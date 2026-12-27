from datetime import date
import json
import os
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
from huarongdao.profile_transfer import (
    ImportPreview, activate_local_profile, active_record_directory, export_profile, import_profile,
    has_local_profiles, load_local_profile, local_profiles, preview_local_profile, profile_label,
    rename_profile, save_profile_copy,
)
from huarongdao.progress import Profile, ProgressStore
from huarongdao.records import RecordStore


class ProfileTransferTests(unittest.TestCase):
    def test_preview_rechecks_name_time_scores_and_progress_before_activation(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            other = root / ('profile-' + 'b' * 32)
            path = other / 'progress.json'
            ProgressStore(path).save(GameModel(), Profile())
            os.utime(path, (1700000000, 1700000000))
            first = preview_local_profile(root, other)
            (other / 'profile-name.txt').write_text('Renamed', encoding='utf-8')
            with self.assertRaises(ValueError):
                first.activate(root)
            renamed = preview_local_profile(root, other)
            self.assertEqual(renamed.name, 'Renamed')
            os.utime(path, (1750000000, 1750000000))
            with self.assertRaises(ValueError):
                renamed.activate(root)
            updated = preview_local_profile(root, other)
            self.assertEqual(updated.modified_ns, 1750000000 * 10**9)
            RecordStore.for_puzzle(other, 'classic').update_best(116, 77)
            with self.assertRaises(ValueError):
                updated.activate(root)
            before = preview_local_profile(root, other)
            self.assertEqual(before.profile.best_scores['classic']['seconds'], 77)
            game = GameModel()
            game.move(8, 1, 0)
            ProgressStore(path).save(game, Profile())
            os.utime(path, (1750000000, 1750000000))
            with self.assertRaises(ValueError):
                before.activate(root)
            self.assertEqual(active_record_directory(root), root)
            after = preview_local_profile(root, other)
            self.assertEqual(after.game.steps, 1)
            after.activate(root)
            self.assertEqual(active_record_directory(root), other)

    def test_statistics_can_offer_switch_without_scanning_all_saved_boards(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            self.assertFalse(has_local_profiles(root, root))
            for key in 'acb':
                path = root / ('profile-' + key * 32) / 'progress.json'
                ProgressStore(path).save(GameModel(), Profile())
                os.utime(path, (1700000000, 1700000000))
            from huarongdao import profile_transfer
            with patch.object(profile_transfer, '_local_progress', wraps=profile_transfer._local_progress) as checked, \
                    patch.object(ProgressStore, 'load') as load:
                self.assertTrue(has_local_profiles(root, root))
                checked.assert_called_once()
                self.assertEqual([p.name[-1] for p, _ in local_profiles(root, root)], list('cba'))
                load.assert_not_called()

    def test_copy_preserves_external_save_and_uses_live_game_and_history(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'progress.json'
            alternate = GameModel()
            alternate.select_puzzle('first_arrival')
            ProgressStore(source).save(alternate, Profile())
            original = source.read_bytes()
            rename_profile(root, root, '原始進度')
            PracticeCheckins(root).mark(date(2026, 12, 19))
            (root / 'progress.lock').touch()
            (root / 'unrelated.txt').touch()
            game, profile = GameModel(), Profile()
            game.move(8, 1, 0)
            profile.add('classic', 'moves')
            store, stats, copy = save_profile_copy(root, root, game, profile, '  練習  ')
            folder = store.path.parent
            self.assertEqual(active_record_directory(root), folder)
            self.assertEqual(profile_label(folder), '練習')
            self.assertEqual(profile_label(root), '原始進度')
            self.assertFalse((folder / 'progress.lock').exists())
            self.assertFalse((folder / 'unrelated.txt').exists())
            self.assertTrue(copy.paused)
            self.assertEqual(copy.positions, game.positions)
            self.assertEqual(copy.history, game.history)
            self.assertEqual(stats.stats, profile.stats)
            self.assertEqual(PracticeCheckins(folder).load_month(2026, 12), {19})
            copy.toggle_pause()
            self.assertTrue(copy.undo())
            stats.add('classic', 'undos')
            store.save(copy, stats)
            PracticeCheckins(folder).mark(date(2026, 12, 20))
            self.assertEqual(PracticeCheckins(root).load_month(2026, 12), {19})
            self.assertEqual(game.steps, 1)
            self.assertEqual(profile.stats['classic']['undos'], 0)
            self.assertEqual(source.read_bytes(), original)
            self.assertEqual(load_local_profile(root, root)[2].puzzle_id, 'first_arrival')

    def test_cancelled_copy_on_invalid_side_record_or_failed_activation_keeps_source(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            ProgressStore(root / 'progress.json').save(GameModel(), Profile())
            store, profile, game = save_profile_copy(root, root, GameModel(), Profile(), 'A')
            current = store.path.parent
            original = store.path.read_bytes()
            marker = (root / 'active-profile').read_bytes()
            before = set(root.iterdir())
            for folder, name in ((root, 'wrong source'), (current, 'x' * 25)):
                with self.assertRaises(ValueError):
                    save_profile_copy(root, folder, game, profile, name)
            bad = AchievementStore(current).path
            bad.write_bytes(b'bad data')
            with self.assertRaises(ValueError):
                save_profile_copy(root, current, game, profile, 'B')
            self.assertEqual(bad.read_bytes(), b'bad data')
            bad.unlink()
            with patch('huarongdao.profile_transfer._set_active_directory', side_effect=OSError('disk full')):
                with self.assertRaises(ValueError):
                    save_profile_copy(root, current, game, profile, 'C')
            self.assertEqual((root / 'active-profile').read_bytes(), marker)
            self.assertEqual(active_record_directory(root), current)
            self.assertEqual(profile_label(current), 'A')
            self.assertEqual(store.path.read_bytes(), original)
            self.assertEqual(set(root.iterdir()), before)

    def test_nonrestorable_snapshot_does_not_replace_a_good_export_or_become_active(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / 'safe.hrdsave'
            game = GameModel()
            export_profile(archive, root, game, Profile())
            original = archive.read_bytes()
            game.steps = 1  # One move with no matching history cannot be restored.
            with self.assertRaises(ValueError):
                export_profile(archive, root, game, Profile())
            with self.assertRaises(ValueError):
                save_profile_copy(root, root, game, Profile(), 'Unusable')
            self.assertEqual(archive.read_bytes(), original)
            self.assertEqual(list(root.iterdir()), [archive])

    def test_names_stay_local_and_independent_across_imports_and_switches(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            original = root / 'progress.json'
            ProgressStore(original).save(GameModel(), Profile())
            original_bytes = original.read_bytes()
            rename_profile(root, root, '  家用電腦  ')
            self.assertEqual(profile_label(root), '家用電腦')
            archive = root / 'backup.hrdsave'
            export_profile(archive, root, GameModel(), Profile())
            with ZipFile(archive) as package:
                self.assertEqual(set(package.namelist()), {'manifest.json', 'progress.json'})
            imported = import_profile(archive, root)[0].path.parent
            self.assertEqual(profile_label(imported), '')
            rename_profile(root, imported, '練習 02')
            with self.assertRaises(ValueError):
                rename_profile(root, root, 'wrong target')
            activate_local_profile(root, load_local_profile(root, root)[0])
            self.assertEqual(profile_label(root), '家用電腦')
            self.assertEqual(profile_label(imported), '練習 02')
            rename_profile(root, root, '')
            self.assertEqual(profile_label(root), '')
            self.assertEqual(original.read_bytes(), original_bytes)

    def test_invalid_or_failed_name_edit_preserves_previous_name(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            rename_profile(root, root, '棋' * 24)
            for bad in ['棋' * 25, 'two\nlines', 'hidden\u202econtrol']:
                with self.assertRaises(ValueError):
                    rename_profile(root, root, bad)
            with patch('huarongdao.profile_transfer.os.replace', side_effect=OSError('disk full')):
                with self.assertRaises(OSError):
                    rename_profile(root, root, 'new')
            self.assertEqual(profile_label(root), '棋' * 24)
            path, = root.iterdir()
            for invalid in (b'\xff', b'X' * 1000, b'line1\nline2'):
                path.write_bytes(invalid)
                self.assertEqual(profile_label(root), '')

    def test_local_selection_recognizes_v120_records_and_only_saves_the_marker(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            game = GameModel(clock=lambda: 10.0)
            game.move(8, 1, 0)
            ProgressStore(root / 'progress.json').save(game, Profile())
            original = (root / 'progress.json').read_bytes()
            imported = root / ('profile-' + 'a' * 32)
            other = root / ('profile-' + 'b' * 32)
            for folder in (imported, other, root / 'progress-backup-1', root / 'profile-123', root / '.import-old'):
                ProgressStore(folder / 'progress.json').save(GameModel(), Profile())
            os.utime(other / 'progress.json', (1700000000, 1700000000))
            os.utime(imported / 'progress.json', (1800000000, 1800000000))
            self.assertEqual([path for path, _ in local_profiles(root, root)], [imported, other])
            (root / 'active-profile').write_bytes(f'{imported.name}\n'.encode('ascii'))
            before = imported.joinpath('progress.json').read_bytes()
            store, _, restored = load_local_profile(root, root)
            self.assertEqual(active_record_directory(root), imported)
            self.assertTrue(restored.paused)
            self.assertEqual(restored.positions, game.positions)
            activate_local_profile(root, store)
            self.assertFalse((root / 'active-profile').exists())
            self.assertEqual(active_record_directory(root), root)
            activate_local_profile(root, load_local_profile(root, imported)[0])
            self.assertEqual(active_record_directory(root), imported)
            self.assertEqual((root / 'progress.json').read_bytes(), original)
            self.assertEqual((imported / 'progress.json').read_bytes(), before)

    def test_preview_change_or_marker_failure_leaves_previous_profile_active(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'backup.hrdsave'
            export_profile(source, root, GameModel(), Profile())
            previous = import_profile(source, root)[0].path.parent
            active = import_profile(source, root)[0].path.parent
            before = set(root.iterdir())
            store, _, _ = load_local_profile(root, previous)
            with patch('huarongdao.profile_transfer.os.replace', side_effect=OSError('disk full')):
                with self.assertRaises(OSError):
                    activate_local_profile(root, store)
            self.assertEqual(set(root.iterdir()), before)
            self.assertEqual(active_record_directory(root), active)
            game = GameModel()
            game.select_puzzle('first_arrival')
            ProgressStore(store.path).save(game, Profile())
            with self.assertRaises(ValueError):
                activate_local_profile(root, store)
            store.path.unlink()
            with self.assertRaises(ValueError):
                activate_local_profile(root, store)
            self.assertEqual(active_record_directory(root), active)
            self.assertFalse(store.path.exists())
            self.assertEqual(local_profiles(root, active), [])

    def test_unconfirmed_import_and_external_directories_are_not_selectable(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'backup.hrdsave'
            export_profile(source, root, GameModel(), Profile())

            def cancel(_):
                self.assertEqual(local_profiles(root, root), [])
                return False

            self.assertIsNone(import_profile(source, root, confirm=cancel))
            self.assertEqual(list(root.iterdir()), [source])
            folder = root / 'elsewhere' / ('profile-' + 'a' * 32)
            ProgressStore(folder / 'progress.json').save(GameModel(), Profile())
            with self.assertRaises(ValueError):
                load_local_profile(root, folder)
            with self.assertRaises(ValueError):
                load_local_profile(root, folder.parent)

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
            copy, _, copied_game = save_profile_copy(new_computer, store.path.parent, restored_game,
                                                      restored_profile, '打卡副本')
            self.assertEqual(copied_game.positions, game.positions)
            for record in old_computer.glob('*.json'):
                self.assertEqual((copy.path.parent / record.name).read_bytes(), record.read_bytes())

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

    def test_changed_checkin_in_staging_cannot_replace_backup_or_activate_copy(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / 'backup.hrdsave'
            game, profile = GameModel(), Profile()
            PracticeCheckins(root).mark(date(2026, 12, 25))
            export_profile(archive, root, game, profile)
            before = archive.read_bytes()
            names = set(root.iterdir())

            def wrong_day(path, data, *, durable):
                record = json.loads(data)
                record['days'] = [24]
                path.write_bytes(json.dumps(record).encode())

            with patch('huarongdao.profile_transfer._write_staged_record', side_effect=wrong_day):
                with self.assertRaises(OSError):
                    export_profile(archive, root, game, profile)
                with self.assertRaises(ValueError):
                    save_profile_copy(root, root, game, profile, '另一份')
            self.assertEqual(archive.read_bytes(), before)
            self.assertEqual(PracticeCheckins(root).load_month(2026, 12), {25})
            self.assertEqual(set(root.iterdir()), names)
            self.assertEqual(active_record_directory(root), root)

    def test_export_checks_finished_archive_before_replacing_good_backup(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / 'backup.hrdsave'
            game = GameModel()
            profile = Profile()
            PracticeCheckins(root).mark(date(2026, 12, 25))
            export_profile(archive, root, game, profile)
            before = archive.read_bytes()
            names = set(root.iterdir())
            game.move(8, 1, 0)
            write = ZipFile.write

            def incorrect_entry(package, path, arcname):
                if not path.name.startswith('practice-checkins-'):
                    return write(package, path, arcname)
                if mode == 'omit':
                    return
                if mode == 'different':
                    # This is a readable file with a valid CRC, but the wrong day.
                    data = json.loads(path.read_bytes())
                    data['days'] = [24]
                    package.writestr(arcname, json.dumps(data))
                else:
                    package.writestr('unexpected.json', b'{}')
                    write(package, path, arcname)

            for mode in ('omit', 'different', 'extra'):
                with self.subTest(mode=mode), patch.object(ZipFile, 'write', incorrect_entry):
                    with self.assertRaises(ValueError):
                        export_profile(archive, root, game, profile)
                    self.assertEqual(archive.read_bytes(), before)
                    self.assertEqual(set(root.iterdir()), names)
            export_profile(archive, root, game, profile)
            store, _, restored = import_profile(archive, root)
            self.assertEqual(restored.steps, 1)
            self.assertEqual(PracticeCheckins(store.path.parent).load_month(2026, 12), {25})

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
