#!/usr/bin/env python3
"""Offline cross-check of the frozen LEZ road network against OSMnx 2.1.1."""

from __future__ import annotations

import argparse
import json
import math
import sqlite3
import sys
import tempfile
import time
from collections import Counter, defaultdict
from contextlib import closing
from itertools import groupby, islice, pairwise
from pathlib import Path
from xml.etree import ElementTree as xml

import geopandas as gpd
import networkx as nx
import osmnx as ox
import pyogrio
from pyproj import Transformer
from shapely.geometry import Point


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def connect(path):
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    return db


def batches(items, size):
    items = iter(items)
    while batch := list(islice(items, size)):
        yield batch


def fetch_ids(db, query, ids):
    for batch in batches(sorted(ids), 900):
        yield from db.execute(query.format(ids=",".join("?" for _ in batch)), batch)


def graph_from_ways(index, ways, xml_path):
    refs = {node for way in ways.values() for node in way["nodes"]}
    root = xml.Element("osm", version="0.6", generator="LEZ frozen-snapshot audit")
    query = "SELECT payload FROM objects WHERE type='node' AND id IN ({ids})"
    for (payload,) in fetch_ids(index, query, refs):
        node = json.loads(payload)
        xml.SubElement(root, "node", id=str(node["id"]), lat=str(node["lat"]), lon=str(node["lon"]))
    if len(root) != len(refs):
        raise ValueError("OSM way references nodes absent from the frozen index")
    for way_id, obj in ways.items():
        way = xml.SubElement(root, "way", id=str(way_id))
        for node in obj["nodes"]:
            xml.SubElement(way, "nd", ref=str(node))
        for key in ("highway", "junction", "oneway", "name", "name:vi", "layer", "bridge", "tunnel"):
            if key in obj["tags"]:
                xml.SubElement(way, "tag", k=key, v=obj["tags"][key])
    xml.ElementTree(root).write(xml_path, encoding="utf-8", xml_declaration=True)
    return ox.graph.graph_from_xml(xml_path, bidirectional=False, simplify=False, retain_all=True)


def level(tags):
    return tuple(tags.get(k, default) for k, default in (("layer", "0"), ("bridge", "no"), ("tunnel", "no")))


def difference_reason(tags, errors):
    if errors:
        return errors[0].split(":", 1)[0]
    if any(k in tags for k in ("oneway:motorcycle", "oneway:motor_vehicle", "oneway:vehicle")):
        return "vehicle_specific_oneway"
    if any(k in tags for k in ("motorcycle:forward", "motorcycle:backward", "motor_vehicle:forward", "motor_vehicle:backward")):
        return "vehicle_specific_directional_access"
    if tags.get("highway") in ("motorway", "motorway_link") and "oneway" not in tags:
        return "implicit_motorway_direction"
    if tags.get("junction") == "roundabout" and tags.get("oneway") in ("no", "0", "false"):
        return "explicit_two_way_roundabout"
    return "other_direction_tag_difference"


def audit_network(index, network, crs, batch_size, focus_nodes, xml_path, directions):
    stats = Counter()
    flags = []
    direction_rows = []
    directions_by_way = {}
    nearby = defaultdict(set)
    grade_levels = {}
    # Project tables preserve the OSM way and the index range of each physical segment.
    segment_rows = network.execute("""SELECT way_id,segment_id,start_index,end_index,from_node,to_node,length_m
                                      FROM segments ORDER BY way_id,start_index,end_index""")
    arc_rows = network.execute("SELECT way_id,arc_id,part_id,direction,routable FROM arcs ORDER BY way_id")
    segments = groupby(segment_rows, key=lambda row: row["way_id"])
    arcs = groupby(arc_rows, key=lambda row: row["way_id"])
    segment_group, arc_group = next(segments, (None, ())), next(arcs, (None, ()))
    transform = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    ways = (json.loads(row[0]) for row in index.execute("SELECT payload FROM objects WHERE type='way' ORDER BY id"))
    road_ways = (way for way in ways if "highway" in way.get("tags", {}))
    maximum_length_difference = 0.0
    for n_batch, batch in enumerate(batches(road_ways, batch_size), 1):
        by_id = {w["id"]: w for w in batch}
        graph = graph_from_ways(index, by_id, xml_path)
        edges = defaultdict(Counter)
        one_way = set()
        for u, v, data in graph.edges(data=True):
            wid = data["osmid"]
            edges[wid][u, v] += 1
            if data["oneway"]:
                one_way.add(wid)
        node_ids = list(graph)
        x, y = transform.transform([graph.nodes[n]["x"] for n in node_ids], [graph.nodes[n]["y"] for n in node_ids])
        coordinates = dict(zip(node_ids, zip(x, y)))
        for node in focus_nodes & graph.nodes.keys():
            adjacent = {data["osmid"] for _, _, data in graph.in_edges(node, data=True)}
            adjacent.update(data["osmid"] for _, _, data in graph.out_edges(node, data=True))
            for wid in adjacent:
                tags = by_id[wid]["tags"]
                name = tags.get("name") or tags.get("name:vi")
                if name and tags["highway"] in ("primary", "primary_link"):
                    nearby[node].add((wid, name, level(tags)))

        for way_id, way in by_id.items():
            refs, tags = way["nodes"], way["tags"]
            forward = Counter(pairwise(refs))
            backward = Counter({(v, u): count for (u, v), count in forward.items()})
            observed = edges[way_id]
            if len(refs) < 2:
                stats["ways_with_fewer_than_two_refs"] += 1
                generic = ()
            elif way_id not in one_way and observed == forward + backward:
                generic = ("forward", "backward")
            elif way_id in one_way and observed == forward == backward:
                # Symmetric loops/backtracks can have identical ordered pair counts.
                stats["symmetric_oneway_ways"] += 1
                generic = ("backward",) if tags.get("oneway") in ("-1", "reverse", "T") else ("forward",)
            elif way_id in one_way and observed == forward:
                generic = ("forward",)
            elif way_id in one_way and observed == backward:
                generic = ("backward",)
            else:
                generic = ()
                flags.append(("osmnx_pair_count_or_order", way_id, ""))
            allowed, errors = directions(tags)
            directions_by_way[way_id] = (generic, tuple(allowed))
            for node in refs[1:-1]:
                signature = level(tags)
                previous = grade_levels.setdefault(node, signature)
                if previous != signature:
                    # Store only IDs here. Resolve all involved ways in the review step.
                    grade_levels[node] = None

            seen_routable_difference = False
            if arc_group[0] == way_id:
                for arc in arc_group[1]:
                    stats["project_arcs_checked"] += 1
                    if arc["direction"] not in allowed:
                        flags.append(("project_arc_direction_conflict", way_id, arc["arc_id"]))
                    if arc["routable"]:
                        stats["project_routable_arcs_checked"] += 1
                        if arc["direction"] not in generic:
                            seen_routable_difference = True
                            stats["routable_arcs_absent_in_generic_direction"] += 1
                arc_group = next(arcs, (None, ()))
            if set(generic) != set(allowed) and len(refs) >= 2:
                stats["direction_difference_ways"] += 1
                direction_rows.append({"way_id": way_id, "street_osm": tags.get("name", ""), "highway": tags["highway"],
                                       "oneway": tags.get("oneway", ""), "oneway_motorcycle": tags.get("oneway:motorcycle", ""),
                                       "osmnx": "/".join(generic), "project": "/".join(allowed),
                                       "reason": difference_reason(tags, errors), "has_routable_osmnx_difference": seen_routable_difference})

            # Zero-length fragments can be omitted when building the project segments.
            distances = [math.dist(coordinates[u], coordinates[v]) for u, v in pairwise(refs)]
            if segment_group[0] == way_id:
                prev_end = 0
                for seg in segment_group[1]:
                    stats["project_segments_checked"] += 1
                    a, b = seg["start_index"], seg["end_index"]
                    if not prev_end <= a < b < len(refs):
                        flags.append(("invalid_source_index_range", way_id, seg["segment_id"]))
                        continue
                    if sum(distances[prev_end:a]) > 1e-6:
                        flags.append(("positive_length_gap_between_segments", way_id, seg["segment_id"]))
                    prev_end = b
                    if (seg["from_node"], seg["to_node"]) != (f"osm/{refs[a]}", f"osm/{refs[b]}"):
                        flags.append(("wrong_project_segment_endpoints", way_id, seg["segment_id"]))
                    delta = abs(sum(distances[a:b]) - seg["length_m"])
                    maximum_length_difference = max(maximum_length_difference, delta)
                    if delta > 0.02:
                        flags.append(("segment_length_diff_over_2cm", way_id, seg["segment_id"]))
                if sum(distances[prev_end:]) > 1e-6:
                    flags.append(("positive_length_gap_at_way_end", way_id, ""))
                segment_group = next(segments, (None, ()))
            elif sum(distances) > 1e-6:
                flags.append(("positive_length_way_absent_from_project", way_id, ""))
        stats.update(road_ways=len(batch), osmnx_edges=graph.number_of_edges(), batches=1)
        print(f"OSMnx {n_batch:02d} · {stats['road_ways']:,} ways · {stats['project_segments_checked']:,} segments", flush=True)

    if segment_group[0] is not None or arc_group[0] is not None:
        raise ValueError("Project network contains ways absent from the frozen index")
    return (dict(stats, max_project_segment_length_difference_m=maximum_length_difference), flags,
            direction_rows, directions_by_way, nearby, {n for n, sig in grade_levels.items() if sig is None})


def verify_walks(network, scenarios, way_directions, MotorcycleNetwork):
    wanted = {arc for scenario in scenarios for r in scenario["walks"] for arc in r["arc_ids"]}
    arcs = {r["arc_id"]: dict(r) for r in fetch_ids(network, "SELECT * FROM arcs WHERE arc_id IN ({ids})", wanted)}
    turns = [dict(r) for r in network.execute("SELECT * FROM turn_rules") if r["from_arc"] in wanted]
    graph = MotorcycleNetwork({"arcs": [a for a in arcs.values() if a["routable"]], "turn_rules": turns})
    route_rows = []
    for scenario in scenarios:
        for route in scenario["walks"]:
            route_id = route["route_id"]
            arc_ids = route["arc_ids"]
            valid, why = graph.validate_walk(arc_ids)
            route_arcs = [arcs[aid] for aid in arc_ids if aid in arcs]
            measured_length = sum(a["length_m"] for a in route_arcs)
            different = [a for a in route_arcs if a["direction"] not in way_directions[a["way_id"]][0]]
            route_rows.append({"scenario": scenario["name"], "route_id": route_id, "selected": route_id in scenario["selected"],
                               "valid_turn_aware_walk": valid and bool(arc_ids), "error": why or "",
                               "ordered_part_ids_match": [a["part_id"] for a in route_arcs] == route["part_ids"],
                               "length_difference_m": abs(measured_length - route["length_m"]), "traversed_length_m": measured_length,
                               "generic_direction_conflict_arcs": len(different),
                               "generic_direction_conflict_m": sum(a["length_m"] for a in different)})
    return route_rows


def rc1_overlay(network, gpkg, scenarios, evidence):
    a = scenarios[0]["A"]
    if any(not a.equals(s["A"]) for s in scenarios):
        raise ValueError("The two A polygons differ, so their RC1 inventories require separate overlays")
    segments = pyogrio.read_dataframe(gpkg, layer="segments", bbox=a.bounds, where="rc = 'RC1'",
                                     columns=["segment_id", "way_id", "tags_json", "reason"], read_geometry=False)
    parts = pyogrio.read_dataframe(gpkg, layer="scope_parts", bbox=a.bounds).merge(segments, on="segment_id")
    parts["length_inside_A_m"] = parts.geometry.intersection(a).length
    parts = parts[parts["length_inside_A_m"] > 1e-6].copy()
    routable = {r[0] for r in fetch_ids(network, "SELECT DISTINCT part_id FROM arcs WHERE routable=1 AND part_id IN ({ids})",
                                      set(parts["part_id"]))}
    parts["base_routable"] = parts["part_id"].isin(routable)
    parts["wholly_in_A"] = parts.geometry.difference(a.buffer(0.001)).length <= 0.02
    summary = {}
    for scenario in scenarios:
        name = scenario["name"]
        intersects = parts.geometry.intersects(scenario["uncertainty"])
        parts[f"intersects_band_{name}"] = intersects
        eligible = parts[parts["base_routable"] & parts["wholly_in_A"] & ~intersects]
        summary[name] = dict(eligible_parts=len(eligible), eligible_length_m=float(eligible.length_m.sum()),
                             parts_intersecting_band=int(intersects.sum()))
    # The earlier A×RC1 inventory was computed on parts that passed the base road rules.
    expected = {item["part_id"]: item["overlay_in_A_length_m"] for item in evidence["physical_parts"]}
    eligible_source = parts[parts["base_routable"]].set_index("part_id")
    if set(eligible_source.index) != set(expected) or any(
        abs(eligible_source.loc[pid, "length_inside_A_m"] - length) > 0.02 for pid, length in expected.items()
    ):
        raise ValueError("The audited base-routable A×RC1 overlay differs from the frozen inventory")
    return parts, summary


def rc1_review(parts, nearby, scenarios):
    rows = []
    for part in parts.sort_values("part_id").to_dict(orient="records"):
        tags = json.loads(part["tags_json"])
        name = tags.get("name") or tags.get("name:vi") or ""
        endpoint_names = []
        supporting_ways = set()
        for endpoint in (part["from_node"], part["to_node"]):
            node = int(endpoint.removeprefix("osm/")) if endpoint.startswith("osm/") else None
            candidates = {(wid, n) for wid, n, sig in nearby.get(node, ()) if wid != part["way_id"] and sig == level(tags)}
            endpoint_names.append({n for _, n in candidates})
            supporting_ways.update(wid for wid, _ in candidates)
        rows.append({"part_id": part["part_id"], "way_id": part["way_id"], "street_osm": name,
                     "length_inside_A_m": part["length_inside_A_m"], "base_routable": part["base_routable"],
                     "access_status": part["access_status"], "base_network_reason": part["reason"],
                     "wholly_in_A": part["wholly_in_A"],
                     **{f"intersects_band_{s['name']}": part[f"intersects_band_{s['name']}"] for s in scenarios},
                     "same_level_named_neighbors": " | ".join(sorted(endpoint_names[0] | endpoint_names[1])) if not name else "",
                     "names_at_both_ends": " | ".join(sorted(endpoint_names[0] & endpoint_names[1])) if not name else "",
                     "supporting_osm_way_ids": "/".join(map(str, sorted(supporting_ways))) if not name else "",
                     "geometry": part["geometry"]})
    return rows


def ordered_pairs(way, directions):
    refs = way["nodes"]
    if "forward" in directions:
        yield from pairwise(refs)
    if "backward" in directions:
        yield from pairwise(reversed(refs))


def via_way_check(members, ways, way_directions):
    """Narrow geometry screening for single-via-way relations awaiting review."""
    roles = [[m["ref"] for m in members if m["role"] == role and m["type"] == "way"]
             for role in ("from", "via", "to")]
    if any(len(ids) != 1 for ids in roles):
        return "complex_membership", []
    source, via, target = (ids[0] for ids in roles)
    if any(wid not in ways or wid not in way_directions for wid in (source, via, target)):
        return "missing_road_member", []
    via_graph = nx.DiGraph(ordered_pairs(ways[via], way_directions[via][1]))
    entries = {v for u, v in ordered_pairs(ways[source], way_directions[source][1]) if u != v and v in via_graph}
    exits = {u for u, v in ordered_pairs(ways[target], way_directions[target][1]) if u != v and u in via_graph}
    if not entries or not exits:
        return "no_directed_entry_or_exit", []
    if len(entries) != 1 or len(exits) != 1 or entries == exits:
        return "ambiguous_entry_or_exit", []
    paths = list(islice(nx.all_simple_paths(via_graph, next(iter(entries)), next(iter(exits))), 2))
    if len(paths) == 1:
        return "one_directed_via_chain", paths[0]
    return ("multiple_via_chains" if paths else "no_directed_via_chain"), []


def turn_review(index, network, way_directions, rc1_way_ids):
    turns = [dict(r, members=json.loads(r["members_json"])) for r in network.execute(
        "SELECT * FROM restrictions WHERE status='review_required' ORDER BY restriction_id")]
    wanted_ways = {m["ref"] for r in turns for m in r["members"] if m["type"] == "way"}
    ways = {r[0]: json.loads(r[1]) for r in fetch_ids(index, "SELECT id,payload FROM objects WHERE type='way' AND id IN ({ids})", wanted_ways)}
    result = []
    for turn in turns:
        members = turn["members"]
        by_role = {role: [m for m in members if m["role"] == role] for role in ("from", "via", "to")}
        review, chain = (via_way_check(members, ways, way_directions) if turn["reason"] == "via_way_state_not_implemented"
                         else ("", []))
        via_nodes = [m["ref"] for m in by_role["via"] if m["type"] == "node"]
        via_ways = [ways[m["ref"]]["nodes"] for m in by_role["via"] if m["type"] == "way" and m["ref"] in ways]
        via_refs = [node for refs in via_ways for node in refs]
        anchor = next(iter(via_nodes), None)
        if anchor is None and (refs := chain or via_refs):
            anchor = refs[len(refs) // 2]
        related = {m["ref"] for m in members if m["type"] == "way"}
        names = {ways[wid]["tags"].get("name", "") for wid in related if wid in ways}
        result.append(dict(osm_relation_id=turn["restriction_id"], restriction=turn["value"],
                           reason=turn["reason"], via_screen=review, osm_node_for_map=anchor,
                           via_chain_nodes="/".join(map(str, chain)), streets_osm=" | ".join(sorted(names - {""})),
                           member_way_ids="/".join(map(str, sorted(related))), relates_to_A_RC1=bool(related & rc1_way_ids),
                           missing_roles="/".join(role for role, items in by_role.items() if not items)))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--batch-size", type=int, default=12000)
    args = parser.parse_args()
    work, out = args.work.resolve(), args.output.resolve()
    if args.batch_size < 1:
        parser.error("--batch-size must be positive")
    sys.path.insert(0, str(work))
    from scripts.lez.access import directions
    from scripts.lez.common import atomic_json, file_hash, input_path, write_csv
    from scripts.lez.graph import MotorcycleNetwork
    from scripts.lez.osm_index import inventory

    def verified(path, expected):
        actual = file_hash(path)
        if actual != expected:
            raise ValueError(f"SHA-256 mismatch for {path.name}")
        return actual

    started = time.monotonic()
    pipeline = read_json(work / "reports/lez/latest_pipeline.json")
    network_dir = input_path(work, pipeline["paths"]["network_dir"])
    index_dir = input_path(work, pipeline["paths"]["index_dir"])
    net_manifest = read_json(network_dir / "manifest.json")
    osm_manifest = read_json(index_dir / "manifest.json")
    net_report, osm_report = net_manifest["report"], osm_manifest["report"]
    tiles = inventory(work)
    if not tiles["is_full_scope"] or any(tiles[k] != osm_report[k] for k in ("snapshot_utc", "tiles", "metric_crs")):
        raise ValueError("Frozen index and validated tile inventory differ")
    snapshot = tiles["snapshot_utc"]
    if net_report["snapshot_utc"] != snapshot or not net_report["is_full_scope"]:
        raise ValueError("Frozen index and network snapshot or extent differ")
    osm_path, net_path = index_dir / "osm_index.sqlite", network_dir / "network_tables.sqlite"
    network_gpkg = network_dir / "network.gpkg"
    osm_sha = verified(osm_path, osm_manifest["output_hashes"][osm_path.name])
    if osm_sha != net_report["input_hashes"]["index"]:
        raise ValueError("Frozen network was built from a different OSM index")
    net_sha = verified(net_path, net_manifest["output_hashes"][net_path.name])
    verified(network_gpkg, net_manifest["output_hashes"][network_gpkg.name])
    scenarios = []
    for name, root in (("lez2030", work), ("ring1", work / "data/processed/ring1_scenario")):
        selection = read_json(root / "reports/selection/latest_selection_30.json")
        sampling = read_json(root / "reports/sampling/latest_sampling_abc.json")
        if selection["snapshot_utc"] != snapshot or selection["source_bundle"] != sampling["paths"]["directory"]:
            raise ValueError(f"Selection {name} does not match the frozen sampling source")
        directory = input_path(root, selection["source_bundle"])
        walk_path = directory / "candidate_walks.json"
        gate_hashes = selection["mandatory_gates"]["input_hashes"]
        walk_sha, = [value for path, value in gate_hashes.items() if path.endswith("/candidate_walks.json")]
        graph_sha, = [value for path, value in gate_hashes.items() if path.endswith("/motorcycle_graph.json.gz")]
        if graph_sha != net_manifest["output_hashes"]["motorcycle_graph.json.gz"]:
            raise ValueError(f"Selection {name} was built from a different motorcycle graph")
        verified(walk_path, walk_sha)
        for filename in ("sampling_zones.gpkg", "abc_boundaries.gpkg"):
            sha, = [value for path, value in gate_hashes.items() if path.endswith(f"/{filename}")]
            verified(directory / filename, sha)
        walks = read_json(walk_path)
        selected = set(selection["selected_route_ids"])
        if len(walks) != len({w["route_id"] for w in walks}) or not selected <= {w["route_id"] for w in walks}:
            raise ValueError(f"Invalid route IDs in {name}")
        a = pyogrio.read_dataframe(directory / "sampling_zones.gpkg", layer="lez2027").geometry.union_all()
        uncertainty = pyogrio.read_dataframe(directory / "abc_boundaries.gpkg", layer="routing_exclusion").geometry.union_all()
        scenarios.append(dict(name=name, selected=selected, walks=walks, walk_sha256=walk_sha, A=a, uncertainty=uncertainty))
    rc1 = read_json(work / "reports/sampling/A_RC1_limitation.json")
    if rc1["snapshot_utc"] != snapshot or rc1["sampling_bundle"] != read_json(work / "reports/selection/latest_selection_30.json")["source_bundle"]:
        raise ValueError("A×RC1 inventory does not match the audited LEZ 2030 bundle")

    print(f"Đã kiểm tra SHA-256 của {tiles['selected_tiles']} ô, chỉ mục OSM và mạng xe máy", flush=True)
    out.mkdir(parents=True, exist_ok=True)
    with closing(connect(osm_path)) as index, closing(connect(net_path)) as network, tempfile.TemporaryDirectory() as tmp:
        rc1_parts, eligibility = rc1_overlay(network, network_gpkg, scenarios, rc1)
        focus = {int(p[4:]) for key in ("from_node", "to_node") for p in rc1_parts[key] if p.startswith("osm/")}
        stats, flags, direction_rows, by_way, nearby, grade_nodes = audit_network(
            index, network, tiles["metric_crs"], args.batch_size, focus, Path(tmp) / "roads.osm", directions)
        for expected, actual in (("highway_ways", "road_ways"), ("segments", "project_segments_checked"),
                                 ("arcs", "project_arcs_checked"), ("routable_arcs", "project_routable_arcs_checked"),
                                 ("interior_node_level_conflicts", None)):
            count = len(grade_nodes) if actual is None else stats[actual]
            if count != net_report[expected]:
                raise ValueError(f"Coverage mismatch for {expected}: {count} != {net_report[expected]}")
        route_rows = verify_walks(network, scenarios, by_way, MotorcycleNetwork)
        rc1_rows = rc1_review(rc1_parts, nearby, scenarios)
        turns = turn_review(index, network, by_way, set(rc1_parts["way_id"]))
        node_ids = {row["osm_node_for_map"] for row in turns if row["osm_node_for_map"] is not None}
        turn_points = {n: Point(obj["lon"], obj["lat"]) for n, payload in fetch_ids(
            index, "SELECT id,payload FROM objects WHERE type='node' AND id IN ({ids})", node_ids) for obj in [json.loads(payload)]}
        grade_points = []
        for row in fetch_ids(index, "SELECT id,payload FROM objects WHERE type='node' AND id IN ({ids})", grade_nodes):
            grade_points.append((row[0], json.loads(row[1])))
        known_issues = [dict(row) for row in network.execute("SELECT * FROM issues ORDER BY kind,object_id")]

    gpkg = out / "kiem_tra_osmnx.gpkg"
    with tempfile.TemporaryDirectory(dir=out) as staging:
        draft = Path(staging) / gpkg.name
        gpd.GeoDataFrame(rc1_rows, crs=tiles["metric_crs"]).to_file(draft, layer="A_RC1_doi_chieu", engine="pyogrio")
        if grade_points:
            gpd.GeoDataFrame({"osm_node_id": [node for node, _ in grade_points]},
                             geometry=gpd.points_from_xy([p["lon"] for _, p in grade_points], [p["lat"] for _, p in grade_points]),
                             crs="EPSG:4326").to_file(draft, layer="nut_khac_cao_do", engine="pyogrio")
        if turns:
            mapped = [dict(row, geometry=turn_points.get(row["osm_node_for_map"])) for row in turns]
            gpd.GeoDataFrame(mapped, crs="EPSG:4326").to_file(draft, layer="han_che_re_can_kiem_tra", engine="pyogrio")
        draft.replace(gpkg)
    if direction_rows:
        write_csv(out / "doi_chieu_chieu_di.csv", direction_rows, list(direction_rows[0]))
    write_csv(out / "kiem_tra_tuyen.csv", route_rows, list(route_rows[0]))
    write_csv(out / "A_RC1_doi_chieu.csv", rc1_rows, [k for k in rc1_rows[0] if k != "geometry"])
    if turns:
        write_csv(out / "han_che_re_can_kiem_tra.csv", turns, list(turns[0]))
    write_csv(out / "bat_thuong_mang.csv", [dict(zip(("check", "way_id", "object_id"), row)) for row in flags],
              ("check", "way_id", "object_id"))
    summary = {}
    for scenario in scenarios:
        rows = [r for r in route_rows if r["scenario"] == scenario["name"]]
        selected = [r for r in rows if r["selected"]]
        failed = [r["route_id"] for r in rows if not r["valid_turn_aware_walk"] or not r["ordered_part_ids_match"] or r["length_difference_m"] > 0.02]
        summary[scenario["name"]] = dict(candidates=len(rows), selected=len(selected), failed=failed,
            candidates_with_generic_direction_difference=[r["route_id"] for r in rows if r["generic_direction_conflict_arcs"]],
            selected_with_generic_direction_difference=[r["route_id"] for r in selected if r["generic_direction_conflict_arcs"]],
            max_walk_length_difference_m=max(r["length_difference_m"] for r in rows),
            candidate_walks_sha256=scenario["walk_sha256"])
    report = dict(snapshot_utc=snapshot, tiles=tiles["selected_tiles"], metric_crs=tiles["metric_crs"],
                  osmnx_version=ox.__version__, pyogrio_version=pyogrio.__version__, python=sys.version.split()[0],
                  index_sha256=osm_sha, network_sqlite_sha256=net_sha, network_calls=0,
                  network=stats, checks_flagged=dict(Counter(f[0] for f in flags)),
                  generic_direction_difference_reasons=dict(Counter(r["reason"] for r in direction_rows)),
                  grade_conflict_nodes=len(grade_nodes), known_source_issues=known_issues,
                  unresolved_turns=dict(Counter(row["reason"] for row in turns)),
                  via_way_screen=dict(Counter(row["via_screen"] for row in turns if row["via_screen"])),
                  turn_records_mapped=sum(row["osm_node_for_map"] in turn_points for row in turns),
                  distinct_turn_map_nodes=len(turn_points), routes=summary,
                  A_RC1=dict(all_source_parts=len(rc1_rows), base_routable_parts=int(rc1_parts["base_routable"].sum()),
                             all_source_overlay_length_m=float(rc1_parts.length_inside_A_m.sum()),
                             reference_overlay_length_m=rc1["evidence"]["network_overlay_length_m"],
                             extra_review_parts=[r["part_id"] for r in rc1_rows if not r["base_routable"]],
                             scenarios=eligibility,
                             unnamed_parts=sum(not r["street_osm"] for r in rc1_rows),
                             unnamed_with_context=sum(bool(r["same_level_named_neighbors"]) for r in rc1_rows),
                             unnamed_with_common_name_both_ends=sum(bool(r["names_at_both_ends"]) for r in rc1_rows)),
                  elapsed_seconds=round(time.monotonic() - started, 2))
    atomic_json(out / "audit_report.json", report)
    print(json.dumps(report, indent=2, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
