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
                self.assertEqual(month.read_bytes(), bad)
