"""V0.12 settings consolidation, themed table and campaign integration."""
import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from huarongdao.i18n import LANGUAGES, tr
from huarongdao.campaign import CampaignRecords, CampaignStatus
from huarongdao.achievements import AchievementStore
from test_challenge import solve


@unittest.skipUnless(importlib.util.find_spec('PySide6'), 'Requires PySide6 / Qt')
class AchievementCampaignGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_four_buttons_language_and_hidden_duplicate_speed(self):
        from huarongdao.gui import MainWindow
        win = MainWindow()
        try:
            for language, _ in LANGUAGES:
                win.set_language(language, persist=False)
                for size in ((990, 700), (1170, 840), (990, 700)):
                    win.resize(*size)
                    win.show()
                    win.set_help_expanded(True)
                    self.app.processEvents()
                    buttons = (win.stats_button, win.achievement_button, win.challenge_button, win.challenge_overview)
                    self.assertTrue(all(b.isVisible() for b in buttons))
                    self.assertEqual(len({b.height() for b in buttons}), 1)
                    self.assertEqual(len({b.font().pointSize() for b in buttons}), 1)
                    self.assertTrue(win.language_button.isVisible())
                    self.assertTrue(win.speed_combo.isHidden())
                    for scroll in (win.side_scroll, win.help_scroll):
                        self.assertEqual(scroll.horizontalScrollBar().maximum(), 0)
                        self.assertLessEqual(scroll.widget().width(), scroll.viewport().width())
                    for button in buttons:
                        rect, _, _, bounds = button.text_layout()
                        self.assertLessEqual(bounds.width(), rect.width(), button.text())
                        self.assertLessEqual(bounds.height(), rect.height(), button.text())
                        self.assertTrue(button.parentWidget().rect().contains(button.geometry()))
                    self.assertLessEqual(abs(buttons[0].width() - buttons[1].width()), 1)
        finally:
            win.close()

    def test_settings_single_combo_and_themed_compact_table(self):
        from PySide6.QtWidgets import QComboBox, QDialog, QSlider, QTableWidget
        from huarongdao.gui import MainWindow
        from huarongdao.dialog_theme import DIALOG_STYLE
        with TemporaryDirectory() as td:
            win = MainWindow()
            win.record_directory = Path(td)
            try:
                def inspect_settings(dialog):
                    combos = dialog.findChildren(QComboBox)
                    self.assertEqual(len(combos), 1)
                    self.assertEqual(combos[0].count(), 3)
                    self.assertEqual({slider.objectName() for slider in dialog.findChildren(QSlider)},
                                     {'backgroundDimSlider', 'boardOpacitySlider'})
                    self.assertEqual(dialog.styleSheet(), DIALOG_STYLE)
                    return QDialog.DialogCode.Rejected
                with patch.object(win, '_exec_preferences_dialog', side_effect=inspect_settings):
                    win._open_settings()
                def inspect_table(dialog):
                    table = dialog.findChild(QTableWidget)
                    self.assertEqual(table.rowCount(), 78)
                    self.assertEqual(table.verticalHeader().defaultSectionSize(), 42)
                    self.assertTrue(table.alternatingRowColors())
                    self.assertEqual(dialog.styleSheet(), DIALOG_STYLE)
                    return QDialog.DialogCode.Rejected
                with patch.object(win, '_exec_preferences_dialog', side_effect=inspect_table):
                    win._open_challenge_overview()
            finally:
                win.close()

    def test_campaign_completion_banner_clears_when_advancing_stage(self):
        from huarongdao.gui import MainWindow, CampaignDialog
        from huarongdao.core import BOARD_W, index_for_solver_move, shortest_path
        win = MainWindow()
        dialog = CampaignDialog(win, 'standard', False)
        try:
            dialog.clock.start()
            dialog.timer.start()
            game = dialog.campaign.session.game
            for move in shortest_path(game.positions):
                piece = index_for_solver_move(game.positions, move)
                dialog.move_group((piece,), move.target % BOARD_W - move.source % BOARD_W,
                                  move.target // BOARD_W - move.source // BOARD_W, 1)
            self.assertTrue(dialog.campaign.session.game.finished)
            self.assertTrue(dialog.board.win_banner_visible)
            animation = dialog.board._animation
            animation.setCurrentTime(animation.duration())
            dialog.advance()
            self.assertFalse(dialog.board.game.finished)
            self.assertFalse(dialog.board.win_banner_visible)
            self.assertFalse(dialog.board._win_banner_timer.isActive())
        finally:
            dialog.close()
            win.close()

    def test_campaign_completion_preserves_classic_and_unlocks_achievement(self):
        from huarongdao.gui import MainWindow, CampaignDialog
        with TemporaryDirectory() as td:
            win = MainWindow()
            win.enable_progress(Path(td))
            before = win.game.positions
            dialog = CampaignDialog(win, 'standard', True)
            try:
                for i in range(3):
                    dialog.clock.start()
                    dialog.timer.start()
                    dialog.move_group((999,), 1, 0, 1)
                    self.assertEqual(dialog.campaign.session.game.steps, 0)
                    solve(dialog.campaign.session)
                    dialog.refresh()
                    self.assertFalse(dialog.timer.isActive())
                    if i < 2:
                        dialog.advance()
                self.assertEqual(dialog.campaign.poll(), CampaignStatus.SUCCESS)
                self.assertTrue(dialog.saved)
                self.assertEqual(CampaignRecords(td, 'standard').load()['steps'], 248)
                self.assertIn('campaign', AchievementStore(td).load())
                self.assertEqual(win.game.positions, before)
                self.assertEqual(win.game.steps, 0)
                self.assertEqual(sum(r['wins'] for r in win.profile.stats.values()), 0)
                self.assertEqual(win.achievement_button.text(), tr(win.language, 'achievement_title'))
            finally:
                dialog.timer.stop()
                dialog.close()
                win.close()
