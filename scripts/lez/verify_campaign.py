"""Read-only consistency checks for the pinned pre-survey cohort and optional benchmarks."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
import json
from pathlib import Path
import sqlite3
import zipfile
from xml.etree import ElementTree

from . import sampling_abc, trip_processing as trips
from .common import WORK, file_hash, input_path, relative
from .field_workflow import assert_current_source
from .project_automation import maps_cached, validate_sensitivity
from .selection_30 import verify_approved


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def _require(condition, name):
    if not condition:
        raise ValueError("Campaign mismatch: " + str(name))


def _roster(rows, expected, name, column="route_id"):
    _require(Counter(r[column] for r in rows) == Counter(set(expected)), name)


def _versions(rows, routes, name):
    for row in rows:
        rid = row["route_id"]
        _require(rid in routes and all(row[k] == routes[rid][k]
                 for k in ("route_version", "source_bundle_sha256")), f"{name} {rid}")


def _schedule(rows, routes, slots_per_route):
    _versions(rows, routes, "schedule")
    _require(Counter(r["route_id"] for r in rows) == dict.fromkeys(routes, slots_per_route),
             "schedule quota")
    _require(len({r["plan_id"] for r in rows}) == len(rows) and all(r["plan_id"] for r in rows),
             "duplicate or missing plan_id")
    return Counter((r["route_id"], r["time_block"], r["day_type"]) for r in rows)


def _geometry(path, layers):
    with sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True) as db:
        for table, expected in layers.items():
            ids = [row[0] for row in db.execute(f'SELECT route_id FROM "{table}"')]
            _require(Counter(ids) == Counter(set(expected)), table)


def _directions(work, src, chains):
    report = _read(work / "reports/routes/latest_route_instructions.json")
    _require(report["source_bundle_sha256"] == src["source_bundle_sha256"], "T2 source")
    paths = {k: input_path(work, v) for k, v in report["paths"].items()}
    summary = _rows(paths["summary"])
    _roster(summary, chains, "T2 summary")
    _versions(summary, src["routes"], "T2 summary")
    arcs = defaultdict(list)
    for row in _rows(paths["arcs"]):
        seq = arcs[row["route_id"]]
        _require(int(row["order"]) == len(seq), "T2 arc order")
        seq.append(row["arc_id"])
    _require(arcs == chains, "T2 directed arcs")
    _require((work / "maps/route_instructions").resolve() == paths["directory"], "T2 link")
    with zipfile.ZipFile(paths["gpx_zip"]) as archive:
        _require(Counter(archive.namelist()) == Counter(k + ".gpx" for k in chains), "GPX names")
        for rid in chains:
            name = rid + ".gpx"
            data = archive.read(name)
            _require(data == (paths["gpx"] / name).read_bytes(), name)
            root = ElementTree.fromstring(data)
            _require(len(root.findall(".//{*}trkpt")) >= 2, name + " track")
    return report["instruction_count"]


def _itinerary(work, pin):
    """If the survey book is installed locally, compare every WGS84 track point."""
    folder = work / "maps/survey" / pin["name"]
    if not folder.exists():
        return None
    book = _read(folder / "itinerary.json")
    chains = book["primary"]["chains"]
    _require(book["fingerprint"] == pin["experiment_fingerprint"] and
             Counter(rid for chain in chains for rid in chain) == Counter(pin["route_ids"]),
             "survey itinerary")
    def points(data):
        return [(p.attrib["lat"], p.attrib["lon"])
                for p in ElementTree.fromstring(data).findall(".//{*}trkpt")]
    with zipfile.ZipFile(folder / ("Vet_GPX_" + pin["name"] + ".zip")) as archive:
        for rid in pin["route_ids"]:
            name = rid + ".gpx"
            _require(points(archive.read("30_tuyen/" + name)) ==
                     points((work / "maps/route_instructions/gpx" / name).read_bytes()), name + " itinerary")
    return len(chains)


def _comparisons(work, selected, pool):
    results = {}
    manifest = input_path(work, selected["paths"]["directory"]) / "manifest.json"
    for section in ("random_baseline", "benchmarks", "m1_benchmark"):
        report = _read(work / ("reports/selection/latest_" + section + ".json"))
        folder = input_path(work, report["paths"]["directory"])
        sources = (report["source_hashes"] if section == "m1_benchmark"
                   else _read(folder / "inputs.json")["input_hashes"])
        _require(sources.get(relative(manifest, work)) == file_hash(manifest), section)
        if section == "random_baseline":
            _require(report["baseline_selected_ids"] == selected["selected_route_ids"], "M0 reference")
            draws = _rows(folder / "random_sets.csv")
            _require(len(draws) == report["valid_samples"] == 1000, "M0 count")
            for row in draws:
                ids = row["route_ids"].split("|")
                _require(len(set(ids)) == len(ids) == 30 and set(ids) <= pool and
                         Counter(i[0] for i in ids) == selected["metrics"]["sampling_zone_counts"],
                         "M0 draw " + row["sample_id"])
            results["M0_draws"] = len(draws)
            continue
        for method, row in report["methods"].items():
            ids = row["selected_route_ids"]
            _require(len(set(ids)) == len(ids) == 30 and set(ids) <= pool, method)
            if method == "M5":
                _require(ids == selected["selected_route_ids"], "M5 reference")
            results[method] = row["metrics"]["D_combined"]
    _require({"M1", "M2", "M2a", "M2b", "M3", "M4", "M5"} <= results.keys(), "missing comparison")
    return results


def verify_campaign(work=WORK, *, comparisons=False, automation=None):
    """Check current pre-survey outputs. Never re-select, download or import measurements."""
    work = Path(work).resolve()
    sample = sampling_abc.configuration(work)
    config = _read(work / "config/selection_30.json")
    pin = config["approved_selection"]
    sampling = _read(work / "reports/sampling/latest_sampling_abc.json")
    selected = _read(work / "reports/selection/latest_selection_30.json")
    source = input_path(work, sampling["paths"]["directory"])
    directory = input_path(work, selected["paths"]["directory"])
    pool_walks = _read(source / "candidate_walks.json")
    pool = {w["route_id"] for w in pool_walks}
    _require(len(pool) == len(pool_walks) == len(sample["targets"]) ==
             selected["candidate_pool_size"] == selected["baseline_pool"]["route_count"] ==
             selected["mandatory_gates"]["routes_checked"], "candidate pool size")
    _roster(sample["targets"], pool, "candidate targets")
    _require(sampling_abc.ordered_walks_digest(pool_walks) == sample["candidate_walks_digest"],
             "candidate walks")
    _require(input_path(work, selected["source_bundle"]) == source, "selection parent")
    walks = _read(directory / "selected_walks.json")
    verify_approved(config, walks, selected["metrics"]["D_combined"])
    chains = {w["route_id"]: w["arc_ids"] for w in walks}
    ids = set(chains)
    _require(list(chains) == selected["selected_route_ids"] and ids <= pool and
             Counter(i[0] for i in ids) == {"A": 10, "B": 8, "C": 12}, "selected roster")
    _require({w["route_id"]: w["arc_ids"] for w in pool_walks if w["route_id"] in ids}
             == chains, "selected walks vs pool")
    for name, expected in (("selected_routes", ids), ("field_checklist", ids),
                           ("candidate_classification", pool), ("reserve_routes", pool-ids)):
        _roster(_rows(directory / (name + ".csv")), expected, name)
    _geometry(directory / "selected_routes.gpkg", {"selected_routes": ids,
              "reserve_routes": pool-ids, "candidate_assessment": pool})
    _geometry(source / "candidate_routes.gpkg", {"candidate_routes": pool})
    for alias, target in (("candidate_routes_abc.gpkg", source / "candidate_routes.gpkg"),
                          ("selected_routes_30.gpkg", directory / "selected_routes.gpkg")):
        _require((work / "data/processed" / alias).resolve() == target, alias)
    _require(maps_cached(work), "map versions or hashes")
    for entry in _read(work / "maps/routes/route_maps_manifest.json")["exports"]:
        n = entry["total"]
        expected = ids if n == len(ids) else pool
        _require(set(entry["route_ids"]) == expected, "map roster")
        _roster(_rows(work / f"maps/routes/{n}_tuyen_danh_sach.csv"), expected, f"map {n}")
    validate_sensitivity(_read(work / "reports/selection/latest_sensitivity.json"), selected, work)

    field = _read(work / "reports/field/latest_field_workflow.json")
    folder = input_path(work, field["directory"])
    assert_current_source(folder)
    revision = _read(work / "reports/field/latest_survey_revision.json")
    _require(input_path(work, revision["source_campaign"]) == folder, "field revision")
    _require(not revision["surveyed_set_locked"], "a field-approved revision supersedes the pre-survey cohort")
    src = trips.route_sources(work)
    routes = src["routes"]
    registry = _rows(folder / "route_registry.csv")
    _roster(registry, pool, "field registry")
    current = [r for r in registry if r["selected"].lower() == "true"]
    _roster(current, ids, "field selection")
    _versions(current, routes, "field registry")
    checklist = _rows(folder / "survey_checklist.csv")
    _roster(checklist, ids, "survey checklist")
    _versions(checklist, routes, "survey checklist")
    _versions(_rows(folder / "trip_registry.csv"), routes, "registered trip")
    plan = _rows(folder / "trip_schedule_template.csv")
    matrix = _schedule(plan, routes, field["proposed_schedule_rows"] // len(ids))
    coverage = _read(work / "reports/field/latest_survey_coverage.json")
    other = _rows(input_path(work, coverage["paths"]["trip_schedule_template"]))
    _require(other == plan and len(plan) == coverage["planned_slots"], "coverage schedule")
    cells = _rows(input_path(work, coverage["paths"]["coverage_matrix"]))
    _require(len(cells) == len(matrix) == coverage["planned_cells"] and
             {(r["route_id"], r["time_block"], r["day_type"]): int(r["proposed_slots"])
              for r in cells} == matrix, "coverage cells")
    real = _read(work / "reports/trips/latest_real.json")
    _require(not real["is_test_data"] and real["source_hashes"] == coverage["source_hashes"]
             == src["hashes"], "GPS sources")
    for item in real["input_files"].values():
        if item["exists"]:
            _require(file_hash(input_path(work, item["path"])) == item["sha256"], "measurements changed")
    info = automation or _read(work / "reports/automation/latest_project_automation.json")
    _require(info["steps"]["selection_30"]["selected_route_ids"] == list(chains)
             and info["candidate_routes"] == len(pool), "automation")
    corridors = info["steps"]["directed_trip_corridors"]
    _require(corridors["source_hashes"] == src["hashes"], "corridor source")
    data = _read(input_path(work, corridors["directory"]) / "corridors.json")
    _require({k: [a["arc_id"] for a in v["arcs"]] for k, v in data["routes"].items()} == chains,
             "GPS directed arcs")
    steps = _directions(work, src, chains)
    if automation is None:
        for name, expected in (("current_survey", folder), ("current_selection", directory),
                               ("current_trip_corridors", input_path(work, corridors["directory"])),
                               ("candidate_routes_2030.gpkg", source / "candidate_routes.gpkg")):
            _require((work / "data/processed" / name).resolve() == expected, name)
    result = dict(status="consistent_pre_survey", campaign=pin["name"], candidates=len(pool),
                  itinerary_chains=_itinerary(work, pin), selected=len(ids), reserve=len(pool-ids), selected_route_ids=list(chains),
                  D=selected["metrics"]["D_combined"], source_bundle_sha256=src["source_bundle_sha256"],
                  field_directory=relative(folder, work), schedule_slots=len(plan), coverage_cells=len(cells),
                  gpx_routes=len(ids), instructions=steps, arc_occurrences=sum(map(len, chains.values())),
                  measured_trips=real["trip_count"], gps_points=real["point_count"],
                  measurement_verified=real["measurement_verified"],
                  official_gis_verified=selected["official_gis_verified"])
    if comparisons:
        result["comparisons"] = _comparisons(work, selected, pool)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--comparisons", action="store_true")
    parser.add_argument("--work", type=Path, default=WORK)
    args = parser.parse_args()
    print(json.dumps(verify_campaign(args.work, comparisons=args.comparisons), indent=2, ensure_ascii=False))
