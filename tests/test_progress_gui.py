"""Integration tests for persisted games, statistics UI, and translations."""
import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from huarongdao.i18n import LANGUAGES, tr
from huarongdao.progress import Profile


class ProgressTranslationTests(unittest.TestCase):
    def test_statistic_translations(self):
        row = Profile().stats['classic']
        for language, _ in LANGUAGES:
            self.assertIn('0', tr(language, 'stats_counts', **row))
            for key in ('stats_title', 'save_ready', 'save_restored', 'save_error', 'save_invalid', 'save_locked'):
                self.assertTrue(tr(language, key))


@unittest.skipUnless(importlib.util.find_spec('PySide6'), 'Requires PySide6 / Qt')
class ProgressGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_archive_view_and_full_id_search_preserve_current_game_and_exact_selection(self):
        import os
        from PySide6.QtWidgets import QDialog
        from huarongdao.gui import MainWindow
        from huarongdao.model import GameModel
        from huarongdao.profile_transfer import active_record_directory, profile_archived
        from huarongdao.progress import ProgressStore

        with TemporaryDirectory() as directory:
            root = Path(directory)
            first, second = (root / ('profile-' + key * 24 + '12345678') for key in 'ab')
            for rank, folder in enumerate((first, second)):
                path = folder / 'progress.json'
                ProgressStore(path).save(GameModel(), Profile())
                (folder / 'profile-name.txt').write_text('Same name', encoding='utf-8')
                os.utime(path, (1700000000 + rank, 1700000000 + rank))
            window = MainWindow()
            window.enable_progress(root)
            live = window.game
            live.select_puzzle('first_arrival')
            try:
                def inspect(dialog):
                    self.assertEqual(dialog.view_mode.currentData(), 'normal')
                    self.assertEqual(dialog.selector.count(), 2)
                    dialog.search.setText(first.name.removeprefix('profile-').upper())
                    self.assertEqual(dialog.selector.count(), 1)
                    self.assertEqual(dialog.selected.store.path.parent, first)
                    self.assertIn(first.name.removeprefix('profile-').upper(), dialog.record_id.text())
                    dialog.search.setText('same name')
                    self.assertEqual(dialog.selector.count(), 2)
                    self.assertEqual(dialog.selected.store.path.parent, first)
                    with patch.object(window, '_confirm_discard', return_value=False):
                        dialog.archive_button.click()
                    self.assertFalse(profile_archived(first))
                    self.assertEqual(dialog.selected.store.path.parent, first)
                    with patch.object(window, '_confirm_discard', return_value=True):
                        dialog.archive_button.click()
                    self.assertTrue(profile_archived(first))
                    self.assertFalse(profile_archived(second))
                    self.assertEqual(dialog.selector.count(), 1)
                    self.assertEqual(dialog.selector.currentIndex(), -1)
                    self.assertIsNone(dialog.selected)
                    self.assertFalse(dialog.archive_button.isEnabled())
                    self.assertEqual(dialog.record_id.text(), '')
                    dialog.view_mode.setCurrentIndex(dialog.view_mode.findData('archived'))
                    self.assertEqual(dialog.selector.count(), 1)
                    self.assertEqual(dialog.selected.store.path.parent, first)
                    self.assertTrue(dialog.selected.archived)
                    self.assertFalse(dialog.switch.isEnabled())
                    self.assertTrue(dialog.rename_button.isEnabled())
                    self.assertTrue(dialog.copy_button.isEnabled())
                    self.assertTrue(dialog.export_button.isEnabled())
                    self.assertTrue(dialog.archive_button.isEnabled())
                    dialog.view_mode.setCurrentIndex(dialog.view_mode.findData('all'))
                    self.assertEqual(dialog.selector.count(), 2)
                    self.assertEqual(dialog.selected.store.path.parent, first)
                    dialog.archive_button.click()
                    self.assertFalse(profile_archived(first))
                    self.assertEqual(dialog.selected.store.path.parent, first)
                    self.assertTrue(dialog.switch.isEnabled())
                    self.assertEqual(dialog.search.text(), 'same name')
                    self.assertEqual(dialog.result(), QDialog.DialogCode.Rejected)
                    return QDialog.DialogCode.Rejected

                with patch.object(window, '_exec_preferences_dialog', side_effect=inspect), \
                        patch.object(window, '_save_progress') as save:
                    window._switch_profile(QDialog(window))
                    save.assert_not_called()
                self.assertIs(window.game, live)
                self.assertEqual(window.game.puzzle_id, 'first_arrival')
                self.assertEqual(active_record_directory(root), root)
            finally:
                window.close()

    def test_only_archived_record_is_discoverable_but_cannot_be_activated(self):
        from PySide6.QtWidgets import QDialog
        from huarongdao.gui import MainWindow
        from huarongdao.model import GameModel
        from huarongdao.profile_transfer import active_record_directory, profile_archived
        from huarongdao.progress import ProgressStore

        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / ('profile-' + 'e' * 32)
            ProgressStore(source / 'progress.json').save(GameModel(), Profile())
            (source / 'profile-archived').write_bytes(b'1\n')
            window = MainWindow()
            window.enable_progress(root)
            try:
                def inspect(dialog):
                    self.assertEqual(dialog.view_mode.currentData(), 'archived')
                    self.assertTrue(dialog.selected.archived)
                    self.assertFalse(dialog.switch.isEnabled())
                    return QDialog.DialogCode.Accepted

                with patch.object(window, '_exec_preferences_dialog', side_effect=inspect), \
                        patch.object(window, '_save_progress') as save:
                    window._switch_profile(QDialog(window))
                    save.assert_not_called()
                self.assertTrue(profile_archived(source))
                self.assertEqual(active_record_directory(root), root)
            finally:
                window.close()

    def test_manage_selected_record_with_filter_without_switching_or_saving_current_game(self):
        import os
        from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLineEdit
        from huarongdao.gui import MainWindow
        from huarongdao.model import GameModel
        from huarongdao.profile_transfer import active_record_directory, load_local_profile, profile_label
        from huarongdao.progress import ProgressStore

        with TemporaryDirectory() as directory:
            root = Path(directory)
            first, second = (root / ('profile-' + key * 32) for key in 'ab')
            for rank, folder in enumerate((first, second)):
                game = GameModel()
                if folder == second:
                    game.move(8, 1, 0)
                path = folder / 'progress.json'
                ProgressStore(path).save(game, Profile())
                (folder / 'profile-name.txt').write_text('Same', encoding='utf-8')
                os.utime(path, (1700000000 + rank, 1700000000 + rank))
            window = MainWindow()
            window.enable_progress(root)
            live = window.game
            live.select_puzzle('first_arrival')
            original = (second / 'progress.json').read_bytes()
            try:
                def inspect(dialog):
                    nonlocal action
                    # The outer dialog uses the same dispatcher as the name editor.
                    if not hasattr(dialog, 'rename_button'):
                        if action == 'cancel':
                            return QDialog.DialogCode.Rejected
                        field = dialog.findChild(QLineEdit)
                        save = dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save)
                        field.setText('棋' * 25)
                        self.assertFalse(save.isEnabled())
                        field.setText(action)
                        self.assertTrue(save.isEnabled())
                        save.click()
                        return dialog.result()
                    dialog.search.setText('same')
                    self.assertEqual(dialog.selected.store.path.parent, second)
                    action = 'cancel'
                    dialog.rename_button.click()
                    self.assertEqual(profile_label(second), 'Same')
                    dialog.copy_button.click()
                    self.assertEqual(dialog.selector.count(), 2)
                    action = 'Renamed'
                    dialog.rename_button.click()
                    self.assertEqual(profile_label(second), 'Renamed')
                    self.assertEqual(profile_label(first), 'Same')
                    self.assertEqual(dialog.search.text(), 'same')
                    self.assertEqual(dialog.selector.count(), 1)
                    self.assertEqual(dialog.selector.currentIndex(), -1)
                    self.assertIsNone(dialog.selected)
                    self.assertFalse(dialog.rename_button.isEnabled())
                    self.assertFalse(dialog.copy_button.isEnabled())
                    self.assertFalse(dialog.archive_button.isEnabled())
                    dialog.search.clear()
                    self.assertEqual(dialog.selected.store.path.parent, second)
                    action = 'Snapshot'
                    dialog.copy_button.click()
                    self.assertEqual(dialog.selected.store.path.parent, second)
                    self.assertEqual(dialog.selector.count(), 3)
                    dialog.search.setText('snapshot')
                    copy = dialog.selected.store.path.parent
                    self.assertNotIn(copy, (first, second))
                    self.assertEqual(profile_label(copy), 'Snapshot')
                    self.assertEqual(load_local_profile(root, copy)[2].steps, 1)
                    self.assertEqual((second / 'progress.json').read_bytes(), original)
                    self.assertEqual(dialog.result(), QDialog.DialogCode.Rejected)
                    self.assertIs(window.game, live)
                    self.assertEqual(window.game.puzzle_id, 'first_arrival')
                    self.assertEqual(active_record_directory(root), root)
                    return QDialog.DialogCode.Rejected

                action = 'cancel'
                with patch.object(window, '_exec_preferences_dialog', side_effect=inspect), \
                        patch.object(window, '_save_progress') as save, \
                        patch('huarongdao.gui.QMessageBox.information') as notice:
                    window._switch_profile(QDialog(window))
                    save.assert_not_called()
                    notice.assert_called_once()
            finally:
                window.close()

    def test_sort_and_export_selected_record_without_switching_or_saving_live_game(self):
        import os
        from PySide6.QtWidgets import QDialog
        from huarongdao.gui import MainWindow
        from huarongdao.model import GameModel
        from huarongdao.profile_transfer import active_record_directory, import_profile
        from huarongdao.progress import ProgressStore

        with TemporaryDirectory() as directory:
            root = Path(directory)
            first, second, third = (root / ('profile-' + key * 32) for key in 'abc')
            for rank, (folder, name) in enumerate(((first, 'Copy Zebra'), (second, 'Copy Alpha'), (third, 'Other'))):
                game = GameModel()
                if folder == second:
                    game.move(8, 1, 0)
                path = folder / 'progress.json'
                ProgressStore(path).save(game, Profile())
                (folder / 'profile-name.txt').write_text(name, encoding='utf-8')
                os.utime(path, (1700000000 + rank, 1700000000 + rank))
            window = MainWindow()
            window.enable_progress(root)
            live = window.game
            live.select_puzzle('first_arrival')
            archive = root / 'selected.hrdsave'
            try:
                def inspect(dialog):
                    def select_order(order, expected_row):
                        dialog.sort_order.setCurrentIndex(dialog.sort_order.findData(order))
                        self.assertEqual(dialog.selector.currentIndex(), expected_row)
                        self.assertEqual(dialog.selected.store.path.parent, second)
                        self.assertEqual(dialog.search.text(), 'copy')
                    dialog.search.setText('copy')
                    self.assertEqual(dialog.selector.count(), 2)
                    self.assertEqual(dialog.selected.store.path.parent, second)
                    select_order('oldest', 1)
                    select_order('name', 0)
                    select_order('newest', 0)
                    dialog.search.setText('no match')
                    self.assertFalse(dialog.export_button.isEnabled())
                    dialog.search.setText('copy')
                    self.assertTrue(dialog.export_button.isEnabled())
                    with patch('huarongdao.gui.QFileDialog') as picker, \
                            patch('huarongdao.gui.QMessageBox.information') as info:
                        instance = picker.return_value
                        instance.selectedFiles.return_value = [str(archive)]
                        instance.exec.return_value = QDialog.DialogCode.Rejected
                        dialog.export_button.click()
                        self.assertFalse(archive.exists())
                        info.assert_not_called()
                        instance.exec.return_value = QDialog.DialogCode.Accepted
                        dialog.export_button.click()
                        self.assertIn(second.name[-8:].upper(), instance.selectFile.call_args.args[0])
                        info.assert_called_once()
                    self.assertEqual(dialog.result(), QDialog.DialogCode.Rejected)
                    self.assertIs(window.game, live)
                    self.assertEqual(window.game.puzzle_id, 'first_arrival')
                    self.assertEqual(active_record_directory(root), root)
                    return QDialog.DialogCode.Rejected

                with patch.object(window, '_exec_preferences_dialog', side_effect=inspect), \
                        patch.object(window, '_save_progress') as save:
                    window._switch_profile(QDialog(window))
                    save.assert_not_called()
                new_computer = root / 'new'
                new_computer.mkdir()
                self.assertEqual(import_profile(archive, new_computer)[2].steps, 1)
            finally:
                window.close()

    def test_name_edit_updates_header_and_can_reset_in_all_languages(self):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QLineEdit
        from huarongdao.gui import MainWindow
        from huarongdao.profile_transfer import profile_label

        with TemporaryDirectory() as directory:
            root = Path(directory)
            window = MainWindow()
            window.enable_progress(root)
            parent = QDialog(window)
            header = QLabel(parent)
            try:
                def edit(dialog):
                    field = dialog.findChild(QLineEdit)
                    save = dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save)
                    field.setText('棋' * 25)
                    self.assertFalse(save.isEnabled())
                    field.setText(name)
                    self.assertTrue(save.isEnabled())
                    save.click()
                    return dialog.result()

                for language, _ in LANGUAGES:
                    window.set_language(language, persist=False)
                    for name in ('<b>私人棋局</b>', ''):
                        with patch.object(window, '_exec_preferences_dialog', side_effect=edit):
                            window._rename_profile(parent, header)
                        self.assertEqual(profile_label(root), name)
                        self.assertEqual(header.textFormat(), Qt.TextFormat.PlainText)
                        self.assertEqual(header.accessibleName(), name or tr(language, 'profile_original'))
            finally:
                window.close()

    def test_conflict_aborts_switch_and_keeps_live_board_exportable(self):
        from PySide6.QtWidgets import QDialog
        from huarongdao.gui import MainWindow
        from huarongdao.model import GameModel
        from huarongdao.profile_transfer import active_record_directory, export_profile, import_profile, local_profiles
        from huarongdao.progress import ProgressStore

        with TemporaryDirectory() as directory:
            root = Path(directory)
            current = root / 'progress.json'
            ProgressStore(current).save(GameModel(), Profile())
            alternate = root / ('profile-' + 'a' * 32)
            ProgressStore(alternate / 'progress.json').save(GameModel(), Profile())
            window = MainWindow()
            window.enable_progress(root)
            try:
                window._make_move(8, 1, 0, 1)
                replacement = GameModel()
                replacement.select_puzzle('first_arrival')
                ProgressStore(current).save(replacement, Profile())
                before = current.read_bytes()
                with patch.object(window, '_exec_preferences_dialog', return_value=QDialog.DialogCode.Accepted), \
                        patch('huarongdao.gui.QMessageBox.warning') as warning:
                    window._switch_profile(QDialog(window), local_profiles(root, root))
                    warning.assert_called_once()
                self.assertEqual(window._progress_state, 'save_conflict')
                self.assertEqual(active_record_directory(root), root)
                self.assertEqual(window.game.steps, 1)
                archive = root / 'preserved.hrdsave'
                export_profile(archive, root, window.game, window.profile)
                other = root / 'restored'
                other.mkdir()
                self.assertEqual(import_profile(archive, other)[2].positions, window.game.positions)
                self.assertEqual(current.read_bytes(), before)
            finally:
                with patch.object(window, '_ask_save_failure', return_value='discard'):
                    window.close()

    def test_conflict_stops_move_writes_and_requires_explicit_retry(self):
        from PySide6.QtWidgets import QPushButton, QLabel
        from huarongdao.gui import MainWindow
        from huarongdao.model import GameModel
        from huarongdao.progress import ProgressStore

        with TemporaryDirectory() as directory:
            root = Path(directory)
            window = MainWindow()
            window.enable_progress(root)
            try:
                window._make_move(8, 1, 0, 1)
                path = root / 'progress.json'
                original = path.read_bytes()
                path.write_bytes(b'outside change')
                self.assertFalse(window._save_progress())
                with patch.object(window.progress_store, 'save') as write:
                    window._checkpoint_running_game()
                    window._make_move(8, -1, 0, 1)
                    window._make_move(8, 1, 0, 1)
                    write.assert_not_called()
                self.assertEqual(window.game.steps, 3)
                self.assertEqual(path.read_bytes(), b'outside change')
                with patch.object(window, '_ask_save_failure', side_effect=['retry', 'cancel']):
                    self.assertFalse(window._save_before_leaving(for_challenge=False))
                self.assertEqual(path.read_bytes(), b'outside change')
                def retry(dialog):
                    button = next(b for b in dialog.findChildren(QPushButton)
                                  if b.text() == tr(window.language, 'save_retry'))
                    button.click()
                    self.assertEqual(path.read_bytes(), b'outside change')
                    self.assertIn(tr(window.language, 'profile_retry_conflict'),
                                  [label.text() for label in dialog.findChildren(QLabel)])
                    path.write_bytes(original)
                    button.click()
                    self.assertTrue(button.isHidden())
                    return dialog.result()

                with patch.object(window, '_exec_preferences_dialog', side_effect=retry):
                    window._open_statistics()
                loaded = GameModel()
                ProgressStore(path).load(loaded)
                self.assertEqual(loaded.steps, 3)
                self.assertFalse(window._save_failed)
            finally:
                with patch.object(window, '_ask_save_failure', return_value='discard'):
                    window.close()

    def test_win_during_save_conflict_updates_achievements_on_retry_before_export(self):
        from huarongdao.achievements import AchievementStore
        from huarongdao.core import shortest_path, index_for_solver_move
        from huarongdao.gui import MainWindow
        from huarongdao.model import GameModel
        from huarongdao.profile_transfer import export_profile, import_profile
        from huarongdao.progress import ProgressStore

        with TemporaryDirectory() as directory:
            root = Path(directory)
            window = MainWindow()
            window.enable_progress(root)
            path = root / 'progress.json'
            try:
                self.assertTrue(window.select_puzzle('first_arrival'))
                moves = shortest_path(window.game.positions)
                for i, move in enumerate(moves):
                    if i == len(moves) - 1:
                        previous = path.read_bytes()
                        path.write_bytes(b'changed outside game')
                    piece = index_for_solver_move(window.game.positions, move)
                    window._make_move(piece, move.target % 4 - move.source % 4,
                                      move.target // 4 - move.source // 4, 1)
                self.assertTrue(window.game.finished)
                self.assertEqual(window._progress_state, 'save_conflict')
                self.assertFalse(window._save_progress(retry_conflict=True))
                self.assertFalse(AchievementStore(root).path.exists())
                self.assertEqual(path.read_bytes(), b'changed outside game')
                path.write_bytes(previous)
                with patch.object(window, '_refresh_achievements', wraps=window._refresh_achievements) as refresh:
                    self.assertTrue(window._save_progress(retry_conflict=True))
                    self.assertTrue(window._save_progress())
                    refresh.assert_called_once()
                expected = {'first_win', 'no_assist', 'optimal'}
                self.assertEqual(AchievementStore(root).load(), expected)
                saved = ProgressStore(path).load(GameModel())
                self.assertEqual(saved.stats['first_arrival']['wins'], 1)
                self.assertIn('first_arrival', saved.best_replays)

                archive = root / 'winner.hrdsave'
                export_profile(archive, root, window.game, window.profile)
                destination = root / 'other'
                destination.mkdir()

                def confirm(preview):
                    self.assertEqual(preview.achievements, len(expected))
                    return True

                store, profile, game = import_profile(archive, destination, confirm=confirm)
                self.assertEqual(AchievementStore(store.path.parent).load(), expected)
                self.assertTrue(game.finished)
                self.assertEqual(profile.stats['first_arrival']['wins'], 1)
                self.assertEqual(profile.best_replays, saved.best_replays)
            finally:
                with patch.object(window, '_ask_save_failure', return_value='discard'):
                    window.close()

    def test_copy_on_conflict_close_cancel_failure_then_reopen(self):
        from PySide6.QtWidgets import QDialogButtonBox, QLineEdit, QLabel
        from huarongdao.gui import MainWindow
        from huarongdao.model import GameModel
        from huarongdao.progress import ProgressStore
        from huarongdao.profile_transfer import active_record_directory, profile_label

        with TemporaryDirectory() as directory:
            root = Path(directory)
            window = MainWindow()
            window.enable_progress(root)
            try:
                window._make_move(8, 1, 0, 1)
                new_game = GameModel()
                new_game.select_puzzle('first_arrival')
                path = root / 'progress.json'
                ProgressStore(path).save(new_game, Profile())
                before = path.read_bytes()
                board = window.game

                def save_copy(dialog):
                    field = dialog.findChild(QLineEdit)
                    button = dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save)
                    field.setText('A' * 25)
                    self.assertFalse(button.isEnabled())
                    field.setText('保留棋局')
                    button.click()
                    if not dialog.result():
                        self.assertIn(tr(window.language, 'profile_copy_error'),
                                      [label.text() for label in dialog.findChildren(QLabel)])
                        dialog.reject()
                    return dialog.result()

                with patch.object(window, '_ask_save_failure', return_value='copy'):
                    with patch.object(window, '_exec_preferences_dialog', return_value=0):
                        self.assertFalse(window.close())
                    with patch.object(window, '_exec_preferences_dialog', side_effect=save_copy):
                        with patch('huarongdao.gui.save_profile_copy', side_effect=OSError('disk full')):
                            self.assertFalse(window.close())
                        self.assertIs(window.game, board)
                        self.assertTrue(window._progress_timer.isActive())
                        self.assertTrue(window._progress_lock.isLocked())
                        self.assertEqual(active_record_directory(root), root)
                        self.assertEqual(window._progress_state, 'save_conflict')
                        self.assertTrue(window.close())
                self.assertEqual(path.read_bytes(), before)
                self.assertEqual(profile_label(active_record_directory(root)), '保留棋局')
            finally:
                with patch.object(window, '_ask_save_failure', return_value='discard'):
                    window.close()
            reopened = MainWindow()
            try:
                reopened.enable_progress(root)
                self.assertEqual(reopened.game.positions, board.positions)
                self.assertTrue(reopened.game.paused)
                self.assertEqual(reopened.profile.stats['classic']['moves'], 1)
                self.assertTrue(reopened._save_progress())
                self.assertEqual(path.read_bytes(), before)
            finally:
                reopened.close()

    def test_copy_from_statistics_on_first_launch_keeps_original_selectable(self):
        from PySide6.QtWidgets import QDialogButtonBox, QPushButton, QLineEdit
        from huarongdao.gui import MainWindow
        from huarongdao.profile_transfer import local_profiles, profile_label

        with TemporaryDirectory() as directory:
            root = Path(directory)
            window = MainWindow()
            window.enable_progress(root)
            try:
                def choose(dialog):
                    if dialog.windowTitle() == tr(window.language, 'stats_title'):
                        next(b for b in dialog.findChildren(QPushButton)
                             if b.text() == tr(window.language, 'profile_copy')).click()
                    else:
                        dialog.findChild(QLineEdit).clear()
                        dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()
                    return dialog.result()

                with patch.object(window, '_exec_preferences_dialog', side_effect=choose):
                    window._open_statistics()
                self.assertNotEqual(window.record_directory, root)
                self.assertTrue(profile_label(window.record_directory))
                self.assertEqual([d for d, _ in local_profiles(root, window.record_directory)], [root])
            finally:
                window.close()

    def test_switch_local_records_and_resume_after_restart(self):
        from datetime import date
        from PySide6.QtWidgets import QComboBox, QDialog, QLabel, QPushButton
        from huarongdao.gui import MainWindow
        from huarongdao.model import GameModel
        from huarongdao.practice_checkins import PracticeCheckins
        from huarongdao.profile_transfer import active_record_directory, import_profile, profile_label, rename_profile
        from huarongdao.progress import ProgressStore

        with TemporaryDirectory() as directory:
            root = Path(directory)
            original = GameModel(clock=lambda: 10.0)
            original.move(8, 1, 0)
            profile = Profile()
            profile.add('classic', 'moves')
            ProgressStore(root / 'progress.json').save(original, profile)
            rename_profile(root, root, '家用電腦')
            PracticeCheckins(root).mark(date(2026, 12, 18))
            game = GameModel()
            game.select_puzzle('first_arrival')
            legacy = root / 'incoming.json'
            ProgressStore(legacy).save(game, Profile())
            imported = import_profile(legacy, root)[0].path.parent
            rename_profile(root, imported, 'W' * 24)
            window, reader = MainWindow(), MainWindow()
            try:
                window.enable_progress(root)
                reader.enable_progress(root)
                self.assertEqual(reader._progress_state, 'save_locked')
                with patch.object(reader, '_exec_preferences_dialog') as show:
                    reader._open_statistics()
                readonly = show.call_args.args[0]
                actions = [button.text() for button in readonly.findChildren(QPushButton)]
                self.assertNotIn(tr(reader.language, 'profile_manage'), actions)
                self.assertNotIn(tr(reader.language, 'profile_rename'), actions)
                self.assertNotIn(tr(reader.language, 'profile_copy'), actions)
                with patch.object(reader, '_exec_preferences_dialog') as prompt:
                    self.assertFalse(reader._copy_profile(reader))
                    prompt.assert_not_called()
                window.profile.add('first_arrival', 'hints')
                previews = []

                def choose(dialog):
                    if dialog.windowTitle() == tr(window.language, 'stats_title'):
                        switch = next(button for button in dialog.findChildren(QPushButton)
                                      if button.text() == tr(window.language, 'profile_manage'))
                        switch.click()
                        return dialog.result()
                    selector = dialog.findChild(QComboBox)
                    self.assertGreater(selector.minimumWidth(), selector.fontMetrics().horizontalAdvance(selector.currentText()))
                    self.assertGreater(dialog.minimumWidth(), selector.minimumWidth())
                    previews.append((selector.currentText(),
                                     '\n'.join(label.text() for label in dialog.findChildren(QLabel))))
                    return QDialog.DialogCode.Accepted

                with patch.object(window, '_exec_preferences_dialog', side_effect=choose):
                    window._open_statistics()
                    self.assertIn(tr(window.language, 'profile_original'), previews[0][0])
                    self.assertIn('家用電腦', previews[0][0])
                    self.assertIn(tr(window.language, 'puzzle_classic'), previews[0][1])
                    self.assertEqual(active_record_directory(root), root)
                    self.assertEqual(window.game.positions, original.positions)
                    self.assertTrue(window.game.paused)
                    self.assertIs(window.board.game, window.game)
                    self.assertTrue(window.puzzle_actions['classic'].isChecked())
                    self.assertEqual(window.profile.stats['classic']['moves'], 1)
                    self.assertEqual(PracticeCheckins(window.record_directory).load_month(2026, 12), {18})
                    self.assertTrue((root / 'progress.lock').is_file())
                    reader._load_readonly_profile()
                    self.assertEqual(reader.record_directory, root)
                    window._open_statistics()
                self.assertIn(imported.name[-8:].upper(), previews[1][0])
                self.assertIn('W' * 24, previews[1][0])
                self.assertEqual(active_record_directory(root), imported)
                self.assertEqual(window.game.puzzle_id, 'first_arrival')
                self.assertEqual(window.profile.stats['first_arrival']['hints'], 1)
                self.assertFalse(PracticeCheckins(window.record_directory).load_month(2026, 12))
                with patch('huarongdao.gui.ProgressStore.load', side_effect=OSError('unavailable')):
                    reader._load_readonly_profile()
                self.assertEqual(reader.record_directory, imported)
                self.assertEqual(reader.profile.stats['classic']['moves'], 0)
            finally:
                reader.close()
                window.close()
            reopened = MainWindow()
            try:
                reopened.enable_progress(root)
                self.assertEqual(reopened.record_directory, imported)
                self.assertEqual(profile_label(reopened.record_directory), 'W' * 24)
                self.assertEqual(reopened.game.puzzle_id, 'first_arrival')
            finally:
                reopened.close()

    def test_switch_back_to_original_when_active_import_is_missing(self):
        from PySide6.QtWidgets import QDialog, QLabel, QPushButton
        from huarongdao.gui import MainWindow
        from huarongdao.model import GameModel
        from huarongdao.profile_transfer import active_record_directory
        from huarongdao.progress import ProgressStore

        with TemporaryDirectory() as directory:
            root = Path(directory)
            original = GameModel()
            original.select_puzzle('first_arrival')
            ProgressStore(root / 'progress.json').save(original, Profile())
            missing = root / ('profile-' + 'a' * 32)
            (root / 'active-profile').write_bytes(f'{missing.name}\n'.encode('ascii'))
            window = MainWindow()
            try:
                window.enable_progress(root)
                self.assertEqual(window._progress_state, 'save_unavailable')
                with patch.object(window, '_exec_preferences_dialog') as show:
                    window._open_statistics()
                    stats = show.call_args.args[0]
                    show.return_value = QDialog.DialogCode.Accepted
                    switch = next(button for button in stats.findChildren(QPushButton)
                                  if button.text() == tr(window.language, 'profile_manage'))
                    switch.click()
                    preview = show.call_args.args[0]
                    self.assertIn(tr(window.language, 'profile_switch_readonly'),
                                  [label.text() for label in preview.findChildren(QLabel)])
                self.assertTrue(window._records_writable)
                self.assertEqual(window.game.puzzle_id, 'first_arrival')
                self.assertEqual(active_record_directory(root), root)
                self.assertFalse(missing.exists())
            finally:
                window.close()

    def test_search_switches_to_exact_duplicate_name_by_id_without_mutating_the_live_game(self):
        from datetime import datetime
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QDialog, QLabel
        from huarongdao.gui import MainWindow
        from huarongdao.model import GameModel
        from huarongdao.profile_transfer import active_record_directory
        from huarongdao.progress import ProgressStore

        with TemporaryDirectory() as directory:
            root = Path(directory)
            choices = []
            for key in 'abc':
                folder = root / ('profile-' + key * 32)
                game = GameModel()
                if key == 'b':
                    game.move(8, 1, 0)
                ProgressStore(folder / 'progress.json').save(game, Profile())
                (folder / 'profile-name.txt').write_text('練習 [A]' if key != 'c' else '測試', encoding='utf-8')
                choices.append((folder, datetime(2001, 1, 1)))
            window = MainWindow()
            window.enable_progress(root)
            live = window.game
            target = choices[1][0]
            try:
                def select(dialog):
                    self.assertEqual(dialog.selector.count(), 3)
                    self.assertNotIn('2001-01-01', dialog.saved.text())
                    opening = dialog.thumbnail.pixmap().toImage()
                    self.assertFalse(opening.isNull())
                    dialog.search.setText('  練習 [a] ')
                    self.assertEqual(dialog.selector.count(), 2)
                    QTest.keyClick(dialog.search, Qt.Key.Key_Down)
                    self.assertEqual(dialog.selected.store.path.parent, target)
                    board = dialog.thumbnail.pixmap().toImage()
                    self.assertNotEqual(board, opening)
                    # Compare at the same display scale. QLabel adapts a 2x pixmap to the screen.
                    expected = QLabel(dialog)
                    expected.setPixmap(window.board.position_thumbnail(dialog.selected.game.positions))
                    self.assertEqual(board, expected.pixmap().toImage())
                    dialog.search.setText('bBbBb')
                    self.assertEqual(dialog.selector.count(), 1)
                    self.assertEqual(dialog.selected.store.path.parent, target)
                    dialog.search.clear()
                    self.assertEqual(dialog.selector.currentIndex(), 1)
                    self.assertEqual(dialog.thumbnail.pixmap().toImage(), board)
                    dialog.search.setText('BBBB')
                    QTest.keyClick(dialog.search, Qt.Key.Key_Return)
                    self.assertEqual(dialog.result(), QDialog.DialogCode.Rejected)
                    self.assertEqual(active_record_directory(root), root)
                    self.assertIs(window.game, live)
                    self.assertEqual(live.steps, 0)
                    return QDialog.DialogCode.Accepted

                with patch.object(window, '_exec_preferences_dialog', side_effect=select):
                    window._switch_profile(QDialog(window), choices)
                self.assertEqual(active_record_directory(root), target)
                self.assertEqual(window.game.steps, 1)
                self.assertTrue(window.game.paused)
            finally:
                window.close()

    def test_no_match_invalid_or_removed_record_clears_the_previous_preview_in_all_languages(self):
        from PySide6.QtWidgets import QDialog
        from huarongdao.gui import MainWindow
        from huarongdao.model import GameModel
        from huarongdao.profile_transfer import active_record_directory
        from huarongdao.progress import ProgressStore

        with TemporaryDirectory() as directory:
            root = Path(directory)
            folder = root / ('profile-' + '1' * 32)
            path = folder / 'progress.json'
            window = MainWindow()
            window.enable_progress(root)
            try:
                def inspect(dialog):
                    self.assertTrue(dialog.switch.isEnabled())
                    self.assertTrue(dialog.export_button.isEnabled())
                    self.assertTrue(dialog.rename_button.isEnabled())
                    self.assertTrue(dialog.copy_button.isEnabled())
                    self.assertTrue(dialog.archive_button.isEnabled())
                    dialog.search.setText('ZZZ')
                    self.assertEqual(dialog.message.text(), tr(language, 'profile_no_match'))
                    self.assertFalse(dialog.switch.isEnabled())
                    self.assertFalse(dialog.export_button.isEnabled())
                    self.assertFalse(dialog.rename_button.isEnabled())
                    self.assertFalse(dialog.copy_button.isEnabled())
                    self.assertFalse(dialog.archive_button.isEnabled())
                    self.assertTrue(dialog.thumbnail.pixmap().isNull())
                    self.assertIsNone(dialog.selected)
                    dialog.search.clear()
                    self.assertTrue(dialog.switch.isEnabled())
                    path.write_bytes(b'broken')
                    dialog.reload()
                    self.assertEqual(dialog.message.text(), tr(language, 'profile_switch_invalid'))
                    self.assertEqual(dialog.progress.text(), '')
                    self.assertTrue(dialog.thumbnail.pixmap().isNull())
                    self.assertFalse(dialog.switch.isEnabled())
                    self.assertFalse(dialog.export_button.isEnabled())
                    self.assertFalse(dialog.rename_button.isEnabled())
                    self.assertFalse(dialog.copy_button.isEnabled())
                    self.assertFalse(dialog.archive_button.isEnabled())
                    path.unlink()
                    dialog.reload()
                    self.assertEqual(dialog.message.text(), tr(language, 'profile_empty'))
                    self.assertIsNone(dialog.selected)
                    return QDialog.DialogCode.Accepted  # Still cannot activate an empty result.

                for language, _ in LANGUAGES:
                    window.set_language(language, persist=False)
                    ProgressStore(path).save(GameModel(), Profile())
                    with patch.object(window, '_exec_preferences_dialog', side_effect=inspect), \
                            patch.object(window, '_save_progress') as save:
                        window._switch_profile(QDialog(window))
                        save.assert_not_called()
                    self.assertEqual(active_record_directory(root), root)
            finally:
                window.close()

    def test_refresh_preserves_query_and_selection_after_reorder_and_checks_name_on_accept(self):
        import os
        from PySide6.QtWidgets import QDialog
        from huarongdao.gui import MainWindow
        from huarongdao.model import GameModel
        from huarongdao.profile_transfer import active_record_directory
        from huarongdao.progress import ProgressStore

        with TemporaryDirectory() as directory:
            root = Path(directory)
            first, second = (root / ('profile-' + key * 32) for key in 'ab')
            for i, folder in enumerate((first, second)):
                path = folder / 'progress.json'
                ProgressStore(path).save(GameModel(), Profile())
                (folder / 'profile-name.txt').write_text('Copy', encoding='utf-8')
                os.utime(path, (1700000000 - i, 1700000000 - i))
            window = MainWindow()
            window.enable_progress(root)
            try:
                def refresh(dialog):
                    dialog.search.setText('cop')
                    dialog.selector.setCurrentIndex(1)
                    self.assertEqual(dialog.selected.store.path.parent, second)
                    new_game = GameModel()
                    new_game.select_puzzle('first_arrival')
                    ProgressStore(second / 'progress.json').save(new_game, Profile())
                    os.utime(second / 'progress.json', (1800000000, 1800000000))
                    dialog.reload()
                    self.assertEqual(dialog.search.text(), 'cop')
                    self.assertEqual(dialog.selector.currentIndex(), 0)
                    self.assertEqual(dialog.selected.store.path.parent, second)
                    self.assertEqual(dialog.selected.game.puzzle_id, 'first_arrival')
                    (second / 'profile-name.txt').write_text('Different', encoding='utf-8')
                    return QDialog.DialogCode.Accepted

                with patch.object(window, '_exec_preferences_dialog', side_effect=refresh), \
                        patch('huarongdao.gui.QMessageBox.warning') as warning:
                    window._switch_profile(QDialog(window))
                    warning.assert_called_once()
                self.assertEqual(active_record_directory(root), root)
                self.assertEqual(window.game.puzzle_id, 'classic')
            finally:
                window.close()

    def test_refresh_losing_selected_namesake_waits_for_a_new_selection(self):
        from PySide6.QtWidgets import QDialog
        from huarongdao.gui import MainWindow
        from huarongdao.model import GameModel
        from huarongdao.profile_transfer import active_record_directory
        from huarongdao.progress import ProgressStore

        with TemporaryDirectory() as directory:
            root = Path(directory)
            for key in 'ab':
                folder = root / ('profile-' + key * 32)
                ProgressStore(folder / 'progress.json').save(GameModel(), Profile())
                (folder / 'profile-name.txt').write_text('Same name', encoding='utf-8')
            window = MainWindow()
            window.enable_progress(root)
            try:
                def inspect(dialog):
                    dialog.search.setText('same')
                    dialog.selector.setCurrentIndex(1)
                    path = dialog.selected.store.path
                    moved = path.rename(path.with_suffix('.moved'))
                    for _ in range(2):
                        dialog.reload()
                        self.assertEqual(dialog.selector.count(), 1)
                        self.assertEqual(dialog.selector.currentIndex(), -1)
                        self.assertIsNone(dialog.selected)
                        self.assertTrue(dialog.thumbnail.pixmap().isNull())
                        self.assertFalse(dialog.switch.isEnabled())
                        self.assertEqual(dialog.message.text(), tr(window.language, 'profile_selection_lost'))
                    moved.rename(path)
                    dialog.reload()
                    self.assertEqual(dialog.selected.store.path, path)
                    (path.parent / 'profile-name.txt').write_text('Other', encoding='utf-8')
                    dialog.reload()
                    self.assertFalse(dialog.switch.isEnabled())
                    dialog.selector.setCurrentIndex(0)
                    self.assertTrue(dialog.switch.isEnabled())
                    self.assertNotEqual(dialog.selected.store.path, path)
                    self.assertEqual(dialog.selected.name, 'Same name')
                    return QDialog.DialogCode.Rejected

                with patch.object(window, '_exec_preferences_dialog', side_effect=inspect):
                    window._switch_profile(QDialog(window))
                self.assertEqual(active_record_directory(root), root)
            finally:
                window.close()

    def test_statistics_receives_conflict_and_recovers_while_still_open(self):
        from PySide6.QtWidgets import QLabel, QPushButton
        from huarongdao.gui import MainWindow

        with TemporaryDirectory() as directory:
            root = Path(directory)
            window = MainWindow()
            window.enable_progress(root)
            try:
                window._make_move(8, 1, 0, 1)

                def inspect(dialog):
                    path = root / 'progress.json'
                    saved = path.read_bytes()
                    retry = next(b for b in dialog.findChildren(QPushButton)
                                 if b.text() == tr(window.language, 'save_retry'))
                    self.assertTrue(retry.isHidden())
                    path.write_bytes(b'external')
                    window._checkpoint_running_game()
                    self.assertFalse(retry.isHidden())
                    self.assertIn(tr(window.language, 'save_conflict_detail'),
                                  [label.text() for label in dialog.findChildren(QLabel)])
                    retry.click()
                    self.assertEqual(path.read_bytes(), b'external')
                    self.assertFalse(retry.isHidden())
                    path.write_bytes(saved)
                    retry.click()
                    self.assertTrue(retry.isHidden())
                    self.assertEqual(window._progress_state, 'save_ready')
                    return dialog.result()

                with patch.object(window, '_exec_preferences_dialog', side_effect=inspect):
                    window._open_statistics()
                    window._open_statistics()
            finally:
                with patch.object(window, '_ask_save_failure', return_value='discard'):
                    window.close()

    def test_switch_cancellation_invalid_preview_and_save_failure_keep_current_game(self):
        from datetime import datetime
        from PySide6.QtWidgets import QComboBox, QDialog, QDialogButtonBox
        from huarongdao.gui import MainWindow
        from huarongdao.model import GameModel
        from huarongdao.profile_transfer import active_record_directory
        from huarongdao.progress import ProgressStore

        with TemporaryDirectory() as directory:
            root = Path(directory)
            good, bad = (root / ('profile-' + key * 32) for key in ('a', 'b'))
            ProgressStore(good / 'progress.json').save(GameModel(), Profile())
            bad.mkdir()
            (bad / 'progress.json').write_bytes(b'invalid')
            choices = [(bad, datetime.now()), (good, datetime.now())]
            window = MainWindow()
            parent = QDialog(window)
            try:
                window.enable_progress(root)
                original = window.game

                def cancel(dialog):
                    buttons = dialog.findChild(QDialogButtonBox)
                    switch = buttons.button(QDialogButtonBox.StandardButton.Ok)
                    self.assertFalse(switch.isEnabled())
                    dialog.findChild(QComboBox).setCurrentIndex(1)
                    self.assertTrue(switch.isEnabled())
                    return QDialog.DialogCode.Rejected

                with patch.object(window, '_exec_preferences_dialog', side_effect=cancel), \
                        patch.object(window, '_save_progress') as save:
                    window._switch_profile(parent, choices)
                    save.assert_not_called()
                with patch.object(window, '_exec_preferences_dialog', return_value=QDialog.DialogCode.Accepted), \
                        patch.object(window, '_save_progress', return_value=False), \
                        patch('huarongdao.gui.QMessageBox.warning') as warning:
                    window._switch_profile(parent, choices[1:])
                    warning.assert_called_once()
                self.assertEqual(active_record_directory(root), root)
                self.assertIs(window.game, original)
                self.assertEqual((bad / 'progress.json').read_bytes(), b'invalid')
            finally:
                window.close()

    def test_manage_import_from_empty_library_without_saving_or_switching_live_game(self):
        from PySide6.QtWidgets import QDialog, QPushButton
        from huarongdao.gui import MainWindow
        from huarongdao.model import GameModel
        from huarongdao.profile_transfer import active_record_directory, export_profile, local_profiles

        with TemporaryDirectory() as directory:
            root = Path(directory)
            incoming = GameModel()
            incoming.select_puzzle('first_arrival')
            archive = root / 'backup.hrdsave'
            export_profile(archive, root, incoming, Profile())
            window = MainWindow()
            try:
                window.enable_progress(root)
                window._make_move(8, 1, 0, 1)
                live = window.game
                original = (root / 'progress.json').read_bytes()
                created = []

                def inspect(dialog):
                    if not hasattr(dialog, 'import_button'):
                        manager = next(button for button in dialog.findChildren(QPushButton)
                                       if button.text() == tr(window.language, 'profile_manage'))
                        manager.click()
                        return QDialog.DialogCode.Rejected
                    self.assertEqual(dialog.selector.count(), 0)
                    self.assertTrue(dialog.import_button.isEnabled())
                    self.assertFalse(dialog.switch.isEnabled())
                    dialog.search.setText('old search')
                    dialog.view_mode.setCurrentIndex(dialog.view_mode.findData('archived'))
                    dialog.sort_order.setCurrentIndex(dialog.sort_order.findData('oldest'))
                    with patch('huarongdao.gui.QFileDialog.getOpenFileName', return_value=('', '')):
                        dialog.import_button.click()
                    self.assertEqual(dialog.search.text(), 'old search')
                    self.assertEqual(dialog.view_mode.currentData(), 'archived')
                    with patch('huarongdao.gui.QFileDialog.getOpenFileName', return_value=(str(archive), '')),                             patch.object(window, '_confirm_discard', return_value=False):
                        dialog.import_button.click()
                    self.assertEqual(local_profiles(root, root), [])
                    self.assertEqual(dialog.search.text(), 'old search')
                    with patch('huarongdao.gui.QFileDialog.getOpenFileName', return_value=(str(archive), '')),                             patch.object(window, '_confirm_discard', return_value=True) as confirm,                             patch('huarongdao.gui.QMessageBox.information') as notice:
                        dialog.import_button.click()
                    self.assertIn(tr(window.language, 'profile_import_local_confirm'), confirm.call_args.args[1])
                    notice.assert_called_once()
                    self.assertEqual(dialog.search.text(), '')
                    self.assertEqual(dialog.view_mode.currentData(), 'normal')
                    self.assertEqual(dialog.sort_order.currentData(), 'oldest')
                    self.assertEqual(dialog.selector.count(), 1)
                    self.assertTrue(dialog.switch.isEnabled())
                    self.assertEqual(dialog.selected.game.positions, incoming.positions)
                    created.append(dialog.selected.store.path.parent)
                    self.assertEqual(dialog.result(), QDialog.DialogCode.Rejected)
                    return QDialog.DialogCode.Rejected

                # This path must work even when saving the active record would fail.
                with patch.object(window, '_exec_preferences_dialog', side_effect=inspect),                         patch.object(window, '_save_progress', return_value=False) as save:
                    window._open_statistics()
                save.assert_not_called()
                self.assertEqual(len(created), 1)
                self.assertIs(window.game, live)
                self.assertIs(window.board.game, live)
                self.assertEqual(window.game.steps, 1)
                self.assertEqual(active_record_directory(root), root)
                self.assertEqual((root / 'progress.json').read_bytes(), original)
                self.assertFalse(list(root.glob('.import-*')))
            finally:
                window.close()

    def test_import_switches_live_game_and_keeps_root_lock(self):
        from PySide6.QtWidgets import QDialog
        from huarongdao.gui import MainWindow
        from huarongdao.model import GameModel
        from huarongdao.profile_transfer import export_profile

        with TemporaryDirectory() as directory:
            root = Path(directory)
            incoming = GameModel(clock=lambda: 10.0)
            incoming.move(9, -1, 0)
            archive = root / 'backup.hrdsave'
            export_profile(archive, root, incoming, Profile())
            first, second = MainWindow(), MainWindow()
            dialog = QDialog(first)
            try:
                first.enable_progress(root)
                first._make_move(8, 1, 0, 1)
                with patch('huarongdao.gui.QFileDialog.getOpenFileName', return_value=(str(archive), '')), \
                        patch.object(first, '_confirm_discard', return_value=True) as confirm, \
                        patch('huarongdao.gui.QMessageBox.information') as notice:
                    first._import_profile(dialog)
                preview = confirm.call_args.args[1]
                self.assertIn(archive.name, preview)
                self.assertIn(tr(first.language, 'profile_import_preview_game',
                                 puzzle=tr(first.language, 'puzzle_classic'), steps=1, time='00:00'), preview)
                notice.assert_called_once()
                self.assertEqual(first.game.positions, incoming.positions)
                self.assertTrue(first.game.paused)
                self.assertIs(first.board.game, first.game)
                self.assertEqual(first.record_directory, first.progress_store.path.parent)
                self.assertTrue((root / 'progress.json').is_file())
                self.assertTrue((root / 'progress.lock').is_file())
                second.enable_progress(root)
                self.assertEqual(second._progress_state, 'save_locked')
                self.assertEqual(second.record_directory, first.record_directory)
            finally:
                second.close()
                first.close()
            reopened = MainWindow()
            try:
                reopened.enable_progress(root)
                self.assertEqual(reopened.game.positions, incoming.positions)
                self.assertTrue(reopened.game.paused)
            finally:
                reopened.close()

    def test_cancel_import_preview_preserves_current_records(self):
        from PySide6.QtWidgets import QDialog
        from huarongdao.gui import MainWindow
        from huarongdao.model import GameModel
        from huarongdao.profile_transfer import export_profile

        with TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / 'backup.hrdsave'
            export_profile(archive, root, GameModel(), Profile())
            window = MainWindow()
            dialog = QDialog(window)
            try:
                window.enable_progress(root)
                window._make_move(8, 1, 0, 1)
                original = (root / 'progress.json').read_bytes()
                before = set(root.iterdir())
                with patch('huarongdao.gui.QFileDialog.getOpenFileName', return_value=(str(archive), '')), \
                        patch.object(window, '_confirm_discard', return_value=False) as confirm, \
                        patch.object(window, '_save_progress') as save:
                    window._import_profile(dialog)
                confirm.assert_called_once()
                save.assert_not_called()
                self.assertEqual(set(root.iterdir()), before)
                self.assertEqual((root / 'progress.json').read_bytes(), original)
                self.assertEqual(window.game.steps, 1)
            finally:
                window.close()

    def test_incomplete_imported_profile_preserves_records_and_allows_reimport(self):
        from datetime import date
        from PySide6.QtWidgets import QDialog
        from huarongdao.gui import MainWindow
        from huarongdao.model import GameModel
        from huarongdao.practice_checkins import PracticeCheckins
        from huarongdao.profile_transfer import export_profile, import_profile

        with TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / 'backup.hrdsave'
            game = GameModel(clock=lambda: 10.0)
            game.move(9, -1, 0)
            checkin = date(2026, 12, 18)
            PracticeCheckins(root).mark(checkin)
            export_profile(archive, root, game, Profile())
            store, _, _ = import_profile(archive, root)
            store.path.unlink()
            record = store.path.parent / 'practice-checkins-v1-2026-12.json'
            original = record.read_bytes()
            marker = (root / 'active-profile').read_bytes()

            window = MainWindow()
            dialog = QDialog(window)
            try:
                window.enable_progress(root)
                self.assertEqual(window._progress_state, 'save_unavailable')
                self.assertEqual(window.record_directory, store.path.parent)
                self.assertIsNone(window.progress_store)
                window._make_move(8, 1, 0, 1)
                self.assertFalse(store.path.exists())
                self.assertEqual(record.read_bytes(), original)
                self.assertEqual((root / 'active-profile').read_bytes(), marker)

                with patch('huarongdao.gui.QFileDialog.getOpenFileName', return_value=(str(archive), '')), \
                        patch.object(window, '_confirm_discard', return_value=True), \
                        patch('huarongdao.gui.QMessageBox.information') as notice:
                    window._import_profile(dialog)
                notice.assert_called_once()
                self.assertEqual(window.game.positions, game.positions)
                self.assertTrue(window.game.paused)
                self.assertEqual(PracticeCheckins(window.record_directory).load_month(2026, 12), {18})
                self.assertFalse(store.path.exists())
                self.assertEqual(record.read_bytes(), original)
            finally:
                window.close()

    def test_restart_app_resume_and_switch_puzzle(self):
        from huarongdao.gui import MainWindow
        with TemporaryDirectory() as td:
            first = MainWindow()
            second = None
            try:
                first.enable_progress(Path(td))
                first.select_puzzle('first_arrival')
                first._request_hint()
                hint = first.board.solution_hint
                first._make_move(hint.piece, hint.dx, hint.dy, 1)
                expected = first.game.positions
                first.close()
                second = MainWindow()
                second.enable_progress(Path(td))
                self.assertEqual(second.game.positions, expected)
                self.assertEqual(second.game.steps, 1)
                self.assertEqual(second.game.hint_count, 1)
                self.assertTrue(second.game.paused)
                self.assertEqual(second.profile.stats['first_arrival']['moves'], 1)
                self.assertEqual(second.profile.stats['first_arrival']['hints'], 1)
                self.assertIsNone(second.board.solution_hint)
                second._pause()
                self.assertFalse(second.game.paused)
                second._undo()
                self.assertEqual(second.profile.stats['first_arrival']['undos'], 1)
                self.assertTrue(second.select_puzzle('classic'))
                for language, _ in LANGUAGES:
                    second.set_language(language, persist=False)
                    second.show()
                    second.resize(990, 700)
                    self.app.processEvents()
                    self.assertEqual(second.stats_button.text(), tr(language, 'stats_title'))
                    self.assertEqual(second.side_scroll.horizontalScrollBar().maximum(), 0)
                    self.assertGreaterEqual(second.stats_button.width(), second.stats_button.minimumSizeHint().width())
                    self.assertGreaterEqual(second.save_status.height() + 2,
                                            second.save_status.heightForWidth(second.save_status.width()))
                with patch.object(second, '_exec_preferences_dialog', return_value=0) as open_dialog:
                    second._open_statistics()
                    open_dialog.assert_called_once()
            finally:
                if second is not None:
                    second.close()
                # Do not close a previously closed persistent window a second time.
                if first._progress_timer is None or first._progress_timer.isActive():
                    first.close()

    def test_invalid_save_is_not_overwritten(self):
        from huarongdao.gui import MainWindow
        with TemporaryDirectory() as td:
            path = Path(td) / 'progress.json'
            path.write_bytes(b'corrupt')
            win = MainWindow()
            try:
                win.enable_progress(Path(td))
                self.assertIsNone(win.progress_store)
                self.assertEqual(win._progress_state, 'save_invalid')
                win._make_move(8, 1, 0, 1)
            finally:
                win.close()
            self.assertEqual(path.read_bytes(), b'corrupt')

    def test_second_window_cannot_overwrite_first_window_save(self):
        from huarongdao.gui import MainWindow
        with TemporaryDirectory() as td:
            root = Path(td)
            first, second = MainWindow(), MainWindow()
            try:
                first.enable_progress(root)
                first._make_move(8, 1, 0, 1)
                original = (root / 'progress.json').read_bytes()
                second.enable_progress(root)
                self.assertEqual(second._progress_state, 'save_locked')
                self.assertFalse(second._records_writable)
                second._make_move(9, -1, 0, 1)
                second.close()
                self.assertEqual((root / 'progress.json').read_bytes(), original)
                first.close()
                self.assertFalse((root / 'progress.lock').exists())
            finally:
                first.close()
                second.close()

    def test_save_failure_cancel_then_retry_close(self):
        from huarongdao.gui import MainWindow
        from PySide6.QtGui import QCloseEvent
        with TemporaryDirectory() as td:
            win = MainWindow()
            win.enable_progress(Path(td))
            win._make_move(8, 1, 0, 1)
            try:
                with patch.object(win.progress_store, 'save', side_effect=OSError('denied')), \
                        patch.object(win, '_ask_save_failure', return_value='cancel'):
                    event = QCloseEvent()
                    win.closeEvent(event)
                    self.assertFalse(event.isAccepted())
                    self.assertTrue(win._progress_timer.isActive())
                    self.assertIsNotNone(win._progress_lock)
                self.assertTrue(win._save_failed)
                win._checkpoint_running_game()
                self.assertFalse(win._save_failed)
            finally:
                win.close()

    def test_readonly_statistics_loaded_without_recording_local_moves(self):
        from huarongdao.gui import MainWindow
        with TemporaryDirectory() as td:
            first, second = MainWindow(), MainWindow()
            try:
                first.enable_progress(Path(td))
                first._make_move(8, 1, 0, 1)
                second.enable_progress(Path(td))
                self.assertEqual(second._progress_state, 'save_locked')
                self.assertEqual(second.profile.stats['classic']['moves'], 1)
                self.assertEqual(second.game.steps, 0)
                second._make_move(8, 1, 0, 1)
                self.assertEqual(second.profile.stats['classic']['moves'], 1)
            finally:
                second.close()
                first.close()

    def test_repaired_save_is_not_reset_during_confirmation_and_can_be_reloaded(self):
        from PySide6.QtWidgets import QPushButton, QDialog
        from huarongdao.gui import MainWindow
        from huarongdao.model import GameModel
        from huarongdao.progress import ProgressStore

        with TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / 'progress.json'
            path.write_bytes(b'broken')
            window = MainWindow()
            window.enable_progress(root)
            try:
                window._make_move(8, 1, 0, 1)
                live = window.game
                other = GameModel()
                other.move(9, -1, 0)

                def replace_during_confirmation(*_):
                    ProgressStore(path).save(other, Profile())
                    return True

                with patch.object(window, '_confirm_discard', side_effect=replace_during_confirmation), \
                        patch('huarongdao.gui.QMessageBox.warning') as warning:
                    self.assertFalse(window._recover_progress())
                    warning.assert_called_once()
                self.assertFalse(list(root.glob('progress-recovery-*')))
                before = path.read_bytes()
                self.assertIs(window.game, live)
                self.assertFalse(window._records_writable)
                with patch.object(window, '_confirm_discard', return_value=False):
                    self.assertFalse(window._reload_progress(QDialog(window)))
                self.assertIs(window.game, live)
                self.assertEqual(window.game.steps, 1)
                self.assertEqual(path.read_bytes(), before)

                def click_reload(dialog):
                    button = next(b for b in dialog.findChildren(QPushButton)
                                  if b.text() == tr(window.language, 'save_reload'))
                    button.click()
                    return dialog.result()

                with patch.object(window, '_exec_preferences_dialog', side_effect=click_reload), \
                        patch.object(window, '_confirm_discard', return_value=True) as confirm:
                    window._open_statistics()
                    self.assertIn(tr(window.language, 'puzzle_classic'), confirm.call_args.args[1])
                self.assertEqual(window.game.positions, other.positions)
                self.assertIs(window.board.game, window.game)
                self.assertTrue(window.game.paused)
                self.assertTrue(window._records_writable)
                self.assertEqual(path.read_bytes(), before)
                self.assertEqual(window._progress_state, 'save_restored')
            finally:
                window.close()

    def test_reload_missing_import_requires_same_file_and_preserves_marker_and_history(self):
        from PySide6.QtWidgets import QDialog
        from huarongdao.gui import MainWindow
        from huarongdao.model import GameModel
        from huarongdao.profile_transfer import save_profile_copy
        from huarongdao.progress import ProgressStore

        with TemporaryDirectory() as directory:
            root = Path(directory)
            game = GameModel()
            game.move(8, 1, 0)
            store, _, _ = save_profile_copy(root, root, game, Profile(), '練習')
            before = store.path.read_bytes()
            store.path.unlink()
            marker = (root / 'active-profile').read_bytes()
            window = MainWindow()
            window.enable_progress(root)
            dialog = QDialog(window)
            try:
                live = window.game
                self.assertEqual(window._progress_state, 'save_unavailable')
                with patch('huarongdao.gui.QMessageBox.warning') as warning:
                    self.assertFalse(window._reload_progress(dialog))
                    self.assertFalse(store.path.exists())
                    store.path.write_bytes(before)

                    def replace(*args, **kwargs):
                        ProgressStore(store.path).save(GameModel(), Profile())
                        return True

                    with patch.object(window, '_confirm_discard', side_effect=replace):
                        self.assertFalse(window._reload_progress(dialog))
                    self.assertIs(window.game, live)
                    self.assertEqual(warning.call_count, 2)
                self.assertFalse(window._records_writable)
                store.path.write_bytes(before)
                with patch.object(window, '_confirm_discard', return_value=True):
                    self.assertTrue(window._reload_progress(dialog))
                self.assertEqual(window.record_directory, store.path.parent)
                self.assertEqual(window.game.history, game.history)
                self.assertEqual(window.game.positions, game.positions)
                self.assertTrue(window.game.paused)
                self.assertEqual((root / 'active-profile').read_bytes(), marker)
                self.assertEqual(store.path.read_bytes(), before)
                self.assertFalse((root / 'progress.json').exists())
            finally:
                window.close()

    def test_recovery_write_failure_does_not_reset_the_in_memory_board(self):
        from huarongdao.gui import MainWindow
        with TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / 'progress.json'
            path.write_bytes(b'corrupt')
            window = MainWindow()
            window.enable_progress(root)
            try:
                window._make_move(8, 1, 0, 1)
                with patch.object(window, '_confirm_discard', return_value=True), \
                        patch('huarongdao.progress.shutil.copyfileobj', side_effect=OSError('disk full')), \
                        patch('huarongdao.gui.QMessageBox.warning') as warning:
                    self.assertFalse(window._recover_progress())
                    warning.assert_called_once()
                self.assertEqual(window.game.steps, 1)
                self.assertEqual(window._progress_state, 'save_invalid')
                self.assertFalse(window._records_writable)
                self.assertIsNone(window.progress_store)
                self.assertEqual(path.read_bytes(), b'corrupt')
                self.assertFalse(list(root.glob('progress-recovery-*')))
            finally:
                window.close()

    def test_recover_requires_confirmation_and_archives_original(self):
        from huarongdao.gui import MainWindow
        from huarongdao.model import GameModel
        from huarongdao.progress import ProgressStore
        with TemporaryDirectory() as td:
            root = Path(td)
            original = root / 'progress.json'
            original.write_bytes(b'corrupt')
            win = MainWindow()
            try:
                win.enable_progress(root)
                with patch.object(win, '_confirm_discard', return_value=False):
                    self.assertFalse(win._recover_progress())
                self.assertEqual(original.read_bytes(), b'corrupt')
                self.assertFalse(win._records_writable)
                with patch.object(win, '_confirm_discard', return_value=True), \
                        patch('huarongdao.gui.QMessageBox.information'):
                    self.assertTrue(win._recover_progress())
                self.assertTrue(win._records_writable)
                self.assertEqual(len(list(root.glob('progress-recovery-*/progress.json'))), 1)
                self.assertEqual(next(root.glob('progress-recovery-*/progress.json')).read_bytes(), b'corrupt')
                self.assertEqual(ProgressStore(original).load(GameModel()).stats, Profile().stats)
            finally:
                win.close()
