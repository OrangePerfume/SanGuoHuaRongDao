"""Dual constraints, no-regret and derived ratings; legacy records stay compatible."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest
from huarongdao.challenge import ChallengeSpec, ChallengeSession, challenge_specs, stars_for
from huarongdao.challenge_records import ChallengeRecords, InvalidChallengeRecord
from test_challenge import Clock, solve


class ExtendedChallengeTests(unittest.TestCase):
    def test_catalog(self):
        specs = list(challenge_specs())
        self.assertEqual(len(specs), 78)
        self.assertEqual(len(set(specs)), 78)
        for spec in specs:
            if spec.mode == 'dual':
                self.assertEqual(spec.time_limit, ChallengeSpec(spec.puzzle, 'time', spec.difficulty).time_limit)
                self.assertEqual(spec.step_limit, ChallengeSpec(spec.puzzle, 'steps', spec.difficulty).step_limit)
            elif spec.mode == 'no_regret':
                self.assertIsNone(spec.time_limit)
                self.assertIsNone(spec.step_limit)
        with self.assertRaises(ValueError):
            ChallengeSpec('classic', 'no_regret', 'expert')

    def test_dual_exact_limit_and_timeout(self):
        clock = Clock()
        spec = ChallengeSpec('first_arrival', 'dual', 'extreme')
        session = ChallengeSession(spec, clock)
        clock.now = spec.time_limit - .001
        solve(session)
        self.assertEqual(session.status, 'success')
        self.assertEqual(session.remaining_steps, 0)
        self.assertEqual(session.remaining_time, 1)
        other = ChallengeSession(spec, clock)
        clock.now += spec.time_limit
        self.assertEqual(other.poll(), 'timeout')
        self.assertEqual(other.remaining_steps, spec.step_limit)

    def test_dual_budget_exhaustion(self):
        session = ChallengeSession(ChallengeSpec('classic', 'dual', 'extreme'), Clock())
        for i in range(session.spec.step_limit):
            self.assertEqual(session.move((8,), 1 if i % 2 == 0 else -1, 0), 1)
        self.assertEqual(session.status, 'exhausted')
        self.assertEqual(session.remaining_steps, 0)
        self.assertEqual(session.remaining_time, 180)

    def test_no_regret_no_cap_and_no_assistance(self):
        clock = Clock()
        spec = ChallengeSpec('first_arrival', 'no_regret', 'standard')
        session = ChallengeSession(spec, clock)
        clock.now = 100000
        self.assertEqual(session.poll(), 'active')
        self.assertIsNone(session.remaining)
        solve(session)
        self.assertEqual(session.status, 'success')
        other = ChallengeSession(spec, clock)
        other.game.hint_count = 1
        self.assertEqual(other.poll(), 'abandoned')

    def test_star_boundaries(self):
        time = ChallengeSpec('classic', 'time', 'extreme')
        steps = ChallengeSpec('classic', 'steps', 'beginner')
        dual = ChallengeSpec('classic', 'dual', 'beginner')
        self.assertEqual([stars_for(time, 116, v) for v in (90000,90001,135000,135001,180000)], [3,2,2,1,0])
        self.assertEqual([stars_for(steps, v, 0) for v in (116,117,140,141,233)], [3,2,2,1,0])
        self.assertEqual(stars_for(dual, 116, 450000), 3)
        self.assertEqual(stars_for(dual, 140, 450000), 2)
        self.assertEqual(stars_for(dual, 116, 675001), 1)
        self.assertEqual(stars_for(dual, True, 0), 0)

    def test_record_isolation_and_legacy_schema(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            for mode in ('time', 'steps', 'dual', 'no_regret'):
                spec = ChallengeSpec('first_arrival', mode, 'standard')
                session = ChallengeSession(spec, Clock())
                solve(session)
                store = ChallengeRecords(root, spec)
                self.assertTrue(store.save_success(session))
                self.assertFalse(store.save_success(session))
                self.assertEqual(store.load(), {'steps':47, 'milliseconds':0})
                self.assertEqual(json.loads(store.path.read_text())['schema'], 2)
            self.assertEqual(len(list(root.glob('*.json'))), 4)
            spec = ChallengeSpec('first_arrival', 'dual', 'standard')
            store = ChallengeRecords(root, spec)
            data = json.loads(store.path.read_text())
            for key, val in [('steps', spec.step_limit+1), ('milliseconds', spec.time_limit*1000)]:
                store.path.write_text(json.dumps({**data, key:val}))
                with self.assertRaises(InvalidChallengeRecord):
                    store.load()

    def test_dual_ranking_prioritizes_rating_then_steps(self):
        spec = ChallengeSpec('first_arrival', 'dual', 'beginner')
        with TemporaryDirectory() as td:
            store = ChallengeRecords(Path(td), spec)
            cap = spec.time_limit * 1000
            three = {'steps':47, 'milliseconds':cap//2}
            two = {'steps':47, 'milliseconds':cap//2+1}
            extra = {'steps':48, 'milliseconds':0}
            self.assertLess(store._rank(three), store._rank(two))
            self.assertLess(store._rank(three), store._rank(extra))
            self.assertLess(store._rank({'steps':47, 'milliseconds':0}), store._rank(three))
