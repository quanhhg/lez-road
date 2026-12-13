"""Rebuild the pilot / remainder of Ring 1 / outside Ring 1 study in isolation."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    __package__ = "lez"

from .common import WORK, atomic_json, input_path
from .sampling_abc import run_sampling
from .selection_30 import run_selection

SCOPE = "LEZ2027_A_RING1_minus_A_B_outside_RING1_C"
POLICY = "LEZ2027_RING1_SCENARIO_v1"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def link_input(source, target):
    source = source.resolve(strict=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_symlink() and target.resolve() == source:
        return
    if target.exists() or target.is_symlink():
        raise ValueError(f"Scenario input conflicts with {target}")
    target.symlink_to(source, target_is_directory=source.is_dir())


def prepare(work, scenario):
    marker = scenario / "scenario_inputs.json"
    expected = {"source_work": str(work), "policy_version": POLICY}
    if scenario == work or (scenario.exists() and any(scenario.iterdir()) and
                            (not marker.is_file() or read(marker) != expected)):
        raise ValueError("Choose an empty directory or resume the same Ring 1 study.")
    atomic_json(marker, expected)
    for name in ("config/boundary_project.json", "config/ring_boundaries.json",
                 "data/raw/legal", "data/raw/research", "data/hanoi_tiles/tile_project.json"):
        link_input(work / name, scenario / name)

    baseline = work / "config/baselines/N60"
    sampling = read(baseline / "sampling_abc.json")
    normalization_path = input_path(work, sampling["normalization_report"])
    normalization = read(normalization_path)
    normal_dir = input_path(work, normalization["paths"]["directory"])
    link_input(normal_dir, scenario / normalization["paths"]["directory"].removeprefix("work/"))
    link_input(normalization_path, scenario / sampling["normalization_report"])

    policy = read(baseline / "lez_policy.json")
    for name in ("network_path", "graph_path"):
        link_input(input_path(work, sampling[name]), scenario / sampling[name])
    ring = read(work / "config/ring_boundaries.json")
    for name in (policy["source_network"], ring["source_network"]):
        link_input(input_path(work, name), scenario / name.removeprefix("work/"))
    legacy = policy.get("historical_admin_extent_reference")
    if legacy and input_path(work, legacy["path"]).is_file():
        link_input(input_path(work, legacy["path"]), scenario / legacy["path"].removeprefix("work/"))

    assumptions = {
        "cell": "A×RC1",
        "ignore_LEZ_time_windows": True,
        "assume_all_motorcycle_types_meet_LEZ_emissions": True,
        "active_graph_uses_LEZ_time_windows_or_emissions": False,
        "permanent_OSM_access_direction_turn_and_geometry_checks": "retained",
        "field_or_legal_access_verified": False,
    }
    policy.update(
        policy_version=POLICY,
        sampling_extent="ring1",
        scenario_notes=[
            "A = KV1/KV2/KV3 pilot 2027. B = Ring 1 minus A. C = Hanoi minus Ring 1.",
            "The statutory publication and authentication of the digitized GIS are separate.",
            "LEZ2030 is an independent reference overlay and does not determine the quotas.",
            "The A×RC1 study omits LEZ time and emissions restrictions. No permanent access, direction, turn or geometry gate is relaxed.",
        ],
    )
    policy["rc1_policy_assumptions"] = assumptions
    sampling.update(
        method_version="ABC_LEZ2027_RING1_v1", policy_version=POLICY, scope=SCOPE,
        zone_definition={"A": "2027 pilot", "B": "Ring1 minus A", "C": "Hanoi outside Ring1"},
    )
    for target in sampling["targets"]:
        target["policy_version"] = POLICY
    selection = read(baseline / "selection_30.json")
    selection.update(method_version="ABC_LEZ2027_RING1_pre_survey_C1_C7_v1",
                     scope=SCOPE, zone_basis="ring1_pilot", policy_version=POLICY)
    for name, data in (("lez_policy", policy), ("sampling_abc", sampling), ("selection_30", selection)):
        atomic_json(scenario / f"config/{name}.json", data)
    return assumptions


def build_review(work, scenario, result):
    from .pipeline import kernel_spec

    spec = kernel_spec()
    env = dict(os.environ, **spec.get("env", {}))
    scripts = Path(__file__).resolve().parent

    def native(script, *args):
        subprocess.run([spec["argv"][0], str(scripts / script), *map(str, args)], env=env, check=True)

    new_sampling = input_path(scenario, result["sampling"]["paths"]["directory"])
    new_selection = input_path(scenario, result["selection"]["paths"]["directory"])
    old_selection = read(work / "reports/selection/latest_selection_30.json")
    pilot = scenario / "pilot_subzones.gpkg"
    pilot_report = scenario / "pilot_subzones_report.json"
    with tempfile.TemporaryDirectory(prefix="review-", dir=scenario) as folder:
        review = Path(folder)
        if not pilot.is_file() or not pilot_report.is_file():
            native("build_pilot_subzones.py", work, review)
            (review / pilot.name).replace(pilot)
            (review / pilot_report.name).replace(pilot_report)
        native("render_ring1_map.py", "--sampling-dir", new_sampling,
               "--selection-dir", new_selection, "--network", work / "data/processed/network.gpkg",
               "--expect-ring1", "--pilot-subzones", pilot, "--output", review / "ring1_map.html")
        (review / "ring1_map.html").replace(scenario / "ring1_map.html")
        native("compare_ring1_routes.py", "--old-sampling", input_path(work, old_selection["source_bundle"]),
               "--old-selection", input_path(work, old_selection["paths"]["directory"]),
               "--new-sampling", new_sampling, "--new-selection", new_selection, "--output-dir", scenario)
    return {
        "map": "ring1_map.html",
        "pilot_subzones": pilot.name,
        "pilot_subzones_report": pilot_report.name,
        "comparison": "route_comparison.json",
        "comparison_table": "route_comparison.csv",
    }


def run(work, scenario):
    work, scenario = work.resolve(), scenario.resolve()
    assumptions = prepare(work, scenario)
    sampling = run_sampling(scenario)
    result = {
        "policy_version": POLICY,
        "scope": SCOPE,
        "official_policy_published": True,
        "official_gis_verified": False,
        "measurement_verified": False,
        "A_RC1_assumptions": assumptions,
        "google_routes_api_requests": 0,
        "google_review_mode": "manual_public_maps_links_only",
        "sampling": sampling,
        "selection": None,
    }
    atomic_json(scenario / "scenario_report.json", result)
    if sampling["candidates"]["geometry_quota_achieved"]:
        result["selection"] = run_selection(scenario)
        atomic_json(scenario / "scenario_report.json", result)
        result["review"] = build_review(work, scenario, result)
        atomic_json(scenario / "scenario_report.json", result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, default=WORK)
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args()
    output = args.output_dir or args.work / "data/processed/ring1_scenario"
    result = run(args.work, output)
    print("Candidates", result["sampling"]["candidates"]["created_routes"])
    print("Selected", result["selection"]["metrics"]["route_count"] if result["selection"] else 0)
    print("Report", output / "scenario_report.json")


if __name__ == "__main__":
    main()
