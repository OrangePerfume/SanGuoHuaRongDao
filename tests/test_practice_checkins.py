from datetime import date
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from huarongdao.practice_checkins import PracticeCheckins


class PracticeCheckinsTests(unittest.TestCase):
    def test_checkins_persist_across_months_without_duplicate_writes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store = PracticeCheckins(root)
            self.assertFalse(store.load_month(2024, 2))
            self.assertTrue(store.mark(date(2024, 2, 28)))
            self.assertTrue(store.mark(date(2024, 2, 29)))
            with patch('huarongdao.practice_checkins.os.replace') as replace:
                self.assertFalse(store.mark(date(2024, 2, 29)))
                replace.assert_not_called()
            self.assertTrue(store.mark(date(2024, 3, 1)))
            reopened = PracticeCheckins(root)
            self.assertEqual(reopened.load_month(2024, 2), {28, 29})
            self.assertEqual(reopened.load_month(2024, 3), {1})

    def test_load_days_reads_existing_months_through_the_requested_day(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / 'records'
            store = PracticeCheckins(root)
            cutoff = date(2024, 3, 1)
            prior_days = {date(2024, 2, 28), date(2024, 2, 29), cutoff}
            self.assertEqual(store.load_days(cutoff), set())
            for day in prior_days | {date(2024, 3, 2)}:
                store.mark(day)
            for name in ('practice-checkins-v1-2024-04.json', 'practice-checkins-v1-2024-13.json',
                         'practice-checkins-v2-2024-01.json', 'daily-challenge.json'):
                (root / name).write_bytes(b'invalid')
            self.assertEqual(store.load_days(cutoff), prior_days)

    def test_failed_write_and_unreadable_file_preserve_existing_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store = PracticeCheckins(root)
            store.mark(date(2025, 2, 1))
            month, = root.glob('*.json')
            original = month.read_bytes()
            with patch('huarongdao.practice_checkins.os.replace', side_effect=OSError):
                with self.assertRaises(OSError):
                    store.mark(date(2025, 2, 2))
            self.assertEqual(month.read_bytes(), original)
            self.assertEqual(list(root.iterdir()), [month])
            for bad in (b'broken', b' ' * 1025, b'{"schema":1,"month":"2025-02","days":[29]}'):
                month.write_bytes(bad)
                with self.assertRaises(ValueError):
                    store.mark(date(2025, 2, 2))
                with self.assertRaises(ValueError):
                    store.load_days(date(2025, 3, 1))
                self.assertEqual(month.read_bytes(), bad)


    def test_duplicate_json_fields_are_rejected_and_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store = PracticeCheckins(root)
            path = store._path(2025, 2)
            for raw in (b'{"schema":1,"schema":1,"month":"2025-02","days":[1]}',
                        b'{"schema":1,"month":"2025-02","days":[1],"days":[2]}'):
                path.write_bytes(raw)
                with self.assertRaises(ValueError):
                    store.load_month(2025, 2)
                with self.assertRaises(ValueError):
                    store.mark(date(2025, 2, 3))
                self.assertEqual(path.read_bytes(), raw)

    def test_external_month_change_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store = PracticeCheckins(root)
            store.mark(date(2025, 2, 1))
            path = store._path(2025, 2)
            changed = b'{"schema":1,"month":"2025-02","days":[1,3]}'
            with patch('huarongdao.practice_checkins.regular_or_missing',
                       side_effect=lambda target: target.write_bytes(changed)):
                with self.assertRaises(OSError):
                    store.mark(date(2025, 2, 2))
            self.assertEqual(path.read_bytes(), changed)
            self.assertEqual(list(root.iterdir()), [path])
            self.assertTrue(store.mark(date(2025, 2, 2)))
            self.assertEqual(store.load_month(2025, 2), {1, 2, 3})
