"""Build a self-contained SVG review map from a sampling and selection bundle.

Run with the project's PyQGIS interpreter. All geometry is read from local
inputs. The only external map links are opt-in Google Maps directions previews.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import csv
import json
import math
import os
from pathlib import Path
import re
from urllib.parse import urlencode

from qgis.core import (
    QgsApplication,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsFeatureRequest,
    QgsGeometry,
    QgsProject,
    QgsRectangle,
    QgsVectorLayer,
    QgsWkbTypes,
)


def read_layer(path, layer_name, required=True):
    source = QgsVectorLayer(f"{path.resolve()}|layername={layer_name}", layer_name, "ogr")
    if not source.isValid():
        if required:
            raise ValueError(f"Không mở được lớp {layer_name} trong {path.name}.")
        return None
    return source


def records(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        result = {}
        for row in csv.DictReader(stream):
            route_id = row["route_id"]
            if route_id in result:
                raise ValueError(f"Mã tuyến {route_id} bị lặp trong {path.name}.")
            result[route_id] = row
        return result


def metric(geometry, layer, context):
    copied = QgsGeometry(geometry)
    if layer.crs().authid() != "EPSG:3405":
        crs = QgsCoordinateReferenceSystem("EPSG:3405")
        copied.transform(QgsCoordinateTransform(layer.crs(), crs, context))
    return copied


def bounds(rectangle):
    return [
        round(rectangle.xMinimum(), 1),
        round(-rectangle.yMaximum(), 1),
        round(rectangle.width(), 1),
        round(rectangle.height(), 1),
    ]


def svg_path(geometry):
    if geometry.isNull() or geometry.isEmpty():
        return ""
    kind = geometry.type()
    if kind == QgsWkbTypes.PolygonGeometry:
        polygons = geometry.asMultiPolygon() if geometry.isMultipart() else [geometry.asPolygon()]
        lines = [ring for polygon in polygons for ring in polygon]
        close = "z"
    elif kind == QgsWkbTypes.LineGeometry:
        lines = geometry.asMultiPolyline() if geometry.isMultipart() else [geometry.asPolyline()]
        close = ""
    else:
        raise ValueError(f"Kiểu hình học không hỗ trợ {geometry.wkbType()}.")
    return " ".join(
        "M" + " ".join(f"{p.x():.1f},{-p.y():.1f}" for p in line) + close
        for line in lines if line
    )


def arc_key(features, field, identifier):
    rows = [feature for feature in features if str(feature[field]).casefold() == identifier.casefold()]
    if len(rows) != 1:
        raise ValueError(f"Cần đúng một hình học cho {identifier}.")
    return rows[0]


def directions(anchor_points):
    if len(anchor_points) < 2:
        return ""
    return "https://www.google.com/maps/dir/?" + urlencode({
        "api": 1,
        "origin": anchor_points[0],
        "destination": anchor_points[-1],
        "waypoints": "|".join(anchor_points[1:-1]),
        "travelmode": "two-wheeler",
    })


def render(args):
    ctx = QgsProject.instance().transformContext()
    geography = args.sampling_dir / "abc_boundaries.gpkg"
    routes_gpkg = args.sampling_dir / "candidate_routes.gpkg"
    areas = read_layer(geography, "abc_groups")
    rings = read_layer(geography, "ring_polygons")
    policy = read_layer(geography, "policy_zones")
    zone_features = list(areas.getFeatures())
    ring1 = metric(arc_key(rings.getFeatures(), "ring_id", "ring1").geometry(), rings, ctx)
    lez2030 = metric(arc_key(policy.getFeatures(), "zone_id", "lez2030").geometry(), policy, ctx)
    hanoi = QgsRectangle(areas.extent())
    if areas.crs().authid() != "EPSG:3405":
        extent = QgsCoordinateTransform(areas.crs(), QgsCoordinateReferenceSystem("EPSG:3405"), ctx)
        hanoi = extent.transformBoundingBox(hanoi)

    sampling_scope = json.loads((args.sampling_dir / "report.json").read_text(encoding="utf-8"))
    zone_b = arc_key(zone_features, "abc_group", "B")
    b_geometry = metric(zone_b.geometry(), areas, ctx)
    ring_scope = b_geometry.difference(ring1).area() < 100
    sampling_scope = sampling_scope.get("scope", "")
    if args.expect_ring1 and not ring_scope:
        raise ValueError("Lớp B vượt Vành đai 1, kiểm tra đúng thư mục kết quả.")
    zone_labels = {
        "A": "LEZ thí điểm 2027",
        "B": "Trong Vành đai 1, ngoài A" if ring_scope else "Trong LEZ 2030, ngoài A",
        "C": "Hà Nội ngoài Vành đai 1" if ring_scope else "Hà Nội ngoài LEZ 2030",
    }
    zones = [
        {"code": name, "label": label,
         "path": svg_path(metric(arc_key(zone_features, "abc_group", name).geometry(), areas, ctx))}
        for name, label in zone_labels.items()
    ]

    pilot = []
    if args.pilot_subzones:
        layer = read_layer(args.pilot_subzones, args.pilot_layer)
        for feature in layer.getFeatures():
            zone_id = str(feature["zone_id"]).strip().upper()
            if zone_id not in {"KV1", "KV2", "KV3"}:
                raise ValueError(f"Không nhận diện được lớp {zone_id}.")
            pilot.append({"code": zone_id, "path": svg_path(metric(feature.geometry(), layer, ctx))})
        if not any(item["code"] == "KV3" for item in pilot):
            pilot.append({"code": "KV3", "path": zones[0]["path"]})
        pilot.sort(key=lambda item: item["code"], reverse=True)

    exclusions = read_layer(geography, "routing_exclusion", required=False)
    exclusion_path = " ".join(
        svg_path(metric(feature.geometry(), exclusions, ctx)) for feature in exclusions.getFeatures()
    ) if exclusions is not None else ""

    names = records(args.selection_dir / "candidate_classification.csv")
    selected = records(args.selection_dir / "selected_routes.csv")
    routes = read_layer(routes_gpkg, "candidate_routes")
    anchors = read_layer(routes_gpkg, "anchors")
    wgs84 = QgsCoordinateTransform(anchors.crs(), QgsCoordinateReferenceSystem("EPSG:4326"), ctx)
    points = defaultdict(list)
    for feature in anchors.getFeatures():
        coordinate = wgs84.transform(feature.geometry().asPoint())
        points[str(feature["route_id"])].append((int(feature["order"]), f"{coordinate.y():.8f},{coordinate.x():.8f}"))

    route_items = []
    for feature in routes.getFeatures():
        key = str(feature["route_id"])
        attrs = names[key]
        zone = str(feature["sampling_zone"])
        target = str(feature["rc_target"])
        geometry = metric(feature.geometry(), routes, ctx)
        outside_ring1_m = geometry.difference(ring1).length()
        inside_ring1_m = geometry.intersection(ring1).length()
        length = geometry.length()
        if geometry.isEmpty() or not math.isfinite(length) or length <= 0:
            raise ValueError(f"Hình học tuyến {key} không dùng được.")
        ring1_status = "outside" if inside_ring1_m < 0.05 else (
            "inside" if outside_ring1_m < 0.05 else "crossing"
        )
        if ring_scope and ring1_status != ("outside" if zone == "C" else "inside"):
            raise ValueError(
                f"Phân vùng {key} khác kết quả giao với Vành đai 1 "
                f"({inside_ring1_m:.3f} m trong, {outside_ring1_m:.3f} m ngoài)."
            )
        center = geometry.interpolate(length / 2).asPoint()
        street_names = [s.strip() for s in re.split(r"\s*→\s*|\s*;\s*", attrs["street_sequence"]) if s.strip()]
        route_items.append({
            "id": key,
            "zone": zone,
            "rc": target,
            "special": zone == "A" and target == "RC1",
            "shareRC1": float(attrs["P_RC1"]),
            "inRing1": ring1_status,
            "inLEZ2030": str(feature["lez2030_group"]),
            "km": round(length / 1000, 3),
            "selected": key in selected,
            "streets": list(dict.fromkeys(street_names)),
            "directions": directions([point for _, point in sorted(points[key])]),
            "path": svg_path(geometry),
            "bounds": bounds(geometry.boundingBox()),
            "center": [round(center.x(), 1), round(-center.y(), 1)],
        })
    route_items.sort(key=lambda row: row["id"])
    if len(route_items) != len(names) or {row["id"] for row in route_items} != set(names):
        raise ValueError("Danh mục tuyến và hình học không khớp.")
    if len(selected) == 0 or set(selected) - set(names):
        raise ValueError("Bộ chọn trống hoặc có mã ngoài danh mục ứng viên.")

    road_paths = []
    if args.network:
        network = read_layer(args.network, "segments")
        network_filter = QgsCoordinateTransform(
            QgsCoordinateReferenceSystem("EPSG:3405"), network.crs(), ctx
        )
        extent = QgsRectangle(ring1.boundingBox())
        extent.grow(6500)
        area_of_interest = network_filter.transformBoundingBox(extent)
        request = QgsFeatureRequest().setFilterRect(area_of_interest)
        request.setFilterExpression(
            '"rc" IN (\'RC1\',\'RC2\') OR "tags_json" LIKE \'%motorway%\' OR "tags_json" LIKE \'%trunk%\''
        )
        request.setSubsetOfAttributes(["rc"], network.fields())
        road_paths = [
            svg_path(metric(feature.geometry(), network, ctx).simplify(8)) for feature in network.getFeatures(request)
        ]

    return {
        "ringScope": ring_scope,
        "samplingScope": sampling_scope,
        "hanoi": bounds(hanoi),
        "inner": bounds(ring1.boundingBox()),
        "zones": zones,
        "ring1": svg_path(ring1),
        "lez2030": svg_path(lez2030),
        "pilot": pilot,
        "uncertainty": exclusion_path,
        "roads": " ".join(path for path in road_paths if path),
        "routes": route_items,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sampling-dir", required=True, type=Path)
    parser.add_argument("--selection-dir", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--network", type=Path, help="Optional OSM network.gpkg for context roads.")
    parser.add_argument("--pilot-subzones", type=Path)
    parser.add_argument("--pilot-layer", default="pilot_subzones")
    parser.add_argument("--expect-ring1", action="store_true")
    args = parser.parse_args()
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    qgis = QgsApplication([], False)
    if prefix := os.environ.get("QGIS_PREFIX_PATH"):
        qgis.setPrefixPath(prefix, True)
    qgis.initQgis()
    payload = render(args)
    template = Path(__file__).with_suffix(".html").read_text(encoding="utf-8")
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(template.replace("__MAP_DATA__", data, 1), encoding="utf-8")
    selected = sum(row["selected"] for row in payload["routes"])
    print(f"{len(payload['routes'])} tuyến ứng viên, {selected} tuyến chọn, {len(payload['pilot'])} lớp KV.")
    print(args.output)


if __name__ == "__main__":
    main()
