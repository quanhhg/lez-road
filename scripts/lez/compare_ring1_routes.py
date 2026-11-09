"""Compare two frozen route sets against a common A/B/C geometry in metric CRS."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import tempfile
from collections import Counter, defaultdict
from itertools import pairwise
from pathlib import Path

from qgis.core import QgsApplication, QgsGeometry, QgsVectorLayer, QgsWkbTypes


CRS = 'EPSG:3405'
ZONES = ('A', 'B', 'C')
LENGTH_TOLERANCE_M = 0.02
AREA_TOLERANCE_M2 = 0.1


def shapes(path, layer_name, id_field=None, optional=False):
    layer = QgsVectorLayer(f'{path}|layername={layer_name}', layer_name, 'ogr')
    if optional and not layer.isValid():
        return {}
    if not layer.isValid() or layer.crs().authid() != CRS:
        raise ValueError(f'Cannot load {layer_name} in {CRS} from {path}')
    values = {}
    for feature in layer.getFeatures():
        identifier = str(feature[id_field]) if id_field else str(feature.id())
        geom = QgsGeometry(feature.geometry())
        if identifier in values or geom.isEmpty() or not geom.isGeosValid():
            raise ValueError(f'Invalid or duplicate geometry {layer_name}/{identifier}')
        values[identifier] = geom
    if not values:
        raise ValueError(f'Layer is empty: {layer_name}')
    return values


def scope_shapes(sampling_dir):
    zones_file = sampling_dir / 'sampling_zones.gpkg'
    policy_file = sampling_dir / 'abc_boundaries.gpkg'
    zones = shapes(zones_file, 'abc_zones', 'sampling_zone')
    if set(zones) != set(ZONES):
        raise ValueError('Expected exactly A, B and C.')
    rings = shapes(policy_file, 'ring_polygons', 'ring_id', optional=True)
    policy = shapes(policy_file, 'policy_zones', 'zone_id', optional=True)
    if not rings.get('ring1'):
        rings['ring1'] = one_polygon(zones_file, 'ring1', optional=True)
    if not policy.get('lez2030'):
        policy['lez2030'] = one_polygon(zones_file, 'reference_lez_2030', optional=True)
    hanoi = one_polygon(zones_file, 'hanoi')
    overlap = {
        left + right: zones[left].intersection(zones[right]).area()
        for left, right in (('A', 'B'), ('A', 'C'), ('B', 'C'))
    }
    combined = QgsGeometry.unaryUnion([zones[z] for z in ZONES])
    area_difference = hanoi.symDifference(combined).area()
    if max(area_difference, *overlap.values()) > AREA_TOLERANCE_M2:
        raise ValueError(f'New A/B/C are not a city partition: {overlap}, {area_difference}')
    checks = {
        'zone_area_km2': {zone: zones[zone].area() / 1_000_000 for zone in ZONES},
        'pairwise_area_overlap_m2': overlap,
        'city_partition_sym_difference_m2': area_difference,
        'A_union_B_vs_Ring1_sym_difference_m2': (
            zones['A'].combine(zones['B']).symDifference(rings['ring1']).area()
            if rings.get('ring1') is not None else None
        ),
    }
    return zones, {'ring1': rings.get('ring1'), 'lez2030': policy.get('lez2030')}, checks


def one_polygon(path, layer, optional=False):
    values = shapes(path, layer, optional=optional)
    return QgsGeometry.unaryUnion(list(values.values())) if values else None


def route_data(sampling_dir, selection_dir):
    geometry = shapes(sampling_dir / 'candidate_routes.gpkg', 'candidate_routes', 'route_id')
    walks = json.loads((sampling_dir / 'candidate_walks.json').read_text(encoding='utf-8'))
    if len(walks) != len(geometry) or len({r['route_id'] for r in walks}) != len(walks):
        raise ValueError(f'Walk IDs differ from candidate geometry in {sampling_dir}')
    index = {}
    paths = defaultdict(list)
    for route in walks:
        identifier = route['route_id']
        shape = geometry[identifier]
        arc_ids = tuple(route['arc_ids'])
        if not arc_ids or len(arc_ids) != len(route['part_ids']):
            raise ValueError(f'Missing ordered arc/part identity: {identifier}')
        if route['sampling_zone'] not in ZONES:
            raise ValueError(f'Invalid source A/B/C label: {identifier}')
        if (
            QgsWkbTypes.flatType(shape.wkbType()) != QgsWkbTypes.LineString
            or abs(shape.length() - float(route['length_m'])) > LENGTH_TOLERANCE_M
        ):
            raise ValueError(f'Candidate line/length differs from ordered route: {identifier}')
        index[identifier] = (route, shape, arc_ids)
        paths[arc_ids].append(identifier)

    with (selection_dir / 'selected_routes.csv').open(encoding='utf-8-sig', newline='') as stream:
        selected = [r['route_id'] for r in csv.DictReader(stream)]
    if len(selected) != len(set(selected)) or not set(selected) <= index.keys():
        raise ValueError(f'Selected route IDs are not a unique subset of {sampling_dir}')
    selection_geometry = selection_dir / 'selected_routes.gpkg'
    if selection_geometry.is_file():
        selected_lines = shapes(selection_geometry, 'selected_routes', 'route_id')
        if selected_lines.keys() != set(selected):
            raise ValueError(f'Selected route layer does not match CSV: {selection_dir}')
        for identifier, line in selected_lines.items():
            if bytes(line.asWkb()) != bytes(index[identifier][1].asWkb()):
                raise ValueError(f'Selected route geometry differs from candidate: {identifier}')
    return index, paths, set(selected)


def stable_length(value):
    return round(max(0.0, value), 6)


def engine(geometry):
    if geometry is None:
        return None
    value = QgsGeometry.createGeometryEngine(geometry.constGet())
    value.prepareGeometry()
    return value


def line_segments(shape):
    # A GEOS overlay on the whole linestring can deduplicate a repeated road.
    # Overlay individual original segments when a route crosses a boundary.
    return [
        QgsGeometry.fromPolylineXY([start, end])
        for start, end in pairwise(shape.asPolyline()) if start != end
    ]


def new_geometry_classification(shape, segments, zones, zone_engines):
    total = shape.length()
    hits = [z for z in ZONES if zone_engines[z].intersects(shape.constGet())]
    lengths, unassigned, shared = Counter(), 0.0, 0.0
    if len(hits) == 1 and zone_engines[hits[0]].contains(shape.constGet()):
        lengths[hits[0]] = total
    else:
        for segment in segments():
            remaining = QgsGeometry(segment)
            raw_length, assigned_length = 0.0, 0.0
            for z in hits:
                if not zone_engines[z].intersects(segment.constGet()):
                    continue
                raw_length += segment.intersection(zones[z]).length()
                if remaining.isEmpty() or not zone_engines[z].intersects(remaining.constGet()):
                    continue
                piece = remaining.intersection(zones[z])
                lengths[z] += piece.length()
                assigned_length += piece.length()
                remaining = remaining.difference(zones[z])
            unassigned += remaining.length()
            shared += max(0.0, raw_length - assigned_length)
    if abs(total - unassigned - sum(lengths.values())) > LENGTH_TOLERANCE_M:
        raise ValueError('Route length is not partitioned by A/B/C.')
    nonempty = [z for z in ZONES if lengths[z] > LENGTH_TOLERANCE_M]
    if unassigned > LENGTH_TOLERANCE_M:
        membership = 'outside_study_area' if not nonempty else 'mixed_outside_study_area'
    else:
        membership = nonempty[0] if len(nonempty) == 1 else 'mixed'
    return {
        'new_spatial_zone': membership,
        **{f'new_{zone}_m': stable_length(lengths[zone]) for zone in ZONES},
        'new_unassigned_m': stable_length(unassigned),
        'shared_boundary_m': stable_length(shared),
    }


def binary_classification(shape, segments, scope, scope_engine):
    if scope is None:
        return None, None, None
    total = shape.length()
    if scope_engine.contains(shape.constGet()):
        outside = 0.0
    elif not scope_engine.intersects(shape.constGet()):
        outside = total
    else:
        outside = sum(
            segment.difference(scope).length() if scope_engine.intersects(segment.constGet()) else segment.length()
            for segment in segments()
        )
    inside = total - outside
    if outside <= LENGTH_TOLERANCE_M:
        membership = 'inside'
    elif inside <= LENGTH_TOLERANCE_M:
        membership = 'outside'
    else:
        membership = 'mixed'
    return membership, stable_length(inside), stable_length(outside)


def comparison_rows(label, current, other, zones, scopes):
    current_routes, _, current_selected = current
    other_routes, other_paths, other_selected = other
    rows = []
    zone_engines = {z: engine(g) for z, g in zones.items()}
    scope_engines = {z: engine(g) for z, g in scopes.items()}
    for identifier, (route, shape, arcs) in sorted(current_routes.items()):
        parts = None

        def segments():
            nonlocal parts
            if parts is None:
                parts = line_segments(shape)
            return parts

        geometry = new_geometry_classification(shape, segments, zones, zone_engines)
        matching = sorted(other_paths.get(arcs, ()))
        matching_selected = sorted(other_selected.intersection(matching))
        for other_id in matching:
            if bytes(shape.asWkb()) != bytes(other_routes[other_id][1].asWkb()):
                raise ValueError(f'Matching ordered arc IDs have different geometries: {identifier}/{other_id}')
        row = {
            'case': label,
            'route_id': identifier,
            'source_zone': route['sampling_zone'],
            'source_group': route['group'],
            'source_rc_target': route['rc_target'],
            'selected': identifier in current_selected,
            'route_length_m': stable_length(shape.length()),
            **geometry,
            'source_zone_valid_in_new_geometry': route['sampling_zone'] == geometry['new_spatial_zone'],
        }
        for domain, scope in scopes.items():
            status, inside, outside = binary_classification(shape, segments, scope, scope_engines[domain])
            row[f'{domain}_membership'] = status
            row[f'{domain}_inside_m'] = inside
            row[f'{domain}_outside_m'] = outside
        row.update(
            other_pool_same_id=identifier in other_routes,
            other_pool_same_id_and_ordered_arcs=identifier in matching,
            other_pool_matching_ordered_arcs='|'.join(matching),
            other_selection_matching_ordered_arcs='|'.join(matching_selected),
        )
        rows.append(row)
    return rows


def summarize(rows):
    return {
        'count': len(rows),
        'new_spatial_zone_counts': dict(sorted(Counter(r['new_spatial_zone'] for r in rows).items())),
        'original_zone_still_valid_count': sum(r['source_zone_valid_in_new_geometry'] for r in rows),
        'original_to_new_spatial_counts': {
            z: dict(sorted(Counter(r['new_spatial_zone'] for r in rows if r['source_zone'] == z).items()))
            for z in ZONES
        },
        'ring1_membership_counts': dict(sorted(Counter(r['ring1_membership'] or 'not_available' for r in rows).items())),
        'lez2030_membership_counts': dict(sorted(Counter(r['lez2030_membership'] or 'not_available' for r in rows).items())),
        'ring1_by_lez2030_membership_counts': dict(sorted(Counter(
            f"{r['ring1_membership'] or 'not_available'} / {r['lez2030_membership'] or 'not_available'}" for r in rows
        ).items())),
        'other_pool_same_id_count': sum(r['other_pool_same_id'] for r in rows),
        'other_pool_same_id_same_ordered_arcs_count': sum(r['other_pool_same_id_and_ordered_arcs'] for r in rows),
        'other_pool_same_id_changed_ordered_arcs_ids': [
            r['route_id'] for r in rows if r['other_pool_same_id'] and not r['other_pool_same_id_and_ordered_arcs']
        ],
        'other_pool_same_ordered_arcs_count': sum(bool(r['other_pool_matching_ordered_arcs']) for r in rows),
        'other_selection_same_ordered_arcs_count': sum(bool(r['other_selection_matching_ordered_arcs']) for r in rows),
        'same_ordered_arcs_ids': {r['route_id']: r['other_pool_matching_ordered_arcs'] for r in rows if r['other_pool_matching_ordered_arcs']},
        'same_ordered_arcs_as_other_selected_ids': {
            r['route_id']: r['other_selection_matching_ordered_arcs']
            for r in rows if r['other_selection_matching_ordered_arcs']
        },
        'rc_targets_by_source_zone': {
            z: dict(sorted(Counter(r['source_rc_target'] for r in rows if r['source_zone'] == z).items()))
            for z in ZONES
        },
    }


def file_sha256(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def main(args):
    zones, scopes, checks = scope_shapes(args.new_sampling)
    old = route_data(args.old_sampling, args.old_selection)
    new = route_data(args.new_sampling, args.new_selection)
    old_rows = comparison_rows('old', old, new, zones, scopes)
    new_rows = comparison_rows('new', new, old, zones, scopes)
    rows = old_rows + new_rows
    if not all(r['source_zone_valid_in_new_geometry'] for r in new_rows):
        raise ValueError('At least one new route is not entirely in its declared A/B/C zone.')
    report = {
        'comparison_geometry': 'New A/B/C for both cases; Ring1 and LEZ2030 are independent',
        'geometry_checks': checks,
        'length_tolerance_m': LENGTH_TOLERANCE_M,
        'old_pool': summarize(old_rows),
        'old_selected': summarize([r for r in old_rows if r['selected']]),
        'new_pool': summarize(new_rows),
        'new_selected': summarize([r for r in new_rows if r['selected']]),
        'all_rows_csv': 'route_comparison.csv',
        'inputs_sha256': {
            label: {name: file_sha256(base / name) for name in filenames if (base / name).is_file()}
            for label, base, filenames in (
                ('old_sampling', args.old_sampling, ('candidate_walks.json', 'candidate_routes.gpkg')),
                ('old_selection', args.old_selection, ('selected_routes.csv', 'selected_routes.gpkg')),
                ('new_sampling', args.new_sampling, ('candidate_walks.json', 'candidate_routes.gpkg', 'abc_boundaries.gpkg', 'sampling_zones.gpkg')),
                ('new_selection', args.new_selection, ('selected_routes.csv', 'selected_routes.gpkg')),
            )
        },
    }
    args.output_dir.mkdir(parents=True, exist_ok=True)
    csv_path = args.output_dir / 'route_comparison.csv'
    json_path = args.output_dir / 'route_comparison.json'
    with tempfile.TemporaryDirectory(dir=args.output_dir) as temporary:
        temporary = Path(temporary)
        temp_csv = temporary / csv_path.name
        temp_json = temporary / json_path.name
        with temp_csv.open('w', encoding='utf-8', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        temp_json.write_text(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + '\n', encoding='utf-8')
        temp_csv.replace(csv_path)
        temp_json.replace(json_path)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('old-sampling', 'old-selection', 'new-sampling', 'new-selection', 'output-dir'):
        parser.add_argument('--' + name, required=True, type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as profile:
        QgsApplication.setPrefixPath(os.environ['QGIS_PREFIX_PATH'], True)
        app = QgsApplication([], False, profile)
        app.initQgis()
        report = main(args)
        app.exitQgis()
    print(json.dumps({
        'old_pool_count': report['old_pool']['count'],
        'old_selected_count': report['old_selected']['count'],
        'new_pool_count': report['new_pool']['count'],
        'new_selected_count': report['new_selected']['count'],
        'old_pool_same_ordered_arcs_count': report['old_pool']['other_pool_same_ordered_arcs_count'],
        'old_selected_same_ordered_arcs_count': report['old_selected']['other_selection_same_ordered_arcs_count'],
    }))
