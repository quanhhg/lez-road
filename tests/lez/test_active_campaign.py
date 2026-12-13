"""Contract regressions for the selected pre-survey cohort, independent of local GIS caches."""
import copy
from collections import Counter
import json
from pathlib import Path
import tempfile
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts'))
from lez import sampling_abc, selection_30, selection_metrics as metrics
from lez.verify_campaign import _schedule, _roster

ROOT = Path(__file__).resolve().parents[2]


def read(path):
    return json.loads(path.read_text())


class CampaignTests(unittest.TestCase):
    def test_real_pool_has_unchanged_n60_prefix(self):
        archived = read(ROOT / 'config/baselines/N60/sampling_abc.json')
        with tempfile.TemporaryDirectory() as t:
            folder = Path(t)
            for name in ('config/sampling_abc.json', 'data/hanoi_tiles/tile_project.json'):
                (folder / name).parent.mkdir(parents=True)
            (folder / 'config/sampling_abc.json').write_bytes((ROOT / 'config/sampling_abc.json').read_bytes())
            (folder / 'data/hanoi_tiles/tile_project.json').write_text(
                json.dumps({'snapshot_utc': archived['source_snapshot_utc']}))
            current = sampling_abc.configuration(folder)
            rows = current['targets']
            self.assertEqual(rows[:60], archived['targets'])
            self.assertEqual(len({row['route_id'] for row in rows}), 360)
            for zone in 'ABC':
                rc = Counter(row['rc_target'] for row in rows if row['sampling_zone'] == zone)
                self.assertEqual(rc, current['target_reallocation'][zone])
                self.assertEqual(sum(rc.values()), 120)
            self.assertEqual(sampling_abc.configuration(folder), current)

    def test_approved_roster_and_weights(self):
        opts = read(ROOT / 'config/selection_30.json')
        ref = read(ROOT / 'config/baselines/N60/selection_30.json')
        for name in ('weights', 'quota', 'intersection_quota', 'minimum_cell_fraction',
                     'max_corridor_overlap', 'max_swap_rounds'):
            self.assertEqual(opts[name], ref[name])
        pin = opts['approved_selection']
        main = read(ROOT / 'docs/results/m0_n360/summary.json')
        control = read(ROOT / 'docs/results/m0_2026_11_02/summary.json')
        self.assertEqual(pin['route_ids'], main['baseline_selected_ids'])
        self.assertAlmostEqual(pin['D'], main['baseline_metrics']['D_combined'])
        self.assertNotEqual(pin['route_ids'], control['baseline_selected_ids'])
        self.assertEqual(Counter(i[0] for i in pin['route_ids']), dict(A=10, B=8, C=12))

    def test_reversed_walk_with_same_id_and_D_rejected(self):
        walks = [dict(route_id='A10', arc_ids=['e1', 'e2'])]
        opts = dict(approved_selection=dict(route_ids=['A10'], D=.1,
                   ordered_walks_digest=sampling_abc.ordered_walks_digest(walks)))
        selection_30.verify_approved(opts, walks, .1)
        walks[0]['arc_ids'].reverse()
        with self.assertRaises(ValueError):
            selection_30.verify_approved(opts, walks, .1)

    def test_stale_schedule_is_rejected_even_for_shared_id(self):
        routes = dict(A10=dict(route_version='v', source_bundle_sha256='N360'))
        rows = [dict(routes['A10'], route_id='A10', plan_id=str(i), day_type='weekday',
                     time_block='morning_peak') for i in (1, 2)]
        _schedule(rows, routes, 2)
        for field, value in [('route_id','A17'), ('source_bundle_sha256','N60'),
                             ('route_version','other'), ('plan_id','2')]:
            stale = copy.deepcopy(rows)
            stale[0][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                _schedule(stale, routes, 2)
        with self.assertRaises(ValueError):
            _schedule(rows[:-1], routes, 2)
        with self.assertRaises(ValueError):
            _roster(rows, routes, 'registry')

    def test_capacity_shortcut_matches_generic_feasibility(self):
        opts = read(ROOT / 'config/selection_30.json')
        features = [dict(stratum_id=z, group='outside' if z == 'C' else 'inside')
                    for z in 'ABC' for _ in range(14)]
        for size in (39, 40, 42):
            data = dict(features=features, eligible_indices=set(range(size)))
            fast = metrics.index_quotas(data, opts)
            self.assertIn('_fixed_quota', fast)
            for selected in ([], list(range(10)), list(range(14,22)), list(range(28,40))):
                for i in range(42):
                    args = selected, i, opts['quota'], set('ABC'), opts
                    self.assertEqual(metrics.feasible_add(data, *args), metrics.feasible_add(fast, *args))
        opts['required_material_cells'] = [['A', 'RC2']]
        self.assertNotIn('_fixed_quota', metrics.index_quotas(data, opts))
