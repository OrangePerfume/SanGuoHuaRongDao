"""Regression tests for exactly-once completion notifications."""
import importlib.util
import unittest
from unittest.mock import Mock, patch


# Cao Cao is one legal downward move from the exit; the remaining pieces
# occupy every cell except the two destination cells at the bottom.
NEAR_WIN = (9, 1, 0, 3, 8, 11, 5, 6, 16, 19)


@unittest.skipUnless(importlib.util.find_spec('PySide6'), 'Requires PySide6 / Qt')
class CompletionGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from huarongdao.core import valid
        from huarongdao.gui import MainWindow
        self.assertTrue(valid(NEAR_WIN))
        self.win = MainWindow()
        self.addCleanup(self.win.close)
        self.win.game.replace_for_test(NEAR_WIN)
        self.win._show_win_dialog = Mock()
        self.win.board.set_animation_speed('slow')

    def complete_animation(self):
        animation = self.win.board._animation
        animation.setCurrentTime(animation.duration())
        self.assertFalse(self.win.board._motion.starts)

    def deliver(self):
        self.assertTrue(self.win._win_timer.isActive())
        self.win._win_timer.stop()
        self.win._win_timer.timeout.emit()

    def test_undo_before_completion_and_rewin_only_notifies_once(self):
        win = self.win
        win._make_move(0, 0, 1, 1)
        self.assertTrue(win.game.finished)
        self.assertTrue(win._win_pending)
        self.assertTrue(win.board.win_banner_visible)
        self.assertFalse(win._win_timer.isActive())
        win._undo()
        self.assertFalse(win.game.finished)
        self.assertFalse(win._win_pending)
        self.assertFalse(win.board.win_banner_visible)
        self.assertFalse(win.board._win_banner_timer.isActive())
        win._make_move(0, 0, 1, 1)
        self.assertTrue(win.game.finished)
        win._win()  # A stale callback cannot interrupt the new animation.
        win._show_win_dialog.assert_not_called()
        # Immediate undo/re-win can retarget to the already displayed origin.
        if win.board._motion.starts:
            self.complete_animation()
        self.deliver()
        win._win()
        win._show_win_dialog.assert_called_once_with()
        self.assertFalse(win._win_pending)

    def test_undo_during_post_animation_delay_cancels_notification(self):
        win = self.win
        win._make_move(0, 0, 1, 1)
        self.complete_animation()
        self.assertTrue(win._win_timer.isActive())
        win._undo()
        self.assertFalse(win._win_timer.isActive())
        win._win()
        win._show_win_dialog.assert_not_called()

    def test_group_win_and_speed_change_wait_for_actual_animation(self):
        win = self.win
        win._make_group_move((0, 6), 0, 1, 1)
        self.assertTrue(win.game.finished)
        self.assertEqual(win.game.steps, 2)
        self.assertTrue(win.board.win_banner_visible)
        win.board._animation.setCurrentTime(30)
        win.board.set_animation_speed('fast')
        self.assertFalse(win._win_timer.isActive())
        self.complete_animation()
        self.deliver()
        win._show_win_dialog.assert_called_once_with()

    def test_restart_confirmation_cancels_or_resumes_pending_win(self):
        from PySide6.QtWidgets import QMessageBox
        win = self.win
        for answer in (QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes):
            with self.subTest(answer=answer):
                win.game.replace_for_test(NEAR_WIN)
                win.board.clear_animation()
                win._show_win_dialog.reset_mock()
                win._make_move(0, 0, 1, 1)
                with patch('huarongdao.gui.QMessageBox') as message_box:
                    message_box.StandardButton = QMessageBox.StandardButton
                    message_box.Icon = QMessageBox.Icon
                    def confirm():
                        self.complete_animation()
                        win._win()
                        win._show_win_dialog.assert_not_called()
                        return answer
                    message_box.return_value.exec.side_effect = confirm
                    win._restart()
                if answer == QMessageBox.StandardButton.No:
                    self.assertTrue(win.game.finished)
                    self.deliver()
                    win._show_win_dialog.assert_called_once_with()
                else:
                    self.assertFalse(win.game.finished)
                    self.assertFalse(win._win_timer.isActive())
                    self.assertFalse(win._win_pending)
                    win._show_win_dialog.assert_not_called()

    def test_board_banner_disappears_after_five_seconds_without_changing_the_game(self):
        from PySide6.QtTest import QTest
        win = self.win
        win.show()
        win._make_move(0, 0, 1, 1)
        self.complete_animation()
        self.app.processEvents()
        self.assertTrue(win.board.win_banner_visible)
        self.assertEqual(win.board._win_banner_timer.interval(), 5000)
        self.assertTrue(win.board._win_banner_timer.isSingleShot())
        visible = win.board.grab().toImage()
        positions = win.game.positions
        steps, elapsed = win.game.steps, win.game.elapsed
        QTest.qWait(5100)
        self.assertFalse(win.board.win_banner_visible)
        self.assertFalse(win.board._win_banner_timer.isActive())
        hidden = win.board.grab().toImage()
        self.assertNotEqual(visible, hidden)  # The real painted plaque disappears.
        self.assertTrue(win.game.finished)
        self.assertEqual((win.game.positions, win.game.steps, win.game.elapsed), (positions, steps, elapsed))
        win._show_win_dialog.assert_called_once_with()

    def test_banner_deadline_and_reset_do_not_replay_completed_notification(self):
        win = self.win
        with patch('huarongdao.gui.time.monotonic', return_value=100.0):
            win._make_move(0, 0, 1, 1)
        self.complete_animation()
        deadline = win.board._win_banner_deadline
        self.assertEqual(deadline, 105.0)
        with patch('huarongdao.gui.time.monotonic', return_value=104.999):
            win.set_language('zh-TW', persist=False)
            win.board.update()
            self.assertTrue(win.board.win_banner_visible)
            self.assertEqual(win.board._win_banner_deadline, deadline)
        with patch('huarongdao.gui.time.monotonic', return_value=105.0):
            self.assertFalse(win.board.win_banner_visible)
            win.set_language('en', persist=False)
            self.assertFalse(win.board.win_banner_visible)
        win._undo()
        self.assertFalse(win.board._win_banner_timer.isActive())
        with patch('huarongdao.gui.time.monotonic', return_value=110.0):
            win._make_move(0, 0, 1, 1)
            self.assertTrue(win.board.win_banner_visible)
            self.assertEqual(win.board._win_banner_deadline, 115.0)
        with patch.object(win, '_confirm_discard', return_value=True):
            win._restart()
        self.assertFalse(win.game.finished)
        self.assertFalse(win.board.win_banner_visible)
        self.assertFalse(win.board._win_banner_timer.isActive())

    def test_restart_and_import_completed_save_without_celebration(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from huarongdao.core import BOARD_W, index_for_solver_move, shortest_path
        from huarongdao.gui import MainWindow
        from huarongdao.model import GameModel
        from huarongdao.profile_transfer import export_profile, import_profile
        from huarongdao.progress import Profile, ProgressStore

        with TemporaryDirectory() as folder:
            root = Path(folder)
            game, profile = GameModel(), Profile()
            game.select_puzzle('first_arrival')
            for move in shortest_path(game.positions):
                piece = index_for_solver_move(game.positions, move)
                self.assertTrue(game.move(piece, move.target % BOARD_W - move.source % BOARD_W,
                                          move.target // BOARD_W - move.source // BOARD_W))
            self.assertTrue(game.finished)
            profile.add(game.puzzle_id, 'moves', game.steps)
            profile.record_completion(game)
            path = root / 'progress.json'
            ProgressStore(path).save(game, profile)
            archive = root / 'completed.hrdsave'
            export_profile(archive, root, game, profile)
            for _ in range(2):
                reopened = MainWindow()
                try:
                    reopened.enable_progress(root)
                    reopened.show()
                    self.app.processEvents()
                    self.assertTrue(reopened.game.finished)
                    self.assertEqual(reopened.game.positions, game.positions)
                    self.assertEqual(reopened.game.steps, game.steps)
                    self.assertFalse(reopened.board.win_banner_visible)
                    self.assertFalse(reopened.board._win_banner_timer.isActive())
                    self.assertFalse(reopened._win_pending)
                    imported = import_profile(archive, root)
                    reopened._use_profile(*imported)
                    self.assertTrue(reopened.game.finished)
                    self.assertFalse(reopened.board.win_banner_visible)
                    self.assertFalse(reopened.board._win_banner_timer.isActive())
                    self.assertFalse(reopened._win_pending)
                finally:
                    reopened.close()

    def test_real_timer_notifies_once_and_close_cancels(self):
        from PySide6.QtTest import QTest
        win = self.win
        win._make_move(0, 0, 1, 1)
        self.complete_animation()
        for _ in range(20):
            if win._show_win_dialog.called:
                break
            QTest.qWait(25)
        win._show_win_dialog.assert_called_once_with()
        QTest.qWait(100)
        win._show_win_dialog.assert_called_once_with()
        win._undo()
        win._make_move(0, 0, 1, 1)
        if win.board._motion.starts:
            self.complete_animation()
        win.close()
        self.assertFalse(win._win_timer.isActive())
        self.assertFalse(win._win_pending)
        QTest.qWait(100)
        win._show_win_dialog.assert_called_once_with()


if __name__ == '__main__':
    unittest.main()
