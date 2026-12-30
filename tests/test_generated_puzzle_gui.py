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
                    self.assertTrue(window.board.win_banner_visible)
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
                        self.assertEqual(table.item(0, 4).text(), tr(window.language, 'replay_verified'))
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
                            self.assertTrue(practice.board.win_banner_visible)
                            practice.reject()
                            self.assertFalse(practice.board._win_banner_timer.isActive())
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

    def test_daily_history_filter_and_order_keep_original_date_and_readonly_scores(self):
        import json
        from PySide6.QtWidgets import QComboBox, QLabel, QPushButton, QTableWidget, QWidget
        from huarongdao.challenge import DailyChallengeSpec
        from huarongdao.challenge_ui import read_daily_overview
        from huarongdao.gui import MainWindow

        days = (date(2025, 12, 31), date(2026, 1, 1), date(2026, 1, 3))
        today = date(2026, 2, 2)
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for day in days[:2]:
                spec = DailyChallengeSpec(day)
                store = ChallengeRecords(root, spec)
                store.path.write_text(json.dumps({
                    **store._identity(), 'steps': spec.layout.minimum_steps, 'milliseconds': 1234,
                }), encoding='utf-8')
            ChallengeRecords(root, DailyChallengeSpec(days[2])).path.write_bytes(b'corrupt')
            original = {path.name: path.read_bytes() for path in root.glob('challenge-*.json')}
            window = MainWindow()
            try:
                window.enable_progress(root)
                for language, _ in LANGUAGES:
                    with self.subTest(language=language):
                        window.set_language(language, persist=False)
                        page = QWidget(window)
                        try:
                            with (patch('huarongdao.gui.date') as calendar,
                                  patch('huarongdao.gui.read_daily_overview', wraps=read_daily_overview) as read,
                                  patch.object(window, '_open_practice') as practice):
                                calendar.today.return_value = today
                                window._populate_daily_overview(page)
                                month = page.findChild(QComboBox, 'dailyHistoryMonth')
                                order = page.findChild(QComboBox, 'dailyHistoryOrder')
                                summary = page.findChild(QLabel, 'dailyHistorySummary')
                                table = page.findChild(QTableWidget)
                                button = next(b for b in page.findChildren(QPushButton)
                                              if b.text() == tr(language, 'daily_practice_open'))

                                def visible_days():
                                    return [table.item(row, 0).text() for row in range(table.rowCount())]

                                def select_month(value):
                                    index = month.findData(value)
                                    self.assertGreaterEqual(index, 0)
                                    month.setCurrentIndex(index)

                                def check_summary(valid, unreadable):
                                    self.assertEqual(summary.text(), tr(language, 'daily_history_count',
                                                                        valid=valid, unreadable=unreadable))

                                self.assertEqual([month.itemData(i) for i in range(month.count())],
                                                 ['', '2026-02', '2026-01', '2025-12'])
                                self.assertEqual(visible_days(), [d.isoformat() for d in reversed(days)])
                                self.assertEqual(table.item(0, 4).text(), '—')
                                self.assertEqual(table.item(1, 4).text(), tr(language, 'replay_legacy'))
                                check_summary(2, 1)
                                self.assertFalse(button.isEnabled())
                                streaks = next(label for label in page.findChildren(QLabel)
                                               if tr(language, 'daily_history_streak_partial') in label.text())
                                original_streaks = streaks.text()
                                self.assertIn(tr(language, 'daily_history_streaks', current=0, longest=2),
                                              original_streaks)
                                table.selectRow(0)  # corrupt record
                                self.assertFalse(button.isEnabled())
                                table.selectRow(1)  # 2026-01-01
                                self.assertTrue(button.isEnabled())
                                order.setCurrentIndex(order.findData('oldest'))
                                self.assertEqual(visible_days(), [d.isoformat() for d in days])
                                self.assertEqual(table.item(table.currentRow(), 0).text(), days[1].isoformat())
                                self.assertTrue(button.isEnabled())
                                button.click()
                                self.assertEqual(practice.call_args.kwargs['daily'].day, days[1])
                                select_month('2026-01')
                                self.assertEqual(visible_days(), [d.isoformat() for d in days[1:]])
                                self.assertEqual(table.item(table.currentRow(), 0).text(), days[1].isoformat())
                                self.assertTrue(button.isEnabled())
                                button.click()
                                self.assertEqual(practice.call_args.kwargs['daily'].day, days[1])
                                check_summary(1, 1)
                                select_month('2025-12')
                                self.assertEqual(visible_days(), [days[0].isoformat()])
                                self.assertFalse(button.isEnabled())
                                check_summary(1, 0)
                                table.selectRow(0)
                                button.click()
                                self.assertEqual(practice.call_args.kwargs['daily'].day, days[0])
                                select_month('2026-02')
                                self.assertEqual(table.rowCount(), 0)
                                self.assertFalse(button.isEnabled())
                                check_summary(0, 0)
                                select_month('')
                                self.assertEqual(visible_days(), [d.isoformat() for d in days])
                                self.assertFalse(button.isEnabled())
                                check_summary(2, 1)
                                self.assertEqual(streaks.text(), original_streaks)
                                self.assertEqual(practice.call_count, 3)
                                read.assert_called_once_with(root)
                        finally:
                            page.deleteLater()
                            self.app.processEvents()
                self.assertEqual({path.name: path.read_bytes() for path in root.glob('challenge-*.json')}, original)
            finally:
                window.close()

    def test_daily_running_attempt_can_finish_after_midnight_but_not_restart(self):
        from PySide6.QtWidgets import QMessageBox
        from huarongdao.challenge import DailyChallengeSpec
        from huarongdao.gui import MainWindow

        before, after = date(2024, 2, 29), date(2024, 3, 1)
        with TemporaryDirectory() as directory:
            root = Path(directory)
            window = MainWindow()
            try:
                window.enable_progress(root)
                classic = window.game
                with (patch('huarongdao.gui.date') as calendar,
                      patch.object(window, '_confirm_discard', return_value=True),
                      patch.object(QMessageBox, 'information') as warning):
                    calendar.today.return_value = before
                    window._choose_daily_challenge()
                    original = window.challenge
                    self.assertEqual(original.spec.day, before)
                    calendar.today.return_value = after
                    window._restart()
                    self.assertIs(window.challenge, original)
                    warning.assert_called_once()
                    for move in shortest_path(window.game.positions):
                        index = index_for_solver_move(window.game.positions, move)
                        window._make_move(index, move.target % BOARD_W - move.source % BOARD_W,
                                          move.target // BOARD_W - move.source // BOARD_W, 1)
                    self.assertEqual(original.status, 'success')
                    self.assertTrue(window._challenge_saved)
                    store = ChallengeRecords(root, original.spec)
                    saved = store.path.read_bytes()
                    window._restart()
                    self.assertEqual(warning.call_count, 2)
                    self.assertIs(window.challenge, original)
                    self.assertEqual(store.path.read_bytes(), saved)
                    self.assertFalse(ChallengeRecords(root, DailyChallengeSpec(after)).path.exists())
                    window._leave_challenge()
                    self.assertIs(window.game, classic)
                    window._choose_daily_challenge()
                    self.assertEqual(window.challenge.spec.day, after)
            finally:
                if window.challenge is not None:
                    window._leave_challenge()
                window.close()

    def test_daily_confirmation_that_crosses_midnight_does_not_start_old_attempt(self):
        from PySide6.QtWidgets import QMessageBox
        from huarongdao.gui import MainWindow

        with TemporaryDirectory() as directory:
            window = MainWindow()
            try:
                window.enable_progress(Path(directory))
                window._make_move(8, 1, 0, 1)
                classic = window.game
                with (patch('huarongdao.gui.date') as calendar,
                      patch.object(QMessageBox, 'information') as warning):
                    calendar.today.return_value = date(2024, 12, 31)
                    def cross_midnight(*args):
                        calendar.today.return_value = date(2025, 1, 1)
                        return True
                    with patch.object(window, '_confirm_discard', side_effect=cross_midnight):
                        window._choose_daily_challenge()
                    self.assertIsNone(window.challenge)
                    self.assertIs(window.game, classic)
                    self.assertEqual(window.game.steps, 1)
                    warning.assert_called_once()
            finally:
                window.close()

    def test_future_daily_results_remain_on_disk_but_are_not_eligible(self):
        import json
        from PySide6.QtWidgets import QLabel, QPushButton, QTableWidget, QWidget
        from huarongdao.challenge import DailyChallengeSpec
        from huarongdao.gui import MainWindow

        today, future = date(2024, 2, 29), date(2024, 3, 1)
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for day in (today, future):
                spec = DailyChallengeSpec(day)
                store = ChallengeRecords(root, spec)
                store.path.write_text(json.dumps({
                    **store._identity(), 'steps': spec.layout.minimum_steps, 'milliseconds': 1234,
                }), encoding='utf-8')
            original = {p: p.read_bytes() for p in root.glob('challenge-*.json')}
            window = MainWindow()
            try:
                window.enable_progress(root)
                for language, _ in LANGUAGES:
                    window.set_language(language, persist=False)
                    page = QWidget(window)
                    try:
                        with (patch('huarongdao.gui.date') as calendar,
                              patch.object(window, '_open_practice') as practice):
                            calendar.today.return_value = today
                            window._populate_daily_overview(page)
                            summary = page.findChild(QLabel, 'dailyHistorySummary')
                            self.assertEqual(summary.text(), tr(language, 'daily_history_count',
                                valid=1, unreadable=0) + ' · ' +
                                tr(language, 'daily_history_future_count', count=1))
                            table = page.findChild(QTableWidget)
                            self.assertEqual(table.item(0, 0).text(), future.isoformat())
                            self.assertEqual(table.item(0, 1).text(), '—')
                            self.assertEqual(table.item(0, 3).text(), tr(language, 'daily_history_future'))
                            button = next(b for b in page.findChildren(QPushButton)
                                          if b.text() == tr(language, 'daily_practice_open'))
                            table.selectRow(0)
                            self.assertFalse(button.isEnabled())
                            button.click()
                            practice.assert_not_called()
                            table.selectRow(1)
                            self.assertTrue(button.isEnabled())
                            button.click()
                            self.assertEqual(practice.call_args.kwargs['daily'].day, today)
                    finally:
                        page.deleteLater()
                self.assertEqual({p: p.read_bytes() for p in root.glob('challenge-*.json')}, original)
            finally:
                window.close()

    def test_achievement_dialog_excludes_unsupported_history_in_all_languages(self):
        from PySide6.QtWidgets import QLabel, QProgressBar
        from huarongdao.achievements import ACHIEVEMENTS, AchievementStore
        from huarongdao.gui import MainWindow
        from huarongdao.progress import Profile

        with TemporaryDirectory() as directory:
            root = Path(directory)
            profile = Profile()
            profile.add('classic', 'wins')
            profile.add('classic', 'moves', 116)
            profile.add('classic', 'unassisted_wins')
            store = AchievementStore(root)
            store.update(profile)
            saved = store.path.read_bytes()
            window = MainWindow()
            try:
                window.enable_progress(root)
                for language, _ in LANGUAGES:
                    window.set_language(language, persist=False)
                    def check(dialog):
                        texts = [label.text() for label in dialog.findChildren(QLabel)]
                        self.assertIn(tr(language, 'achievement_count', done=0, total=len(ACHIEVEMENTS)), texts)
                        self.assertIn(tr(language, 'achievement_uncorroborated_notice', count=2), texts)
                        self.assertEqual(dialog.findChild(QProgressBar).value(), 0)
                        self.assertEqual(sum(t.startswith(tr(language, 'achievement_uncorroborated') + ' ·') for t in texts), 2)
                        return dialog.result()
                    with patch.object(window, '_exec_preferences_dialog', side_effect=check) as shown:
                        window._open_achievements()
                    shown.assert_called_once()
                self.assertEqual(store.path.read_bytes(), saved)
            finally:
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
        from PySide6.QtWidgets import QPushButton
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
                self.assertEqual(daily.code_field.text(), practice_code(daily.game.layout))
                daily.reject()
            finally:
                daily.deleteLater()
            self.assertIs(window.game, classic)
            self.assertEqual(classic.steps, 0)
        finally:
            self.app.clipboard().clear()
            window.close()

    def test_today_practice_menu_records_checkin_and_restores_classic(self):
        from huarongdao.challenge import DailyChallengeSpec
        from huarongdao.gui import MainWindow, PracticePuzzleDialog
        from huarongdao.practice_checkins import PracticeCheckins

        today = date(2024, 2, 29)
        spec = DailyChallengeSpec(today)
        with TemporaryDirectory() as directory, patch('huarongdao.gui.date') as calendar:
            folder = Path(directory)
            calendar.today.return_value = today - timedelta(days=1)
            window = MainWindow()
            try:
                window.enable_progress(folder)
                window._make_move(8, 1, 0, 1)
                self.assertTrue(window.game.running)
                classic = window.game
                positions = classic.positions
                calendar.today.return_value = today

                def play(dialog):
                    self.assertIsInstance(dialog, PracticePuzzleDialog)
                    self.assertEqual(dialog.daily, spec)
                    self.assertEqual(dialog.game.layout, spec.layout)
                    self.assertTrue(classic.paused)
                    for move in shortest_path(spec.layout.positions):
                        index = index_for_solver_move(dialog.game.positions, move)
                        dialog.move((index,), move.target % BOARD_W - move.source % BOARD_W,
                                    move.target // BOARD_W - move.source // BOARD_W, 1)
                    self.assertTrue(dialog.game.finished)
                    dialog.reject()
                    return dialog.result()

                with patch.object(window, '_exec_preferences_dialog', side_effect=play) as opened:
                    window.today_practice_action.trigger()
                self.assertEqual(opened.call_count, 1)
                self.assertEqual(PracticeCheckins(folder).load_month(2024, 2), {29})
                self.assertFalse(ChallengeRecords(folder, spec).path.exists())
                self.assertIs(window.game, classic)
                self.assertTrue(classic.running)
                self.assertEqual(classic.positions, positions)
                self.assertEqual(classic.steps, 1)
            finally:
                window.close()

    def test_daily_practice_can_retry_checkin_after_write_failure(self):
        from huarongdao.challenge import DailyChallengeSpec
        from huarongdao.gui import MainWindow, PracticePuzzleDialog
        from huarongdao.practice_checkins import PracticeCheckins
        from shiboken6 import delete

        today = date(2024, 2, 29)
        spec = DailyChallengeSpec(today)
        for retry_day in (today, today + timedelta(days=1)):
            with self.subTest(retry_day=retry_day), TemporaryDirectory() as directory:
                folder = Path(directory)
                window = MainWindow()
                window.enable_progress(folder)
                checkins = PracticeCheckins(folder)
                checkins.mark(today - timedelta(days=1))
                record = folder / 'practice-checkins-v1-2024-02.json'
                original = record.read_bytes()
                dialog = PracticePuzzleDialog(window, daily=spec)
                try:
                    with patch('huarongdao.gui.date') as calendar:
                        calendar.today.return_value = today
                        with patch('huarongdao.practice_checkins.os.replace', side_effect=OSError):
                            for move in shortest_path(spec.layout.positions):
                                index = index_for_solver_move(dialog.game.positions, move)
                                dialog.move((index,), move.target % BOARD_W - move.source % BOARD_W,
                                            move.target // BOARD_W - move.source // BOARD_W, 1)
                        self.assertTrue(dialog.game.finished)
                        self.assertEqual(record.read_bytes(), original)
                        self.assertFalse(dialog.retry_checkin_button.isHidden())
                        calendar.today.return_value = retry_day
                        dialog.retry_checkin_button.click()
                        self.assertTrue(dialog.retry_checkin_button.isHidden())
                        if retry_day == today:
                            self.assertEqual(checkins.load_month(2024, 2), {28, 29})
                            status = 'daily_checkin_complete'
                        else:
                            self.assertEqual(record.read_bytes(), original)
                            status = 'daily_checkin_retry_expired'
                        self.assertIn(tr(window.language, status), dialog.status.text())
                        self.assertFalse(ChallengeRecords(folder, spec).path.exists())
                finally:
                    delete(dialog)
                    window.close()

    def test_daily_practice_by_date_shares_an_unplayed_layout_without_saving_a_result(self):
        from PySide6.QtCore import QDate
        from PySide6.QtWidgets import QPushButton
        from huarongdao.challenge import DailyChallengeSpec
        from huarongdao.generated_puzzles import puzzle_from_practice_code
        from huarongdao.gui import DailyPracticeCalendarDialog, MainWindow, PracticePuzzleDialog
        from huarongdao.practice_checkins import PracticeCheckins

        today = date(2026, 12, 10)
        chosen = date(2024, 2, 29)
        spec = DailyChallengeSpec(chosen)
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            window = MainWindow()
            try:
                window.enable_progress(folder)
                window._make_move(8, 1, 0, 1)
                classic = window.game
                saved = (folder / 'progress.json').read_bytes()
                record = ChallengeRecords(folder, spec)
                self.assertFalse(record.path.exists())
                for language, _ in LANGUAGES:
                    window.set_language(language, persist=False)
                    self.assertEqual(window.daily_practice_action.text(), tr(language, 'daily_practice_by_date'))

                    def visit(dialog, *, cancel=False):
                        self.assertTrue(classic.paused)
                        if isinstance(dialog, PracticePuzzleDialog):
                            self.assertEqual(dialog.game.layout, spec.layout)
                            self.assertFalse(any(button.text() == tr(language, 'daily_practice_back')
                                                 for button in dialog.findChildren(QPushButton)))
                            dialog.copy_code_button.click()
                            self.assertEqual(puzzle_from_practice_code(self.app.clipboard().text()), spec.layout)
                            for move in shortest_path(spec.layout.positions):
                                index = index_for_solver_move(dialog.game.positions, move)
                                dialog.move((index,), move.target % BOARD_W - move.source % BOARD_W,
                                            move.target // BOARD_W - move.source // BOARD_W, 1)
                            self.assertTrue(dialog.game.finished)
                            self.assertFalse(record.path.exists())
                            dialog.reject()
                        else:
                            self.assertIsInstance(dialog, DailyPracticeCalendarDialog)
                            day = dialog.day
                            self.assertEqual(day.date().toPython(), today)
                            self.assertEqual(day.maximumDate().toPython(), today)
                            day.setDate(QDate(chosen.year, chosen.month, chosen.day))
                            today_button = next(button for button in dialog.findChildren(QPushButton)
                                                if button.text() == tr(language, 'daily_practice_today'))
                            today_button.click()
                            self.assertEqual(day.date().toPython(), today)
                            day.setDate(QDate(chosen.year, chosen.month, chosen.day))
                            if not cancel:
                                dialog.start_practice()
                            dialog.reject()
                        return dialog.result()

                    with patch('huarongdao.gui.date') as calendar:
                        calendar.today.return_value = today
                        with patch.object(window, '_exec_preferences_dialog', side_effect=visit) as opened:
                            window.daily_practice_action.trigger()
                            self.assertEqual(opened.call_count, 2)
                        with patch.object(window, '_exec_preferences_dialog',
                                          side_effect=lambda dialog: visit(dialog, cancel=True)) as opened:
                            window.daily_practice_action.trigger()
                            self.assertEqual(opened.call_count, 1)
                    self.assertIs(window.game, classic)
                    self.assertTrue(classic.running)
                    self.assertEqual(classic.steps, 1)
                    self.assertEqual((folder / 'progress.json').read_bytes(), saved)
                    self.assertFalse(record.path.exists())
                    self.assertFalse(PracticeCheckins(folder).load_month(chosen.year, chosen.month))
            finally:
                self.app.clipboard().clear()
                window.close()

    def test_practice_calendar_updates_date_limit_across_new_year(self):
        from PySide6.QtCore import QDate
        from huarongdao.challenge import DailyChallengeSpec
        from huarongdao.gui import DailyPracticeCalendarDialog, MainWindow
        from huarongdao.practice_checkins import PracticeCheckins
        from shiboken6 import delete

        before_midnight = date(2026, 12, 31)
        after_midnight = date(2027, 1, 1)
        historical = QDate(2026, 12, 30)
        new_day = QDate(2027, 1, 1)
        with TemporaryDirectory() as directory, patch('huarongdao.gui.date') as calendar:
            calendar.today.return_value = before_midnight
            window = MainWindow()
            folder = Path(directory)
            window.enable_progress(folder)
            checkins = PracticeCheckins(folder)
            checkins.mark(date(2026, 12, 29))
            checkins.mark(historical.toPython())
            picker = DailyPracticeCalendarDialog(window)
            try:
                picker.show()
                self.assertTrue(picker.date_limit_timer.isActive())
                self.assertEqual(picker.streaks.text(), tr(window.language, 'daily_checkin_streaks',
                                                           current=2, longest=2))
                picker.calendar.setSelectedDate(historical)
                calendar.today.return_value = after_midnight
                picker.date_limit_timer.timeout.emit()

                self.assertEqual(picker.calendar.maximumDate(), new_day)
                self.assertEqual(picker.day.maximumDate(), new_day)
                self.assertEqual(picker.calendar.selectedDate(), historical)
                self.assertEqual(picker.day.date(), historical)
                self.assertEqual(picker.streaks.text(), tr(window.language, 'daily_checkin_streaks',
                                                           current=0, longest=2))
                picker.calendar.setSelectedDate(new_day)
                with patch.object(window, '_open_practice') as start:
                    picker.start_practice()
                start.assert_called_once_with(daily=DailyChallengeSpec(after_midnight), dialog_parent=picker)

                picker.hide()
                self.assertFalse(picker.date_limit_timer.isActive())
                calendar.today.return_value = before_midnight
                picker.show()
                self.assertEqual(picker.calendar.selectedDate().toPython(), before_midnight)
                self.assertEqual(picker.day.date().toPython(), before_midnight)
                self.assertEqual(picker.calendar.maximumDate().toPython(), before_midnight)
                self.assertEqual(picker.day.maximumDate().toPython(), before_midnight)
            finally:
                delete(picker)
                window.close()

    def test_practice_calendar_recounts_month_when_local_date_moves(self):
        from PySide6.QtCore import QDate
        from huarongdao.gui import DailyPracticeCalendarDialog, MainWindow
        from huarongdao.practice_checkins import PracticeCheckins
        from shiboken6 import delete

        with TemporaryDirectory() as directory, patch('huarongdao.gui.date') as clock:
            clock.today.return_value = date(2027, 1, 3)
            folder = Path(directory)
            window = MainWindow()
            window.enable_progress(folder)
            records = PracticeCheckins(folder)
            for day in (1, 2, 3):
                records.mark(date(2027, 1, day))
            record = folder / 'practice-checkins-v1-2027-01.json'
            saved = record.read_bytes()
            picker = DailyPracticeCalendarDialog(window)
            try:
                picker.show()
                for day in (3, 1, 2, 3):
                    with self.subTest(day=day):
                        clock.today.return_value = date(2027, 1, day)
                        picker.date_limit_timer.timeout.emit()
                        self.assertEqual(picker.calendar.checked_dates,
                                         {QDate(2027, 1, item) for item in range(1, day + 1)})
                        self.assertIn(tr(window.language, 'daily_checkin_summary', count=day, days=31),
                                      picker.summary.text())
                        self.assertEqual(picker.streaks.text(),
                                         tr(window.language, 'daily_checkin_streaks', current=day, longest=day))
                        self.assertEqual(record.read_bytes(), saved)
            finally:
                delete(picker)
                window.close()

    def test_practice_calendar_reports_unreadable_streak_history_separately(self):
        from huarongdao.gui import DailyPracticeCalendarDialog, MainWindow
        from huarongdao.practice_checkins import PracticeCheckins
        from shiboken6 import delete

        today = date(2027, 1, 1)
        with TemporaryDirectory() as directory, patch('huarongdao.gui.date') as calendar:
            calendar.today.return_value = today
            folder = Path(directory)
            window = MainWindow()
            window.enable_progress(folder)
            records = PracticeCheckins(folder)
            records.mark(today)
            history = folder / 'practice-checkins-v1-2026-12.json'
            history.write_bytes(b'invalid')
            picker = DailyPracticeCalendarDialog(window)
            try:
                self.assertIn(tr(window.language, 'daily_checkin_summary', count=1, days=31),
                              picker.summary.text())
                self.assertEqual(picker.streaks.text(), tr(window.language, 'daily_checkin_streak_read_error'))
                self.assertEqual(history.read_bytes(), b'invalid')
            finally:
                delete(picker)
                window.close()

    def test_practice_calendar_marks_today_once_and_keeps_challenge_scores_separate(self):
        from PySide6.QtCore import QDate
        from huarongdao.challenge import DailyChallengeSpec
        from huarongdao.gui import DailyPracticeCalendarDialog, MainWindow, PracticePuzzleDialog
        from huarongdao.practice_checkins import PracticeCheckins
        from shiboken6 import delete

        today = date(2024, 2, 29)
        qt_today = QDate(2024, 2, 29)
        spec = DailyChallengeSpec(today)
        with TemporaryDirectory() as directory, patch('huarongdao.gui.date') as calendar:
            calendar.today.return_value = today
            folder = Path(directory)
            window = MainWindow()
            window.enable_progress(folder)
            try:
                checkins = PracticeCheckins(folder)
                scores = ChallengeRecords(folder, spec)
                self.assertTrue(window._start_challenge(spec))
                for move in shortest_path(spec.layout.positions):
                    index = index_for_solver_move(window.game.positions, move)
                    window._make_move(index, move.target % BOARD_W - move.source % BOARD_W,
                                      move.target // BOARD_W - move.source // BOARD_W, 1)
                self.assertTrue(window._challenge_saved)
                saved_scores = scores.path.read_bytes()
                window._leave_challenge()
                self.assertEqual(checkins.load_month(2024, 2), frozenset())

                def solve(practice):
                    for move in shortest_path(spec.layout.positions):
                        index = index_for_solver_move(practice.game.positions, move)
                        practice.move((index,), move.target % BOARD_W - move.source % BOARD_W,
                                      move.target // BOARD_W - move.source // BOARD_W, 1)
                    self.assertTrue(practice.game.finished)

                for args in ({'puzzle': spec.layout}, {'daily': spec}):
                    other = PracticePuzzleDialog(window, **args)
                    try:
                        if 'daily' in args:
                            calendar.today.return_value = today + timedelta(days=1)
                        solve(other)
                    finally:
                        calendar.today.return_value = today
                        delete(other)
                    self.assertFalse(checkins.load_month(2024, 2))

                picker = DailyPracticeCalendarDialog(window)
                try:
                    self.assertEqual(picker.calendar.checked_dates, set())
                    self.assertEqual(picker.streaks.text(), tr(window.language, 'daily_checkin_streaks',
                                                               current=0, longest=0))

                    def play(practice):
                        self.assertIsInstance(practice, PracticePuzzleDialog)
                        solve(practice)
                        self.assertIn(tr(window.language, 'daily_checkin_complete'), practice.status.text())
                        practice.reject()
                        return practice.result()

                    with patch.object(window, '_exec_preferences_dialog', side_effect=play):
                        picker.start_practice()
                        picker.start_practice()
                    self.assertEqual(checkins.load_month(2024, 2), {29})
                    self.assertEqual(picker.calendar.checked_dates, {qt_today})
                    self.assertIn(tr(window.language, 'daily_checkin_summary', count=1, days=29),
                                  picker.summary.text())
                    self.assertEqual(picker.streaks.text(), tr(window.language, 'daily_checkin_streaks',
                                                               current=1, longest=1))
                    picker.calendar.setCurrentPage(2024, 1)
                    self.assertFalse(picker.calendar.checked_dates)
                    self.assertEqual(picker.streaks.text(), tr(window.language, 'daily_checkin_streaks',
                                                               current=1, longest=1))
                    picker.go_today()
                    self.assertEqual(picker.calendar.checked_dates, {qt_today})
                finally:
                    delete(picker)
                self.assertEqual(scores.path.read_bytes(), saved_scores)
            finally:
                if window.challenge is not None:
                    window._leave_challenge()
                window.close()
            reopened = MainWindow()
            try:
                reopened.enable_progress(folder)
                picker = DailyPracticeCalendarDialog(reopened)
                try:
                    self.assertEqual(picker.calendar.checked_dates, {qt_today})
                finally:
                    delete(picker)
            finally:
                reopened.close()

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
