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
    ImportPreview, activate_local_profile, active_record_directory, copy_local_profile, export_local_profile,
    export_profile, import_profile,
    has_local_profiles, load_local_profile, local_profile_metadata, local_profiles, preview_local_profile,
    profile_archived, profile_label,
    rename_local_profile, rename_profile, save_profile_copy, set_local_profile_archived,
)
from huarongdao.progress import Profile, ProgressStore
from huarongdao.records import RecordStore


class ProfileTransferTests(unittest.TestCase):
    def test_archive_selected_record_only_changes_local_visibility_and_is_reversible(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / ('profile-' + 'c' * 32)
            source_game = GameModel()
            source_game.move(8, 1, 0)
            ProgressStore(source / 'progress.json').save(source_game, Profile())
            PracticeCheckins(source).mark(date(2026, 12, 18))
            ProgressStore(root / 'progress.json').save(GameModel(), Profile())
            before = {p: p.read_bytes() for p in root.rglob('*.json')}
            initial = preview_local_profile(root, source)
            self.assertFalse(initial.archived)
            set_local_profile_archived(root, initial, True)
            self.assertTrue(profile_archived(source))
            self.assertEqual(active_record_directory(root), root)
            self.assertTrue(has_local_profiles(root, root))
            self.assertEqual([folder for folder, _ in local_profiles(root, root)], [source])
            for path, content in before.items():
                self.assertEqual(path.read_bytes(), content)
            with self.assertRaises(ValueError):
                initial.activate(root)
            archived = preview_local_profile(root, source)
            self.assertTrue(archived.archived)
            with self.assertRaises(ValueError):
                archived.activate(root)
            with self.assertRaises(ValueError):
                activate_local_profile(root, archived.store)
            # Archive visibility is intentionally not inherited by a copy or a portable backup.
            copy = copy_local_profile(root, archived, 'Recovered copy')
            self.assertFalse(profile_archived(copy))
            self.assertEqual(load_local_profile(root, copy)[2].positions, source_game.positions)
            archive = root / 'archived.hrdsave'
            export_local_profile(archive, root, archived)
            with ZipFile(archive) as package:
                self.assertNotIn('profile-archived', package.namelist())
            rename_local_profile(root, archived, 'Stored')
            selected = preview_local_profile(root, source)
            set_local_profile_archived(root, selected, False)
            self.assertFalse(profile_archived(source))
            self.assertEqual(active_record_directory(root), root)
            self.assertEqual(PracticeCheckins(source).load_month(2026, 12), {18})
            with self.assertRaises(ValueError):
                selected.activate(root)  # The preview is stale after restoring visibility.
            restored = preview_local_profile(root, source)
            restored.activate(root)
            self.assertEqual(active_record_directory(root), source)
            self.assertEqual(restored.game.positions, source_game.positions)
            with self.assertRaises(ValueError):
                set_local_profile_archived(root, restored, True)

    def test_archive_rejects_changed_or_active_record_and_failed_marker_write(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / ('profile-' + 'd' * 32)
            ProgressStore(source / 'progress.json').save(GameModel(), Profile())
            ProgressStore(root / 'progress.json').save(GameModel(), Profile())
            current = preview_local_profile(root, root)
            with self.assertRaises(ValueError):
                set_local_profile_archived(root, current, True)
            initial = preview_local_profile(root, source)
            before = set(source.iterdir())
            with patch('huarongdao.profile_transfer.os.replace', side_effect=OSError('disk full')):
                with self.assertRaises(OSError):
                    set_local_profile_archived(root, initial, True)
            self.assertEqual(set(source.iterdir()), before)
            self.assertFalse(profile_archived(source))
            initial.activate(root)
            with self.assertRaises(ValueError):
                set_local_profile_archived(root, initial, True)
            self.assertFalse(profile_archived(source))
            current.activate(root)
            marker = source / 'profile-archived'
            marker.mkdir()
            with self.assertRaises(ValueError):
                profile_archived(source)
            with self.assertRaises(ValueError):
                set_local_profile_archived(root, initial, True)
            marker.rmdir()
            # An external change to the marker must not be silently overwritten.
            marker.write_bytes(b'1\n')
            with self.assertRaises(ValueError):
                set_local_profile_archived(root, initial, True)
            self.assertEqual(marker.read_bytes(), b'1\n')
            self.assertEqual(active_record_directory(root), root)

    def test_cached_list_metadata_rejects_records_outside_local_root_and_invalid_markers(self):
        with TemporaryDirectory() as directory:
            parent = Path(directory)
            root = parent / 'local'
            local = root / ('profile-' + 'a' * 32)
            external = parent / ('profile-' + 'a' * 32)
            for folder in (local, external):
                ProgressStore(folder / 'progress.json').save(GameModel(), Profile())
                (folder / 'profile-name.txt').write_text('Record', encoding='utf-8')
            self.assertEqual(local_profile_metadata(root, local), ('Record', False))
            with self.assertRaises(ValueError):
                local_profile_metadata(root, external)
            (local / 'profile-archived').mkdir()
            with self.assertRaises(ValueError):
                local_profile_metadata(root, local)

    def test_rename_and_copy_selected_original_record_keep_active_record_and_data(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source_game, source_profile = GameModel(), Profile()
            source_game.move(8, 1, 0)
            source_profile.add('classic', 'moves')
            ProgressStore(root / 'progress.json').save(source_game, source_profile)
            rename_profile(root, root, 'Old name')
            PracticeCheckins(root).mark(date(2026, 12, 18))
            AchievementStore(root).path.write_text('{"schema":1,"unlocked":["first_win"]}', encoding='utf-8')
            spec = ChallengeSpec('classic', 'steps', 'beginner')
            challenge = ChallengeRecords(root, spec)
            challenge.path.write_text(json.dumps({
                **challenge._identity(), 'steps': spec.layout.minimum_steps, 'milliseconds': 1000,
            }), encoding='utf-8')
            active = root / ('profile-' + 'e' * 32)
            ProgressStore(active / 'progress.json').save(GameModel(), Profile())
            preview_local_profile(root, active).activate(root)
            marker = (root / 'active-profile').read_bytes()
            before = {p: p.read_bytes() for p in root.rglob('*.json')}

            previous = preview_local_profile(root, root)
            rename_local_profile(root, previous, '  舊棋局  ')
            self.assertEqual(profile_label(root), '舊棋局')
            self.assertEqual(profile_label(active), '')
            with self.assertRaises(ValueError):
                rename_local_profile(root, previous, 'Stale name')
            selected = preview_local_profile(root, root)
            copied = copy_local_profile(root, selected, '副本')
            self.assertNotEqual(copied, active)
            self.assertEqual(profile_label(copied), '副本')
            self.assertEqual((root / 'active-profile').read_bytes(), marker)
            self.assertEqual(active_record_directory(root), active)
            for path, content in before.items():
                self.assertEqual(path.read_bytes(), content)
            store, profile, game = load_local_profile(root, copied)
            self.assertEqual(game.positions, source_game.positions)
            self.assertEqual(game.history, source_game.history)
            self.assertEqual(profile.stats, source_profile.stats)
            self.assertEqual(PracticeCheckins(copied).load_month(2026, 12), {18})
            self.assertEqual(AchievementStore(copied).load(), {'first_win'})
            self.assertEqual(ChallengeRecords(copied, spec).load(), challenge.load())
            game.toggle_pause()
            self.assertTrue(game.undo())
            store.save(game, profile)
            PracticeCheckins(copied).mark(date(2026, 12, 19))
            self.assertEqual(load_local_profile(root, root)[2].steps, 1)
            self.assertEqual(PracticeCheckins(root).load_month(2026, 12), {18})
            rename_local_profile(root, selected, '')
            self.assertEqual(profile_label(root), '')
            self.assertEqual(active_record_directory(root), active)

    def test_selected_mutations_reject_stale_and_invalid_sources_and_clean_up(self):
        from huarongdao import profile_transfer
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / ('profile-' + 'd' * 32)
            path = source / 'progress.json'
            ProgressStore(path).save(GameModel(), Profile())
            initial = preview_local_profile(root, source)
            rename_local_profile(root, initial, 'Old')
            selected = preview_local_profile(root, source)
            before = set(root.iterdir())
            for operation in (rename_local_profile, copy_local_profile):
                with self.assertRaises(ValueError):
                    operation(root, selected, 'X' * 25)
                with self.assertRaises(ValueError):
                    operation(root, initial, 'Stale')
            with patch('huarongdao.profile_transfer.os.replace', side_effect=OSError('disk full')):
                with self.assertRaises(OSError):
                    rename_local_profile(root, selected, 'New')
                with self.assertRaises(ValueError):
                    copy_local_profile(root, selected, 'New')
            self.assertEqual(profile_label(source), 'Old')
            self.assertEqual(set(root.iterdir()), before)
            stage = profile_transfer._stage_snapshot

            def change_during_copy(*args, **kwargs):
                staged = stage(*args, **kwargs)
                PracticeCheckins(source).mark(date(2026, 12, 18))
                return staged

            with patch.object(profile_transfer, '_stage_snapshot', side_effect=change_during_copy):
                with self.assertRaises(ValueError):
                    copy_local_profile(root, selected, 'New')
            self.assertEqual(set(root.iterdir()), before)
            # A renamed or replaced board during preparation must not be published either.
            original_sync = Profile.sync_legacy_scores

            def change_side_before_publish(profile, folder):
                original_sync(profile, folder)
                PracticeCheckins(source).mark(date(2026, 12, 19))

            with patch.object(Profile, 'sync_legacy_scores', change_side_before_publish):
                with self.assertRaises(ValueError):
                    copy_local_profile(root, selected, 'New')
            self.assertEqual(set(root.iterdir()), before)

            def change_before_publish(profile, folder):
                original_sync(profile, folder)
                (source / 'profile-name.txt').write_text('External', encoding='utf-8')

            with patch.object(Profile, 'sync_legacy_scores', change_before_publish):
                with self.assertRaises(ValueError):
                    copy_local_profile(root, selected, 'New')
            self.assertEqual(profile_label(source), 'External')
            self.assertEqual(set(root.iterdir()), before)
            self.assertEqual(active_record_directory(root), root)

    def test_export_selected_local_records_without_activating_or_writing_original(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / ('profile-' + 'b' * 32)
            other = GameModel()
            other.move(8, 1, 0)
            profile = Profile()
            profile.add('classic', 'moves')
            ProgressStore(target / 'progress.json').save(other, profile)
            PracticeCheckins(target).mark(date(2026, 12, 18))
            AchievementStore(target).path.write_text('{"schema":1,"unlocked":["first_win"]}', encoding='utf-8')
            (target / 'profile-name.txt').write_text('Selected', encoding='utf-8')
            original = root / 'progress.json'
            ProgressStore(original).save(GameModel(), Profile())
            PracticeCheckins(root).mark(date(2026, 12, 19))
            before = {p: p.read_bytes() for p in root.rglob('*') if p.is_file()}
            preview = preview_local_profile(root, target)
            archive = root / 'selected.hrdsave'
            export_local_profile(archive, root, preview)
            self.assertEqual(active_record_directory(root), root)
            for path, content in before.items():
                self.assertEqual(path.read_bytes(), content)
            new_computer = root / 'new'
            new_computer.mkdir()
            store, restored, game = import_profile(archive, new_computer)
            self.assertEqual(game.positions, other.positions)
            self.assertEqual(game.history, other.history)
            self.assertEqual(restored.stats, profile.stats)
            self.assertEqual(PracticeCheckins(store.path.parent).load_month(2026, 12), {18})
            self.assertEqual(AchievementStore(store.path.parent).load(), {'first_win'})
            self.assertEqual(profile_label(store.path.parent), '')

    def test_export_selected_revalidates_preview_and_preserves_existing_backup(self):
        from huarongdao import profile_transfer
        with TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / ('profile-' + 'a' * 32)
            path = target / 'progress.json'
            ProgressStore(path).save(GameModel(), Profile())
            archive = root / 'selected.hrdsave'
            first = preview_local_profile(root, target)
            export_local_profile(archive, root, first)
            original = archive.read_bytes()
            (target / 'profile-name.txt').write_text('New name', encoding='utf-8')
            with self.assertRaises(ValueError):
                export_local_profile(archive, root, first)
            preview = preview_local_profile(root, target)
            verify = profile_transfer._verify_export

            def change_after_packaging(stream, records):
                verify(stream, records)
                changed = GameModel()
                changed.move(8, 1, 0)
                ProgressStore(path).save(changed, Profile())

            with patch.object(profile_transfer, '_verify_export', side_effect=change_after_packaging):
                with self.assertRaises(ValueError):
                    export_local_profile(archive, root, preview)
            self.assertEqual(archive.read_bytes(), original)
            self.assertEqual(active_record_directory(root), root)
            self.assertEqual(load_local_profile(root, target)[2].steps, 1)
            self.assertEqual(set(root.iterdir()), {archive, target})
            preview = preview_local_profile(root, target)
            def changed_side_record(stream, records):
                verify(stream, records)
                PracticeCheckins(target).mark(date(2026, 12, 18))

            with patch.object(profile_transfer, '_verify_export', side_effect=changed_side_record):
                with self.assertRaises(ValueError):
                    export_local_profile(archive, root, preview)
            self.assertEqual(archive.read_bytes(), original)
            self.assertEqual(PracticeCheckins(target).load_month(2026, 12), {18})
            AchievementStore(target).path.write_bytes(b'invalid')
            with self.assertRaises(ValueError):
                export_local_profile(archive, root, preview)
            self.assertEqual(archive.read_bytes(), original)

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

    def test_import_without_activation_preserves_active_marker_and_all_existing_data(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'source'
            source.mkdir()
            game = GameModel()
            game.select_puzzle('first_arrival')
            profile = Profile()
            profile.remember_best('classic', 116, 120)
            PracticeCheckins(source).mark(date(2026, 12, 25))
            archive = root / 'backup.hrdsave'
            export_profile(archive, source, game, profile)
            legacy = source / 'progress.json'
            ProgressStore(legacy).save(game, profile)
            target = root / 'target'
            target.mkdir()
            active, _, _ = import_profile(archive, target)
            before = {p: p.read_bytes() for p in target.rglob('*') if p.is_file()}
            original_backup = archive.read_bytes()
            original_legacy = legacy.read_bytes()
            for backup in (archive, legacy):
                with self.subTest(backup=backup.suffix):
                    self.assertIsNone(import_profile(backup, target, activate=False, confirm=lambda _: False))
                    self.assertFalse(list(target.glob('.import-*')))
                    previews = []
                    store, imported, imported_game = import_profile(
                        backup, target, activate=False, confirm=lambda preview: not previews.append(preview))
                    self.assertEqual(len(previews), 1)
                    self.assertEqual(previews[0].puzzle, game.puzzle_id)
                    self.assertEqual(imported_game.positions, game.positions)
                    self.assertEqual(imported.best_scores, profile.best_scores)
                    self.assertEqual(active_record_directory(target), active.path.parent)
                    self.assertNotEqual(store.path.parent, active.path.parent)
                    self.assertFalse(profile_archived(store.path.parent))
                    self.assertIn(store.path.parent, [p for p, _ in local_profiles(target, active.path.parent)])
                    if backup == archive:
                        self.assertEqual(PracticeCheckins(store.path.parent).load_month(2026, 12), {25})
                    for path, data in before.items():
                        self.assertEqual(path.read_bytes(), data)
            self.assertEqual(archive.read_bytes(), original_backup)
            self.assertEqual(legacy.read_bytes(), original_legacy)
            self.assertFalse(list(target.glob('.import-*')))

    def test_import_rejects_staging_changes_before_and_after_preview(self):
        from huarongdao import profile_transfer
        with TemporaryDirectory() as directory:
            root = Path(directory)
            game = GameModel()
            PracticeCheckins(root).mark(date(2026, 12, 25))
            archive = root / 'backup.hrdsave'
            export_profile(archive, root, game, Profile())
            active, _, _ = import_profile(archive, root)
            original = {p: p.read_bytes() for p in root.rglob('*') if p.is_file()}
            original_write = profile_transfer._write_staged_record

            def change_day(path):
                record = json.loads(path.read_bytes())
                record['days'] = [24]
                path.write_bytes(json.dumps(record).encode())

            def wrong_write(path, data, *, durable):
                original_write(path, data, durable=durable)
                if path.name.startswith('practice-checkins-'):
                    change_day(path)

            def change_during_preview(_):
                change_day(next(root.glob('.import-*/practice-checkins-*.json')))
                return True

            original_sync = Profile.sync_legacy_scores

            def change_after_sync(profile, folder):
                original_sync(profile, folder)
                change_day(next(folder.glob('practice-checkins-*.json')))

            for activate in (False, True):
                with self.subTest(activate=activate):
                    with patch.object(profile_transfer, '_write_staged_record', side_effect=wrong_write):
                        with self.assertRaises(ValueError):
                            import_profile(archive, root, activate=activate,
                                           confirm=lambda _: self.fail('Corrupted import reached preview'))
                    with self.assertRaises(ValueError):
                        import_profile(archive, root, activate=activate, confirm=change_during_preview)
                    with patch.object(Profile, 'sync_legacy_scores', change_after_sync):
                        with self.assertRaises(ValueError):
                            import_profile(archive, root, activate=activate)
                    self.assertEqual(active_record_directory(root), active.path.parent)
                    self.assertFalse(list(root.glob('.import-*')))
                    self.assertEqual({p: p.read_bytes() for p in root.rglob('*') if p.is_file()}, original)

    def test_import_with_identifier_collision_does_not_replace_existing_profile(self):
        from uuid import UUID
        with TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / 'backup.hrdsave'
            export_profile(archive, root, GameModel(), Profile())
            collision = UUID(hex='f' * 32)
            target = root / f'profile-{collision.hex}'
            target.mkdir()
            sentinel = target / 'keep.txt'
            sentinel.write_bytes(b'keep')
            with patch('huarongdao.profile_transfer.uuid4', return_value=collision):
                with self.assertRaises(ValueError):
                    import_profile(archive, root, activate=False)
            self.assertEqual(sentinel.read_bytes(), b'keep')
            self.assertEqual(set(target.iterdir()), {sentinel})
            self.assertFalse(list(root.glob('.import-*')))

    def test_active_marker_must_be_a_regular_file(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'active-profile').mkdir()
            with self.assertRaises(ValueError):
                active_record_directory(root)
            self.assertTrue((root / 'active-profile').is_dir())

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
