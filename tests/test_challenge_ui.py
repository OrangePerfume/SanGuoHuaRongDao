"""Presentation integration helpers run even without Qt."""
from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from huarongdao.challenge import ChallengeSpec, ChallengeSession, DailyChallengeSpec
from huarongdao.challenge_records import ChallengeRecords
from huarongdao.challenge_ui import (
    PreparationClock, archive_invalid_record, daily_streaks, invalid_record_version, read_challenge_overview, read_daily_overview,
)
from huarongdao.core import shortest_path, index_for_solver_move


class ChallengePresentationTests(unittest.TestCase):
    def test_prepare_clock_excludes_setup_but_never_pauses_after_start(self):
        now = [100.0]
        clock = PreparationClock(lambda: now[0])
        session = ChallengeSession(ChallengeSpec('classic', 'time', 'extreme'), clock)
        now[0] += 12.5
        self.assertEqual(session.elapsed, 0)
        clock.start()
        now[0] += 1.25
        clock.start()
        self.assertEqual(session.elapsed, 1.25)
        now[0] += session.spec.limit
        self.assertEqual(session.poll(), 'timeout')

    def test_overview_separates_missing_invalid_and_completed(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            spec = ChallengeSpec('first_arrival', 'steps', 'extreme')
            session = ChallengeSession(spec, lambda: 0.0)
            for move in shortest_path(session.game.positions):
                index = index_for_solver_move(session.game.positions, move)
                session.move((index,), move.target % 4 - move.source % 4,
                             move.target // 4 - move.source // 4)
            self.assertTrue(ChallengeRecords(root, spec).save_success(session))
            invalid = ChallengeSpec('classic', 'time', 'beginner')
            ChallengeRecords(root, invalid).path.write_bytes(b'invalid')
            records = dict(read_challenge_overview(root))
            self.assertEqual(len(records), 78)
            self.assertEqual(sum(bool(best) for best in records.values()), 1)
            self.assertEqual(records[spec]['steps'], 47)
            self.assertIsNone(records[invalid])
            self.assertEqual(records[ChallengeSpec('classic', 'time', 'extreme')], {})

    def test_daily_overview_reads_existing_scores_in_order_and_preserves_invalid_files(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            recent = DailyChallengeSpec(date(2026, 12, 2))
            older = DailyChallengeSpec(date(2024, 2, 29))
            invalid = DailyChallengeSpec(date(2025, 6, 1))
            for spec in (older, recent):
                store = ChallengeRecords(root, spec)
                # Write the record shape already used by V0.13.0.
                store.path.write_text(json.dumps(dict(
                    schema=2, rule_version=1, mode='daily', puzzle=spec.puzzle,
                    date=spec.day.isoformat(), difficulty=spec.difficulty,
                    steps=spec.layout.minimum_steps, milliseconds=1234,
                )), encoding='utf-8')
            bad = ChallengeRecords(root, invalid).path
            bad.write_bytes(b'corrupt')
            (root / 'challenge-daily-r1-2025-02-30.json').write_bytes(b'ignored')
            (root / 'challenge-daily-r1-20250502.json').write_bytes(b'ignored')
            ChallengeRecords(root, ChallengeSpec('classic', 'steps', 'beginner')).path.write_bytes(b'ignored')
            records = read_daily_overview(root)
            self.assertEqual([spec for spec, _ in records], [recent, invalid, older])
            self.assertEqual(records[0][1], {'steps': recent.layout.minimum_steps, 'milliseconds': 1234})
            self.assertIsNone(records[1][1])
            self.assertEqual(records[2][1]['steps'], older.layout.minimum_steps)
            self.assertEqual(bad.read_bytes(), b'corrupt')
            self.assertEqual(read_daily_overview(root / 'missing'), [])

    def test_daily_streaks_use_distinct_dates_and_keep_yesterdays_streak(self):
        today = date(2026, 1, 2)
        days = [date(2025, 12, 30), date(2025, 12, 31), date(2026, 1, 1),
                date(2026, 1, 1), date(2026, 1, 3)]
        self.assertEqual(daily_streaks(iter(days), today), (3, 3))
        self.assertEqual(daily_streaks([*days, today], today), (4, 4))
        self.assertEqual(daily_streaks(days[:-1], date(2026, 1, 3)), (0, 3))
        self.assertEqual(daily_streaks([], today), (0, 0))

    def test_archive_preserves_original_bytes_and_never_overwrites(self):
        with TemporaryDirectory() as td:
            store = ChallengeRecords(Path(td), ChallengeSpec('classic', 'time', 'extreme'))
            self.assertIsNone(archive_invalid_record(store))
            store.path.write_bytes(b'first invalid')
            first = archive_invalid_record(store)
            self.assertEqual(first.read_bytes(), b'first invalid')
            self.assertFalse(store.path.exists())
            store.path.write_bytes(b'second invalid')
            second = archive_invalid_record(store)
            self.assertNotEqual(first.parent, second.parent)
            self.assertEqual(second.read_bytes(), b'second invalid')
            self.assertEqual(first.read_bytes(), b'first invalid')

    def test_archive_failure_leaves_original_and_read_failure_is_not_corruption(self):
        with TemporaryDirectory() as td:
            store = ChallengeRecords(Path(td), ChallengeSpec('classic', 'time', 'extreme'))
            store.path.write_bytes(b'original')
            with patch('huarongdao.challenge_ui.os.replace', side_effect=PermissionError('denied')):
                with self.assertRaises(PermissionError):
                    archive_invalid_record(store)
            self.assertEqual(store.path.read_bytes(), b'original')
            with patch.object(store, 'load', side_effect=PermissionError('denied')):
                with self.assertRaises(PermissionError):
                    archive_invalid_record(store)
            self.assertEqual(store.path.read_bytes(), b'original')
            self.assertEqual(list(Path(td).iterdir()), [store.path])


    def test_recovery_refuses_a_different_or_repaired_file_after_confirmation(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            store = ChallengeRecords(root, ChallengeSpec('classic', 'time', 'extreme'))
            store.path.write_bytes(b'original invalid')
            confirmed = invalid_record_version(store)
            self.assertIsNotNone(confirmed)
            for replacement in (b'different invalid record', json.dumps({
                    **store._identity(), 'steps': 116, 'milliseconds': 1000}).encode()):
                store.path.write_bytes(replacement)
                with self.assertRaises(OSError):
                    archive_invalid_record(store, expected=confirmed)
                self.assertEqual(store.path.read_bytes(), replacement)
                self.assertEqual(list(root.iterdir()), [store.path])

    def test_recovery_rechecks_version_after_backup_directory_creation(self):
        import tempfile
        with TemporaryDirectory() as td:
            root = Path(td)
            store = ChallengeRecords(root, ChallengeSpec('classic', 'time', 'extreme'))
            store.path.write_bytes(b'original invalid record')
            confirmed = invalid_record_version(store)
            real_mkdtemp = tempfile.mkdtemp

            def changed(**kwargs):
                folder = real_mkdtemp(**kwargs)
                store.path.write_bytes(b'outside replacement')
                return folder

            with patch('huarongdao.challenge_ui.tempfile.mkdtemp', side_effect=changed):
                with self.assertRaises(OSError):
                    archive_invalid_record(store, expected=confirmed)
            self.assertEqual(store.path.read_bytes(), b'outside replacement')
            self.assertEqual(list(root.iterdir()), [store.path])
