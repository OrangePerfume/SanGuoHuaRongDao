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
