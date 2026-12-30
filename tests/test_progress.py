"""Resume, bounded local storage, replay validation, and achievement counters."""
import copy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from huarongdao.core import START, shortest_path, index_for_solver_move
from huarongdao.hint import next_move
from huarongdao.model import GameModel
from huarongdao.progress import (MAX_BYTES, MAX_COUNTER, MAX_ELAPSED, InvalidProgress, Profile,
                                 ProgressConflict, ProgressStore, snapshot, restore_snapshot)
from huarongdao.records import RecordStore


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def solve(game, profile):
    for move in shortest_path(game.positions):
        i = index_for_solver_move(game.positions, move)
        game.move(i, move.target % 4 - move.source % 4, move.target // 4 - move.source // 4)
        profile.add(game.puzzle_id, 'moves')
    return profile.record_completion(game)


class ProgressTests(unittest.TestCase):
    def test_resume_restores_history_and_excludes_offline_time(self):
        clock = Clock()
        game = GameModel(clock=clock)
        self.assertEqual(game.move(8, 1, 0, 2), 2)
        clock.now += 15.5
        game.hint_count = 2
        game.undo()
        self.assertEqual(game.undo_count, 1)
        profile = Profile()
        profile.add('classic', 'moves', 2)
        profile.add('classic', 'undos')
        profile.add('classic', 'hints', 2)
        with TemporaryDirectory() as td:
            store = ProgressStore(Path(td) / 'progress.json')
            store.save(game, profile)
            clock.now += 900
            fresh = GameModel(clock=clock)
            restored = store.load(fresh)
            self.assertEqual(restored.stats, profile.stats)
            self.assertEqual(snapshot(fresh), json.loads(store.path.read_text())['active'])
            self.assertTrue(fresh.paused)
            self.assertFalse(fresh.running)
            self.assertEqual(fresh.elapsed, 15.5)
            self.assertEqual(fresh.move(8, 1, 0), 0)
            fresh.toggle_pause()
            clock.now += 3
            self.assertEqual(fresh.elapsed, 18.5)
            self.assertTrue(fresh.undo())
            self.assertEqual(fresh.positions, START)
            self.assertEqual(fresh.undo_count, 2)

    def test_nonclassic_and_group_history_round_trip(self):
        game = GameModel()
        game.select_puzzle('first_arrival')
        hint = next_move(game.positions)
        self.assertEqual(game.move(hint.piece, hint.dx, hint.dy), 1)
        restored = GameModel()
        restore_snapshot(restored, snapshot(game))
        self.assertEqual(restored.puzzle_id, 'first_arrival')
        self.assertEqual(restored.history, game.history)
        game.select_puzzle('classic')
        self.assertEqual(game.move(8, 1, 0), 1)
        self.assertEqual(game.move_group((8, 9), -1, 0), 1)
        restore_snapshot(restored, snapshot(game))
        self.assertEqual(restored.history_costs, [1, 2])
        restored.toggle_pause()
        self.assertTrue(restored.undo())
        self.assertEqual(restored.steps, 1)

    def test_invalid_snapshots_do_not_mutate_live_game(self):
        game = GameModel()
        game.move(8, 1, 0)
        good = snapshot(game)
        original = snapshot(GameModel())
        variants = [('puzzle', '../escape'), ('elapsed', float('nan')), ('elapsed', float('inf')),
                    ('elapsed', -1), ('steps', True), ('steps', 2), ('costs', [0]),
                    ('positions', [True] * 10), ('positions', list(START)),
                    ('history', [list(game.positions)]), ('history', [list(START)] * 20001),
                    ('completion_recorded', 1), ('hint_count', -1)]
        for key, value in variants:
            with self.subTest(key=key):
                bad = copy.deepcopy(good)
                bad[key] = value
                fresh = GameModel()
                with self.assertRaises(InvalidProgress):
                    restore_snapshot(fresh, bad)
                self.assertEqual(snapshot(fresh), original)
        # A legal destination is not proof of a legal history action.
        bad = copy.deepcopy(good)
        game.move(8, 1, 0)
        bad['positions'] = list(game.positions)
        with self.assertRaises(InvalidProgress):
            restore_snapshot(GameModel(), bad)

    def test_corrupt_future_and_oversized_files_preserved(self):
        with TemporaryDirectory() as td:
            path = Path(td) / 'progress.json'
            store = ProgressStore(path)
            self.assertEqual(store.load(GameModel()).stats, Profile().stats)
            for raw in (b'{broken', b'\xff', b'[' * 1500 + b']' * 1500,
                        b'{"schema":2}', b' ' * (MAX_BYTES + 1)):
                path.write_bytes(raw)
                with self.assertRaises(InvalidProgress):
                    store.load(GameModel())
                self.assertEqual(path.read_bytes(), raw)

    def test_atomic_failure_preserves_previous_file_and_removes_temp(self):
        with TemporaryDirectory() as td:
            path = Path(td) / 'progress.json'
            store = ProgressStore(path)
            game, profile = GameModel(), Profile()
            store.save(game, profile)
            old = path.read_bytes()
            game.move(8, 1, 0)
            with patch('huarongdao.progress.os.replace', side_effect=OSError('denied')):
                with self.assertRaises(OSError):
                    store.save(game, profile)
            self.assertEqual(path.read_bytes(), old)
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_completion_counted_once_across_undo_reload_and_rewin(self):
        game, profile = GameModel(), Profile()
        game.select_puzzle('first_arrival')
        self.assertTrue(solve(game, profile))
        row = profile.stats['first_arrival']
        self.assertEqual((row['wins'], row['unassisted_wins'], row['optimal_wins']), (1, 1, 1))
        self.assertFalse(profile.record_completion(game))
        self.assertTrue(game.undo())
        with TemporaryDirectory() as td:
            store = ProgressStore(Path(td) / 'progress.json')
            store.save(game, profile)
            fresh = GameModel()
            profile = store.load(fresh)
            fresh.toggle_pause()
            self.assertFalse(solve(fresh, profile))
        self.assertEqual(profile.stats['first_arrival']['wins'], 1)
        fresh.reset()
        fresh.hint_count = 1
        self.assertTrue(solve(fresh, profile))
        row = profile.stats['first_arrival']
        self.assertEqual((row['wins'], row['unassisted_wins'], row['optimal_wins']), (2, 1, 1))
        self.assertEqual(profile.stats['classic']['wins'], 0)

    def test_old_score_retained_without_inventing_achievements(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            RecordStore.for_puzzle(root, 'classic').update_best(116, 240)
            game = GameModel()
            profile = ProgressStore(root / 'progress.json').load(game)
            self.assertEqual(profile.stats['classic']['wins'], 0)
            self.assertEqual(RecordStore.for_puzzle(root, 'classic').load(), {'steps': 116, 'seconds': 240})

    def test_legacy_stats_and_new_best_cache_round_trip(self):
        from huarongdao.progress import LEGACY_COUNTERS
        with TemporaryDirectory() as td:
            root = Path(td)
            store = ProgressStore(root / 'progress.json')
            game, profile = GameModel(), Profile()
            old = {p: {k: row[k] for k in LEGACY_COUNTERS} for p, row in profile.stats.items()}
            store.path.write_text(json.dumps({'schema': 1, 'active': snapshot(game), 'stats': old}))
            profile = store.load(game)
            self.assertEqual(profile.stats['classic']['completed_seconds'], 0)
            self.assertEqual(profile.fastest_seconds, {})
            RecordStore.for_puzzle(root, 'classic').update_best(120, 300)
            profile.import_legacy_scores(root)
            self.assertEqual(profile.best_scores['classic'], {'steps': 120, 'seconds': 300})
            self.assertEqual(profile.stats['classic']['wins'], 0)
            self.assertTrue(store.save(game, profile))
            restored = ProgressStore(store.path).load(GameModel())
            self.assertEqual(restored.best_scores, profile.best_scores)

    def test_best_cache_recovers_after_mirror_failure_without_duplicate_wins(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            clock = Clock()
            game, profile = GameModel(clock=clock), Profile()
            game.select_puzzle('first_arrival')
            moves = shortest_path(game.positions)
            for move in moves:
                i = index_for_solver_move(game.positions, move)
                game.move(i, move.target % 4 - move.source % 4, move.target // 4 - move.source // 4)
                clock.now += 1
                profile.add(game.puzzle_id, 'moves')
            self.assertTrue(profile.record_completion(game))
            self.assertTrue(profile.remember_best(game.puzzle_id, game.steps, int(game.elapsed)))
            store = ProgressStore(root / 'progress.json')
            store.save(game, profile)
            with patch.object(RecordStore, 'update_best', side_effect=OSError('denied')):
                with self.assertRaises(OSError):
                    profile.sync_legacy_scores(root)
            fresh = GameModel()
            restored = ProgressStore(store.path).load(fresh)
            self.assertFalse(restored.record_completion(fresh))
            self.assertEqual(restored.stats['first_arrival']['wins'], 1)
            self.assertEqual(restored.stats['first_arrival']['completed_seconds'], int(game.elapsed))
            self.assertEqual(restored.fastest_seconds['first_arrival'], int(game.elapsed))
            restored.sync_legacy_scores(root)
            score = RecordStore.for_puzzle(root, 'first_arrival').load()
            self.assertEqual(score, restored.best_scores['first_arrival'])
            with patch('huarongdao.records.os.replace', side_effect=AssertionError('unneeded write')):
                restored.sync_legacy_scores(root)

    def test_external_replacement_survives_autosave_and_retry(self):
        with TemporaryDirectory() as td:
            path = Path(td) / 'progress.json'
            store = ProgressStore(path)
            game, profile = GameModel(), Profile()
            store.save(game, profile)
            original = path.read_bytes()
            other = GameModel()
            other.select_puzzle('first_arrival')
            ProgressStore(path).save(other, Profile())
            replacement = path.read_bytes()
            with self.assertRaises(ProgressConflict):
                store.save(game, profile)
            game.move(8, 1, 0)
            with self.assertRaises(ProgressConflict):
                store.save(game, profile)
            self.assertEqual(path.read_bytes(), replacement)
            self.assertEqual(list(path.parent.iterdir()), [path])
            path.write_bytes(original)
            self.assertTrue(store.save(game, profile))
            restored = GameModel()
            ProgressStore(path).load(restored)
            self.assertEqual(restored.positions, game.positions)

    def test_first_save_respects_a_new_file_and_can_recreate_a_moved_save(self):
        with TemporaryDirectory() as td:
            path = Path(td) / 'progress.json'
            store = ProgressStore(path)
            game = GameModel()
            profile = store.load(game)
            path.write_bytes(b'external')
            with self.assertRaises(ProgressConflict):
                store.save(game, profile)
            self.assertEqual(path.read_bytes(), b'external')
            path.unlink()
            store.save(game, profile)
            moved = path.rename(path.with_name('moved.json'))
            self.assertTrue(store.save(game, profile))
            self.assertEqual(path.read_bytes(), moved.read_bytes())

    def test_identical_snapshot_skips_disk_write_and_manual_backup_is_independent(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            store = ProgressStore(root / 'progress.json')
            game, profile = GameModel(), Profile()
            self.assertTrue(store.save(game, profile))
            original = store.path.read_bytes()
            with patch('huarongdao.progress.os.replace', side_effect=AssertionError('duplicate write')):
                self.assertFalse(store.save(game, profile))
            game.move(8, 1, 0)
            game.toggle_pause()
            backup = store.backup(game, profile)
            backup2 = store.backup(game, profile)
            self.assertNotEqual(backup.parent, backup2.parent)
            restored = GameModel()
            ProgressStore(backup).load(restored)
            self.assertEqual(restored.positions, game.positions)
            self.assertEqual(store.path.read_bytes(), original)

    def test_resume_at_storage_limits_remains_readable_after_more_play(self):
        with TemporaryDirectory() as td:
            clock = Clock()
            store = ProgressStore(Path(td) / 'progress.json')
            game = GameModel(clock=clock)
            game.move(8, 1, 0, 2)
            game.undo_count = game.hint_count = MAX_COUNTER
            clock.now += MAX_ELAPSED
            store.save(game, Profile())
            resumed = GameModel(clock=clock)
            profile = store.load(resumed, require_file=True)
            self.assertEqual(resumed.elapsed, MAX_ELAPSED)
            resumed.toggle_pause()
            clock.now += 1
            self.assertTrue(resumed.undo())
            resumed.hint_count += 1
            self.assertTrue(store.save(resumed, profile))
            for path in (store.path, store.backup(resumed, profile)):
                restored = GameModel()
                ProgressStore(path).load(restored, require_file=True)
                self.assertEqual(restored.positions, resumed.positions)
                self.assertEqual(restored.steps, 1)
                self.assertEqual(restored.elapsed, MAX_ELAPSED)
                self.assertEqual(restored.undo_count, MAX_COUNTER)
                self.assertEqual(restored.hint_count, MAX_COUNTER)

    def test_manual_backup_rejects_unrestorable_or_substituted_snapshot_and_cleans_up(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            store = ProgressStore(root / 'progress.json')
            game, profile = GameModel(), Profile()
            store.save(game, profile)
            original = store.path.read_bytes()
            game.steps = 1  # No corresponding move history.
            with self.assertRaises(InvalidProgress):
                store.backup(game, profile)
            game.reset()
            game.move(8, 1, 0)
            save = ProgressStore.save

            def replace_backup(backup, *args):
                save(backup, *args)
                backup.path.write_bytes(original)  # A valid but different game.

            with patch.object(ProgressStore, 'save', replace_backup), self.assertRaises(OSError):
                store.backup(game, profile)
            self.assertEqual(store.path.read_bytes(), original)
            self.assertEqual(list(root.iterdir()), [store.path])

    def test_archive_invalid_preserves_bytes_and_failed_archive_leaves_original(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            store = ProgressStore(root / 'progress.json')
            store.path.write_bytes(b'{bad')
            with patch('huarongdao.progress.os.replace', side_effect=OSError('denied')):
                with self.assertRaises(OSError):
                    store.archive_invalid()
            self.assertEqual(store.path.read_bytes(), b'{bad')
            self.assertEqual(list(root.iterdir()), [store.path])
            archived = store.archive_invalid()
            self.assertEqual(archived.read_bytes(), b'{bad')
            self.assertFalse(store.path.exists())
            store.save(GameModel(), Profile())
            self.assertEqual(archived.read_bytes(), b'{bad')

    def test_recovery_refuses_readable_or_replaced_save(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            store = ProgressStore(root / 'progress.json')
            store.path.write_bytes(b'broken')
            confirmed = store.invalid_version()
            store.path.write_bytes(b'different broken file')
            with self.assertRaises(ProgressConflict):
                store.archive_invalid(expected=confirmed, restart=Profile())
            self.assertEqual(store.path.read_bytes(), b'different broken file')
            game = GameModel()
            game.move(8, 1, 0)
            ProgressStore(store.path).save(game, Profile())
            restored = store.path.read_bytes()
            with self.assertRaises(ProgressConflict):
                store.archive_invalid()
            self.assertEqual(store.path.read_bytes(), restored)
            self.assertEqual(list(root.iterdir()), [store.path])

    def test_recovery_failure_during_staging_backup_or_publish_preserves_live_path(self):
        import os
        with TemporaryDirectory() as td:
            root = Path(td)
            store = ProgressStore(root / 'progress.json')
            store.path.write_bytes(b'unreadable')
            confirmed = store.invalid_version()
            replace = os.replace

            def fail_publish(source, target):
                if Path(target) == store.path:
                    raise OSError('read-only destination')
                replace(source, target)

            for failure in (
                patch.object(ProgressStore, 'save', side_effect=OSError('cannot stage')),
                patch('huarongdao.progress.shutil.copyfileobj', side_effect=OSError('disk full')),
                patch('huarongdao.progress.shutil.copyfileobj', return_value=None),
                patch('huarongdao.progress.os.replace', side_effect=fail_publish),
            ):
                with failure, self.assertRaises(OSError):
                    store.archive_invalid(expected=confirmed, restart=Profile())
                self.assertEqual(store.path.read_bytes(), b'unreadable')
                self.assertEqual(list(root.iterdir()), [store.path])
            profile = Profile()
            profile.remember_best('classic', 116, 83)
            archive = store.archive_invalid(expected=confirmed, restart=profile)
            self.assertEqual(archive.read_bytes(), b'unreadable')
            self.assertEqual(ProgressStore(store.path).load(GameModel()), profile)
            self.assertFalse(store.save(GameModel(), profile))

    def test_recovery_requires_an_exact_copy_even_for_oversized_originals(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            store = ProgressStore(root / 'progress.json')
            original = b'x' * MAX_BYTES + b'!'
            store.path.write_bytes(original)

            def damage_tail(source, target):
                data = source.read()
                target.write(data[:-1] + b'?')

            with patch('huarongdao.progress.shutil.copyfileobj', side_effect=damage_tail):
                with self.assertRaises(OSError):
                    store.archive_invalid(restart=Profile())
            self.assertEqual(store.path.read_bytes(), original)
            self.assertEqual(list(root.iterdir()), [store.path])
            backup = store.archive_invalid(restart=Profile())
            self.assertEqual(backup.read_bytes(), original)
            self.assertEqual(store.load(GameModel(), require_file=True), Profile())

    def test_repair_during_backup_does_not_get_overwritten(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            store = ProgressStore(root / 'progress.json')
            store.path.write_bytes(b'invalid')
            game = GameModel()
            game.move(8, 1, 0)
            other = ProgressStore(root / 'other.json')
            other.save(game, Profile())
            repaired = other.path.read_bytes()

            def replace_during_copy(source, target):
                target.write(source.read())
                store.path.write_bytes(repaired)

            with patch('huarongdao.progress.shutil.copyfileobj', side_effect=replace_during_copy):
                with self.assertRaises(ProgressConflict):
                    store.archive_invalid(restart=Profile())
            self.assertEqual(store.path.read_bytes(), repaired)
            self.assertFalse(list(root.glob('progress-recovery-*')))

    def test_extended_profile_rejects_invalid_scores_and_time(self):
        profile = Profile()
        for best, fastest in [({'../bad': {'steps': 1, 'seconds': 0}}, {}),
                              ({'classic': {'steps': True, 'seconds': 0}}, {}),
                              ({'classic': {'steps': 1, 'seconds': -1}}, {}),
                              ({}, {'classic': 3}), ({}, {'unknown': 2})]:
            with self.subTest(best=best, fastest=fastest), self.assertRaises(InvalidProgress):
                Profile.from_data(profile.stats, best, fastest)
