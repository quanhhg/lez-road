"""Build KV1/KV2 map context from the official listed streets and cached OSM.

The Appendix 1 maps are raster illustrations. This tool extracts contours
from the local OSM road graph using recorded street-junction node anchors.
The contours are separately versioned interpretive map context.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile

from qgis.core import (
    QgsApplication,
    QgsCoordinateReferenceSystem,
    QgsProject,
    QgsVectorLayer,
    QgsWkbTypes,
)

DEFINITIONS = {
    'KV1': {
        'streets': ['Tràng Tiền', 'Hàng Khay', 'Lê Thái Tổ', 'Hàng Đào',
                    'Hàng Ngang', 'Hàng Buồm', 'Mã Mây', 'Hàng Bạc', 'Hàng Mắm',
                    'Nguyễn Hữu Huân', 'Lý Thái Tổ', 'Ngô Quyền'],
        'junctions': [75618029, 75617751, 6644523689, 75618721, 81795094,
                      81795093, 317156881, 84786846, 4023155512, 84787075,
                      104768131, 13026719368, 13026719363, 75618029],
        'area_km2': 0.45,
        'area_bounds_km2': [0.34, 0.55],
        'perimeter_m': 3200,
        'joins': ['Lý Thái Tổ → Ngô Quyền: OSM centerline junction near Vườn hoa Con Cóc; '
                  'a short proxy link is only for the map outline.'],
    },
    'KV2': {
        'streets': ['Tràng Thi', 'Thợ Nhuộm', 'Hàng Bông', 'Phùng Hưng',
                    'Lê Văn Linh', 'Phan Đình Phùng', 'Hàng Đậu', 'Trần Nhật Duật',
                    'Trần Quang Khải', 'Tràng Tiền', 'Quảng trường Cách mạng Tháng Tám', 'Hàng Khay'],
        'junctions': [6644523689, 92383107, 6647148044, 6648066799, 438166276, 2290021880, 103016321,
                      103015876, 103021827, 84797193, 6600251031, 6648055354, 993037757, 75617751, 6644523689],
        'area_km2': 1.65,
        'area_bounds_km2': [1.3, 1.95],
        'perimeter_m': 5500,
        'joins': ['Connect the two Phùng Hưng spans via their shared OSM segment on Lê Văn Linh.',
                  'Connect the two Tràng Tiền spans at Nhà hát Lớn via Quảng trường Cách mạng Tháng Tám.'],
    },
}

SOURCE_FILES = (
    'data/raw/legal/decision_3273_20260629.pdf',
    'data/raw/legal/decision_3273_map_appendices.pdf',
    'data/raw/legal/lez_vd1_project_report.pdf',
)

GEOMETRY_STATUS = 'official_map_informed_cached_osm_street_contour_proxy'


def build(work, output):
    sys.path.insert(0, str(work / 'scripts'))
    from lez import policy_boundaries
    from lez.common import atomic_json, file_hash
    from lez.gis import sink

    policy = json.loads((work / 'config/lez_policy.json').read_text())
    sources_by_path = {item['path']: item for item in policy['local_sources']}
    sources = []
    for name in SOURCE_FILES:
        source = sources_by_path[name]
        if file_hash(work / name) != source['sha256']:
            raise ValueError(f'Unexpected source PDF hash for {name}')
        sources.append({k: source[k] for k in ('path', 'sha256', 'url')})

    network = (work / 'data/processed/network.gpkg').resolve()
    layer = QgsVectorLayer(str(network) + '|layername=segments', 'source_segments', 'ogr')
    if not layer.isValid() or layer.crs().authid() != 'EPSG:3405':
        raise ValueError('Cached OSM source segments must be valid EPSG:3405')
    crs = QgsCoordinateReferenceSystem('EPSG:3405')
    context = QgsProject.instance().transformContext()
    contours = {}
    descriptions = {}
    with sqlite3.connect(network.as_uri() + '?mode=ro&immutable=1', uri=True) as db:
        for name, zone in DEFINITIONS.items():
            waypoints = []
            for node in zone['junctions']:
                row = db.execute('select lon,lat from nodes where node_id=?', (f'osm/{node}',)).fetchone()
                if row is None:
                    raise ValueError(f'Missing OSM junction anchor {node} for {name}')
                waypoints.append(row)
            names = [prefix + street for street in zone['streets'] for prefix in ('', 'Phố ', 'Đường ')]
            contours[name], _, descriptions[name] = policy_boundaries._pilot_geometry(layer, {
                'names': names,
                'official_street_names': zone['streets'],
                'bbox_wgs84': [105.833, 21.015, 105.873, 21.048],
                'maximum_component_snap_m': 12,
                'maximum_waypoint_offset_m': 0.1,
                'waypoints_wgs84': waypoints,
                'reference_area_km2': zone['area_km2'],
                'area_bounds_km2': zone['area_bounds_km2'],
                'reference_perimeter_m': zone['perimeter_m'],
                'map_informed_connectors': zone['joins'],
                'interpretation_issues': ['Street-centerline contours for map context.'],
            }, context)
            actual = [p['source_node'] for p in descriptions[name]['waypoints']]
            expected = [f'osm/{node}' for node in zone['junctions']]
            if actual != expected:
                raise ValueError(f'Nearest OSM anchors for {name} disagree with source junction IDs')
            if descriptions[name]['declared_official_streets_absent_from_final_trace']:
                raise ValueError(f'Boundary trace for {name} omits named streets')

    output.mkdir(parents=True, exist_ok=True)
    path = output / 'pilot_subzones.gpkg'
    if path.exists():
        raise FileExistsError(path)
    columns = [('zone_id', 'str'), ('geometry_status', 'str'), ('official_gis_verified', 'bool'),
               ('area_km2', 'float'), ('perimeter_m', 'float')]
    with sink(path, 'pilot_subzones', columns, QgsWkbTypes.Polygon, crs, context) as out:
        for name, geometry in contours.items():
            out.add({'zone_id': name, 'geometry_status': GEOMETRY_STATUS,
                     'official_gis_verified': False, 'area_km2': geometry.area()/1e6,
                     'perimeter_m': geometry.length()}, geometry)
    reloaded = QgsVectorLayer(str(path) + '|layername=pilot_subzones', 'pilot_subzones_qa', 'ogr')
    if not reloaded.isValid() or reloaded.crs().authid() != 'EPSG:3405' or reloaded.featureCount() != 2:
        raise RuntimeError('Pilot subzone output failed GeoPackage QA')
    for feature in reloaded.getFeatures():
        geometry = feature.geometry()
        if not geometry.isGeosValid() or geometry.symDifference(contours[feature['zone_id']]).area() > 0.1:
            raise RuntimeError('Pilot subzone differs after GeoPackage round-trip')
    report = {
        'method': GEOMETRY_STATUS,
        'purpose': 'panorama_map_context_only',
        'metric_crs': 'EPSG:3405',
        'official_policy_published': True,
        'official_gis_verified': False,
        'scope': 'KV1 and KV2 full nested extents. Existing A is KV3 outer contour.',
        'sources': sources,
        'source_pdf_sections': 'Đề án trang in 17; Phụ lục 1 trang 1–2',
        'source_network': 'data/processed/network.gpkg',
        'source_network_sha256': file_hash(network),
        'zones': descriptions,
        'kv1_outside_kv2_m2': contours['KV1'].difference(contours['KV2']).area(),
    }
    atomic_json(output / 'pilot_subzones_report.json', report)
    for name, zone in descriptions.items():
        print(name, zone['area_km2'], zone['perimeter_m'], zone['component_snap_total_m'])
    print('KV1 outside KV2 (m²):', report['kv1_outside_kv2_m2'])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('work', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    QgsApplication.setPrefixPath(os.environ['QGIS_PREFIX_PATH'], True)
    with tempfile.TemporaryDirectory(prefix='qgis_pilot_') as profile:
        app = QgsApplication([], False, profile)
        app.initQgis()
        try:
            build(args.work.resolve(), args.output.resolve())
        finally:
            app.exitQgis()


if __name__ == '__main__':
    main()
