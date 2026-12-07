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
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QLabel, QPushButton, QTabWidget, QTableWidget
        from huarongdao.gui import MainWindow, PracticePuzzleDialog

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
                    calendar.today.return_value = leap_day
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

                    def open_daily_scores(dialog):
                        tabs = dialog.findChild(QTabWidget)
                        self.assertEqual(tabs.currentWidget().findChild(QTableWidget).rowCount(), 78)
                        self.assertIsNone(tabs.widget(1).findChild(QTableWidget))
                        tabs.setCurrentIndex(1)
                        self.assertEqual(tabs.tabText(1), tr(window.language, 'daily_history'))
                        self.assertIn(tr(window.language, 'daily_history_streaks', current=1, longest=1),
                                      [label.text() for label in tabs.currentWidget().findChildren(QLabel)])
                        table = tabs.currentWidget().findChild(QTableWidget)
                        self.assertEqual(table.rowCount(), 1)
                        self.assertEqual(table.item(0, 0).text(), leap_day.isoformat())
                        self.assertEqual(table.item(0, 1).text(), str(spec.layout.minimum_steps))
                        self.assertIn('★★★', table.item(0, 3).text())
                        practice_button = next(button for button in dialog.findChildren(QPushButton)
                                               if button.text() == tr(window.language, 'daily_practice_open'))
                        self.assertFalse(practice_button.isEnabled())
                        table.selectRow(0)
                        self.assertTrue(practice_button.isEnabled())
                        daily_path = ChallengeRecords(Path(directory), spec).path
                        daily_bytes = daily_path.read_bytes()

                        def complete_practice(practice):
                            self.assertIsInstance(practice, PracticePuzzleDialog)
                            self.assertIs(practice.parent(), dialog)
                            self.assertEqual(practice.game.layout, spec.layout)
                            self.assertIs(window.game, classic)
                            practice.show()
                            self.app.processEvents()
                            practice.hint_button.click()
                            hint = practice.board.solution_hint
                            self.assertIsNotNone(hint)
                            practice.move((hint.piece,), hint.dx, hint.dy, 1)
                            self.assertEqual(practice.game.steps, 1)
                            QTest.keyClick(practice.board, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
                            self.assertEqual(practice.game.steps, 0)
                            for move in shortest_path(practice.game.positions):
                                index = index_for_solver_move(practice.game.positions, move)
                                practice.move((index,), move.target % BOARD_W - move.source % BOARD_W,
                                              move.target // BOARD_W - move.source // BOARD_W, 1)
                            self.assertTrue(practice.game.finished)
                            practice.reject()
                            return practice.result()

                        with patch.object(window, '_exec_preferences_dialog', side_effect=complete_practice) as opened:
                            practice_button.click()
                        opened.assert_called_once()
                        self.assertEqual(daily_path.read_bytes(), daily_bytes)
                        self.assertEqual(window.game.positions, positions)
                        self.assertEqual(window.profile.stats['classic']['wins'], 0)
                        return dialog.result()

                    with patch.object(window, '_exec_preferences_dialog', side_effect=open_daily_scores):
                        window.challenge_overview.click()

                    calendar.today.return_value = next_day
                    window.challenge_button.click()
                    self.assertEqual(window.challenge.spec.day, next_day)
                    self.assertNotEqual(window.game.positions, spec.layout.positions)
                    self.assertEqual(window._challenge_best, {})
            finally:
                if window.challenge is not None:
                    window._leave_challenge()
                window.close()

    def test_random_menu_reroll_hint_and_undo_leave_the_classic_game_intact(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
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
                    QTest.keyClick(dialog.board, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
                    self.assertEqual(dialog.game.steps, 0)
                    old = dialog.game.layout
                    dialog.difficulty.setCurrentIndex(dialog.difficulty.findData('beginner'))
                    dialog.board.move_requested.emit(hint.piece, hint.dx, hint.dy, 1)
                    moved_positions = dialog.game.positions
                    with patch.object(window, '_confirm_discard', side_effect=[False, True]):
                        QTest.keyClick(dialog.board, Qt.Key.Key_R)
                        self.assertEqual(dialog.game.positions, moved_positions)
                        self.assertEqual(dialog.game.steps, 1)
                        QTest.keyClick(dialog.board, Qt.Key.Key_R)
                    self.assertEqual(dialog.game.layout, old)
                    self.assertEqual(dialog.game.positions, old.positions)
                    self.assertEqual((dialog.game.steps, dialog.game.elapsed), (0, 0))
                    self.assertFalse(dialog.game.history)
                    self.assertFalse(dialog.board._motion.starts)
                    self.assertFalse(dialog.restart_button.isEnabled())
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

    def test_practice_code_controls_preserve_progress_until_a_valid_open(self):
        from PySide6.QtWidgets import QLineEdit, QPushButton
        from huarongdao.challenge import DailyChallengeSpec
        from huarongdao.generated_puzzles import practice_code, random_puzzle
        from huarongdao.gui import MainWindow, PracticePuzzleDialog

        window = MainWindow()
        classic = window.game
        try:
            target = random_puzzle('extreme')
            code = practice_code(target)
            for language, _ in LANGUAGES:
                window.set_language(language, persist=False)
                with self.subTest(language=language):
                    dialog = PracticePuzzleDialog(window)
                    try:
                        open_code = next(b for b in dialog.findChildren(QPushButton)
                                         if b.text() == tr(language, 'practice_code_open'))
                        self.assertTrue(dialog.code_field.isReadOnly())
                        dialog.hint()
                        hint = dialog.board.solution_hint
                        dialog.move((hint.piece,), hint.dx, hint.dy, 1)
                        opening = dialog.game.layout
                        before = dialog.game.positions
                        dialog.copy_code_button.click()
                        self.assertEqual(self.app.clipboard().text(), practice_code(opening))
                        self.assertEqual(dialog.copy_code_button.text(), tr(language, 'practice_code_copied'))

                        with (patch.object(window, '_prompt_practice_code', side_effect=[None, target, target]),
                              patch.object(window, '_confirm_discard', side_effect=[False, True]) as confirm):
                            for _ in range(2):
                                open_code.click()
                                self.assertEqual((dialog.game.layout, dialog.game.positions, dialog.game.steps),
                                                 (opening, before, 1))
                                self.assertEqual(dialog.code_field.text(), practice_code(opening))
                            self.assertEqual(confirm.call_count, 1)
                            open_code.click()
                            self.assertEqual(confirm.call_count, 2)
                        self.assertEqual((dialog.game.layout, dialog.game.positions), (target, target.positions))
                        self.assertEqual((dialog.game.steps, dialog.game.elapsed), (0, 0))
                        self.assertEqual(dialog.difficulty.currentData(), 'extreme')
                        self.assertEqual(dialog.code_field.text(), code)
                        self.assertFalse(dialog.board._motion.starts)
                        dialog.reject()
                    finally:
                        dialog.deleteLater()
            daily = PracticePuzzleDialog(window, daily=DailyChallengeSpec(date(2024, 2, 29)))
            try:
                self.assertFalse(daily.findChildren(QLineEdit))
                daily.reject()
            finally:
                daily.deleteLater()
            self.assertIs(window.game, classic)
            self.assertEqual(classic.steps, 0)
        finally:
            self.app.clipboard().clear()
            window.close()

    def test_open_by_code_menu_retries_and_pauses_classic_without_replacing_it(self):
        from PySide6.QtWidgets import QDialog, QPushButton
        from huarongdao.generated_puzzles import practice_code, random_puzzle
        from huarongdao.gui import MainWindow, PracticeCodeDialog, PracticePuzzleDialog

        with TemporaryDirectory() as directory:
            window = MainWindow()
            try:
                window.enable_progress(Path(directory))
                classic = window.game
                now = [0.0]
                classic.clock = lambda: now[0]
                window._make_move(8, 1, 0, 1)
                saved = (Path(directory) / 'progress.json').read_bytes()
                positions = classic.positions
                target = random_puzzle('expert')
                code = practice_code(target)

                for language, _ in LANGUAGES:
                    window.set_language(language, persist=False)
                    self.assertIn(window.practice_code_action, window.puzzle_menu.actions())
                    self.assertEqual(window.practice_code_action.text(), tr(language, 'practice_code_open'))

                    def visit(dialog, *, cancel=False):
                        self.assertTrue(classic.paused)
                        now[0] += 5
                        if isinstance(dialog, PracticeCodeDialog):
                            dialog.code.setText('bad')
                            dialog.accept()
                            self.assertFalse(dialog.error.isHidden())
                            self.assertIsNone(dialog.puzzle)
                            self.assertNotEqual(dialog.result(), QDialog.DialogCode.Accepted)
                            if cancel:
                                dialog.reject()
                                return dialog.result()
                            self.app.clipboard().setText(f'  {code.lower()}  ')
                            paste = next(b for b in dialog.findChildren(QPushButton)
                                         if b.text() == tr(language, 'practice_code_paste'))
                            paste.click()
                            self.assertFalse(dialog.code.text().startswith('bad'))
                            self.assertTrue(dialog.error.isHidden())
                            dialog.accept()
                            self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
                        else:
                            self.assertIsInstance(dialog, PracticePuzzleDialog)
                            self.assertEqual(dialog.game.layout, target)
                            self.assertEqual(dialog.game.steps, 0)
                            self.assertEqual(dialog.difficulty.currentData(), 'expert')
                            self.assertEqual(dialog.code_field.text(), code)
                            dialog.reject()
                        return dialog.result()

                    with (patch.object(window, '_exec_preferences_dialog', side_effect=visit) as opened,
                          patch('huarongdao.gui.random_puzzle') as reroll):
                        window.practice_code_action.trigger()
                        self.assertEqual(opened.call_count, 2)
                        reroll.assert_not_called()
                    with patch.object(window, '_exec_preferences_dialog', side_effect=lambda d: visit(d, cancel=True)) as opened:
                        window.practice_code_action.trigger()
                        self.assertEqual(opened.call_count, 1)
                    self.assertIs(window.game, classic)
                    self.assertTrue(classic.running)
                    self.assertEqual((classic.positions, classic.steps, classic.elapsed), (positions, 1, 0))
                    self.assertEqual((Path(directory) / 'progress.json').read_bytes(), saved)
            finally:
                self.app.clipboard().clear()
                window.close()

    def test_closed_challenge_overview_releases_widgets(self):
        from PySide6.QtCore import QCoreApplication, QEvent
        from PySide6.QtWidgets import QDialog, QTabWidget
        from shiboken6 import isValid
        from huarongdao.gui import MainWindow

        with TemporaryDirectory() as directory:
            window = MainWindow()
            dialogs = []
            try:
                window.enable_progress(Path(directory))

                def close_overview(dialog):
                    dialog.findChild(QTabWidget).setCurrentIndex(1)
                    dialogs.append(dialog)
                    return QDialog.DialogCode.Accepted

                with patch.object(window, '_exec_preferences_dialog', side_effect=close_overview):
                    for _ in range(5):
                        window.challenge_overview.click()
                        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                self.assertEqual(len(dialogs), 5)
                self.assertTrue(all(not isValid(dialog) for dialog in dialogs))
            finally:
                window.close()
