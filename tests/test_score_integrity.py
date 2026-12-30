"""Consistency checks protect local records without claiming player authentication."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from huarongdao.achievements import AchievementStore, achievement_progress, partition_unlocks
from huarongdao.model import GameModel
from huarongdao.profile_transfer import active_record_directory, export_profile, import_profile
from huarongdao.progress import InvalidProgress, MAX_COUNTER, Profile, ProgressStore
from huarongdao.puzzles import PUZZLES
from huarongdao.records import MAX_RECORD_BYTES, RecordStore


class ScoreIntegrityTests(unittest.TestCase):
    def test_all_puzzle_minimums_and_exact_backup(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            for puzzle in PUZZLES.values():
                with self.subTest(puzzle=puzzle.id):
                    store = RecordStore.for_puzzle(root, puzzle.id)
                    bad = json.dumps({'steps': puzzle.minimum_steps - 1, 'seconds': 1}).encode()
                    store.path.write_bytes(bad)
                    self.assertEqual(store.load(), {})
                    with self.assertRaises(ValueError):
                        store.update_best(puzzle.minimum_steps - 1, 1)
                    self.assertEqual(store.path.read_bytes(), bad)
                    self.assertTrue(store.update_best(puzzle.minimum_steps, 123))
                    self.assertEqual(store.load(), {'steps': puzzle.minimum_steps, 'seconds': 123})
                    backups = list(root.glob(f'score-backup-*/{store.path.name}'))
                    self.assertEqual(len(backups), 1)
                    self.assertEqual(backups[0].read_bytes(), bad)

    def test_duplicate_fields_and_failed_or_oversized_record_replacement(self):
        with TemporaryDirectory() as folder:
            store = RecordStore.for_puzzle(Path(folder), 'classic')
            invalid = b'{"steps":116,"steps":117,"seconds":100}'
            store.path.write_bytes(invalid)
            self.assertEqual(store.load(), {})
            with patch('huarongdao.records.os.replace', side_effect=OSError('denied')):
                with self.assertRaises(OSError):
                    store.update_best(116, 120)
            self.assertEqual(store.path.read_bytes(), invalid)
            oversized = bytes(MAX_RECORD_BYTES + 1)
            store.path.write_bytes(oversized)
            with self.assertRaises(ValueError):
                store.update_best(116, 120)
            self.assertEqual(store.path.read_bytes(), oversized)

    def test_invalid_aggregate_and_embedded_scores(self):
        for variant in (
            {'wins': 1, 'moves': 115},
            {'wins': 1, 'optimal_wins': 1, 'moves': 116},
            {'wins': 1, 'unassisted_wins': 2, 'moves': 116},
            {'moves': 1, 'undos': 2},
        ):
            with self.subTest(variant=variant):
                profile = Profile()
                profile.stats['classic'].update(variant)
                with self.assertRaises(InvalidProgress):
                    Profile.from_data(profile.stats)
        profile = Profile()
        for puzzle in PUZZLES.values():
            with self.assertRaises(InvalidProgress):
                profile.remember_best(puzzle.id, puzzle.minimum_steps - 1, 0)
            with self.assertRaises(InvalidProgress):
                Profile.from_data(profile.stats, {puzzle.id: {
                    'steps': puzzle.minimum_steps - 1, 'seconds': 0}})
        # Score-only historical data and saturated counters are legal.
        profile.remember_best('classic', 116, 120)
        self.assertEqual(Profile.from_data(profile.stats, profile.best_scores), profile)
        profile.stats['classic'].update(dict(moves=MAX_COUNTER, wins=MAX_COUNTER,
            unassisted_wins=MAX_COUNTER, optimal_wins=MAX_COUNTER, undos=MAX_COUNTER))
        self.assertEqual(Profile.from_data(profile.stats, profile.best_scores), profile)

    def test_invalid_profile_is_not_saved_or_loaded(self):
        with TemporaryDirectory() as folder:
            store = ProgressStore(Path(folder) / 'progress.json')
            game, profile = GameModel(), Profile()
            store.save(game, profile)
            original = store.path.read_bytes()
            profile.stats['classic']['wins'] = 1
            with self.assertRaises(InvalidProgress):
                store.save(game, profile)
            self.assertEqual(store.path.read_bytes(), original)
            data = json.loads(original)
            data['stats'] = profile.stats
            invalid = json.dumps(data).encode()
            duplicate = original.replace(b'"schema":1', b'"schema":1,"schema":1', 1)
            self.assertNotEqual(duplicate, original)
            for raw in (invalid, duplicate):
                store.path.write_bytes(raw)
                fresh = GameModel()
                with self.assertRaises(InvalidProgress):
                    store.load(fresh)
                self.assertEqual(fresh.steps, 0)
                self.assertEqual(store.path.read_bytes(), raw)

    def test_inconsistent_import_preserves_source_and_current_record(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            current = root / 'current'
            current.mkdir()
            game, profile = GameModel(), Profile()
            store = ProgressStore(current / 'progress.json')
            store.save(game, profile)
            archive = root / 'input.hrdsave'
            export_profile(archive, current, game, profile)
            data = json.loads(store.path.read_bytes())
            data['stats']['classic']['wins'] = 1
            raw = json.dumps(data).encode()
            legacy = root / 'input.json'
            legacy.write_bytes(raw)
            staged = root / 'invalid.hrdsave'
            with ZipFile(archive) as source, ZipFile(staged, 'w') as target:
                for name in source.namelist():
                    target.writestr(name, raw if name == 'progress.json' else source.read(name))
            before = {p: p.read_bytes() for p in current.rglob('*') if p.is_file()}
            for source in (legacy, staged):
                original = source.read_bytes()
                previews = []
                with self.assertRaises(ValueError):
                    import_profile(source, current, confirm=lambda p: not previews.append(p))
                self.assertEqual(previews, [])
                self.assertEqual(source.read_bytes(), original)
                self.assertEqual(active_record_directory(current), current)
                self.assertEqual({p: p.read_bytes() for p in current.rglob('*') if p.is_file()}, before)

    def test_historical_achievement_flags_remain_without_unsupported_count(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            profile = Profile()
            profile.add('classic', 'wins')
            profile.add('classic', 'moves', 116)
            profile.add('classic', 'unassisted_wins')
            store = AchievementStore(root)
            unlocked, _ = store.update(profile)
            self.assertEqual(unlocked, {'first_win', 'no_assist'})
            persisted = store.path.read_bytes()
            history = Profile()
            self.assertEqual(partition_unlocks(unlocked, achievement_progress(history, root)),
                             (frozenset(), unlocked))
            self.assertEqual(store.update(history), (unlocked, frozenset()))
            self.assertEqual(store.path.read_bytes(), persisted)
            history.remember_best('classic', 116, 60)
            self.assertEqual(partition_unlocks(unlocked, achievement_progress(history, root)),
                             ({'first_win'}, {'no_assist'}))
            archive = root / 'old.hrdsave'
            export_profile(archive, root, GameModel(), history)
            destination = root / 'target'
            destination.mkdir()
            previews = []
            imported, _, _ = import_profile(archive, destination, confirm=lambda p: not previews.append(p))
            self.assertEqual(previews[0].unverified_achievements, 1)
            self.assertEqual(AchievementStore(imported.path.parent).path.read_bytes(), persisted)
