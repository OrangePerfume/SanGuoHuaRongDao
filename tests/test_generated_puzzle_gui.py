from datetime import date, timedelta
import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from huarongdao.challenge_records import ChallengeRecords
from huarongdao.core import BOARD_W, index_for_solver_move, shortest_path
from huarongdao.i18n import LANGUAGES, tr


@unittest.skipUnless(importlib.util.find_spec('PySide6'), 'Requires PySide6 / Qt')
class GeneratedPuzzleGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_daily_entry_keeps_its_date_and_records_only_daily_scores(self):
        from PySide6.QtWidgets import QLabel, QPushButton
        from huarongdao.gui import MainWindow

        leap_day = date(2024, 2, 29)
        next_day = leap_day + timedelta(days=1)
        with TemporaryDirectory() as directory:
            window = MainWindow()
            try:
                window.enable_progress(Path(directory))
                window._make_move(8, 1, 0, 1)
                classic = window.game
                positions = classic.positions

                def click_daily(dialog):
                    button = next(button for button in dialog.findChildren(QPushButton)
                                  if button.text() == tr(window.language, 'challenge_daily'))
                    button.click()
                    return dialog.result()

                with (patch('huarongdao.gui.date') as calendar,
                      patch.object(window, '_exec_preferences_dialog', side_effect=click_daily),
                      patch.object(window, '_confirm_discard', return_value=True)):
                    calendar.today.side_effect = [leap_day, next_day]
                    window.challenge_button.click()
                    spec = window.challenge.spec
                    self.assertEqual(spec.day, leap_day)
                    self.assertEqual(window.game.positions, spec.layout.positions)
                    self.assertEqual(window.board.title_key, 'challenge_daily')
                    self.assertTrue(classic.paused)
                    window.show()
                    for language, _ in LANGUAGES:
                        window.set_language(language, persist=False)
                        self.assertIn(tr(language, 'daily_date', date=leap_day.isoformat()), window.challenge_status.text())
                        self.assertFalse(window.hint_button.isEnabled())
                        self.assertFalse(window.undo_button.isEnabled())
                        self.assertFalse(window.pause_button.isEnabled())

                    for move in shortest_path(window.game.positions):
                        index = index_for_solver_move(window.game.positions, move)
                        window._make_move(index, move.target % BOARD_W - move.source % BOARD_W,
                                          move.target // BOARD_W - move.source // BOARD_W, 1)
                    window.board.clear_animation()
                    self.app.processEvents()
                    self.assertEqual(window.challenge.status, 'success')
                    self.assertTrue(window._challenge_saved)
                    self.assertEqual(ChallengeRecords(Path(directory), spec).load()['steps'], spec.layout.minimum_steps)
                    self.assertIn(leap_day.isoformat(), '\n'.join(
                        label.text() for label in window._challenge_dialog.findChildren(QLabel)))
                    window._restart()
                    self.assertEqual(window.challenge.spec, spec)
                    window._leave_challenge()
                    self.assertIs(window.game, classic)
                    self.assertEqual(window.game.positions, positions)
                    self.assertEqual(window.profile.stats['classic']['wins'], 0)

                    window.challenge_button.click()
                    self.assertEqual(window.challenge.spec.day, next_day)
                    self.assertNotEqual(window.game.positions, spec.layout.positions)
                    self.assertEqual(window._challenge_best, {})
            finally:
                if window.challenge is not None:
                    window._leave_challenge()
                window.close()

    def test_random_menu_reroll_hint_and_undo_leave_the_classic_game_intact(self):
        from huarongdao.gui import MainWindow

        with TemporaryDirectory() as directory:
            window = MainWindow()
            now = [0.0]
            try:
                window.enable_progress(Path(directory))
                window.game.clock = lambda: now[0]
                window._make_move(8, 1, 0, 1)
                classic = window.game
                save = Path(directory) / 'progress.json'
                saved_bytes = save.read_bytes()
                window.set_language('en', persist=False)
                self.assertEqual(window.random_puzzle_action.text(), 'Random puzzle')

                def play_random(dialog):
                    self.assertIsNot(dialog.game, classic)
                    self.assertTrue(classic.paused)
                    now[0] = 15.0
                    dialog.show()
                    self.app.processEvents()
                    dialog.hint_button.click()
                    hint = dialog.board.solution_hint
                    self.assertEqual(hint.remaining, dialog.game.layout.minimum_steps)
                    dialog.board.move_requested.emit(hint.piece, hint.dx, hint.dy, 1)
                    self.assertEqual(dialog.game.steps, 1)
                    self.assertIsNone(dialog.board.solution_hint)
                    dialog.undo_button.click()
                    self.assertEqual(dialog.game.steps, 0)
                    old = dialog.game.layout
                    dialog.difficulty.setCurrentIndex(dialog.difficulty.findData('beginner'))
                    dialog.new_puzzle()
                    self.assertNotEqual(dialog.game.layout, old)
                    self.assertLessEqual(dialog.game.layout.minimum_steps, 35)
                    self.assertIn('Beginner', dialog.status.text())
                    dialog.reject()
                    self.assertFalse(dialog.timer.isActive())
                    return dialog.result()

                with patch.object(window, '_exec_preferences_dialog', side_effect=play_random):
                    window.random_puzzle_action.trigger()
                self.assertIs(window.game, classic)
                self.assertTrue(window.game.running)
                self.assertEqual(window.game.elapsed, 0)
                self.assertEqual(window.game.steps, 1)
                self.assertEqual(save.read_bytes(), saved_bytes)
            finally:
                window.close()
