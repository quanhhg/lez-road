"""Matched M0 for the frozen N60/N90/N120/N150 candidate-pool experiment."""
from __future__ import annotations

from collections import Counter
from functools import lru_cache
import json
import math
from pathlib import Path
import platform

import numpy as np

from . import selection_metrics as metrics, selection_random as m0
from .common import atomic_json, cached_manifest, file_hash, input_path, relative, write_csv
from .selection_30 import configuration


SEEDS = {60: 20261102, 90: 20261103, 120: 20261104, 150: 20261105}
QUOTA = {'A': 10, 'B': 8, 'C': 12}


def _read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def _pool_dirs(work, experiment, n, row):
    processed = work / 'data/processed'
    if n == 60:
        return (
            processed / 'sampling_abc' / row['sampling_run_fingerprint'][:20],
            processed / 'selection_30' / row['selection_run_fingerprint'][:20],
        )
    folder = processed / 'pool90_experiment' / experiment.name if n == 90 else experiment / f'p{n}'
    return folder / 'sampling', folder / 'selection'


def _verified_pool(work, n, row, comparison, sampling_dir, selection_dir, sha):
    # Relocated experiment bundles can have new fingerprints. Verify their
    # own manifests and compare the saved selection to the frozen result row.
    sampling_fp = _read(sampling_dir / 'manifest.json')['fingerprint']
    selection_fp = _read(selection_dir / 'manifest.json')['fingerprint']
    sampling = cached_manifest(sampling_dir, sampling_fp)
    selection = cached_manifest(selection_dir, selection_fp)
    if sampling is None or selection is None:
        raise ValueError(f'N{n}: Thiếu dữ liệu đối chứng gốc hoặc mã kiểm tra không khớp.')
    parent, baseline = sampling['report'], selection['report']
    gates = _read(selection_dir / 'gate_checks.json')
    summary = gates['summary']
    gate_names = ('G1_OSM_passed', 'G2_actual_graph_passed', 'G3_actual_geometry_passed',
                  'uncertain_ring_alignment_avoided_on_all_routes')
    if (summary['routes_checked'] != n or len(gates['routes']) != n
            or not all(summary[k] is True for k in gate_names)
            or not all(r['pre_survey_admissible'] for r in gates['routes'].values())):
        raise ValueError(f'N{n}: Tập ứng viên chưa đạt kiểm tra kỹ thuật.')
    for name, expected in summary['input_hashes'].items():
        path = (sampling_dir / Path(name).name if name.startswith('experiment/sampling/')
                else input_path(work, name))
        # Historical experiments were run with the N60 configuration.
        if name in ('work/config/sampling_abc.json', 'work/config/selection_30.json'):
            archived = work / 'config/baselines/N60' / Path(name).name
            if archived.is_file():
                path = archived
        if sha(path.resolve()) != expected:
            raise ValueError(f'N{n}: Dữ liệu đã thay đổi sau khi kiểm tra: {name}.')
    weights = baseline.get('weights') or baseline['criteria']['document_weights']
    if (baseline['snapshot_utc'] != comparison['snapshot'] or baseline['scope'] != comparison['scope']
            or weights != comparison['weights']
            or set(baseline['selected_route_ids']) != set(row['ids'])
            or not math.isclose(baseline['metrics']['D_combined'], row['D'], abs_tol=1e-12)
            or not math.isclose(baseline['metrics']['traversed_length_m'] / 1000, row['travel_km'])):
        raise ValueError(f'N{n}: Bộ M5 lưu trữ khác với bảng đối chứng.')
    parent = {**parent, 'paths': {**parent['paths'], 'directory': str(sampling_dir)}}
    return parent, baseline, gates, sampling_fp, selection_fp


def run_matched_m0(work, comparison_path, output_dir=None):
    """Generate 1,000 accepted draws per pool and save four CSVs plus summary."""
    work, comparison_path = Path(work).resolve(), Path(comparison_path).resolve()
    comparison = _read(comparison_path)
    rows = {row['pool']: row for row in comparison['rows']}
    opts = configuration(work)
    cfg = m0.protocol(work)
    if (list(rows) != list(SEEDS) or comparison['quota'] != QUOTA
            or opts['weights'] != comparison['weights'] or opts['max_corridor_overlap'] != .7
            or cfg['valid_samples'] != 1000):
        raise ValueError('Tập ứng viên hoặc cấu hình khác thiết kế đối chứng 60/90/120/150.')
    root = Path(output_dir) if output_dir is not None else comparison_path.parent / 'm0_matched'
    sha = lru_cache(maxsize=None)(file_hash)
    result = {
        'protocol': dict(cfg, random_seeds=SEEDS), 'zone_quota': QUOTA,
        'scope': comparison['scope'], 'snapshot': comparison['snapshot'],
        'denominator_km': comparison['reference_km'],
        'comparison_sha256': sha(comparison_path), 'python': platform.python_version(),
        'numpy': np.__version__, 'algorithm_hash': sha(Path(m0.__file__)), 'pools': {},
    }
    previous, network_hash, flat_by_pool = {}, None, {}
    with m0.output_lock(root):
        for n, seed in SEEDS.items():
            print(f'N{n} · kiểm tra dữ liệu và bốc mẫu', flush=True)
            sampling_dir, selection_dir = _pool_dirs(work, comparison_path.parent, n, rows[n])
            parent, baseline, gates, sampling_fp, selection_fp = _verified_pool(
                work, n, rows[n], comparison, sampling_dir, selection_dir, sha,
            )
            current_hash = sha((sampling_dir / 'network_matrix.csv').resolve())
            if network_hash is not None and network_hash != current_hash:
                raise ValueError(f'N{n}: Mạng tham chiếu không cùng phiên bản.')
            network_hash = current_hash
            data = metrics.load_data(work, parent, opts)
            routes = {r['route_id']: (r['arc_ids'], r['part_ids'], r['length_m']) for r in data['walks']}
            if (len(data['walks']) != n or routes.keys() != gates['routes'].keys()
                    or any(routes.get(key) != route for key, route in previous.items())):
                raise ValueError(f'N{n}: Tập ứng viên khác danh sách đã duyệt hoặc thay đổi tuyến cũ.')
            previous = routes
            baseline_metrics = m0.validate_baseline(data, opts, baseline)
            buckets = m0.sampling_buckets(data, opts)
            if sorted((len(members), count) for _, members, count in buckets) != [(n // 3, k) for k in (8, 10, 12)]:
                raise ValueError(f'N{n}: Thành phần tập ứng viên hoặc hạn ngạch sai thiết kế.')
            state = m0.generate_samples(data, opts, dict(cfg, random_seed=seed))
            samples = state['samples']
            if len(samples) != cfg['valid_samples']:
                raise RuntimeError(f"N{n}: Chỉ có {len(samples)} bộ hợp lệ sau {state['attempts']} lần bốc.")
            flat = []
            for sample in samples:
                ids, values = sample['route_ids'], sample['metrics']
                if (len(ids) != len(set(ids)) or values['sampling_zone_counts'] != QUOTA
                        or values['max_unique_corridor_overlap_fraction'] >= opts['max_corridor_overlap']):
                    raise RuntimeError(f'N{n}: Bộ M0 không đạt hạn ngạch hoặc vượt ngưỡng trùng hành lang.')
                flat.append({'sample_id': sample['sample_id'], 'attempt': sample['attempt'],
                             'route_ids': '|'.join(ids), **m0.flat_metrics(values)})
            flat_by_pool[n] = flat
            stats = m0.comparison(samples, baseline_metrics, cfg['comparison_tolerance'])
            length = baseline_metrics['traversed_length_m']
            within = [s for s in samples if abs(s['metrics']['traversed_length_m'] / length - 1)
                      <= cfg['secondary_length_window_fraction']]
            result['pools'][str(n)] = {
                'candidate_count': n, 'seed': seed, 'valid_samples': len(samples),
                'unique_sets': len({s['route_ids'] for s in flat}),
                'attempts': state['attempts'], 'rejections': state['rejections'],
                'quota_only_combinations': math.prod(math.comb(len(members), count) for _, members, count in buckets),
                'random_D': stats['D_distribution'], 'm5_metrics': baseline_metrics,
                'm5_ids': baseline['selected_route_ids'], 'm0_no_higher_D': stats['no_higher_D_count'],
                'length_matched': m0.comparison(within, baseline_metrics, cfg['comparison_tolerance']),
                'source': {'candidate_bundle': relative(sampling_dir, work),
                           'candidate_fingerprint': sampling_fp,
                           'M5_bundle': relative(selection_dir, work),
                           'M5_fingerprint': selection_fp},
            }
            print(f"N{n} · {len(samples)}/{cfg['valid_samples']} bộ hợp lệ", flush=True)
        for n, flat in flat_by_pool.items():
            filename = root / f'm0_n{n}.csv'
            write_csv(filename, flat, list(flat[0]))
            result['pools'][str(n)]['source']['sample_sha256'] = file_hash(filename)
        atomic_json(root / 'matched_m0_summary.json', result)
    return result
