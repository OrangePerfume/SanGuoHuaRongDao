from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from huarongdao.achievements import AchievementStore
from huarongdao.campaign import CAMPAIGN_PUZZLES, CAMPAIGN_VERSION, CampaignRecords
from huarongdao.challenge import ChallengeSpec, DailyChallengeSpec
from huarongdao.challenge_records import ChallengeRecords
from huarongdao.model import GameModel
from huarongdao.practice_checkins import PracticeCheckins
from huarongdao.profile_transfer import ImportPreview, active_record_directory, export_profile, import_profile
from huarongdao.progress import Profile, ProgressStore
from huarongdao.records import RecordStore


class ProfileTransferTests(unittest.TestCase):
    def test_export_and_import_all_game_records(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            old_computer = root / 'old'
            new_computer = root / 'new'
            old_computer.mkdir()
            new_computer.mkdir()
            previous = new_computer / 'progress.json'
            ProgressStore(previous).save(GameModel(), Profile())
            previous_bytes = previous.read_bytes()
            game, profile = GameModel(clock=lambda: 10.0), Profile()
            game.move(8, 1, 0)
            profile.add('classic', 'moves')
            RecordStore.for_puzzle(old_computer, 'classic').update_best(116, 120)
            for spec in (ChallengeSpec('classic', 'steps', 'beginner'), DailyChallengeSpec(date(2026, 12, 18))):
                record = ChallengeRecords(old_computer, spec)
                record.path.write_text(json.dumps({
                    **record._identity(), 'steps': spec.layout.minimum_steps, 'milliseconds': 1000,
                }), encoding='utf-8')
            campaign = CampaignRecords(old_computer, 'beginner')
            campaign.path.write_text(json.dumps({
                'schema': CAMPAIGN_VERSION, 'difficulty': 'beginner', 'stages': [
                    {'puzzle': puzzle, 'steps': ChallengeSpec(puzzle, 'dual', 'beginner').layout.minimum_steps,
                     'milliseconds': 1000} for puzzle in CAMPAIGN_PUZZLES],
            }), encoding='utf-8')
            achievements = AchievementStore(old_computer)
            achievements.path.write_text(json.dumps({'schema': 1, 'unlocked': ['first_win']}), encoding='utf-8')
            PracticeCheckins(old_computer).mark(date(2026, 12, 18))
            (old_computer / 'progress.lock').touch()
            (old_computer / 'unrelated.txt').touch()

            archive = root / 'migration.hrdsave'
            export_profile(archive, old_computer, game, profile)

            def confirm(preview):
                self.assertEqual(active_record_directory(new_computer), new_computer)
                self.assertEqual(preview, ImportPreview(
                    puzzle='classic', steps=1, seconds=0, best_scores=1,
                    challenges=2, campaigns=1, achievements=1, checkins=1,
                ))
                return True

            store, restored_profile, restored_game = import_profile(archive, new_computer, confirm=confirm)
            self.assertEqual(active_record_directory(new_computer), store.path.parent)
            self.assertEqual(restored_game.positions, game.positions)
            self.assertTrue(restored_game.paused)
            self.assertEqual(restored_profile.stats['classic']['moves'], 1)
            self.assertEqual(restored_profile.best_scores['classic'], {'steps': 116, 'seconds': 120})
            self.assertEqual(previous.read_bytes(), previous_bytes)
            for record in old_computer.glob('*.json'):
                self.assertEqual((store.path.parent / record.name).read_bytes(), record.read_bytes())
            with ZipFile(archive) as package:
                self.assertNotIn('progress.lock', package.namelist())
                self.assertNotIn('unrelated.txt', package.namelist())

    def test_failed_import_leaves_active_directory_and_records_intact(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / 'target'
            target.mkdir()
            archive = root / 'valid.hrdsave'
            export_profile(archive, target, GameModel(), Profile())
            active, _, _ = import_profile(archive, target)
            original = (target / 'active-profile').read_bytes()
            active_save = active.path.read_bytes()
            before = set(target.iterdir())
            invalid = root / 'invalid.hrdsave'
            invalid.write_bytes(archive.read_bytes())
            with ZipFile(invalid, 'a') as package:
                package.writestr('../progress.json', b'foreign file')
            with self.assertRaises(ValueError):
                import_profile(invalid, target, confirm=lambda _: self.fail('Invalid backup reached preview'))
            with patch('huarongdao.profile_transfer.os.replace', side_effect=OSError('disk error')):
                with self.assertRaises(ValueError):
                    import_profile(archive, target)
            self.assertEqual(set(target.iterdir()), before)
            self.assertEqual((target / 'active-profile').read_bytes(), original)
            self.assertEqual(active_record_directory(target), active.path.parent)
            self.assertEqual(active.path.read_bytes(), active_save)

    def test_failed_export_preserves_existing_portable_backup(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / 'backup.hrdsave'
            export_profile(archive, root, GameModel(), Profile())
            original = archive.read_bytes()
            corrupt = AchievementStore(root).path
            corrupt.write_bytes(b'malformed record')
            names = set(root.iterdir())
            with self.assertRaises(ValueError):
                export_profile(archive, root, GameModel(), Profile())
            self.assertEqual(archive.read_bytes(), original)
            self.assertEqual(corrupt.read_bytes(), b'malformed record')
            self.assertEqual(set(root.iterdir()), names)

    def test_legacy_progress_backup_can_be_imported(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            legacy = root / 'progress.json'
            game = GameModel()
            game.move(8, 1, 0)
            ProgressStore(legacy).save(game, Profile())
            previous = legacy.read_bytes()
            store, _, restored = import_profile(legacy, root)
            self.assertEqual(restored.positions, game.positions)
            self.assertEqual(store.path.read_bytes(), previous)
            self.assertEqual(legacy.read_bytes(), previous)
