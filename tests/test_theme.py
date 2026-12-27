"""Red Cliffs resources, board/plaque geometry, and redesigned UI behavior."""
from pathlib import Path
import importlib.util
import unittest
from unittest.mock import patch
from huarongdao.theme import board_layout, plaque_geometry, normalize_dimming, normalize_board_opacity
from huarongdao.i18n import LANGUAGES, tr, selected_names

ROOT = Path(__file__).resolve().parents[1]


class ThemeTests(unittest.TestCase):
    def test_board_opacity_preferences(self):
        for value, expected in ((None,100), ('bad',100), ('55',55), (-20,0), (180,100), (0,0), (100,100)):
            self.assertEqual(normalize_board_opacity(value), expected)
        for language, _ in LANGUAGES:
            self.assertTrue(tr(language, 'board_opacity'))
            self.assertTrue(tr(language, 'board_opacity_help'))

    def test_scene_resource_is_valid_and_independent(self):
        from PySide6.QtGui import QImageReader

        path = ROOT / 'huarongdao/assets/red_cliffs.jpg'
        with path.open('rb') as source:
            source.seek(-2, 2)
            self.assertEqual(source.read(), b'\xff\xd9', 'Missing JPEG end marker')
        reader = QImageReader(str(path))
        reader.setDecideFormatFromContent(True)
        self.assertEqual(bytes(reader.format()), b'jpeg')
        image = reader.read()
        self.assertFalse(image.isNull(), reader.errorString())
        self.assertGreaterEqual(image.width(), 1200)
        self.assertGreaterEqual(image.height(), 800)

    def test_board_plaque_never_overlaps_or_leaves_play_area(self):
        for locale, _ in LANGUAGES:
            for width, height in ((500, 520), (527, 600), (660, 735), (1000, 900)):
                with self.subTest(locale=locale, size=(width, height)):
                    x, y, cell = board_layout(width, height, locale)
                    px, py, pw, ph = plaque_geometry(width, height, locale)
                    self.assertGreaterEqual(cell, 78)
                    self.assertGreaterEqual(x-24, 0)
                    self.assertGreaterEqual(y-66, 0)
                    self.assertLessEqual(y+5*cell+39, height)
                    self.assertGreater(px, x+4*cell+24)
                    self.assertLessEqual(px+pw, width)
                    self.assertGreaterEqual(py, 0)
                    self.assertLessEqual(py+ph, height)

    def test_english_plaque_uses_reserved_gutter_without_shrinking_board(self):
        for width, height in ((500, 520), (527, 600), (660, 735), (1000, 900)):
            x, y, cell = board_layout(width, height, 'en')
            px, py, pw, ph = plaque_geometry(width, height, 'en')
            self.assertEqual(pw, 112)
            self.assertGreaterEqual(pw - 16, 96)
            self.assertGreaterEqual(cell, 78)
            self.assertGreater(px, x + 4 * cell + 24)
            self.assertLessEqual(px + pw, width)
            self.assertEqual(plaque_geometry(width, height, 'zh-CN')[2], 74)

    def test_dimming_bounds_and_invalid_preferences(self):
        for value, expected in [(None,22), ('oops',22), ('45',45), (-20,0), (99,65), (float('inf'),22)]:
            self.assertEqual(normalize_dimming(value), expected)

    def test_new_controls_have_all_translations(self):
        for locale, _ in LANGUAGES:
            for key in ('settings','about','language_heading','background_dim','selection_heading','solution_heading','solution_idle'):
                self.assertTrue(tr(locale, key))


@unittest.skipUnless(importlib.util.find_spec('PySide6'), 'Requires PySide6 / Qt')
class ThemeGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_about_project_link_uses_theme_text_color(self):
        from PySide6.QtGui import QColor, QTextDocument
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QDialog, QLabel
        from huarongdao.gui import MainWindow
        win = MainWindow()
        def inspect(dialog):
            label = dialog.findChild(QLabel, 'aboutProjectLink')
            self.assertIsNotNone(label)
            self.assertTrue(label.openExternalLinks())
            self.assertTrue(label.textInteractionFlags() & Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
            doc = QTextDocument()
            doc.setHtml(label.text())
            fmt = doc.begin().begin().fragment().charFormat()
            self.assertTrue(fmt.isAnchor())
            self.assertEqual(fmt.anchorHref(), 'https://github.com/OrangePerfume/SanGuoHuaRongDao')
            self.assertEqual(fmt.foreground().color(), QColor('#62402B'))
            self.assertTrue(fmt.fontUnderline())
            return QDialog.DialogCode.Accepted
        try:
            with patch.object(win, '_exec_preferences_dialog', side_effect=inspect):
                win._open_about()
        finally:
            win.close()

    def test_default_collapsed_help_expands_without_changing_game(self):
        from huarongdao.gui import MainWindow
        win = MainWindow()
        try:
            win.show()
            self.app.processEvents()
            before = (win.game.positions, win.game.steps, win.game.running)
            self.assertFalse(win.help_toggle.isChecked())
            self.assertTrue(win.help_scroll.isHidden())
            win.help_toggle.click()
            self.app.processEvents()
            self.assertTrue(win.help_scroll.isVisible())
            self.assertGreater(win.help_scroll.viewport().height(),65)
            win.help_toggle.click()
            self.assertTrue(win.help_scroll.isHidden())
            self.assertEqual(before,(win.game.positions, win.game.steps, win.game.running))
        finally:
            win.close()

    def test_three_languages_selection_plaque_and_top_bar(self):
        from PySide6.QtGui import QFontMetrics
        from huarongdao.gui import MainWindow
        win = MainWindow()
        try:
            win.show()
            for locale,_ in LANGUAGES:
                win.set_language(locale,persist=False)
                for width,height in ((990,700),(1170,840)):
                    win.resize(width,height)
                    for selection in ((), (8,), (0,1), tuple(range(10))):
                        win.board._selected = set(selection)
                        win.board._emit_selection()
                        self.app.processEvents()
                        plaque = win.selected_info
                        self.assertEqual(plaque.toolTip(), tr(locale,'selection_prefix',names=selected_names(locale,selection)))
                        self.assertTrue(win.board.rect().contains(plaque.geometry()))
                        self.assertFalse(win.board._piece_rect(0).toAlignedRect().intersects(plaque.geometry()))
                        target, flags, text, f = plaque.text_layout()
                        bounds = QFontMetrics(f).boundingRect(target, flags, text)
                        self.assertLessEqual(bounds.height(),target.height()+2)
                        self.assertLessEqual(bounds.width(),target.width()+2)
                    for label in (win.title_label,win.subtitle_label):
                        self.assertFalse(label.wordWrap())
                        self.assertLessEqual(label.fontMetrics().horizontalAdvance(label.text()),label.contentsRect().width()+2)
                    self.assertEqual(win.side_scroll.horizontalScrollBar().maximum(),0)
                    self.assertTrue(win.settings_button.isVisible())
                    self.assertTrue(win.about_button.isVisible())
                    self.assertFalse(win.grab().isNull())
        finally:
            win.close()

    def test_english_plaque_fits_every_name_and_narrow_resize(self):
        from PySide6.QtGui import QFontMetrics
        from huarongdao.gui import MainWindow, SelectionPlaque
        win = MainWindow()
        try:
            win.set_language('en', persist=False)
            win.show()
            for size in ((990, 700), (1170, 840), (990, 700)):
                win.resize(*size)
                self.app.processEvents()
                for selection in ((), *((i,) for i in range(10)), (4, 5), tuple(range(10))):
                    with self.subTest(size=size, selection=selection):
                        win.board._selected = set(selection)
                        win.board._emit_selection()
                        plaque = win.selected_info
                        target, flags, text, f = plaque.text_layout()
                        self.assertEqual(plaque.toolTip(), plaque.text())
                        if len(selection) == 1:
                            self.assertIn(selected_names('en', selection), text)
                        for metrics in (QFontMetrics(f), QFontMetrics(f, plaque)):
                            bounds = metrics.boundingRect(target, flags, text)
                            self.assertLessEqual(bounds.width(), target.width(), text)
                            self.assertLessEqual(bounds.height(), target.height(), text)
            # Force a smaller-than-normal rectangle to exercise the former
            # unchecked 8pt limit, without changing production board geometry.
            plaque = SelectionPlaque(win.board)
            plaque.resize(54, 180)
            plaque.set_selection('en', 'Huang Zhong')
            target, flags, text, f = plaque.text_layout()
            bounds = QFontMetrics(f, plaque).boundingRect(target, flags, text)
            self.assertLessEqual(bounds.width(), target.width())
            self.assertLessEqual(bounds.height(), target.height())
            self.assertIn('Huang Zhong', text)
        finally:
            win.close()

    def test_header_text_fits_and_restores_size_after_resize(self):
        from PySide6.QtGui import QFontMetrics
        from huarongdao.gui import SingleLineTitle
        label = SingleLineTitle(tr('en', 'main_title'), 20, True)
        try:
            label.resize(413, 60)
            label.show()
            self.app.processEvents()
            narrow = label.font().pointSize()
            self.assertEqual(label.text(), tr('en', 'main_title'))
            self.assertFalse(label.wordWrap())
            for metrics in (QFontMetrics(label.font()), QFontMetrics(label.font(), label)):
                self.assertLessEqual(metrics.horizontalAdvance(label.text()), label.contentsRect().width())
            label.resize(1000, 60)
            self.app.processEvents()
            self.assertEqual(label.font().pointSize(), 20)
            self.assertGreaterEqual(label.font().pointSize(), narrow)
            label.resize(210, 60)
            self.app.processEvents()
            for locale, _ in LANGUAGES:
                for key, point, bold in (('main_title', 20, True), ('subtitle', 11, False)):
                    label.set_title(tr(locale, key), point, bold)
                    self.app.processEvents()
                    self.assertEqual(label.text(), tr(locale, key))
                    self.assertEqual(label.toolTip(), label.text())
                    self.assertFalse(label.wordWrap())
                    self.assertLessEqual(label.fontMetrics().horizontalAdvance(label.text()),
                                         label.contentsRect().width())
        finally:
            label.close()

    def test_board_surface_reveals_parent_without_fading_pieces(self):
        from PySide6.QtWidgets import QWidget
        from PySide6.QtGui import QColor, QPalette
        from huarongdao.gui import BoardWidget
        from huarongdao.model import GameModel
        parent = QWidget()
        parent.resize(660, 735)
        palette = parent.palette()
        backdrop = QColor('#1379A2')
        palette.setColor(QPalette.ColorRole.Window, backdrop)
        parent.setPalette(palette)
        parent.setAutoFillBackground(True)
        board = BoardWidget(GameModel(), parent)
        board.setGeometry(parent.rect())
        parent.show()
        try:
            self.app.processEvents()
            x, y, unit = board._layout()
            def sample(col, row):
                pix = parent.grab()
                return pix.toImage().pixelColor(round((x+col*unit)*pix.devicePixelRatio()),
                                                round((y+row*unit)*pix.devicePixelRatio()))
            # Classic layout has an empty cell at (1, 4), and Cao Cao at (1, 0).
            board.set_board_opacity(100)
            wood, piece = sample(1.5, 4.5), sample(1.5, .5)
            board.set_board_opacity(0)
            self.app.processEvents()
            self.assertNotEqual(wood, backdrop)
            self.assertEqual(sample(1.5, 4.5), backdrop)
            self.assertEqual(sample(1.5, .5), piece)
        finally:
            parent.close()

    def test_settings_cancel_and_apply_persist_without_reset(self):
        from PySide6.QtWidgets import QDialog, QSlider, QComboBox
        from huarongdao.gui import MainWindow
        win=MainWindow()
        keys=('ui/background_dim','ui/language','game/animation_speed','ui/board_opacity')
        before_settings={key:win.settings.value(key) for key in keys}
        try:
            win._make_move(8,1,0,1)
            before=(win.game.positions,win.game.steps,tuple(win.game.history))
            previous_dim=win.background_dim
            previous_language=win.language
            previous_speed=win.animation_speed
            previous_opacity=win.board_opacity
            def edit(dialog, accepted):
                dialog.findChild(QSlider, 'backgroundDimSlider').setValue(37)
                dialog.findChild(QSlider, 'boardOpacitySlider').setValue(42)
                self.assertEqual(win.board.board_opacity,42)
                for combo in dialog.findChildren(QComboBox):
                    self.assertEqual(combo.findData('en'), -1)
                    if combo.findData('fast')>=0: combo.setCurrentIndex(combo.findData('fast'))
                return QDialog.DialogCode.Accepted if accepted else QDialog.DialogCode.Rejected
            with patch.object(win,'_exec_preferences_dialog',side_effect=lambda dialog:edit(dialog,False)):
                win._open_settings()
            self.assertEqual(win.background_dim,previous_dim)
            self.assertEqual(win.board.board_opacity,previous_opacity)
            self.assertEqual(win.board_opacity,previous_opacity)
            self.assertEqual(win.animation_speed,previous_speed)
            self.assertEqual(win.language,previous_language)
            with patch.object(win,'_exec_preferences_dialog',side_effect=lambda dialog:edit(dialog,True)):
                win._open_settings()
            self.assertEqual(win.background_dim,37)
            self.assertEqual(win.board.board_opacity,42)
            self.assertEqual(int(win.settings.value('ui/board_opacity')),42)
            self.assertEqual(win.background.dim,37)
            self.assertEqual(win.language,previous_language)
            self.assertEqual(win.animation_speed,'fast')
            self.assertEqual(int(win.settings.value('ui/background_dim')),37)
            self.assertEqual(before,(win.game.positions,win.game.steps,tuple(win.game.history)))
        finally:
            for key,value in before_settings.items():
                if value is None: win.settings.remove(key)
                else: win.settings.setValue(key,value)
            win.settings.sync()
            win.close()
