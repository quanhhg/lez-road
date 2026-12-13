#!/usr/bin/env python3
"""Compare general and motorcycle-specific OSM speed tags on fixed route pools."""

import argparse
import json
import math
import sys
from pathlib import Path


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def changed(before, after):
    if before is None or after is None:
        return before != after
    return not math.isclose(before, after, abs_tol=1e-9, rel_tol=0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    work = args.work.resolve()
    sys.path.insert(0, str(work))
    from scripts.lez import selection_metrics as metrics
    from scripts.lez.common import atomic_json, input_path, write_csv

    if not hasattr(metrics, "osm_speed"):
        raise RuntimeError("This comparison requires the motorcycle_osm_first speed reader")
    comparisons, affected_parts, report = [], [], {}
    for scenario, root in (("lez2030", work), ("ring1", work / "data/processed/ring1_scenario")):
        options = read(root / "config/selection_30.json")
        parent = read(input_path(root, options["parent_report"]))
        saved = read(root / "reports/selection/latest_selection_30.json")
        if parent["paths"]["directory"] != saved["source_bundle"]:
            raise ValueError(f"Sampling and selection sources differ for {scenario}")
        print(f"{scenario} · nạp tập ứng viên, so sánh hai cách đọc tốc độ", flush=True)
        variants = {}
        for mode in ("general_osm", "motorcycle_osm_first"):
            trial = dict(options, maxspeed_source=mode)
            data = metrics.load_data(root, parent, trial)
            selected, _, _, _ = metrics.select(data, trial)
            variants[mode] = (data, set(selected), metrics.summary(data, selected, options["minimum_cell_fraction"]))
        base, selected_base, base_metrics = variants["general_osm"]
        update, selected_update, update_metrics = variants["motorcycle_osm_first"]
        ids = [row["route_id"] for row in base["features"]]
        if ids != [row["route_id"] for row in update["features"]]:
            raise ValueError(f"Comparison pool order changed for {scenario}")
        expected = set(saved["selected_route_ids"])
        if {ids[i] for i in selected_base} != expected or changed(base_metrics["D_combined"], saved["metrics"]["D_combined"]):
            raise ValueError(f"General-tag selection did not reproduce the saved baseline for {scenario}")
        if base_metrics["quota_bucket_counts"] != update_metrics["quota_bucket_counts"]:
            raise ValueError(f"Selection quota changed for {scenario}")

        direct_changes = {}
        for route in base["walks"]:
            for part_id, arc_id in zip(route["part_ids"], route["arc_ids"], strict=True):
                part = base["parts"][part_id]
                tags = json.loads(part["tags_json"])
                if "maxspeed:motorcycle" not in tags:
                    continue
                direction = {"F": "forward", "B": "backward"}[arc_id.rsplit(":", 1)[-1]]
                old = metrics.osm_speed(tags, direction)
                new = metrics.osm_speed(tags, direction, motorcycle_first=True)
                if not changed(old, new):
                    continue
                record = direct_changes.setdefault(arc_id, dict(scenario=scenario, arc_id=arc_id, part_id=part_id,
                    osm_way_id=part["way_id"], street_osm=tags.get("name", ""), direction=direction,
                    maxspeed_general_kmh=old, maxspeed_motorcycle_kmh=new, arc_length_m=part["length_m"], route_ids=set()))
                record["route_ids"].add(route["route_id"])
        affected_parts.extend(dict(record, route_ids="/".join(sorted(record["route_ids"]))) for record in direct_changes.values())

        current = []
        for i, (old, new) in enumerate(zip(base["features"], update["features"], strict=True)):
            record = dict(scenario=scenario, route_id=ids[i], selected_general=i in selected_base,
                          selected_motorcycle_first=i in selected_update, length_m=old["length_m"],
                          maxspeed_general_kmh=old["maxspeed"], maxspeed_motorcycle_first_kmh=new["maxspeed"],
                          scoring_general_kmh=old["maxspeed_scoring_model"], scoring_motorcycle_first_kmh=new["maxspeed_scoring_model"],
                          raw_value_changed=changed(old["maxspeed"], new["maxspeed"]),
                          model_value_changed=changed(old["maxspeed_scoring_model"], new["maxspeed_scoring_model"]))
            for attribute in ("lanes", "maxspeed"):
                record[f"{attribute}_known_length_fraction_general"] = old[f"{attribute}_known_length_fraction"]
                record[f"{attribute}_known_length_fraction_motorcycle_first"] = new[f"{attribute}_known_length_fraction"]
            current.append(record)
        comparisons.extend(current)
        selected_length = sum(base["features"][i]["length_m"] for i in selected_base)
        missing = {attribute: sum(base["features"][i]["length_m"] * (1 - base["features"][i][f"{attribute}_known_length_fraction"])
                                   for i in selected_base) / selected_length for attribute in ("lanes", "maxspeed")}
        report[scenario] = dict(weights=options["weights"], quota=update_metrics["quota_bucket_counts"],
            direct_changed_ways=len({r["osm_way_id"] for r in direct_changes.values()}),
            direct_changed_arcs=len(direct_changes), direct_changed_routes=sorted({rid for r in direct_changes.values() for rid in r["route_ids"]}),
            changed_raw_candidate_routes=[r["route_id"] for r in current if r["raw_value_changed"]],
            changed_scoring_candidate_routes=[r["route_id"] for r in current if r["model_value_changed"]],
            removed=[ids[i] for i in sorted(selected_base - selected_update)], added=[ids[i] for i in sorted(selected_update - selected_base)],
            D_general=base_metrics["D_combined"], D_motorcycle_first=update_metrics["D_combined"],
            unique_rc_coverage_fraction_general=base_metrics["unique_rc_coverage_fraction"],
            unique_rc_coverage_fraction_motorcycle_first=update_metrics["unique_rc_coverage_fraction"],
            selected_missing_numeric_fraction_by_traversed_length=missing)
    write_csv(args.output / "doi_chieu_toc_do.csv", comparisons, list(comparisons[0]))
    if affected_parts:
        write_csv(args.output / "doan_co_toc_do_xe_may.csv", affected_parts, list(affected_parts[0]))
    atomic_json(args.output / "speed_trial.json", report)
    print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
