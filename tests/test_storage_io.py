"""Release regression checks for non-regular storage paths."""
from contextlib import nullcontext
from datetime import date
import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from huarongdao.achievements import AchievementStore
from huarongdao.campaign import CampaignRecords
from huarongdao.challenge import challenge_specs
from huarongdao.challenge_records import ChallengeRecords
from huarongdao.model import GameModel
from huarongdao.practice_checkins import PracticeCheckins
from huarongdao.profile_transfer import export_profile, import_profile
from huarongdao.progress import Profile, ProgressConflict, ProgressStore
from huarongdao.records import RecordStore
from huarongdao.storage_io import open_regular_file


class RegularStorageTests(unittest.TestCase):
    def test_progress_directory_replacement_is_preserved_and_missing_save_can_recover(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / 'progress.json'
            store = ProgressStore(path)
            game, profile = GameModel(), Profile()
            store.save(game, profile)
            original = path.read_bytes()
            path.unlink()
            path.mkdir()
            sentinel = path / 'preserve.txt'
            sentinel.write_bytes(b'keep')
            game.move(8, 1, 0)
            with self.assertRaises(ProgressConflict):
                store.save(game, profile)
            with self.assertRaises(OSError):
                ProgressStore(path).load(GameModel())
            self.assertEqual(sentinel.read_bytes(), b'keep')
            self.assertFalse(list(root.glob('.progress-*.tmp')))
            sentinel.unlink()
            path.rmdir()
            self.assertTrue(store.save(game, profile))
            self.assertNotEqual(path.read_bytes(), original)
            restored = GameModel()
            ProgressStore(path).load(restored)
            self.assertEqual(restored.positions, game.positions)

    def test_nonregular_score_and_other_side_records_are_not_opened_or_replaced(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            scores = RecordStore.for_puzzle(root, 'classic')
            scores.path.mkdir()
            self.assertEqual(scores.load(), {})
            with self.assertRaises(OSError):
                scores.update_best(116, 60)
            self.assertTrue(scores.path.is_dir())
            campaign = CampaignRecords(root, 'standard')
            challenge = ChallengeRecords(root, next(iter(challenge_specs())))
            achievements = AchievementStore(root)
            checkins = PracticeCheckins(root)
            paths = (campaign.path, challenge.path, achievements.path, checkins._path(2026, 12))
            for path in paths:
                path.mkdir()
            for read in (campaign.load, challenge.load, achievements.load,
                         lambda: checkins.load_month(2026, 12)):
                with self.assertRaises(OSError):
                    read()
            with self.assertRaises(OSError):
                checkins.mark(date(2026, 12, 28))
            self.assertTrue(all(path.is_dir() for path in paths))
            self.assertFalse(list(root.glob('.*.tmp')))

    def test_invalid_backup_source_and_destination_do_not_publish_records(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            for suffix in ('.json', '.hrdsave'):
                source = root / ('directory' + suffix)
                source.mkdir()
                before = set(root.iterdir())
                with self.assertRaises(ValueError):
                    import_profile(source, root, activate=False,
                                   confirm=lambda _: self.fail('Nonregular backup reached preview'))
                self.assertEqual(set(root.iterdir()), before)
            dest = root / 'existing.hrdsave'
            dest.mkdir()
            with self.assertRaises(OSError):
                export_profile(dest, root, GameModel(), Profile())
            self.assertTrue(dest.is_dir())
            self.assertFalse(list(root.glob('.import-*')))

    def test_linked_live_save_is_not_read_or_replaced_but_selected_backup_link_works(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            original = root / 'original.json'
            game = GameModel()
            game.move(8, 1, 0)
            ProgressStore(original).save(game, Profile())
            saved = original.read_bytes()
            link = root / 'progress.json'
            guard = nullcontext()
            real_link = True
            try:
                link.symlink_to(original)
            except (OSError, NotImplementedError):
                if os.name != 'nt':
                    raise
                # Windows runners may lack file-link privilege. Exercise the
                # rejection path with a simulated link type without skipping CI.
                real_link = False
                link.write_bytes(saved)
                original_lstat = Path.lstat

                def link_lstat(path, *args, **kwargs):
                    info = original_lstat(path, *args, **kwargs)
                    if path == link:
                        return os.stat_result((stat.S_IFLNK | 0o777, *info[1:]))
                    return info

                guard = patch.object(Path, 'lstat', link_lstat)
            with guard:
                with self.assertRaises(OSError):
                    ProgressStore(link).load(GameModel())
                with self.assertRaises(ProgressConflict):
                    ProgressStore(link).save(GameModel(), Profile())
                store, _, imported = import_profile(link, root, activate=False)
            self.assertEqual(imported.positions, game.positions)
            self.assertTrue(store.path.is_file())
            self.assertEqual(link.is_symlink(), real_link)
            self.assertEqual(link.read_bytes(), saved)
            self.assertEqual(original.read_bytes(), saved)

    def test_special_file_is_never_opened_or_replaced(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'progress.json'
            if hasattr(os, 'mkfifo'):
                os.mkfifo(path)
                has_expected_type = stat.S_ISFIFO
            else:
                # Windows has no filesystem FIFO; use a real directory instead.
                path.mkdir()
                has_expected_type = stat.S_ISDIR
            with patch('huarongdao.storage_io.os.open', side_effect=AssertionError('Special file must not be opened')):
                with self.assertRaises(OSError):
                    with open_regular_file(path):
                        self.fail('Invalid file opened')
                with self.assertRaises(OSError):
                    ProgressStore(path).load(GameModel())
            with self.assertRaises(ProgressConflict):
                ProgressStore(path).save(GameModel(), Profile())
            self.assertTrue(has_expected_type(path.lstat().st_mode))
