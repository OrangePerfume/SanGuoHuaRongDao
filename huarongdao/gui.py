"""三国华容道桌面界面：彩色木纹棋盘与人物画像。"""
from __future__ import annotations

import math
import time
from collections.abc import Callable
from contextlib import contextmanager
from datetime import date, datetime
from html import escape
from pathlib import Path

from PySide6.QtCore import (
    QEasingCurve, QEvent, QPointF, QRect, QRectF, QSize, Qt, QTimer, QVariantAnimation, Signal,
    QSettings, QSignalBlocker, QStandardPaths, QLockFile, QUrl, QDate, QLocale,
)
from PySide6.QtGui import (
    QBrush, QColor, QFont, QFontMetrics, QIcon, QKeySequence, QLinearGradient,
    QAction, QActionGroup, QPainter, QPainterPath, QPen, QPixmap, QShortcut, QDesktopServices, QTextCharFormat,
)
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QMainWindow, QMessageBox,
    QMenu, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
    QDialog, QDialogButtonBox, QFormLayout, QSlider, QGridLayout, QProgressBar,
    QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView,
    QStyle, QStyleOptionButton, QStylePainter, QTabWidget, QLineEdit, QDateEdit, QCalendarWidget,
)

from . import __version__
from .dialog_theme import DIALOG_STYLE
from .achievements import ACHIEVEMENTS, AchievementStore, achievement_progress, partition_unlocks
from .campaign import CAMPAIGN_PUZZLES, CampaignSession, CampaignRecords, CampaignStatus
from .core import (BOARD_W, BOARD_H, PIECES, display_hint_rectangles,
                   occupied_by, shifted_group, target_for_click, destination_footprints)
from .model import GameModel
from .challenge import (
    AVAILABLE_MODES, DIFFICULTIES, ChallengeSession, ChallengeSpec, DailyChallengeSpec,
    difficulties_for, stars_for,
)
from .challenge_records import ChallengeRecords, InvalidChallengeRecord
from .challenge_ui import (
    PreparationClock, archive_invalid_record, daily_streaks, invalid_record_version, read_challenge_overview, read_daily_overview,
)
from .generated_puzzles import difficulty_for_steps, practice_code, puzzle_from_practice_code, random_puzzle
from .hint import NextMove, next_move, format_hint
from .motion import ANIMATION_DURATIONS_MS, MotionTrack
from .records import RecordStore
from .replay import InvalidReplay, ReplayEvidence, classic_replay
from .replay_ui import ReplayDialog
from .progress import InvalidProgress, Profile, ProgressConflict, ProgressStore
from .profile_transfer import (
    ARCHIVE_SUFFIX, MAX_LABEL_LENGTH, ImportPreview, LocalProfilePreview, active_record_directory,
    copy_local_profile, export_local_profile, export_profile, import_profile, local_profiles,
    normalize_profile_label, preview_local_profile, profile_label, rename_local_profile, rename_profile, save_profile_copy,
    set_local_profile_archived,
)
from .profile_switch import ProfileSwitchDialog
from .practice_checkins import PracticeCheckins
from .puzzles import PUZZLES, Puzzle
from .theme import board_layout, plaque_geometry, normalize_dimming, normalize_board_opacity
from .i18n import LANGUAGES, HELP_IDS, DEFAULT_LANGUAGE, normalize_language, piece_name, selected_names, tr

ASSETS = Path(__file__).resolve().parent / "assets"
PORTRAITS = [
    "caocao", "guanyu", "zhangfei", "zhaoyun", "machao", "huangzhong",
    "soldier", "soldier", "soldier", "soldier",
]
BORDERS = [
    "#E8B468", "#CBA36E", "#CF8C59", "#82B6C9", "#79A8D0", "#C9A15F",
    "#AE9B80", "#AE9B80", "#AE9B80", "#AE9B80",
]
TINTS = [
    "#A93A33", "#426B4D", "#8D4D34", "#477A9A", "#456986", "#8F6B33",
    "#71533C", "#71533C", "#71533C", "#71533C",
]


def c(hexcode: str, alpha: int | None = None) -> QColor:
    color = QColor(hexcode)
    if alpha is not None:
        color.setAlpha(alpha)
    return color


def font(point: int, bold: bool = False, serif: bool = False) -> QFont:
    f = QFont("Microsoft YaHei UI" if not serif else "Microsoft YaHei", point)
    f.setWeight(QFont.Weight.DemiBold if bold else QFont.Weight.Normal)
    return f


def wrap_to_available_width(label: QLabel) -> None:
    """Let translated labels wrap to the layout width, not widen a scroll panel.

    Preserve QLabel's height-for-width flag so layouts reserve enough vertical
    space for wrapped lines. Non-text controls keep their natural minimum size.
    """
    label.setWordWrap(True)
    policy = label.sizePolicy()
    policy.setHorizontalPolicy(QSizePolicy.Policy.Ignored)
    policy.setHeightForWidth(True)
    label.setSizePolicy(policy)
    label.setMinimumWidth(0)


class SingleLineTitle(QLabel):
    """Fit complete header text to its actual width, without wrapping or eliding."""
    def __init__(self, text: str, point: int, bold: bool = False):
        super().__init__(text)
        self._preferred_font = font(point, bold)
        self._fitting = False
        self.setWordWrap(False)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setFont(self._preferred_font)
        self.setToolTip(text)

    def set_title(self, text: str, point: int, bold: bool = False) -> None:
        self._preferred_font = font(point, bold)
        self.setText(text)
        self.setToolTip(text)
        self._fit_text()

    def setText(self, text: str) -> None:
        if text != self.text():
            super().setText(text)
            self.setToolTip(text)
            self._fit_text()

    def _fit_text(self) -> None:
        if not hasattr(self, '_preferred_font') or self._fitting:
            return
        available = self.contentsRect().width() - 2 * self.margin()
        if available <= 0:
            return
        self._fitting = True
        try:
            text = self.text()
            # Allow for glyph overhang and rounding at non-integral DPI.
            budget = max(1, available - 2)
            candidate = QFont(self._preferred_font)
            for point in range(self._preferred_font.pointSize(), 0, -1):
                candidate.setPointSize(point)
                metrics = (QFontMetrics(candidate), QFontMetrics(candidate, self))
                if all(max(m.horizontalAdvance(text), m.boundingRect(text).width()) <= budget
                       for m in metrics):
                    break
            if self.font() != candidate:
                self.setFont(candidate)
        finally:
            self._fitting = False

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit_text()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._fit_text()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange,
                            QEvent.Type.DevicePixelRatioChange):
            self._fit_text()


def image_fill(painter: QPainter, pixmap: QPixmap, dest: QRectF, bias_y: float = 0.5) -> None:
    if pixmap.isNull() or dest.isEmpty():
        return
    source_w, source_h = pixmap.width(), pixmap.height()
    target_aspect = dest.width() / dest.height()
    source_aspect = source_w / source_h
    if source_aspect >= target_aspect:
        crop_width = source_h * target_aspect
        source = QRectF((source_w - crop_width) / 2, 0, crop_width, source_h)
    else:
        crop_height = source_w / target_aspect
        source = QRectF(0, (source_h - crop_height) * bias_y, source_w, crop_height)
    painter.drawPixmap(dest, pixmap, source)


class BoardWidget(QWidget):
    WIN_BANNER_MS = 5000

    move_requested = Signal(int, int, int, int)
    group_move_requested = Signal(object, int, int, int)
    selection_changed = Signal(str)
    animation_settled = Signal()

    def __init__(self, game: GameModel, parent: QWidget | None = None):
        super().__init__(parent)
        self.game = game
        self.language = DEFAULT_LANGUAGE
        self.title_key: str | None = None
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setMinimumSize(500, 520)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._images = [QPixmap(str(ASSETS / "portraits" / f"{name}.png")) for name in PORTRAITS]
        self._board = QPixmap(str(ASSETS / "wood_board.jpg"))
        self.board_opacity = 100
        self.selection_plaque = None
        self.compact_playback = False
        self._selected: set[int] = set()
        self.solution_hint: NextMove | None = None
        # 仅在主动选择目标时显示绿色完整棋子落点；移动成功后不再残留。
        self._targets_visible = False
        self._pressed_pos: QPointF | None = None
        self._pressed_index: int | None = None
        self._preview: dict[int, int] | None = None
        self._motion = MotionTrack()
        self.challenge_budget: int | None = None
        self._speed = "normal"
        self._animation = QVariantAnimation(self)
        # Qt requires explicit interpolation endpoints; without them the
        # valueChanged signal need not fire for the intended 0..1 transition.
        self._animation.setStartValue(0.0)
        self._animation.setEndValue(1.0)
        self._animation.setDuration(ANIMATION_DURATIONS_MS[self._speed])
        self._animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._animation.valueChanged.connect(self._frame)
        self._animation.finished.connect(self._end_animation)
        # The celebration is transient UI state, not part of the saved game.
        self._win_banner_game: GameModel | None = None
        self._win_banner_deadline = 0.0
        self._win_banner_timer = QTimer(self)
        self._win_banner_timer.setSingleShot(True)
        self._win_banner_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._win_banner_timer.setInterval(self.WIN_BANNER_MS)
        self._win_banner_timer.timeout.connect(self.clear_win_banner)

    def set_board_opacity(self, value: object) -> None:
        opacity = normalize_board_opacity(value)
        if self.board_opacity != opacity:
            self.board_opacity = opacity
            self.update()

    def sizeHint(self) -> QSize:
        return QSize(660, 735)

    def _layout(self) -> tuple[float, float, float]:
        # 棋盘主体为 4×5；保留上方标题和下方出口铭牌。
        return board_layout(self.width(), self.height(), self.language,
                            reserve_selection=not self.compact_playback)

    def position_selection_plaque(self) -> None:
        plaque = self.selection_plaque
        if plaque is None:
            return
        plaque.setGeometry(*plaque_geometry(self.width(), self.height(), self.language))
        plaque.raise_()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.position_selection_plaque()

    _PIECE_INSET = 3.0

    def _rect_at(self, index: int, x: float, y: float,
                 layout: tuple[float, float, float] | None = None) -> QRectF:
        x0, y0, unit = self._layout() if layout is None else layout
        piece = PIECES[index]
        inset = self._PIECE_INSET
        return QRectF(x0 + x * unit + inset, y0 + y * unit + inset,
                      piece.w * unit - 2 * inset, piece.h * unit - 2 * inset)

    def _piece_rect(self, index: int, positions: tuple[int, ...] | None = None,
                    layout: tuple[float, float, float] | None = None) -> QRectF:
        pos = (self.game.positions if positions is None else positions)[index]
        return self._rect_at(index, pos % BOARD_W, pos // BOARD_W, layout)

    def _hint_rects(self) -> tuple[QRectF, ...]:
        """同方向重叠终点合并为连续矩形，不重复描边或填充。"""
        if not self._selected or not self._targets_visible or self.game.paused or self.game.finished:
            return ()
        x0, y0, unit = self._layout()
        if self.challenge_budget is not None:
            indices = tuple(sorted(self._selected))
            rects = tuple(dict.fromkeys((x, y, w, h)
                for dest, footprints in destination_footprints(self.game.positions, indices)
                if dest.amount * len(indices) <= self.challenge_budget
                for _, x, y, w, h in footprints))
        else:
            rects = display_hint_rectangles(self.game.positions, tuple(sorted(self._selected)))
        return tuple(
            QRectF(x0 + cx * unit + 7, y0 + cy * unit + 7,
                   width * unit - 14, height * unit - 14)
            for cx, cy, width, height in rects
        )

    def _displayed_piece_rect(self, index: int,
                              layout: tuple[float, float, float] | None = None) -> QRectF:
        """The current animated rectangle, shared by painting and hit testing."""
        x, y = self._motion.displayed(index, self.game.positions)
        return self._rect_at(index, x, y, layout)

    def _at(self, point: QPointF) -> int | None:
        layout = self._layout()
        rects = [(i, self._displayed_piece_rect(i, layout))
                 for i in reversed(range(len(PIECES)))]
        # Actual piece bodies take precedence over any other piece's margin.
        # In an overlap, the later-painted body is the visible top piece.
        for index, rect in rects:
            if rect.contains(point):
                return index
        # Restore the original full-cell hit area for a stationary piece;
        # moving pieces carry the same small margin with their visual position.
        inset = self._PIECE_INSET
        for index, rect in rects:
            area = rect.adjusted(-inset, -inset, inset, inset)
            if (area.left() <= point.x() < area.right()
                    and area.top() <= point.y() < area.bottom()):
                return index
        return None

    def _empty_target_cell(self, point: QPointF) -> tuple[int, int] | None:
        """A click destination must be both visually and logically empty."""
        x0, y0, unit = self._layout()
        cx = math.floor((point.x() - x0) / unit)
        cy = math.floor((point.y() - y0) / unit)
        if not (0 <= cx < BOARD_W and 0 <= cy < BOARD_H):
            return None
        if (occupied_by(self.game.positions, cx, cy) is not None
                or self._at(point) is not None):
            return None
        return cx, cy

    @property
    def animation_duration_ms(self) -> int:
        return ANIMATION_DURATIONS_MS[self._speed]

    def set_animation_speed(self, speed: str) -> None:
        if speed not in ANIMATION_DURATIONS_MS:
            raise ValueError(f"unsupported animation speed: {speed}")
        # Changing preferences during motion must not cause an instantaneous
        # progress jump.  The current frame is the new start of the animation.
        moving = bool(self._motion.starts) and self._motion.progress < 1.0
        if moving:
            before = {i: self.game.positions[i] for i in self._motion.starts}
            self._motion.retarget(before, self.game.positions)
            self._animation.stop()
        self._speed = speed
        self._animation.setDuration(self.animation_duration_ms)
        if moving and self._motion.starts:
            self._animation.start()
        elif moving:
            self.animation_settled.emit()
        self.update()

    def _frame(self, value: object) -> None:
        self._motion.set_progress(float(value))
        self.update()

    def _end_animation(self) -> None:
        self._motion.complete()
        self.update()
        self.animation_settled.emit()

    @property
    def win_banner_visible(self) -> bool:
        # The monotonic deadline also prevents repainting an expired banner
        # when a delayed Qt event loop has not processed the timeout yet.
        return (self._win_banner_game is self.game and self.game.finished
                and time.monotonic() < self._win_banner_deadline)

    def _show_win_banner(self) -> None:
        self._win_banner_game = self.game
        self._win_banner_deadline = time.monotonic() + self.WIN_BANNER_MS / 1000
        self._win_banner_timer.start()
        self.update()

    def clear_win_banner(self) -> None:
        was_shown = self._win_banner_game is not None
        self._win_banner_timer.stop()
        self._win_banner_game = None
        self._win_banner_deadline = 0.0
        if was_shown:
            self.update()

    def animate(self, index: int, original_pos: int, *, completed: bool = False) -> None:
        self.animate_group({index: original_pos}, completed=completed)

    def animate_group(self, original_positions: dict[int, int], *, completed: bool = False) -> None:
        # Only a successful player move can request a new celebration.
        if completed and self.game.finished:
            self._show_win_banner()
        else:
            self.clear_win_banner()
        active = self._motion.retarget(original_positions, self.game.positions)
        self._animation.stop()
        if active:
            self._animation.start()
        self.update()
        if not active:
            self.animation_settled.emit()

    def clear_animation(self) -> None:
        self.clear_win_banner()
        self._animation.stop()
        self._motion.complete()
        self._pressed_index = None
        self._pressed_pos = None
        self._preview = None
        self.update()
        self.animation_settled.emit()

    def clear_selection(self) -> None:
        self._selected.clear()
        self._emit_selection()

    def hide_targets(self) -> None:
        """成功移动后关闭落点提示；键盘操作仍可保留当前棋子选择。"""
        self._targets_visible = False
        self.update()

    def set_language(self, language: str) -> None:
        self.language = normalize_language(language)
        self.position_selection_plaque()
        # A language change must not reopen hints hidden by keyboard movement.
        self.selection_changed.emit(selected_names(self.language, tuple(sorted(self._selected))))
        self.update()

    def _emit_selection(self) -> None:
        self._targets_visible = bool(self._selected)
        self.selection_changed.emit(selected_names(self.language, tuple(sorted(self._selected))))
        self.update()

    def _request_move(self, dx: int, dy: int, count: int) -> None:
        indices = tuple(sorted(self._selected))
        if self.challenge_budget is not None and indices:
            count = min(count, self.challenge_budget // len(indices))
        if count <= 0:
            return
        if len(indices) == 1:
            self.move_requested.emit(indices[0], dx, dy, count)
        elif len(indices) > 1:
            self.group_move_requested.emit(indices, dx, dy, count)

    def _draw_piece(self, painter: QPainter, i: int, rect: QRectF, selected: bool = False) -> None:
        painter.save()
        shadow = QRectF(rect).translated(1.7, 3.5)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(c("#0E0805", 120))
        painter.drawRoundedRect(shadow, 9, 9)
        painter.setBrush(c(BORDERS[i] if selected else "#39241A"))
        painter.setPen(QPen(c("#25150C"), 1.2))
        painter.drawRoundedRect(rect, 8, 8)
        interior = rect.adjusted(4, 4, -4, -4)
        path = QPainterPath()
        path.addRoundedRect(interior, 5, 5)
        painter.setClipPath(path)
        painter.fillRect(interior, c(TINTS[i]))
        art_height = max(18, interior.height() - min(33, interior.height() * 0.31))
        art_rect = QRectF(interior.left(), interior.top(), interior.width(), art_height + 6)
        image_fill(painter, self._images[i], art_rect, bias_y=0.31 if PIECES[i].h == 1 else 0.47)
        # 顶部暖光，底部姓名牌更清晰。
        sunlight = QLinearGradient(art_rect.topLeft(), art_rect.bottomLeft())
        sunlight.setColorAt(0, c("#F6D6A0", 35))
        sunlight.setColorAt(1, c(TINTS[i], 95))
        painter.fillRect(art_rect, sunlight)
        tag_h = min(32, max(21, interior.height() * 0.26))
        tag = QRectF(interior.left(), interior.bottom()-tag_h, interior.width(), tag_h+1)
        label_grad = QLinearGradient(tag.topLeft(), tag.bottomLeft())
        label_grad.setColorAt(0, c("#3C2318", 218))
        label_grad.setColorAt(1, c("#21130D", 253))
        painter.fillRect(tag, label_grad)
        painter.setPen(QPen(c("#E8BE73", 155), 1))
        painter.drawLine(tag.topLeft(), tag.topRight())
        painter.setPen(c("#F9E4B8"))
        label_size = 11 if PIECES[i].w == 1 else 16
        if PIECES[i].w == 1 and PIECES[i].h == 1:
            label_size = 12
        name = piece_name(self.language, i, tile=True)
        painter.setFont(font(label_size, True))
        # English labels may be longer than CJK names. Fit the wooden nameplate
        # rather than clipping a general's name or creating a second text row.
        while painter.fontMetrics().horizontalAdvance(name) > tag.width() - 7 and label_size > 8:
            label_size -= 1
            painter.setFont(font(label_size, True))
        if self.compact_playback and painter.fontMetrics().horizontalAdvance(name) > tag.width() - 7:
            if ' ' in name and PIECES[i].h > 1:
                name = name.replace(' ', '\n', 1)
            lines = name.splitlines()
            while (max(painter.fontMetrics().horizontalAdvance(line) for line in lines) > tag.width() - 4
                   or painter.fontMetrics().height()*len(lines) > tag.height()) and label_size > 5:
                label_size -= 1
                painter.setFont(font(label_size, True))
        painter.drawText(tag, Qt.AlignmentFlag.AlignCenter, name)
        painter.setClipping(False)
        # 细致的金属内框（选中时发亮）
        painter.setPen(QPen(c("#F3C878" if selected else "#C79656", 230), 1.5))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(rect.adjusted(2.1, 2.1, -2.1, -2.1), 7, 7)
        # Gold rim, no pulsing or flashing; selection stays separate from hints.
        if selected:
            painter.setPen(QPen(c('#F8BD36'), 3))
            painter.drawRoundedRect(rect.adjusted(1.5, 1.5, -1.5, -1.5), 8, 8)
            painter.setPen(QPen(c("#FFF1B2"), 2.5))
            for sx in [1, -1]:
                for sy in [1, -1]:
                    cx = rect.left()+8 if sx==1 else rect.right()-8
                    cy = rect.top()+8 if sy==1 else rect.bottom()-8
                    painter.drawLine(QPointF(cx,cy), QPointF(cx+sx*5,cy))
                    painter.drawLine(QPointF(cx,cy), QPointF(cx,cy+sy*5))
        painter.restore()

    def position_thumbnail(self, positions: tuple[int, ...]) -> QPixmap:
        """Render only the saved positions, independent of selection, motion and pause overlays."""
        unit, border = 96, 12
        width, height = BOARD_W * unit, BOARD_H * unit
        image = QPixmap(width + border * 2, height + border * 2)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.setBrush(c('#492916'))
            painter.setPen(QPen(c('#C79656'), 3))
            painter.drawRoundedRect(QRectF(image.rect()).adjusted(2, 2, -2, -2), 13, 13)
            image_fill(painter, self._board, QRectF(border, border, width, height))
            for i in range(len(PIECES)):
                self._draw_piece(painter, i, self._piece_rect(i, positions, (border, border, unit)))
            painter.fillRect(border + unit, border + height, 2 * unit, border - 2, c('#EBC37C'))
        finally:
            painter.end()
        image.setDevicePixelRatio(2)
        return image

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        # Keep the battlefield visible around the independently painted board.
        x0, y0, unit = self._layout()
        frame = QRectF(x0-24, y0-24, unit*4+48, unit*5+48)
        board_rect = QRectF(x0,y0,4*unit,5*unit)
        painter.save()
        if self.board_opacity < 100:
            # Cut the play area out of opaque frame and shadow layers.
            exterior = QPainterPath()
            exterior.addRect(QRectF(self.rect()))
            opening = QPainterPath()
            opening.addRect(board_rect)
            painter.setClipPath(exterior.subtracted(opening), Qt.ClipOperation.IntersectClip)
        painter.setBrush(c("#120B07", 160))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(frame.translated(5,8), 16,16)
        painter.setBrush(c("#492916"))
        painter.setPen(QPen(c("#DAB06C"), 3))
        painter.drawRoundedRect(frame, 15,15)
        inner_frame = frame.adjusted(11,11,-11,-11)
        painter.setPen(QPen(c("#8D5527"), 3))
        painter.setBrush(c("#3A2114"))
        painter.drawRoundedRect(inner_frame, 7,7)
        painter.restore()
        painter.save()
        painter.setOpacity(self.board_opacity / 100)
        image_fill(painter,self._board,board_rect)
        painter.fillRect(board_rect,c("#3B2110",35))
        painter.restore()
        painter.setPen(QPen(c("#3C2114", 76), 1))
        for gx in range(1,4):
            px = x0+gx*unit
            painter.drawLine(QPointF(px,y0),QPointF(px,y0+5*unit))
        for gy in range(1,5):
            py = y0+gy*unit
            painter.drawLine(QPointF(x0,py),QPointF(x0+4*unit,py))
        # 上方标题牌
        title_rect = QRectF(x0, max(8,y0-66), unit*4, 31)
        plaque_rect = title_rect.adjusted(-10, -5, 10, 8)
        painter.setBrush(c('#432415'))
        painter.setPen(QPen(c('#E2B76D'), 2.5))
        painter.drawRoundedRect(plaque_rect, 10, 10)
        painter.setPen(c("#F1D7A3"))
        painter.setFont(font(13 if self.language == 'en' else 15, True))
        title_key = self.title_key or ("board_title" if self.game.puzzle_id == "classic"
                                       else "puzzle_" + self.game.puzzle_id)
        title = tr(self.language, title_key)
        if self.compact_playback:
            size = painter.font().pointSize()
            while painter.fontMetrics().horizontalAdvance(title) > title_rect.width()-4 and size > 8:
                size -= 1
                painter.setFont(font(size, True))
        painter.drawText(title_rect, Qt.AlignmentFlag.AlignCenter, title)
        # 底部出口：两格宽位置
        exit_rect = QRectF(x0+unit, y0+5*unit+12, 2*unit, 27)
        if self.compact_playback:
            extra = max(0, (145 - exit_rect.width()) / 2)
            exit_rect.adjust(-extra, 0, extra, 0)
        painter.setBrush(c("#D4A15C"))
        painter.setPen(QPen(c("#72411F"),2))
        painter.drawRoundedRect(exit_rect,5,5)
        painter.setPen(c("#512A17"))
        painter.setFont(font(12,True))
        painter.drawText(exit_rect, Qt.AlignmentFlag.AlignCenter, tr(self.language, "board_exit"))
        # 多选同步动画与多棋子预览；不改变逻辑状态。
        layout = (x0, y0, unit)
        for i in range(len(PIECES)):
            rect = self._displayed_piece_rect(i, layout)
            if self._preview is not None and i in self._preview:
                ghost = list(self.game.positions)
                ghost[i] = self._preview[i]
                painter.setOpacity(0.30)
                self._draw_piece(painter, i, rect, True)
                painter.setOpacity(1.0)
                rect = self._piece_rect(i, tuple(ghost), layout)
            self._draw_piece(painter, i, rect, i in self._selected)
        # 同方向重叠落点先合并，再统一填充和描边，避免中间颜色加深。
        for hint in self._hint_rects():
            painter.setBrush(c('#8CC786', 65))
            painter.setPen(QPen(c('#D8F0B4', 215), 2.2))
            painter.drawRoundedRect(hint, 9, 9)
        if self.solution_hint is not None and not self.game.paused and not self.game.finished:
            # An advisory outline, separate from the normal green destinations.
            rect = self._displayed_piece_rect(self.solution_hint.piece, layout)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(c('#2F1C12'), 6))
            painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 9, 9)
            painter.setPen(QPen(c('#FFD66B'), 3, Qt.PenStyle.DashLine))
            painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 9, 9)
        if self.game.paused:
            painter.fillRect(board_rect,c("#120B08",188))
            painter.setPen(c("#F2D6A0"))
            painter.setFont(font(28,True))
            painter.drawText(board_rect, Qt.AlignmentFlag.AlignCenter, tr(self.language, "board_pause"))
        if self.win_banner_visible:
            painter.setBrush(c("#1A3929",228))
            plaque=QRectF(x0+unit*.35,y0+unit*2.15,unit*3.3,unit*.75)
            painter.setPen(QPen(c("#E8CA88"),2))
            painter.drawRoundedRect(plaque,12,12)
            painter.setPen(c("#FFE9B6"))
            painter.setFont(font(20,True))
            painter.setFont(font(14 if self.language == 'en' else 20, True))
            painter.drawText(plaque, Qt.AlignmentFlag.AlignCenter, tr(self.language, "board_win"))
        painter.end()

    def _drag_direction(self, delta: QPointF) -> tuple[int,int,int] | None:
        _,_,unit=self._layout()
        if max(abs(delta.x()),abs(delta.y())) < unit*0.24:
            return None
        if abs(delta.x()) > abs(delta.y()):
            return (1 if delta.x()>0 else -1,0,max(1,round(abs(delta.x())/unit)))
        return (0,1 if delta.y()>0 else -1,max(1,round(abs(delta.y())/unit)))

    def mousePressEvent(self,event) -> None:
        if self.game.paused or self.game.finished:
            return
        self.setFocus()
        if event.button() == Qt.MouseButton.RightButton:
            self.clear_selection()
            self.clear_animation()
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        index = self._at(event.position())
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            # Ctrl + 点击：逐个加入或移出选择，不影响棋局状态。
            if index is not None:
                if index in self._selected:
                    self._selected.remove(index)
                else:
                    self._selected.add(index)
                self._emit_selection()
            self._pressed_pos = None
            self._pressed_index = None
            self._preview = None
            return
        # A visually vacant but logically occupied destination is not an
        # empty-cell gesture, even if the board changes before mouse release.
        if index is None and self._empty_target_cell(event.position()) is None:
            self._pressed_pos = None
            self._pressed_index = None
            self._preview = None
            self.update()
            return
        self._pressed_pos = event.position()
        self._pressed_index = index
        self._preview = None
        if index is not None:
            if index not in self._selected:
                self._selected = {index}
            # 再次点击已选棋子，也应重新显示可达格。
            self._emit_selection()
        self.update()

    def mouseMoveEvent(self,event) -> None:
        if self._pressed_pos is None or self._pressed_index is None or self.game.paused:
            return
        direction = self._drag_direction(event.position()-self._pressed_pos)
        self._preview = None
        if direction is not None:
            dx, dy, count = direction
            indices = tuple(sorted(self._selected))
            candidate = self.game.positions
            if self.challenge_budget is not None and indices:
                count = min(count, self.challenge_budget // len(indices))
            for _ in range(count):
                next_state = shifted_group(candidate, indices, dx, dy)
                if next_state is None:
                    break
                candidate = next_state
            if candidate != self.game.positions:
                self._preview = {i: candidate[i] for i in indices}
        self.update()

    def mouseReleaseEvent(self,event) -> None:
        if event.button() != Qt.MouseButton.LeftButton or self._pressed_pos is None:
            return
        direction = self._drag_direction(event.position() - self._pressed_pos)
        original = self.game.positions
        if self._pressed_index is not None:
            if direction is not None:
                self._request_move(*direction)
            else:
                # 单击已有多选组员，切换回单选；拖动则保留组成员。
                self._selected = {self._pressed_index}
                self._emit_selection()
        elif direction is None and self._selected:
            # Recheck the target: an animation may have moved a visible piece
            # under the pointer since the press. The core still owns legality.
            cell = self._empty_target_cell(event.position())
            if cell is not None:
                move = target_for_click(self.game.positions, tuple(sorted(self._selected)), *cell)
                if move is not None and (self.challenge_budget is None or
                        move[2] * len(self._selected) <= self.challenge_budget):
                    self._request_move(*move)
        # 仅在实际发生位移后取消选择；无效目标不打断操作。
        if self.game.positions != original:
            self.clear_selection()
        self._pressed_pos = None
        self._pressed_index = None
        self._preview = None
        self.update()

    def keyPressEvent(self,event) -> None:
        if self.game.paused or self.game.finished:
            super().keyPressEvent(event)
            return
        key = event.key()
        if key == Qt.Key.Key_Escape:
            self.clear_selection()
            event.accept()
            return
        if (key in (Qt.Key.Key_Q, Qt.Key.Key_E)
                and event.modifiers() == Qt.KeyboardModifier.NoModifier):
            # Q/E select pieces; Tab and Shift+Tab retain normal focus navigation.
            increment = -1 if key == Qt.Key.Key_Q else 1
            previous = (next(iter(self._selected)) if len(self._selected) == 1
                        else (-1 if increment == 1 else 0))
            self._selected = {(previous + increment) % len(PIECES)}
            self._emit_selection()
            event.accept()
            return
        direction = {
            Qt.Key.Key_Left:(-1,0), Qt.Key.Key_A:(-1,0),
            Qt.Key.Key_Right:(1,0), Qt.Key.Key_D:(1,0),
            Qt.Key.Key_Up:(0,-1), Qt.Key.Key_W:(0,-1),
            Qt.Key.Key_Down:(0,1), Qt.Key.Key_S:(0,1),
        }.get(key)
        if direction and self._selected:
            self._request_move(*direction, 1)
            event.accept()
            return
        super().keyPressEvent(event)

    def wheelEvent(self,event) -> None:
        # 华容道不使用滚轮移动，以免与系统滚动误操作。
        event.ignore()


class SelectionPlaque(QLabel):
    """Compact red-and-gold text plaque; English is never letter-stacked."""
    def __init__(self, parent):
        super().__init__(parent)
        self.language = DEFAULT_LANGUAGE
        self.names = ''
        self.setWordWrap(True)
        self.setFont(font(10, True))
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def set_selection(self, language, names):
        self.language, self.names = language, names
        self.setText(tr(language, 'selection_prefix', names=names))
        self.setToolTip(self.text())
        self.setAccessibleName(self.text())
        self.update()

    def display_text(self) -> str:
        heading = tr(self.language, 'selection_heading')
        if self.language != 'en' and len(self.names) <= 3:
            return '\n'.join(heading) + '\n\n' + '\n'.join(self.names)
        # Full names remain accessible and available as a tooltip. Limit only
        # the painted multi-selection text to keep the board area spacious.
        names = self.names.split(' · ', 1)[0] if len(self.names) > 22 else self.names
        return heading + '\n\n' + names

    def text_layout(self):
        horizontal_inset = 8 if self.language == 'en' else 10
        target = self.rect().adjusted(horizontal_inset, 12, -horizontal_inset, -12)
        flags = Qt.AlignmentFlag.AlignCenter.value | Qt.TextFlag.TextWordWrap.value
        text = self.display_text()
        start = 15 if self.language != 'en' and len(self.names) <= 3 else 11
        # Qt's word-wrap does not break an overwide word. Check the final
        # candidate too, including at 8pt and below, rather than returning an
        # unmeasured minimum. Measure against both the default screen and the
        # actual widget device, which can have a different DPI.
        for point in range(start, 0, -1):
            candidate = font(point, True)
            bounds = (QFontMetrics(candidate).boundingRect(target, flags, text),
                      QFontMetrics(candidate, self).boundingRect(target, flags, text))
            if all(r.width() <= target.width() and r.height() <= target.height()
                   for r in bounds):
                return target, flags, text, candidate
        # Only possible with an abnormally tiny widget, outside the supported
        # board geometry. Keep a valid font during transient resize events.
        return target, flags, text, font(1, True)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        active = self.names != tr(self.language, 'selection_none')
        rect = QRectF(self.rect()).adjusted(3, 3, -3, -3)
        grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
        grad.setColorAt(0, c('#AD351B' if active else '#594536'))
        grad.setColorAt(1, c('#68190D' if active else '#34271F'))
        painter.setBrush(grad)
        painter.setPen(QPen(c('#F4C361' if active else '#A58B67'), 2))
        painter.drawRoundedRect(rect, 12, 12)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(c('#D89F4B'), 1))
        painter.drawRoundedRect(rect.adjusted(5, 5, -5, -5), 8, 8)
        painter.setPen(c('#F5D9A0'))
        target, flags, text, text_font = self.text_layout()
        painter.setFont(text_font)
        painter.drawText(target, flags, text)
        painter.end()


class TextureBackground(QWidget):
    def __init__(self,parent=None):
        super().__init__(parent)
        self._scene = QPixmap(str(ASSETS/'red_cliffs.jpg'))
        self._wood = QPixmap(str(ASSETS/'wood_dark.jpg'))
        self.dim = 22
        self.board = None
        self.panel = None

    def paintEvent(self,event) -> None:
        p=QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if self._scene.isNull():
            image_fill(p, self._wood, QRectF(self.rect()))
        else:
            # Anchor the two flags in the gap beside the board. Keep the CG's
            # original aspect ratio and fade to dark behind the controls.
            p.fillRect(self.rect(), c('#21130D'))
            w, h = self.width(), self.height()
            scene_w = max(w * .82, h * self._scene.width() / self._scene.height())
            scene_h = scene_w * self._scene.height() / self._scene.width()
            anchor = w * .58
            if self.board is not None and self.panel is not None:
                bx, _, cell = self.board._layout()
                edge = self.board.x() + bx + 4 * cell + 24
                anchor = (edge + self.panel.x()) / 2
            left = min(0.0, anchor - .70 * scene_w)
            right = left + scene_w
            p.drawPixmap(QRectF(left, (h - scene_h) / 2, scene_w, scene_h), self._scene,
                         QRectF(self._scene.rect()))
            if right < w:
                fade = QLinearGradient(QPointF(right - 90, 0), QPointF(right, 0))
                fade.setColorAt(0, c('#21130D', 0))
                fade.setColorAt(1, c('#21130D'))
                p.fillRect(QRectF(right - 90, 0, 90, h), fade)
        p.fillRect(self.rect(),c('#130C08',round(self.dim * 255 / 100)))
        p.end()


class ParchmentPanel(QFrame):
    def __init__(self,parent=None):
        super().__init__(parent)
        self._parchment=QPixmap(str(ASSETS/'parchment.jpg'))
        self.setObjectName('parchmentPanel')

    def paintEvent(self,event) -> None:
        p=QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        base=QRectF(self.rect()).adjusted(1,1,-1,-1)
        shape=QPainterPath()
        shape.addRoundedRect(base,13,13)
        p.setClipPath(shape)
        image_fill(p,self._parchment,base)
        p.fillRect(base,c('#EBD6B4',16))
        p.setClipping(False)
        p.setPen(QPen(c('#8B5B33'),3))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(base,13,13)
        p.setPen(QPen(c('#C7A375'),1))
        p.drawRoundedRect(base.adjusted(7,7,-7,-7),9,9)
        p.end()


class CompactFeatureButton(QPushButton):
    """Two-column feature entry with wrapped, fully visible localized text.

    QPushButton's native minimumSizeHint reserves an entire unbroken line.
    On Windows this can force a hidden horizontal scrollbar even when the
    sidebar itself is only 400 logical pixels wide. Keep the accessible text
    intact and paint it in the available content rectangle instead.
    """
    def minimumSizeHint(self) -> QSize:
        return QSize(84, 44)

    def sizeHint(self) -> QSize:
        return QSize(144, 44)

    def text_layout(self):
        option = QStyleOptionButton()
        self.initStyleOption(option)
        rect = self.style().subElementRect(QStyle.SubElement.SE_PushButtonContents, option, self)
        # Leave a small additional margin for glyph overhang at fractional DPI.
        rect = rect.adjusted(2, 1, -2, -1)
        flags = int(Qt.AlignmentFlag.AlignCenter) | int(Qt.TextFlag.TextWordWrap)
        candidate = QFont(self.font())
        # Normally the shared 10pt font fits in one or two lines. Only reduce
        # it for unusually narrow content or a larger effective system font.
        for point in range(max(1, candidate.pointSize()), 0, -1):
            candidate.setPointSize(point)
            metrics = QFontMetrics(candidate, self)
            bounds = metrics.boundingRect(QRect(0, 0, max(1, rect.width()), 10000), flags, self.text())
            if bounds.width() <= rect.width() and bounds.height() <= rect.height():
                break
        return rect, flags, candidate, bounds

    def paintEvent(self, event):
        option = QStyleOptionButton()
        self.initStyleOption(option)
        option.text = ''
        painter = QStylePainter(self)
        painter.drawControl(QStyle.ControlElement.CE_PushButton, option)
        rect, flags, candidate, _ = self.text_layout()
        painter.setFont(candidate)
        painter.setPen(c('#F8E8C4' if self.isEnabled() else '#C4AD91'))
        painter.drawText(rect, flags, self.text())
        painter.end()


def dark_button(text: str, shade: str, parent: QWidget, action: str | None = None, *, compact: bool = False) -> QPushButton:
    b = CompactFeatureButton(text, parent) if compact else QPushButton(text, parent)
    b.setMinimumHeight(51)
    if action is not None:
        b.setIcon(QIcon(str(ASSETS / f"icon_{action}.png")))
    b.setIconSize(QSize(22,22))
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setFont(font(13,True))
    b.setStyleSheet(f'''
        QPushButton {{ background:{shade}; color:#F8E8C4; border:2px solid #C99B59;
                      border-radius:9px; padding:7px 13px; }}
        QPushButton:hover {{ background:#986638; border:2px solid #F0D293; }}
        QPushButton:pressed {{ background:#34241C; }}
        QPushButton:disabled {{ background:#706356; color:#C4AD91; border-color:#93806A; }}
        QPushButton:focus {{ border:2px solid #FFF0A6; }}
    ''')
    return b


def toolbar_icon(kind: str) -> QIcon:
    """Paint scalable, font-independent toolbar symbols in the theme palette."""
    icon = QIcon()
    for scale in (1, 2, 3):
        pixmap = QPixmap(24 * scale, 24 * scale)
        pixmap.fill(Qt.GlobalColor.transparent)
        pixmap.setDevicePixelRatio(scale)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(c('#F6D9A2'), 1.7)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if kind == 'puzzle':
            painter.drawRoundedRect(QRectF(3, 3, 18, 18), 2, 2)
            painter.drawLine(QPointF(10, 3), QPointF(10, 21))
            painter.drawLine(QPointF(3, 11), QPointF(10, 11))
            painter.drawLine(QPointF(10, 14), QPointF(21, 14))
            painter.drawLine(QPointF(16, 14), QPointF(16, 21))
        elif kind == 'language':
            painter.drawEllipse(QRectF(3, 3, 18, 18))
            painter.drawEllipse(QRectF(8, 3, 8, 18))
            painter.drawLine(QPointF(3, 12), QPointF(21, 12))
            painter.drawLine(QPointF(5, 7.5), QPointF(19, 7.5))
            painter.drawLine(QPointF(5, 16.5), QPointF(19, 16.5))
        elif kind == 'settings':
            path = QPainterPath()
            for tooth in range(8):
                for offset, radius in ((-.5, 7.6), (-.31, 10), (.31, 10), (.5, 7.6)):
                    angle = (tooth + offset) * math.pi / 4
                    point = QPointF(12 + radius * math.cos(angle), 12 + radius * math.sin(angle))
                    if tooth == 0 and offset == -.5:
                        path.moveTo(point)
                    else:
                        path.lineTo(point)
            path.closeSubpath()
            painter.drawPath(path)
            painter.drawEllipse(QRectF(9, 9, 6, 6))
        elif kind == 'about':
            painter.drawEllipse(QRectF(3, 3, 18, 18))
            painter.drawLine(QPointF(12, 11), QPointF(12, 17))
            painter.setBrush(c('#F6D9A2'))
            painter.drawEllipse(QRectF(11.35, 6.8, 1.3, 1.3))
        painter.end()
        icon.addPixmap(pixmap)
    return icon


def toolbar_button(kind: str, parent: QWidget) -> QPushButton:
    button = QPushButton(parent)
    button.setFixedSize(44, 42)
    button.setIcon(toolbar_icon(kind))
    button.setIconSize(QSize(24, 24))
    button.setFont(font(10, True))
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setStyleSheet("""
        QPushButton { color:#F7DEAF; background:#50301D; border:2px solid #C69A62;
                      border-radius:8px; padding:2px 4px; }
        QPushButton:hover { background:#755030; border-color:#F0D293; }
        QPushButton:pressed { background:#34241C; }
        QPushButton:focus { border-color:#FFF0A6; }
        QPushButton:disabled { background:#706356; border-color:#93806A; }
        QPushButton::menu-indicator { image:none; width:0px; }
    """)
    return button


class MainWindow(QMainWindow):
    _save_status_changed = Signal()

    def __init__(self):
        super().__init__()
        self.setStyleSheet(DIALOG_STYLE)
        self.game=GameModel()
        self.challenge: ChallengeSession | None = None
        self._classic_game: GameModel | None = None
        self._classic_new_best = False
        self._challenge_best = {}
        self._challenge_saved = False
        self._challenge_error = False
        self._challenge_read_error = False
        self._challenge_invalid_record = False
        self._challenge_write_error = False
        self._challenge_readonly = False
        self._challenge_new_best = False
        self._challenge_previous_best = {}
        self._challenge_result_shown = False
        self._challenge_dialog = None
        self._challenge_transition = False
        self.profile = Profile()
        self.progress_store: ProgressStore | None = None
        self._progress_state = 'save_ready'
        self._progress_timer = None
        self._progress_lock = None
        self._records_writable = True
        self._last_saved = None
        self._save_failed = False
        self._pending_classic_achievements = False
        self._synced_best = {}
        self._new_best = False
        self._hint_snapshot: tuple[int, ...] | None = None
        self._next_hint: NextMove | None = None
        writable = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation)
        if not writable:
            writable = str(Path.home()/'.sanguo_huarongdao')
        self._data_directory = Path(writable)
        self.record_directory = self._data_directory
        self.records = RecordStore.for_puzzle(self.record_directory, self.game.puzzle_id)
        self.best=self.records.load()
        self.settings = QSettings('OrangePerfume', 'SanGuoHuaRongDao')
        self.language = normalize_language(self.settings.value('ui/language', DEFAULT_LANGUAGE))
        self.animation_speed = str(self.settings.value('game/animation_speed', 'normal'))
        if self.animation_speed not in ANIMATION_DURATIONS_MS:
            self.animation_speed = 'normal'
        self.background_dim = normalize_dimming(self.settings.value('ui/background_dim', 22))
        self.board_opacity = normalize_board_opacity(self.settings.value('ui/board_opacity', 100))
        self.setWindowTitle(tr(self.language, 'window_title'))
        self.setWindowIcon(QIcon(str(ASSETS/'icon.png')))
        self.setMinimumSize(990,700)
        self.resize(1170,840)
        self._init_ui()
        self._win_pending = False
        self._restart_confirming = False
        self._win_timer = QTimer(self)
        self._win_timer.setSingleShot(True)
        self._win_timer.setInterval(50)
        self._win_timer.timeout.connect(self._win)
        self.board.animation_settled.connect(self._queue_win_dialog)
        self.board.animation_settled.connect(self._refresh_hint)
        self.board.animation_settled.connect(self._queue_challenge_result)
        self.timer=QTimer(self)
        self.timer.setInterval(250)
        self.timer.timeout.connect(self._update_stats)
        self.timer.start()
        self._update_stats()

    def _init_ui(self) -> None:
        root=TextureBackground()
        self.background = root
        root.dim = self.background_dim
        self.setCentralWidget(root)
        page=QVBoxLayout(root)
        page.setContentsMargins(23,12,23,14)
        page.setSpacing(7)
        titlebar=QHBoxLayout()
        titles=QVBoxLayout()
        titles.setSpacing(0)
        title=SingleLineTitle(tr(self.language, 'main_title'), 20 if self.language == 'en' else 28, True)
        self.title_label = title
        title.setStyleSheet('color:#F6D9A2; background:rgba(33,17,12,130); border-radius:6px;')
        subtitle=SingleLineTitle(tr(self.language, 'subtitle'), 11)
        self.subtitle_label = subtitle
        subtitle.setStyleSheet('color:#F2D3A1; background:rgba(33,17,12,130); padding-top:2px;')
        titles.addWidget(title)
        titles.addWidget(subtitle)
        titlebar.addLayout(titles, 1)
        self.language_button = toolbar_button('language', root)
        self.language_button.setObjectName('languageButton')
        self.language_menu = QMenu(self.language_button)
        self.language_menu.setObjectName('languageMenu')
        self.language_menu.setStyleSheet("""
            QMenu { background:#F5E4C6; color:#54341E; border:1px solid #A77B4A; }
            QMenu::item { padding:8px 22px; }
            QMenu::item:selected { background:#D8B786; }
            QMenu::item:checked { font-weight:bold; }
        """)
        self.language_group = QActionGroup(self.language_menu)
        self.language_group.setExclusive(True)
        self.language_actions = {}
        for locale, visible_name in LANGUAGES:
            action = QAction(visible_name, self.language_menu)
            action.setCheckable(True)
            action.triggered.connect(lambda checked=False, chosen=locale: self.set_language(chosen))
            self.language_group.addAction(action)
            self.language_menu.addAction(action)
            self.language_actions[locale] = action
        self.language_button.setMenu(self.language_menu)
        self.puzzle_button = toolbar_button('puzzle', root)
        self.puzzle_button.setObjectName('puzzleButton')
        self.puzzle_menu = QMenu(self.puzzle_button)
        self.puzzle_menu.setStyleSheet(self.language_menu.styleSheet())
        self.puzzle_group = QActionGroup(self.puzzle_menu)
        self.puzzle_group.setExclusive(True)
        self.puzzle_actions = {}
        for puzzle_id in PUZZLES:
            action = QAction(self.puzzle_menu)
            action.setCheckable(True)
            action.triggered.connect(lambda checked=False, chosen=puzzle_id: self.select_puzzle(chosen))
            self.puzzle_group.addAction(action)
            self.puzzle_menu.addAction(action)
            self.puzzle_actions[puzzle_id] = action
        self.puzzle_menu.addSeparator()
        self.random_puzzle_action = self.puzzle_menu.addAction('')
        self.random_puzzle_action.triggered.connect(lambda: self._open_practice())
        self.practice_code_action = self.puzzle_menu.addAction('')
        self.practice_code_action.triggered.connect(
            lambda: self._open_practice(choose=lambda: self._prompt_practice_code(self)))
        self.today_practice_action = self.puzzle_menu.addAction('')
        self.today_practice_action.triggered.connect(
            lambda: self._open_practice(daily=DailyChallengeSpec(date.today())))
        self.daily_practice_action = self.puzzle_menu.addAction('')
        self.daily_practice_action.triggered.connect(self._open_daily_practice_calendar)
        self.puzzle_button.setMenu(self.puzzle_menu)
        self.puzzle_menu.aboutToShow.connect(self._refresh_puzzle_labels)
        titlebar.addWidget(self.puzzle_button)
        titlebar.addWidget(self.language_button)
        self.settings_button = toolbar_button('settings', root)
        self.about_button = toolbar_button('about', root)
        for button in (self.settings_button, self.about_button):
            titlebar.addWidget(button)
        self.settings_button.clicked.connect(self._open_settings)
        self.about_button.clicked.connect(self._open_about)
        page.addLayout(titlebar)
        main=QHBoxLayout()
        main.setSpacing(17)
        self.board=BoardWidget(self.game)
        self.board.set_board_opacity(self.board_opacity)
        self.board.set_animation_speed(self.animation_speed)
        self.board.move_requested.connect(self._make_move)
        self.board.group_move_requested.connect(self._make_group_move)
        self.board.selection_changed.connect(self._on_selection_changed)
        self.selected_info = SelectionPlaque(self.board)
        self.board.selection_plaque = self.selected_info
        self.selected_info.set_selection(self.language, tr(self.language, 'selection_none'))
        main.addWidget(self.board,5)
        side=ParchmentPanel()
        # 外层侧栏可滚动：极小窗口/高 DPI 下即便控制区本身变高，
        # 仍可到达底部提示框，而不是让布局把其裁切。
        self.side_scroll = QScrollArea()
        self.side_scroll.setObjectName('sideScroll')
        self.side_scroll.setWidgetResizable(True)
        self.side_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.side_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.side_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.side_scroll.setMinimumWidth(400 if self.language == "en" else 300)
        self.side_scroll.setMaximumWidth(430)
        self.side_scroll.setStyleSheet('''
            QScrollArea#sideScroll { background:transparent; border:none; }
            QScrollBar:vertical { background:#50321E; width:11px; }
            QScrollBar::handle:vertical { background:#B38A59; border-radius:4px; min-height:24px; }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height:0; }
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background:none; }
        ''')
        side.setMinimumWidth(0)
        side_layout=QVBoxLayout(side)
        self.side_layout = side_layout
        side_layout.setContentsMargins(27,24,27,22)
        side_layout.setSpacing(8)
        header=QLabel(tr(self.language, 'chapter_title'))
        self.chapter_header = header
        header.setAlignment(Qt.AlignmentFlag.AlignCenter)
        header.setFont(font(24,True))
        wrap_to_available_width(header)
        header.setStyleSheet('color:#532C1C; background:transparent;')

        tagline=QLabel(tr(self.language, 'chapter_subtitle'))
        self.tagline_label = tagline
        tagline.setAlignment(Qt.AlignmentFlag.AlignCenter)
        tagline.setFont(font(11,True))
        wrap_to_available_width(tagline)
        tagline.setStyleSheet('color:#885B3F; background:transparent;')

        line=QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setStyleSheet('color:#B89360; background:#B89360;')

        info=QLabel(tr(self.language, 'description'))
        self.intro_label = info
        info.setWordWrap(True)
        wrap_to_available_width(info)
        info.setFont(font(12))
        info.setStyleSheet('color:#5C3927; background:transparent; line-height:1.5;')

        progress=QLabel(tr(self.language, 'progress'))
        self.progress_title_label = progress
        progress.setFont(font(13,True))
        wrap_to_available_width(progress)
        progress.setStyleSheet('color:#62402B; background:transparent;')
        progress_card, progress_layout = self._section_card(side)
        progress_layout.addWidget(progress)
        metrics=QHBoxLayout()
        metrics.setSpacing(12)
        self.steps_label=self._metric(tr(self.language, 'moves'),'0')
        self.time_label=self._metric(tr(self.language, 'time'),'00:00')
        metrics.addWidget(self.steps_label.parentWidget())
        metrics.addWidget(self.time_label.parentWidget())
        progress_layout.addLayout(metrics)
        self.best_label=QLabel()
        self.best_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.best_label.setWordWrap(True)
        wrap_to_available_width(self.best_label)
        self.best_label.setFont(font(10,True))
        self.best_label.setStyleSheet('color:#775136; background:transparent;')
        progress_layout.addWidget(self.best_label)
        # Independent feature group; all four entry buttons share geometry.
        feature_card, feature_layout = self._section_card(side)
        self.feature_heading = QLabel(tr(self.language, 'feature_heading'))
        self.feature_heading.setFont(font(13, True))
        wrap_to_available_width(self.feature_heading)
        self.feature_heading.setStyleSheet('color:#62402B; background:transparent;')
        feature_layout.addWidget(self.feature_heading)
        feature_grid = QGridLayout()
        feature_grid.setSpacing(6)
        self.stats_button = dark_button('', '#79532E', feature_card, compact=True)
        self.achievement_button = dark_button('', '#79532E', feature_card, compact=True)
        self.challenge_button = dark_button('', '#79532E', feature_card, compact=True)
        self.challenge_button.setObjectName('challengeButton')
        self.challenge_overview = dark_button('', '#79532E', feature_card, compact=True)
        for i, (button, callback) in enumerate((
                (self.stats_button, self._open_statistics),
                (self.achievement_button, self._open_achievements),
                (self.challenge_button, self._choose_challenge),
                (self.challenge_overview, self._open_challenge_overview))):
            button.setFixedHeight(44)
            button.setMinimumWidth(0)
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            button.setFont(font(10, True))
            button.setStyleSheet(button.styleSheet().replace('padding:7px 13px;', 'padding:3px 4px;'))
            button.clicked.connect(callback)
            feature_grid.addWidget(button, i // 2, i % 2)
        feature_grid.setColumnMinimumWidth(0, 84)
        feature_grid.setColumnMinimumWidth(1, 84)
        feature_grid.setColumnStretch(0, 1)
        feature_grid.setColumnStretch(1, 1)
        feature_layout.addLayout(feature_grid)
        self.achievement_notice = QLabel(feature_card)
        wrap_to_available_width(self.achievement_notice)
        self.achievement_notice.setStyleSheet('color:#79532E; background:transparent;')
        self.achievement_notice.hide()
        feature_layout.addWidget(self.achievement_notice)
        self._recent_achievement_ids = ()
        self._achievement_timer = QTimer(self)
        self._achievement_timer.setSingleShot(True)
        self._achievement_timer.timeout.connect(self._hide_achievement_notice)
        self.challenge_panel, challenge_layout = self._section_card(progress_card)
        self.challenge_status = QLabel(self.challenge_panel)
        self.challenge_status.setTextFormat(Qt.TextFormat.PlainText)
        self.challenge_status.setFont(font(11, True))
        wrap_to_available_width(self.challenge_status)
        self.challenge_status.setStyleSheet('color:#79532E;background:transparent;')
        challenge_layout.addWidget(self.challenge_status)
        self.challenge_remaining = QLabel(self.challenge_panel)
        self.challenge_remaining.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.challenge_remaining.setFont(font(24, True))
        challenge_layout.addWidget(self.challenge_remaining)
        self.challenge_bar = QProgressBar(self.challenge_panel)
        self.challenge_bar.setTextVisible(False)
        self.challenge_bar.setFixedHeight(9)
        challenge_layout.addWidget(self.challenge_bar)
        self.challenge_second_remaining = QLabel(self.challenge_panel)
        self.challenge_second_remaining.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.challenge_second_remaining.setFont(font(18, True))
        challenge_layout.addWidget(self.challenge_second_remaining)
        self.challenge_second_bar = QProgressBar(self.challenge_panel)
        self.challenge_second_bar.setTextVisible(False)
        self.challenge_second_bar.setFixedHeight(9)
        challenge_layout.addWidget(self.challenge_second_bar)
        self.challenge_second_remaining.hide()
        self.challenge_second_bar.hide()
        self.challenge_summary = dark_button('', '#79532E', self.challenge_panel)
        self.challenge_summary.clicked.connect(self._show_challenge_result)
        challenge_layout.addWidget(self.challenge_summary)
        progress_layout.addWidget(self.challenge_panel)
        self.challenge_retry = dark_button('', '#79532E', progress_card)
        self.challenge_retry.clicked.connect(self._retry_challenge_record)
        progress_layout.addWidget(self.challenge_retry)
        self.challenge_panel.hide()
        self.challenge_retry.hide()
        self.save_status = QLabel(progress_card)
        self.save_status.setFont(font(9))
        self.save_status.setStyleSheet('color:#775136; background:transparent;')
        wrap_to_available_width(self.save_status)
        self.save_status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.save_status.hide()
        progress_layout.addWidget(self.save_status)
        side_layout.addWidget(progress_card)
        side_layout.addWidget(feature_card)
        controls=QLabel(tr(self.language, 'controls'))
        self.controls_label = controls
        controls.setFont(font(13,True))
        wrap_to_available_width(controls)
        controls.setStyleSheet('color:#62402B; background:transparent;')
        action_card, action_layout = self._section_card(side)
        action_layout.addWidget(controls)
        self.reset_button=dark_button(tr(self.language, 'restart'),'#396751',side,'restart')
        self.undo_button=dark_button(tr(self.language, 'undo'),'#365D7B',side,'undo')
        self.pause_button=dark_button(tr(self.language, 'pause'),'#654D6B',side,'pause')
        action_row = QHBoxLayout()
        action_row.setSpacing(8)
        for button in (self.undo_button,self.pause_button):
            button.setMinimumHeight(44)
            button.setFont(font(10, True))
            button.setIconSize(QSize(18, 18))
            button.setStyleSheet(button.styleSheet().replace('padding:7px 13px;', 'padding:5px 6px;'))
            action_row.addWidget(button, 1)
        self.reset_button.setMinimumHeight(44)
        action_layout.addLayout(action_row)
        action_layout.addWidget(self.reset_button)
        side_layout.addWidget(action_card)
        self.reset_button.clicked.connect(self._restart)
        self.undo_button.clicked.connect(self._undo)
        self.pause_button.clicked.connect(self._pause)
        self.hint_card = QFrame(side)
        self.hint_card.setObjectName('hintCard')
        self.hint_card.setStyleSheet('QFrame#hintCard {background:#F8E9CB; border:1px solid #C79B52; border-radius:10px;}')
        card_layout = QVBoxLayout(self.hint_card)
        card_layout.setContentsMargins(9, 8, 9, 9)
        card_layout.setSpacing(6)
        self.hint_heading = QLabel()
        self.hint_heading.setFont(font(12, True))
        wrap_to_available_width(self.hint_heading)
        self.hint_heading.setStyleSheet('color:#63402B; background:transparent;')
        card_layout.addWidget(self.hint_heading)
        hint_row = QHBoxLayout()
        self.hint_portrait = QLabel()
        self.hint_portrait.setFixedSize(58, 58)
        self.hint_portrait.setStyleSheet('border:1px solid #C79B52; border-radius:5px; background:#D9B47E;')
        self.hint_message = QLabel()
        wrap_to_available_width(self.hint_message)
        self.hint_message.setFont(font(10, True))
        self.hint_message.setStyleSheet('color:#895017; background:transparent;')
        self.hint_message.setTextFormat(Qt.TextFormat.PlainText)
        hint_row.addWidget(self.hint_portrait)
        hint_row.addWidget(self.hint_message, 1)
        card_layout.addLayout(hint_row)
        self.hint_button = dark_button(tr(self.language, 'solution_button'), '#79532E', self.hint_card)
        self.hint_button.setObjectName('nextMoveHint')
        self.clear_hint_button = dark_button(tr(self.language, 'solution_clear'), '#A5845B', self.hint_card)
        for button in (self.hint_button, self.clear_hint_button):
            button.setMinimumHeight(39)
            button.setFont(font(10, True))
            button.setStyleSheet(button.styleSheet().replace('padding:7px 13px;', 'padding:5px 6px;'))
        self.hint_button.clicked.connect(self._request_hint)
        self.clear_hint_button.clicked.connect(self._dismiss_hint)
        hint_actions = QHBoxLayout()
        hint_actions.setSpacing(6)
        hint_actions.addWidget(self.hint_button, 1)
        hint_actions.addWidget(self.clear_hint_button, 1)
        card_layout.addLayout(hint_actions)
        side_layout.addWidget(self.hint_card)
        speed_title = QLabel(tr(self.language, 'speed_heading'), side)
        self.speed_title_label = speed_title
        speed_title.setFont(font(11, True))
        wrap_to_available_width(speed_title)
        speed_title.setStyleSheet('color:#62402B; background:transparent;')
        self.speed_combo = QComboBox(side)
        self.speed_combo.setObjectName('animationSpeed')
        self.speed_combo.setFont(font(11))
        for value in ('slow', 'normal', 'fast'):
            self.speed_combo.addItem(tr(self.language, 'speed_' + value), value)
        self.speed_combo.setCurrentIndex(self.speed_combo.findData(self.animation_speed))
        self.speed_combo.setMinimumHeight(38)
        self.speed_combo.setToolTip(tr(self.language, 'speed_tooltip'))
        self.speed_combo.setStyleSheet("""
            QComboBox {background:#F3DFC1; color:#54341E; border:1px solid #C59B6C;
                       border-radius:7px; padding:6px 10px;}
            QComboBox QAbstractItemView {background:#F3DFC1; color:#54341E;
                                        selection-background-color:#C59B6C;}
        """)
        self.speed_combo.currentIndexChanged.connect(self._change_animation_speed)
        self.speed_combo.setMinimumWidth(100)
        # Retain an internal preference adapter for existing settings and tests.
        self.speed_combo.hide()
        self.speed_title_label.hide()
        # No duplicate speed control in the main layout.

        self.help_toggle = QPushButton(side)
        self.help_toggle.setCheckable(True)
        self.help_toggle.setMinimumHeight(36)
        self.help_toggle.setFont(font(11, True))
        self.help_toggle.setStyleSheet('QPushButton { background:#F3DFC1; color:#54341E; border:1px solid #C59B6C; border-radius:8px; padding:6px; }')
        side_layout.addWidget(self.help_toggle)
        # 玩法提示作为独立的可滚动区域：低分辨率、高 DPI 和窄侧栏下
        # 不会再依赖 QLabel 被压缩后的固定高度，亦不会裁切最后几行说明。
        self.help_scroll = QScrollArea(side)
        self.help_scroll.setObjectName('helpScroll')
        self.help_scroll.setWidgetResizable(True)
        self.help_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.help_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.help_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.help_scroll.setMinimumHeight(112)
        # The nested scroll area must not propagate its contents' preferred
        # width to the surrounding side panel. Its text wraps inside the viewport.
        self.help_scroll.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.help_scroll.setStyleSheet('''
            QScrollArea#helpScroll { background:#F5E4C6;
                border:1px solid #C9A87F; border-radius:8px; }
            QScrollArea#helpScroll > QWidget > QWidget { background:#F5E4C6; }
            QScrollBar:vertical { background:#E9D4AF; width:11px; margin:3px; }
            QScrollBar::handle:vertical { background:#A77B4A; border-radius:4px; min-height:24px; }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height:0; }
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background:none; }
        ''')
        help_content = QWidget()
        help_content.setObjectName('helpContent')
        help_content.setStyleSheet('background:#F5E4C6;')
        help_layout = QVBoxLayout(help_content)
        self.help_layout = help_layout
        help_layout.setContentsMargins(13,11,13,12)
        help_layout.setSpacing(4)
        help_heading = QLabel(tr(self.language, 'help_title'))
        self.help_heading_label = help_heading
        help_heading.setFont(font(12,True))
        wrap_to_available_width(help_heading)
        help_heading.setStyleSheet('color:#593A27; background:transparent;')
        help_layout.addWidget(help_heading)
        # Keep context available without duplicating the large board title in the panel.
        for context in (header, tagline, line, info):
            help_layout.addWidget(context)
        # 使用短句和分组说明；布局负责换行，长文字可向下滚动查看。
        self.help_labels = []
        self.help_titles = []
        self.help_sections = {}
        for section_id in HELP_IDS:
            heading_label = QLabel(tr(self.language, f'help.{section_id}.title'))
            heading_label.setFont(font(10, True))
            wrap_to_available_width(heading_label)
            heading_label.setStyleSheet('color:#68452F; background:transparent;')
            help_layout.addWidget(heading_label)
            description_label = QLabel(tr(self.language, f'help.{section_id}.body'))
            description_label.setWordWrap(True)
            description_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            description_label.setFont(font(10))
            description_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            description_label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
            wrap_to_available_width(description_label)
            description_label.setStyleSheet('color:#63442D; background:transparent;')
            help_layout.addWidget(description_label)
            help_layout.addSpacing(5)
            self.help_labels.append(description_label)
            self.help_titles.append(heading_label)
        self._index_help_sections()
        self.help_scroll.setWidget(help_content)
        side_layout.addWidget(self.help_scroll, 1)
        self.help_toggle.toggled.connect(self.set_help_expanded)
        self.help_scroll.hide()
        side_layout.addStretch(1)
        self.help_spacer_index = side_layout.count() - 1
        self.side_scroll.setWidget(side)
        main.addWidget(self.side_scroll,3)
        root.board, root.panel = self.board, self.side_scroll
        page.addLayout(main,1)
        foot=QLabel(tr(self.language, 'footer'))
        self.footer_label = foot
        foot.setFont(font(10))
        foot.setWordWrap(True)
        foot.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        foot.setStyleSheet('color:#F6D9A2; background:rgba(38,21,13,180); border-radius:6px; padding:5px 8px;')
        page.addWidget(foot)
        QShortcut(QKeySequence('Ctrl+Z'),self,activated=self._undo)
        QShortcut(QKeySequence('R'),self,activated=self._restart)
        QShortcut(QKeySequence('Space'),self,activated=self._pause)
        self._apply_language()
        self.board.setFocus()

    def _index_help_sections(self) -> None:
        """Keep the indexed help descriptions consistent with the active locale."""
        self.help_sections = {
            tr(self.language, f'help.{section_id}.title'): self.help_labels[i]
            for i, section_id in enumerate(HELP_IDS)
        }

    def _on_selection_changed(self, names: str) -> None:
        self.selected_info.set_selection(self.language, names)

    def set_language(self, language: str, persist: bool = True) -> None:
        """Translate all UI surfaces in place without resetting the game or timers."""
        self.language = normalize_language(language)
        self._apply_language()
        if persist:
            self.settings.setValue('ui/language', self.language)
            self.settings.sync()
        self.board.setFocus()

    def _apply_language(self) -> None:
        self._close_challenge_dialog()
        language = self.language
        t = lambda key, **kwargs: tr(language, key, **kwargs)
        self.setWindowTitle(t('window_title'))
        self.title_label.set_title(t('main_title'), 20 if language == 'en' else 28, True)
        self.subtitle_label.set_title(t('subtitle'), 11)
        for button, key in ((self.settings_button, 'settings'), (self.about_button, 'about')):
            button.setToolTip(t(key))
            button.setAccessibleName(t(key))
        self.language_button.setToolTip(t('language_button').removesuffix(' ▾') + '\n' + t('language_tooltip'))
        self.language_button.setAccessibleName(t('language_button').removesuffix(' ▾'))
        self.language_actions[language].setChecked(True)
        self._refresh_puzzle_labels()
        self.chapter_header.setFont(font(18 if language == 'en' else 24, True))
        # Longer English text gets extra room, without shrinking the board below
        # its 500px minimum (990 - 46 margins - 17 spacing - 400 = 527px).
        # Revert to the original flexible widths when switching back to Chinese.
        self.side_scroll.setMinimumWidth(400 if language == 'en' else 300)
        margin = 15 if language == 'en' else 18
        self.side_layout.setContentsMargins(margin, 15, margin, 15)
        help_margin = 10 if language == 'en' else 13
        self.help_layout.setContentsMargins(help_margin, 11, help_margin, 12)
        self.intro_label.setText(t('description'))
        self.progress_title_label.setText(t('progress'))
        self.steps_caption.setText(t('moves'))
        self.time_caption.setText(t('time'))
        self.controls_label.setText(t('controls'))
        self.stats_button.setText(t('stats_title'))
        self.feature_heading.setText(t('feature_heading'))
        self.achievement_button.setText(t('achievement_title'))
        self._update_achievement_notice()
        self.challenge_retry.setText(t('challenge_retry'))
        self.challenge_overview.setText(t('challenge_overview'))
        self.challenge_summary.setText(t('challenge_summary'))
        self._refresh_save_status()
        self.reset_button.setText(t('restart'))
        self.undo_button.setText(t('undo'))
        self.hint_button.setToolTip(t('solution_tooltip'))
        self.hint_heading.setText(t('solution_heading'))
        self.clear_hint_button.setText(t('solution_clear'))
        self.set_help_expanded(self.help_toggle.isChecked())
        self.speed_title_label.setText(t('speed_heading'))
        self.speed_combo.setToolTip(t('speed_tooltip'))
        with QSignalBlocker(self.speed_combo):
            for i in range(self.speed_combo.count()):
                self.speed_combo.setItemText(i, t('speed_' + self.speed_combo.itemData(i)))
        self.help_heading_label.setText(t('help_title'))
        for i, section_id in enumerate(HELP_IDS):
            self.help_titles[i].setText(t(f'help.{section_id}.title'))
            self.help_labels[i].setText(t(f'help.{section_id}.body'))
        self._index_help_sections()
        self.footer_label.setText(t('footer'))
        self.board.set_language(language)
        self._update_stats()
        # Recompute both height-for-width layouts after replacing their text.
        self.help_layout.invalidate()
        self.side_layout.invalidate()
        self.help_scroll.widget().updateGeometry()
        self.side_scroll.widget().updateGeometry()
        self.help_scroll.updateGeometry()
        self.side_scroll.updateGeometry()
        self.background.update()

    def _change_animation_speed(self, _index: int) -> None:
        speed = self.speed_combo.currentData()
        if speed not in ANIMATION_DURATIONS_MS:
            return
        self.animation_speed = speed
        self.board.set_animation_speed(speed)
        self.settings.setValue('game/animation_speed', speed)
        self.settings.sync()
        self.board.setFocus()

    def _section_card(self, parent: QWidget) -> tuple[QFrame, QVBoxLayout]:
        card = QFrame(parent)
        card.setObjectName('sectionCard')
        card.setStyleSheet('QFrame#sectionCard {background:rgba(255,241,211,165); border:1px solid #D7B883; border-radius:10px;}')
        layout = QVBoxLayout(card)
        layout.setContentsMargins(8, 7, 8, 8)
        layout.setSpacing(6)
        return card, layout

    def _metric(self, caption: str, value: str) -> QLabel:
        card=QFrame(self)
        card.setStyleSheet('QFrame {background:#F3DFC1; border:1px solid #C59B6C; border-radius:10px;} QLabel{border:none; background:transparent;}')
        v=QVBoxLayout(card)
        v.setContentsMargins(7,8,7,9)
        v.setSpacing(3)
        name=QLabel(caption)
        name.setObjectName('metricCaption')
        if caption == tr(self.language, 'moves'):
            self.steps_caption = name
        else:
            self.time_caption = name
        name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        name.setFont(font(10,True))
        wrap_to_available_width(name)
        name.setStyleSheet('color:#755239;')
        number=SingleLineTitle(value, 22, True)
        number.setAlignment(Qt.AlignmentFlag.AlignCenter)
        number.setFont(font(22,True))
        number.setStyleSheet('color:#4A2C1D;')
        v.addWidget(name)
        v.addWidget(number)
        return number

    def _update_stats(self) -> None:
        self.steps_label.setText(str(self.game.steps))
        elapsed=int(self.game.elapsed)
        self.time_label.setText(f'{elapsed//60:02}:{elapsed%60:02}')
        self.undo_button.setEnabled(bool(self.game.history) and not self.game.paused)
        self.pause_button.setText(tr(self.language, 'resume' if self.game.paused else 'pause'))
        self.pause_button.setIcon(QIcon(str(ASSETS / ('icon_play.png' if self.game.paused else 'icon_pause.png'))))
        self.pause_button.setEnabled(self.game.running or self.game.paused)
        self.best_label.setText(
            tr(self.language, 'best', steps=self.best['steps'],
               time=f"{self.best['seconds']//60:02}:{self.best['seconds']%60:02}")
            if self.best else tr(self.language, 'best_none')
        )
        self._refresh_hint()
        self._refresh_challenge()
        self.board.update()

    @staticmethod
    def _challenge_time(seconds: int) -> str:
        return f'{seconds//60:02}:{seconds%60:02}'

    def _choose_challenge(self) -> None:
        if self._challenge_transition:
            return
        if self.challenge is not None:
            if self._confirm_challenge_leave():
                self._leave_challenge()
            return
        t = lambda key, **kwargs: tr(self.language, key, **kwargs)
        dialog = QDialog(self)
        dialog.setWindowTitle(t('challenge_title'))
        dialog.setMinimumWidth(320)
        layout = QVBoxLayout(dialog)
        form = QFormLayout()
        puzzle, mode, difficulty = QComboBox(dialog), QComboBox(dialog), QComboBox(dialog)
        for key in PUZZLES:
            puzzle.addItem(t('puzzle_' + key), key)
        puzzle.setCurrentIndex(puzzle.findData(self.game.puzzle_id))
        for key in AVAILABLE_MODES:
            mode.addItem(t('challenge_' + key), key)
        for key in difficulties_for(mode.currentData()):
            difficulty.addItem(t('challenge_' + key), key)
        difficulty.setCurrentIndex(1)
        for key, widget in (('puzzle_button', puzzle), ('challenge_mode', mode), ('challenge_difficulty', difficulty)):
            form.addRow(t(key), widget)
        layout.addLayout(form)
        details = QLabel(dialog)
        wrap_to_available_width(details)
        layout.addWidget(details)
        def chosen():
            return ChallengeSpec(puzzle.currentData(), mode.currentData(), difficulty.currentData())
        def update_details(_index=0):
            spec = chosen()
            text = '\n'.join(self._challenge_limits(spec) + [t('challenge_rules'), t('challenge_star_rules')])
            try:
                best = ChallengeRecords(self.record_directory, spec).load()
            except (OSError, ValueError):
                text += '\n' + t('challenge_read_error')
            else:
                if best:
                    text += '\n' + self._challenge_best_text(best, spec)
            details.setText(text)
        def update_mode(_index=0):
            selected = difficulty.currentData()
            with QSignalBlocker(difficulty):
                difficulty.clear()
                for key in difficulties_for(mode.currentData()):
                    difficulty.addItem(t('challenge_unrestricted' if mode.currentData() == 'no_regret' else 'challenge_' + key), key)
                index = difficulty.findData(selected)
                difficulty.setCurrentIndex(index if index >= 0 else max(0, difficulty.findData('standard')))
            update_details()
        mode.currentIndexChanged.connect(update_mode)
        for combo in (puzzle, difficulty):
            combo.currentIndexChanged.connect(update_details)
        update_details()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, dialog)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(t('challenge_start'))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(t('confirm_no'))
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        campaign_button = dark_button(t('campaign_title'), '#79532E', dialog)
        campaign_button.clicked.connect(lambda: dialog.done(2))
        daily_button = dark_button(t('challenge_daily'), '#79532E', dialog)
        daily_button.clicked.connect(lambda: dialog.done(3))
        layout.addWidget(daily_button)
        layout.addWidget(campaign_button)
        layout.addWidget(buttons)
        choice = self._exec_preferences_dialog(dialog)
        if choice == QDialog.DialogCode.Accepted:
            self._start_challenge(chosen())
        elif choice == 2:
            self._open_campaign()
        elif choice == 3:
            self._choose_daily_challenge()

    def _choose_daily_challenge(self) -> None:
        if self.challenge is not None or self._challenge_transition:
            return
        spec = DailyChallengeSpec(date.today())
        t = lambda key, **kwargs: tr(self.language, key, **kwargs)
        details = [
            self._challenge_caption(spec),
            t('puzzle_minimum', steps=spec.layout.minimum_steps),
            t('daily_rules'),
        ]
        best, read_error, _ = self._read_challenge_best(ChallengeRecords(self.record_directory, spec))
        if read_error:
            details.append(t('challenge_read_error'))
        elif best:
            details.append(self._challenge_best_text(best, spec))
        else:
            details.append(t('challenge_no_best'))
        if self._confirm_discard(t('challenge_daily'), '\n\n'.join(details)):
            self._start_challenge(spec)

    def _start_challenge(self, spec: ChallengeSpec | DailyChallengeSpec, clock=None) -> bool:
        if self._challenge_transition:
            return False
        self._challenge_transition = True
        try:
            return self._prepare_challenge(spec, clock)
        finally:
            self._challenge_transition = False
            self._queue_win_dialog()

    def _check_daily_attempt_date(self, spec: ChallengeSpec | DailyChallengeSpec) -> bool:
        # A running attempt keeps its opening date. Only a NEW attempt must
        # match the current local calendar date, including after modal dialogs.
        if not isinstance(spec, DailyChallengeSpec) or spec.day == date.today():
            return True
        QMessageBox.information(self, tr(self.language, 'challenge_daily'),
                                tr(self.language, 'daily_attempt_date_changed'))
        return False

    def _prepare_challenge(self, spec: ChallengeSpec | DailyChallengeSpec, clock=None) -> bool:
        t = lambda key: tr(self.language, key)
        if not self._check_daily_attempt_date(spec):
            return False
        writable = self._records_writable and self._progress_lock is not None
        if not writable and not self._confirm_discard(t('challenge_title'), t('challenge_readonly_confirm')):
            return False
        if not self._check_daily_attempt_date(spec):
            return False
        store = ChallengeRecords(self.record_directory, spec)
        best, read_error, invalid = self._read_challenge_best(store)
        if invalid and writable:
            try:
                version = invalid_record_version(store)
                if version is not None and self._confirm_discard(t('challenge_recover'), t('challenge_recover_confirm')):
                    if not self._check_daily_attempt_date(spec):
                        return False
                    archive_invalid_record(store, expected=version)
            except OSError:
                QMessageBox.warning(self, t('challenge_recover'), t('challenge_recover_error'))
            best, read_error, invalid = self._read_challenge_best(store)
        if self.challenge is None:
            was_running = self.game.running
            if was_running:
                self.game.toggle_pause()
            # Never leave a writable classic game without a successful save
            # unless the player explicitly chooses to proceed without saving.
            if (not self._save_before_leaving(for_challenge=True)
                    or not self._check_daily_attempt_date(spec)):
                if was_running:
                    self.game.toggle_pause()
                self._update_stats()
                return False
            self._classic_game = self.game
            self._classic_new_best = self._new_best
        else:
            if not self._check_daily_attempt_date(spec):
                return False
            self.challenge.abandon()
        self._cancel_pending_win()
        self._close_challenge_dialog()
        # The clock is frozen only while preparing the board and widgets.
        ready_clock = PreparationClock() if clock is None else PreparationClock(clock)
        self.challenge = ChallengeSession(spec, ready_clock)
        self.game = self.challenge.game
        self.board.game = self.game
        self.board.title_key = 'challenge_daily' if isinstance(spec, DailyChallengeSpec) else None
        self._challenge_saved = False
        self._challenge_read_error = read_error
        self._challenge_invalid_record = invalid
        self._challenge_write_error = False
        self._challenge_readonly = not writable
        self._challenge_error = read_error
        self._challenge_new_best = False
        self._challenge_previous_best = best.copy()
        self._challenge_best = best
        self._challenge_result_shown = False
        self._reset_board_display()
        self._refresh_puzzle_labels()
        ready_clock.start()
        self._update_stats()
        return True

    @staticmethod
    def _read_challenge_best(store):
        try:
            return store.load(), False, False
        except InvalidChallengeRecord:
            return {}, True, True
        except OSError:
            return {}, True, False

    def _confirm_challenge_leave(self) -> bool:
        if self.challenge is None:
            return True
        self._refresh_challenge()
        if self.challenge.status != 'active' and not (self.challenge.status == 'success' and not self._challenge_saved and not self._challenge_readonly):
            return True
        t = lambda key: tr(self.language, key)
        return self._confirm_discard(t('challenge_title'), t('challenge_leave_confirm' if self.challenge.status == 'active' else 'challenge_unsaved_confirm'))

    def _leave_challenge(self) -> None:
        if self.challenge is None:
            return
        self._close_challenge_dialog()
        self.challenge.abandon()
        self.challenge = None
        self.board.challenge_budget = None
        self.game = self._classic_game
        self._classic_game = None
        self.board.game = self.game
        self.board.title_key = None
        self._new_best = self._classic_new_best
        self._load_best()
        self._reset_board_display()
        self._refresh_puzzle_labels()
        self._refresh_save_status()

    def _challenge_limits(self, spec):
        t = lambda key, **kw: tr(self.language, key, **kw)
        lines = []
        if spec.time_limit is not None:
            lines.append(t('challenge_limit_time', limit=self._challenge_time(spec.time_limit)))
        if spec.step_limit is not None:
            lines.append(t('challenge_limit_steps', limit=spec.step_limit))
        return lines or [t('challenge_unrestricted')]

    def _challenge_caption(self, spec: ChallengeSpec | DailyChallengeSpec) -> str:
        t = lambda key, **kwargs: tr(self.language, key, **kwargs)
        difficulty = t('challenge_unrestricted' if spec.mode == 'no_regret' else 'challenge_' + spec.difficulty)
        mode = t('daily_date', date=spec.day.isoformat()) if isinstance(spec, DailyChallengeSpec) else t('challenge_' + spec.mode)
        return f'{mode} · {difficulty}'

    def _challenge_rating(self, spec, steps, ms):
        stars = stars_for(spec, steps, ms)
        return tr(self.language, 'challenge_rating', stars='★' * stars + '☆' * (3-stars), count=stars)

    def _challenge_best_text(self, best: dict, spec=None) -> str:
        ms = best['milliseconds']
        text = tr(self.language, 'challenge_best', steps=best['steps'],
                  time=f'{self._challenge_time(ms//1000)}.{ms%1000:03}')
        return text + '\n' + self._challenge_rating(spec, best['steps'], ms) if spec is not None else text

    def _challenge_meter(self, label, bar, value, remaining, limit):
        label.setText(value)
        bar.setVisible(limit is not None)
        warning = limit is not None and remaining * 5 <= limit
        color = '#963C2D' if warning else '#396751'
        if bar.property('warning') != warning:
            bar.setProperty('warning', warning)
            label.setStyleSheet(f'color:{color};background:transparent;')
            bar.setStyleSheet(f'QProgressBar {{background:#DDC7A3;border:0;border-radius:4px;}} QProgressBar::chunk {{background:{color};border-radius:4px;}}')
        if limit is not None:
            bar.setRange(0, limit)
            bar.setValue(remaining)

    def _retry_challenge_record(self) -> None:
        if (self.challenge is None or self.challenge.status != 'success' or self._challenge_readonly
                or not self._records_writable or self._progress_lock is None):
            return
        store = ChallengeRecords(self.record_directory, self.challenge.spec)
        _, read_error, invalid = self._read_challenge_best(store)
        self._challenge_read_error, self._challenge_invalid_record = read_error, invalid
        if invalid:
            t = lambda key: tr(self.language, key)
            try:
                version = invalid_record_version(store)
                if version is not None:
                    if not self._confirm_discard(t('challenge_recover'), t('challenge_recover_confirm')):
                        return
                    archive_invalid_record(store, expected=version)
            except OSError:
                QMessageBox.warning(self, t('challenge_recover'), t('challenge_recover_error'))
                return
        self._save_challenge_result()
        self._refresh_challenge()

    def _save_challenge_result(self) -> None:
        if self._challenge_saved or self.challenge is None or self.challenge.status != 'success':
            return
        if self._challenge_readonly or not self._records_writable or self._progress_lock is None:
            return
        store = ChallengeRecords(self.record_directory, self.challenge.spec)
        self._challenge_best, self._challenge_read_error, self._challenge_invalid_record = self._read_challenge_best(store)
        self._challenge_write_error = False
        if not self._challenge_read_error:
            try:
                written = store.save_success(self.challenge)
                latest = store.load() if written else self._challenge_best
            except (OSError, ValueError):
                self._challenge_write_error = True
            else:
                self._challenge_saved = True
                self._challenge_previous_best = self._challenge_best.copy()
                self._challenge_new_best = self._challenge_new_best or (written and latest != self._challenge_best)
                snapshot = self.challenge.result
                self._challenge_best = latest
                if isinstance(snapshot.spec, ChallengeSpec):
                    self._refresh_achievements()
        self._challenge_error = self._challenge_read_error or self._challenge_write_error

    def _refresh_challenge(self) -> None:
        active = self.challenge is not None
        t = lambda key, **kwargs: tr(self.language, key, **kwargs)
        self.challenge_button.setText(t('challenge_return' if active else 'challenge_title'))
        self.reset_button.setText(t('challenge_restart' if active else 'restart'))
        self.challenge_panel.setVisible(active)
        self.challenge_retry.setVisible(False)
        self.challenge_overview.setEnabled(not active)
        self.puzzle_button.setEnabled(not active)
        self.stats_button.setEnabled(not active)
        self.achievement_button.setEnabled(not active)
        self.hint_card.setVisible(not active)
        if not active:
            self.board.challenge_budget = None
            self.board.setEnabled(True)
            self.save_status.setVisible(self._progress_timer is not None)
            return
        session = self.challenge
        status = session.poll()
        snapshot = session.result
        if status == 'success' and not self._challenge_saved and not self._challenge_error:
            self._save_challenge_result()
        self.board.challenge_budget = session.remaining_steps
        if snapshot is not None:
            if self.board._selected:
                self.board.clear_selection()
            self.board._pressed_index = self.board._pressed_pos = self.board._preview = None
        self.board.setEnabled(status == 'active')
        self.save_status.hide()
        self.undo_button.setEnabled(False)
        self.pause_button.setEnabled(False)
        self.hint_button.setEnabled(False)
        steps = snapshot.steps if snapshot is not None else self.game.steps
        elapsed = snapshot.milliseconds // 1000 if snapshot is not None else int(session.elapsed)
        self.steps_label.setText(str(steps))
        self.time_label.setText(self._challenge_time(elapsed))
        spec = session.spec
        remaining_time, remaining_steps = session.remaining_time, session.remaining_steps
        text = self._challenge_caption(spec)
        if remaining_time is not None:
            text += '\n' + t('challenge_remaining_time', remaining=self._challenge_time(remaining_time))
        if remaining_steps is not None:
            text += '\n' + t('challenge_remaining_steps', remaining=remaining_steps)
        text += '\n' + t('challenge_' + status)
        if self._challenge_readonly:
            text += '\n' + t('challenge_readonly')
        if self._challenge_read_error:
            text += '\n' + t('challenge_read_error')
        if self._challenge_write_error:
            text += '\n' + t('challenge_write_error')
        self.challenge_retry.setVisible(status == 'success' and self._challenge_error and not self._challenge_readonly)
        self.challenge_status.setText(text)
        if remaining_time is not None:
            self._challenge_meter(self.challenge_remaining, self.challenge_bar,
                                  self._challenge_time(remaining_time), remaining_time, spec.time_limit)
        elif remaining_steps is not None:
            self._challenge_meter(self.challenge_remaining, self.challenge_bar,
                                  str(remaining_steps), remaining_steps, spec.step_limit)
        else:
            self._challenge_meter(self.challenge_remaining, self.challenge_bar,
                                  t('challenge_unrestricted'), None, None)
        dual = spec.mode == 'dual'
        self.challenge_second_remaining.setVisible(dual)
        self.challenge_second_bar.setVisible(dual)
        if dual:
            self._challenge_meter(self.challenge_second_remaining, self.challenge_second_bar,
                                  str(remaining_steps), remaining_steps, spec.step_limit)
        self.challenge_summary.setVisible(snapshot is not None)
        self.best_label.setText(self._challenge_best_text(self._challenge_best, spec) if self._challenge_best else t('challenge_no_best'))
        self._queue_challenge_result()

    def _close_challenge_dialog(self):
        dialog = self._challenge_dialog
        self._challenge_dialog = None
        if dialog is not None:
            dialog.close()

    def _queue_challenge_result(self):
        if (self.challenge is None or self.challenge.result is None or self._challenge_result_shown
                or self._challenge_transition or self._restart_confirming or self.board._motion.starts
                or not self.isVisible()):
            return
        if self.challenge.status == 'success' and not self._challenge_saved and not self._challenge_error and not self._challenge_readonly:
            self._save_challenge_result()
        self._show_challenge_result()

    def _show_challenge_result(self):
        if self.challenge is None or self.challenge.result is None or self.board._motion.starts:
            return
        if self._challenge_dialog is not None:
            self._challenge_dialog.raise_()
            return
        snapshot = self.challenge.result
        t = lambda key, **kw: tr(self.language, key, **kw)
        dialog = QDialog(self)
        dialog.setWindowTitle(t('challenge_summary'))
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.setStyleSheet(DIALOG_STYLE)
        dialog.resize(420, 300)
        layout = QVBoxLayout(dialog)
        heading = QLabel(t('challenge_' + snapshot.status))
        heading.setFont(font(18, True))
        heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(heading)
        ms = snapshot.milliseconds
        spec = snapshot.spec
        puzzle_title = t('challenge_daily' if isinstance(spec, DailyChallengeSpec) else 'puzzle_' + spec.puzzle)
        details = [puzzle_title, self._challenge_caption(spec),
                   t('challenge_result', steps=snapshot.steps, time=f'{self._challenge_time(ms//1000)}.{ms%1000:03}'),
                   *self._challenge_limits(spec),
                   t('challenge_minimum', steps=spec.layout.minimum_steps)]
        if snapshot.status == 'success':
            rating = QLabel(self._challenge_rating(snapshot.spec, snapshot.steps, ms))
            rating.setAlignment(Qt.AlignmentFlag.AlignCenter)
            rating.setFont(font(19, True))
            rating.setStyleSheet('color:#9B702B;')
            layout.addWidget(rating)
        if self._challenge_new_best:
            details.append(t('win_new_best'))
            old = self._challenge_previous_best
            if old:
                delta_ms = old['milliseconds'] - ms
                delta_steps = old['steps'] - snapshot.steps
                if delta_ms > 0 and (snapshot.spec.mode == 'time' or delta_steps <= 0):
                    details.append(t('challenge_improved_time', time=f'{delta_ms / 1000:.3f}'))
                elif delta_steps > 0:
                    details.append(t('challenge_improved_steps', steps=delta_steps))
        if self._challenge_readonly:
            details.append(t('challenge_readonly'))
        if self._challenge_error:
            details.append(t('challenge_read_error' if self._challenge_read_error else 'challenge_write_error'))
        label = QLabel('\n'.join(details))
        wrap_to_available_width(label)
        layout.addWidget(label)
        def action(callback):
            self._close_challenge_dialog()
            callback()
        for key, callback in (('challenge_restart', self._restart), ('challenge_other', self._other_challenge), ('challenge_return', self._choose_challenge)):
            button = dark_button(t(key), '#79532E', dialog)
            button.clicked.connect(lambda checked=False, cb=callback: action(cb))
            layout.addWidget(button)
        if self._challenge_error and not self._challenge_readonly and snapshot.status == 'success':
            retry = dark_button(t('challenge_retry'), '#79532E', dialog)
            retry.clicked.connect(lambda: action(self._retry_challenge_record))
            layout.addWidget(retry)
        done = QPushButton(t('dialog_ok'), dialog)
        done.clicked.connect(dialog.close)
        layout.addWidget(done)
        dialog.finished.connect(lambda _code: self._forget_challenge_dialog(dialog))
        self._challenge_dialog = dialog
        self._challenge_result_shown = True
        dialog.show()

    def _forget_challenge_dialog(self, dialog):
        if self._challenge_dialog is dialog:
            self._challenge_dialog = None

    def _other_challenge(self):
        if self._confirm_challenge_leave():
            self._leave_challenge()
            self._choose_challenge()

    def _open_challenge_overview(self):
        if self.challenge is not None:
            return
        t = lambda key, **kw: tr(self.language, key, **kw)
        records = read_challenge_overview(self.record_directory)
        dialog = QDialog(self)
        dialog.setWindowTitle(t('challenge_overview'))
        dialog.resize(800, 540)
        dialog.setFont(font(10))
        dialog.setStyleSheet(DIALOG_STYLE)
        layout = QVBoxLayout(dialog)
        tabs = QTabWidget(dialog)
        standard_page = QWidget(tabs)
        daily_page = QWidget(tabs)
        tabs.addTab(standard_page, t('regular_challenges'))
        tabs.addTab(daily_page, t('daily_history'))
        layout.addWidget(tabs)
        standard_layout = QVBoxLayout(standard_page)
        completed = sum(bool(best) for _, best in records)
        label = QLabel(t('challenge_completed', done=completed, total=len(records)))
        label.setFont(font(14, True))
        standard_layout.addWidget(label)
        bar = QProgressBar(standard_page)
        bar.setRange(0, len(records))
        bar.setValue(completed)
        standard_layout.addWidget(bar)
        evidence_note = QLabel(t('replay_explanation'), standard_page)
        wrap_to_available_width(evidence_note)
        standard_layout.addWidget(evidence_note)
        headers = [t('puzzle_button'), t('challenge_mode'), t('challenge_difficulty'),
                   t('challenge_overview'), t('replay_heading')]
        rows = [
            [t('puzzle_' + spec.puzzle), t('challenge_' + spec.mode),
             t('challenge_unrestricted' if spec.mode == 'no_regret' else 'challenge_' + spec.difficulty),
             self._challenge_best_text(best, spec) if best else t('challenge_read_error' if best is None else 'challenge_no_best'),
             self._score_evidence(best)]
            for spec, best in records
        ]
        standard_table = self._challenge_records_table(standard_page, headers, rows)
        # Fit the two-line score, but distribute the remaining width across
        # the other four columns rather than compressing short Chinese labels.
        header = standard_table.horizontalHeader()
        header.setMaximumSectionSize(300)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        standard_layout.addWidget(standard_table)
        standard_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        replay = QPushButton(t('replay_open'), standard_page)
        replay.setObjectName('standardScoreReplay')
        replay.setEnabled(False)

        def selected_record():
            row = standard_table.currentRow()
            item = standard_table.item(row, 0)
            return records[row] if item is not None and item.isSelected() else (None, None)

        def update_replay():
            _, best = selected_record()
            replay.setEnabled(self._has_replay(best))

        def open_replay():
            spec, best = selected_record()
            if spec is not None and self._has_replay(best):
                title = (t('puzzle_' + spec.puzzle) + ' · ' + t('challenge_' + spec.mode)
                         + ' · ' + t('challenge_unrestricted' if spec.mode == 'no_regret' else 'challenge_' + spec.difficulty))
                self._open_score_replay(dialog, lambda: ChallengeRecords(self.record_directory, spec).load_replay(best), title)

        standard_table.itemSelectionChanged.connect(update_replay)
        replay.clicked.connect(open_replay)
        standard_layout.addWidget(replay)

        def open_daily(index):
            if tabs.widget(index) is daily_page and daily_page.layout() is None:
                self._populate_daily_overview(daily_page)

        tabs.currentChanged.connect(open_daily)
        done = QPushButton(t('dialog_ok'), dialog)
        done.clicked.connect(dialog.accept)
        layout.addWidget(done)
        try:
            self._exec_preferences_dialog(dialog)
        finally:
            dialog.deleteLater()

    @staticmethod
    def _has_replay(best: dict | None) -> bool:
        return bool(best) and getattr(best, 'replay_status', None) == 'verified'

    def _open_score_replay(self, parent, load_stages, title: str) -> None:
        if self.challenge is not None or self._challenge_transition:
            return
        # Freeze the live clock without clearing the current hint or saving
        # a temporary pause state. Include time spent validating long paths.
        active_timers = [timer for timer in (self.timer, self._progress_timer)
                         if timer is not None and timer.isActive()]
        was_running = self.game.running
        for timer in active_timers:
            timer.stop()
        if was_running:
            self.game.toggle_pause()
        try:
            try:
                dialog = ReplayDialog(parent, self.language, BoardWidget, load_stages(), title)
            except (OSError, ValueError):
                QMessageBox.warning(parent, tr(self.language, 'replay_open'),
                                    tr(self.language, 'replay_unavailable'))
                return
            try:
                dialog.exec()
            finally:
                dialog.deleteLater()
        finally:
            if was_running:
                self.game.toggle_pause()
            for timer in active_timers:
                timer.start()
            self._update_stats()

    def _score_evidence(self, best: dict | None) -> str:
        if not best:
            return '—'
        return tr(self.language, 'replay_' + getattr(best, 'replay_status', 'legacy'))

    @staticmethod
    def _challenge_records_table(parent, headers, rows):
        table = QTableWidget(len(rows), len(headers), parent)
        table.setHorizontalHeaderLabels(headers)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.verticalHeader().hide()
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        for row, values in enumerate(rows):
            for col, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                table.setItem(row, col, item)
        table.setAlternatingRowColors(True)
        table.setWordWrap(False)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        table.verticalHeader().setDefaultSectionSize(42)
        return table

    def _populate_daily_overview(self, page: QWidget) -> None:
        t = lambda key, **kw: tr(self.language, key, **kw)
        layout = QVBoxLayout(page)
        try:
            records = read_daily_overview(self.record_directory)
        except OSError:
            message = QLabel(t('challenge_read_error'), page)
        else:
            if records:
                today = date.today()
                current, longest = daily_streaks((spec.day for spec, best in records if best), today)
                streaks = QLabel(t('daily_history_streaks', current=current, longest=longest), page)
                wrap_to_available_width(streaks)
                streaks.setToolTip(t('daily_history_streak_rule'))
                if any(best is None for _, best in records):
                    streaks.setText(streaks.text() + '\n' + t('daily_history_streak_partial'))
                layout.addWidget(streaks)
                evidence_note = QLabel(t('replay_explanation'), page)
                wrap_to_available_width(evidence_note)
                layout.addWidget(evidence_note)

                filters = QHBoxLayout()
                month = QComboBox(page)
                month.setObjectName('dailyHistoryMonth')
                month.addItem(t('daily_history_all_months'), '')
                months = {today.isoformat()[:7], *(spec.day.isoformat()[:7] for spec, _ in records)}
                for value in sorted(months, reverse=True):
                    month.addItem(value, value)
                month_label = QLabel(t('daily_history_month'), page)
                month_label.setBuddy(month)
                filters.addWidget(month_label)
                filters.addWidget(month, 1)
                order = QComboBox(page)
                order.setObjectName('dailyHistoryOrder')
                order.addItem(t('daily_history_newest'), 'newest')
                order.addItem(t('daily_history_oldest'), 'oldest')
                order_label = QLabel(t('daily_history_order'), page)
                order_label.setBuddy(order)
                filters.addWidget(order_label)
                filters.addWidget(order, 1)
                layout.addLayout(filters)

                summary = QLabel(page)
                summary.setObjectName('dailyHistorySummary')
                wrap_to_available_width(summary)
                layout.addWidget(summary)
                empty = QLabel(t('daily_history_no_matches'), page)
                wrap_to_available_width(empty)
                layout.addWidget(empty)

                # Cache the formatted score and its original date together. Filtering and
                # sorting should not reread files, regenerate ratings, or confuse row indices.
                rows = {}
                for spec, best in records:
                    day = spec.day.isoformat()
                    if spec.day > today:
                        values = [day, '—', '—', t('daily_history_future'), '—']
                    elif best is None:
                        values = [day, '—', '—', t('daily_history_unreadable'), '—']
                    else:
                        seconds, fraction = divmod(best['milliseconds'], 1000)
                        values = [day, str(best['steps']),
                                  f'{self._challenge_time(seconds)}.{fraction:03}',
                                  self._challenge_rating(spec, best['steps'], best['milliseconds']),
                                  self._score_evidence(best)]
                    rows[day] = (spec, best, values)
                headers = [t('daily_history_date'), t('moves'), t('time'), t('daily_history_rating'), t('replay_heading')]
                table = self._challenge_records_table(page, headers, [])
                table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
                layout.addWidget(table, 1)
                practice = QPushButton(t('daily_practice_open'), page)
                practice.setEnabled(False)
                practice.setToolTip(t('daily_practice_tooltip'))
                replay = QPushButton(t('replay_open'), page)
                replay.setObjectName('dailyScoreReplay')
                replay.setEnabled(False)
                page_size = 120
                page_number = 0
                visible_days = []
                navigation = QWidget(page)
                nav = QHBoxLayout(navigation)
                nav.setContentsMargins(0, 0, 0, 0)
                previous_page = QPushButton(t('history_previous_page'), navigation)
                previous_page.setObjectName('dailyPreviousPage')
                next_page = QPushButton(t('history_next_page'), navigation)
                next_page.setObjectName('dailyNextPage')
                page_label = QLabel(navigation)
                page_label.setObjectName('dailyPageLabel')
                page_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
                nav.addWidget(previous_page)
                nav.addWidget(page_label, 1)
                nav.addWidget(next_page)
                layout.addWidget(navigation)

                def selected_day() -> str | None:
                    item = table.item(table.currentRow(), 0)
                    if item is None or not item.isSelected():
                        return None
                    return item.text()

                def update_practice() -> None:
                    day = selected_day()
                    usable = day in rows and rows[day][1] is not None and rows[day][0].day <= min(today, date.today())
                    practice.setEnabled(usable)
                    replay.setEnabled(usable and self._has_replay(rows[day][1]))

                def open_practice() -> None:
                    day = selected_day()
                    if (day in rows and rows[day][1] is not None
                            and rows[day][0].day <= min(today, date.today())):
                        self._open_practice(daily=rows[day][0], dialog_parent=page.window())

                def open_replay():
                    day = selected_day()
                    if (day in rows and self._has_replay(rows[day][1])
                            and rows[day][0].day <= min(today, date.today())):
                        spec, best, _values = rows[day]
                        self._open_score_replay(page.window(),
                                                lambda: ChallengeRecords(self.record_directory, spec).load_replay(best),
                                                t('daily_date', date=day))

                def show_page(selected=None):
                    count = max(1, (len(visible_days) + page_size - 1) // page_size)
                    days = visible_days[page_number*page_size:(page_number+1)*page_size]
                    table.setUpdatesEnabled(False)
                    try:
                        with QSignalBlocker(table):
                            table.clearSelection()
                            table.setCurrentCell(-1, -1)
                            table.clearContents()
                            table.setRowCount(len(days))
                            for row, day in enumerate(days):
                                for col, value in enumerate(rows[day][2]):
                                    item = QTableWidgetItem(value)
                                    item.setToolTip(value)
                                    table.setItem(row, col, item)
                            if selected in days:
                                table.selectRow(days.index(selected))
                                table.scrollToItem(table.item(table.currentRow(), 0))
                            else:
                                table.scrollToTop()
                    finally:
                        table.setUpdatesEnabled(True)
                    page_label.setText(t('history_page', page=page_number+1, total=count))
                    previous_page.setEnabled(page_number > 0)
                    next_page.setEnabled(page_number+1 < count)
                    navigation.setVisible(count > 1)
                    empty.setVisible(not days)
                    update_practice()

                def refresh_rows() -> None:
                    nonlocal page_number, visible_days
                    selected = selected_day()
                    chosen_month = month.currentData()
                    visible_days = sorted((day for day in rows if not chosen_month or day[:7] == chosen_month),
                                          reverse=order.currentData() == 'newest')
                    future = sum(rows[day][0].day > today for day in visible_days)
                    unreadable = sum(rows[day][0].day <= today and rows[day][1] is None for day in visible_days)
                    valid = len(visible_days) - future - unreadable
                    summary.setText(t('daily_history_count', valid=valid, unreadable=unreadable)
                                    + (' · ' + t('daily_history_future_count', count=future) if future else ''))
                    page_number = visible_days.index(selected)//page_size if selected in visible_days else 0
                    show_page(selected)

                def change_page(offset):
                    nonlocal page_number
                    target = page_number + offset
                    if 0 <= target*page_size < len(visible_days):
                        page_number = target
                        show_page()

                table.itemSelectionChanged.connect(update_practice)
                practice.clicked.connect(open_practice)
                replay.clicked.connect(open_replay)
                previous_page.clicked.connect(lambda: change_page(-1))
                next_page.clicked.connect(lambda: change_page(1))
                month.currentIndexChanged.connect(refresh_rows)
                order.currentIndexChanged.connect(refresh_rows)
                actions = QHBoxLayout()
                actions.addWidget(practice)
                actions.addWidget(replay)
                layout.addLayout(actions)
                refresh_rows()
                return
            message = QLabel(t('daily_history_empty'), page)
        wrap_to_available_width(message)
        layout.addWidget(message)
        layout.addStretch()

    def _clear_hint(self) -> None:
        self._hint_snapshot = None
        self._next_hint = None
        self.board.solution_hint = None

    def _refresh_hint(self) -> None:
        if (self._hint_snapshot is not None and
                (self._hint_snapshot != self.game.positions or self.game.paused or self.game.finished)):
            self._clear_hint()
        active = self._hint_snapshot is not None
        self.hint_button.setEnabled(self.challenge is None and not self.game.paused and not self.game.finished
                                    and not self.board._motion.starts)
        self.hint_button.setText(tr(self.language, 'solution_button'))
        self.clear_hint_button.setEnabled(active)
        text = format_hint(self.language, self._next_hint) if active else tr(self.language, 'solution_idle')
        if self.hint_message.text() != text:
            self.hint_message.setText(text)
        hint = self._next_hint if active else None
        self.hint_portrait.setVisible(hint is not None)
        if hint is not None and self.hint_portrait.property('pieceIndex') != hint.piece:
            pixmap = self.board._images[hint.piece].scaled(56, 56, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                                         Qt.TransformationMode.SmoothTransformation)
            self.hint_portrait.setPixmap(pixmap.copy((pixmap.width()-56)//2, (pixmap.height()-56)//2, 56, 56))
            self.hint_portrait.setProperty('pieceIndex', hint.piece)
        self.board.solution_hint = hint
        self.board.update()

    def _request_hint(self) -> None:
        if self.challenge is not None or self.game.paused or self.game.finished or self.board._motion.starts:
            return
        self._next_hint = next_move(self.game.positions)
        if self._next_hint is not None:
            self.game.hint_count += 1
            if self._records_writable:
                self.profile.add(self.game.puzzle_id, 'hints')
            self._save_progress()
        self._hint_snapshot = self.game.positions
        self._refresh_hint()
        self.board.setFocus()

    def _dismiss_hint(self) -> None:
        self._clear_hint()
        self._refresh_hint()
        self.board.setFocus()

    def set_help_expanded(self, expanded: bool) -> None:
        with QSignalBlocker(self.help_toggle):
            self.help_toggle.setChecked(expanded)
        self.help_toggle.setText(tr(self.language, 'help_title') + ('  ▴' if expanded else '  ▾'))
        self.help_scroll.setVisible(expanded)
        self.side_layout.setStretch(self.help_spacer_index, 0 if expanded else 1)
        self.side_layout.invalidate()

    def _refresh_save_status(self) -> None:
        self.save_status.setText(tr(self.language, self._progress_state))
        if self._progress_state == 'save_restored':
            seconds = int(self.game.elapsed)
            detail = tr(self.language, 'save_restore_detail',
                        name=tr(self.language, 'puzzle_' + self.game.puzzle_id),
                        steps=self.game.steps, time=f'{seconds//60:02}:{seconds%60:02}')
        elif self._progress_state == 'save_conflict':
            detail = tr(self.language, 'save_conflict_detail')
        elif self._last_saved is not None:
            detail = tr(self.language, 'save_last', time=self._last_saved)
        else:
            detail = ''
        self.save_status.setToolTip(detail)
        self.save_status.setStyleSheet('color:' + ('#963C2D' if self._progress_state in
            ('save_error', 'save_conflict', 'save_invalid', 'save_locked', 'save_unavailable') else '#775136') +
            '; background:transparent;')
        self._save_status_changed.emit()

    def _load_readonly_profile(self) -> None:
        # Never restore the active board or mutate counters for another window.
        try:
            if self._progress_state == 'save_locked':
                self.record_directory = active_record_directory(self._data_directory)
            imported = self.record_directory != self._data_directory
            self.profile = ProgressStore(self.record_directory / 'progress.json').load(GameModel(), require_file=imported)
        except (OSError, ValueError):
            # The writer may have switched to another profile since the last refresh.
            self.profile = Profile()
        self.profile.import_legacy_scores(self.record_directory)

    def _load_best(self) -> None:
        self.records = RecordStore.for_puzzle(self.record_directory, self.game.puzzle_id)
        self.best = self.profile.best_scores.get(self.game.puzzle_id) or self.records.load()

    def enable_progress(self, directory: Path | None = None) -> None:
        """Opt in for the real app; self-tests never touch the player's save."""
        if self._progress_timer is not None:
            raise RuntimeError('Progress storage already initialized')
        if directory is not None:
            self._data_directory = Path(directory)
        self.record_directory = self._data_directory
        self._records_writable = False
        self.save_status.show()
        try:
            self._data_directory.mkdir(parents=True, exist_ok=True)
            lock = QLockFile(str(self._data_directory / 'progress.lock'))
            lock.setStaleLockTime(0)
            locked = lock.tryLock(0)
            if locked:
                self._progress_lock = lock
            self.record_directory = active_record_directory(self._data_directory)
        except (OSError, ValueError):
            self._progress_state = 'save_unavailable'
        else:
            if not locked:
                self._progress_state = 'save_locked'
            else:
                store = ProgressStore(self.record_directory / 'progress.json')
                try:
                    self.profile = store.load(self.game, require_file=self.record_directory != self._data_directory)
                except InvalidProgress:
                    self._progress_state = 'save_invalid'
                except OSError:
                    self._progress_state = 'save_unavailable'
                else:
                    self.progress_store = store
                    self._records_writable = True
                    self._progress_state = 'save_restored' if self.game.paused else 'save_ready'
                    # Import the old best records without inventing completion statistics.
                    self.profile.import_legacy_scores(self.record_directory)
                    try:
                        self.profile.sync_legacy_scores(self.record_directory)
                    except (OSError, ValueError):
                        self._save_failed = True
                        self._progress_state = 'save_error'
                    else:
                        self._synced_best = dict(self.profile.best_scores)
        if not self._records_writable:
            self._load_readonly_profile()
        self._load_best()
        self._reset_board_display()
        self._refresh_puzzle_labels()
        self._refresh_save_status()
        self._progress_timer = QTimer(self)
        self._progress_timer.setInterval(5000)
        self._progress_timer.timeout.connect(self._checkpoint_running_game)
        self._progress_timer.start()
        self._refresh_achievements()

    def _checkpoint_running_game(self) -> None:
        if self._progress_state == 'save_conflict':
            return
        if (self.challenge is None and self.game.running) or self._save_failed:
            self._save_progress()

    def _save_progress(self, *, retry_conflict: bool = False) -> bool:
        if self.progress_store is None:
            return False
        if self._progress_state == 'save_conflict' and not retry_conflict:
            return False
        try:
            changed = self.progress_store.save(self._classic_game if self.challenge is not None else self.game, self.profile)
            if changed:
                self._last_saved = datetime.now().strftime('%H:%M:%S')
            # Commit counters and best scores together before updating legacy mirrors.
            if self._save_failed or self.profile.best_scores != self._synced_best:
                self.profile.sync_legacy_scores(self.record_directory)
                self._synced_best = dict(self.profile.best_scores)
        except (OSError, ValueError) as exc:
            self._save_failed = True
            if isinstance(exc, ProgressConflict) or self._progress_state == 'save_conflict':
                self._progress_state = 'save_conflict'
            else:
                self._progress_state = 'save_error'
        else:
            self._save_failed = False
            self._progress_state = 'save_ready'
            # A win can precede a failed checkpoint. Unlock only after its
            # counters and score have been saved, including on a later retry.
            if self._pending_classic_achievements:
                self._pending_classic_achievements = False
                self._refresh_achievements()
        self._refresh_save_status()
        return not self._save_failed

    def _record_move(self, cost: int) -> None:
        if self._records_writable:
            self.profile.add(self.game.puzzle_id, 'moves', cost)
            if self.game.finished and self.game.steps >= PUZZLES[self.game.puzzle_id].minimum_steps:
                try:
                    replay = classic_replay(self.game)
                except InvalidReplay:
                    replay = None
                if replay is not None:
                    self.profile.record_completion(self.game)
                    self._pending_classic_achievements = True
                    self._new_best = self.profile.remember_best(self.game.puzzle_id, self.game.steps,
                                                                int(self.game.elapsed), replay=replay)
                    self._load_best()
        self._save_progress()
        if self.game.finished:
            self._refresh_puzzle_labels()

    def _reload_progress(self, parent: QDialog) -> bool:
        """Retry a failed startup read without switching records or initializing a missing file."""
        if (self._progress_state not in ('save_invalid', 'save_unavailable')
                or self._progress_lock is None or self.progress_store is not None
                or self.challenge is not None or self._challenge_transition):
            return False
        t = lambda key, **kwargs: tr(self.language, key, **kwargs)
        try:
            directory = active_record_directory(self._data_directory)
            preview = preview_local_profile(self._data_directory, directory)
            game = preview.game
            default = self._default_profile_name(directory)
            details = '\n'.join((
                f'{preview.name} · {default}' if preview.name else default,
                t('profile_import_preview_game', puzzle=t('puzzle_' + game.puzzle_id),
                  steps=game.steps, time=self._challenge_time(int(game.elapsed))),
                t('profile_last_saved', time=preview.modified.strftime('%Y-%m-%d %H:%M:%S')),
            ))
            if not self._confirm_discard(t('save_reload'), details + '\n\n' + t('save_reload_confirm'), parent=parent):
                return False
            if active_record_directory(self._data_directory) != directory:
                raise ProgressConflict('The active record changed')
            preview.verify(self._data_directory)
        except (OSError, ValueError, OverflowError):
            QMessageBox.warning(parent, t('save_reload'), t('save_reload_error'))
            return False
        self._use_profile(preview.store, preview.profile, game)
        return True

    def _recover_progress(self) -> bool:
        if (self._progress_state != 'save_invalid' or self._progress_lock is None
                or self.challenge is not None or self._challenge_transition):
            return False
        t = lambda key: tr(self.language, key)
        store = ProgressStore(self.record_directory / 'progress.json')
        try:
            if active_record_directory(self._data_directory) != self.record_directory:
                raise ProgressConflict('The active record changed')
            version = store.invalid_version()
            if not self._confirm_discard(t('save_recover'), t('save_recover_confirm')):
                return False
            if active_record_directory(self._data_directory) != self.record_directory:
                raise ProgressConflict('The active record changed')
            profile = Profile()
            profile.import_legacy_scores(self.record_directory)
            backup = store.archive_invalid(expected=version, restart=profile)
        except ProgressConflict:
            QMessageBox.warning(self, t('save_recover'), t('save_recover_changed'))
            return False
        except (OSError, ValueError):
            QMessageBox.warning(self, t('save_recover'), t('save_recover_error'))
            return False
        self._use_profile(store, profile, GameModel())
        QMessageBox.information(self, t('save_recover'),
                                tr(self.language, 'save_recover_backup', folder=backup.parent.name))
        return True

    def _backup_progress(self) -> None:
        if self.progress_store is None:
            return
        t = lambda key: tr(self.language, key)
        try:
            backup = self.progress_store.backup(self.game, self.profile)
        except (OSError, ValueError):
            QMessageBox.warning(self, t('save_backup'), t('save_backup_error'))
        else:
            QMessageBox.information(self, t('save_backup'),
                                    tr(self.language, 'save_backup_done', folder=backup.parent.name))

    def _export_profile(self, parent: QDialog, selected: LocalProfilePreview | None = None) -> None:
        if self.challenge is not None or self._challenge_transition:
            return
        if selected is None and self.progress_store is None:
            return
        if selected is not None and self._progress_lock is None:
            return
        t = lambda key: tr(self.language, key)
        directory = self.record_directory if selected is None else selected.store.path.parent
        title = t('profile_export' if selected is None else 'profile_export_selected')
        code = '' if directory == self._data_directory else '-' + directory.name[-8:].upper()
        filename = f'SanGuoHuaRongDao{code}-{datetime.now():%Y%m%d-%H%M%S}{ARCHIVE_SUFFIX}'
        picker = QFileDialog(parent, title, str(Path.home()), t('profile_archive_filter'))
        picker.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        picker.setDefaultSuffix(ARCHIVE_SUFFIX[1:])
        picker.selectFile(filename)
        if picker.exec() != QDialog.DialogCode.Accepted:
            return
        destination = Path(picker.selectedFiles()[0])
        try:
            if selected is None:
                export_profile(destination, directory, self.game, self.profile)
            else:
                export_local_profile(destination, self._data_directory, selected)
        except (OSError, ValueError):
            error = 'profile_export_error' if selected is None else 'profile_export_selected_error'
            QMessageBox.warning(parent, title, t(error))
        else:
            QMessageBox.information(parent, title, t('profile_export_done'))

    def _import_profile(self, parent: QDialog, *, activate: bool = True) -> Path | None:
        if self._progress_lock is None or self.challenge is not None or self._challenge_transition:
            return
        t = lambda key, **kwargs: tr(self.language, key, **kwargs)
        title = t('profile_import' if activate else 'profile_import_local')
        filename, _ = QFileDialog.getOpenFileName(
            parent, title, str(Path.home()),
            ';;'.join((t('profile_archive_filter'), t('profile_legacy_filter'))))
        if not filename:
            return
        source = Path(filename)

        def confirm(preview: ImportPreview) -> bool:
            details = '\n'.join((
                t('profile_import_preview_file', filename=source.name),
                t('profile_import_preview_game', puzzle=t('puzzle_' + preview.puzzle),
                  steps=preview.steps, time=self._challenge_time(preview.seconds)),
                t('profile_import_preview_scores', best=preview.best_scores,
                  challenges=preview.challenges, campaigns=preview.campaigns),
                t('profile_import_preview_activity', achievements=preview.achievements, checkins=preview.checkins),
            ))
            if preview.unverified_achievements:
                details += '\n' + t('profile_import_unverified_achievements', count=preview.unverified_achievements)
            message = details + '\n\n' + t('profile_import_confirm' if activate else 'profile_import_local_confirm')
            if not self._confirm_discard(title, message, parent=parent):
                return False
            if not activate or self.progress_store is None or self._save_progress():
                return True
            QMessageBox.warning(parent, t('profile_import'), t('profile_save_before_import_error'))
            return False

        try:
            imported = import_profile(source, self._data_directory, confirm=confirm, activate=activate)
        except (OSError, ValueError):
            QMessageBox.warning(parent, title, t('profile_import_error'))
            return
        if imported is None:
            return
        directory = imported[0].path.parent
        if activate:
            self._use_profile(*imported)
            QMessageBox.information(parent, title, t('profile_import_done'))
            parent.accept()
        else:
            QMessageBox.information(parent, title,
                                    t('profile_import_local_done', code=directory.name[-8:].upper()))
        return directory

    def _use_profile(self, store: ProgressStore, profile: Profile, game: GameModel) -> None:
        self._cancel_pending_win()
        self._hide_achievement_notice()
        self.record_directory = store.path.parent
        self.progress_store, self.profile, self.game = store, profile, game
        self.board.game = game
        self._records_writable = True
        self._save_failed = False
        self._pending_classic_achievements = False
        self._last_saved = None
        self._synced_best = dict(profile.best_scores)
        self._new_best = False
        self._progress_state = 'save_restored' if game.paused else 'save_ready'
        self._load_best()
        self._reset_board_display()
        self._refresh_puzzle_labels()
        self._refresh_save_status()
        self._refresh_achievements()

    def _default_profile_name(self, directory: Path) -> str:
        if directory == self._data_directory:
            return tr(self.language, 'profile_original')
        return tr(self.language, 'profile_imported', code=directory.name[-8:].upper())

    def _rename_profile(self, parent: QDialog, name_label: QLabel) -> None:
        directory = self.record_directory
        def commit(name: str) -> None:
            rename_profile(self._data_directory, directory, name)
            self._display_profile_name(name_label, directory)

        self._profile_name_dialog(parent, commit, copying=False)

    def _rename_selected_profile(self, parent: QDialog, selected: LocalProfilePreview) -> None:
        self._profile_name_dialog(parent, lambda name: rename_local_profile(self._data_directory, selected, name),
                                  copying=False, selected=selected)

    def _copy_selected_profile(self, parent: QDialog, selected: LocalProfilePreview) -> None:
        created = None

        def commit(name: str) -> None:
            nonlocal created
            created = copy_local_profile(self._data_directory, selected, name)

        self._profile_name_dialog(parent, commit, copying=True, selected=selected)
        if created is not None:
            QMessageBox.information(parent, tr(self.language, 'profile_copy_selected'),
                                    tr(self.language, 'profile_copy_selected_done', code=created.name[-8:].upper()))

    def _archive_selected_profile(self, parent: QDialog, selected: LocalProfilePreview) -> None:
        if self._progress_lock is None or self.challenge is not None or self._challenge_transition:
            return
        archived = not selected.archived
        t = lambda key: tr(self.language, key)
        title = t('profile_archive_selected' if archived else 'profile_unarchive_selected')
        if archived and not self._confirm_discard(title, t('profile_archive_confirm'), parent=parent):
            return
        try:
            set_local_profile_archived(self._data_directory, selected, archived)
        except (OSError, ValueError):
            QMessageBox.warning(parent, title, t('profile_archive_error'))

    def _copy_profile(self, parent: QWidget) -> bool:
        directory = self.record_directory
        created = None

        def commit(name: str) -> None:
            nonlocal created
            # A first launch may have no original file yet. Keep it selectable.
            if not self._save_failed and not self.progress_store.path.exists():
                if not self._save_progress():
                    raise OSError('Could not initialize the original save')
            created = save_profile_copy(self._data_directory, directory, self.game, self.profile, name)

        self._profile_name_dialog(parent, commit, copying=True)
        if created is None:
            return False
        self._use_profile(*created)
        return True

    def _profile_name_dialog(self, parent: QWidget, on_save: Callable[[str], None], *, copying: bool,
                             selected: LocalProfilePreview | None = None) -> None:
        if (self._progress_lock is None or (selected is None and self.progress_store is None)
                or self.challenge is not None or self._challenge_transition):
            return
        def t(key, **kwargs):
            return tr(self.language, key, **kwargs)

        directory = self.record_directory if selected is None else selected.store.path.parent
        source_name = profile_label(directory) if selected is None else selected.name
        identity = self._default_profile_name(directory)
        default = t('profile_copy_default', time=datetime.now().strftime('%m-%d %H:%M:%S')) if copying else identity
        title_key = ('profile_copy' if selected is None else 'profile_copy_selected') if copying else (
            'profile_rename' if selected is None else 'profile_rename_selected')
        hint_key = ('profile_copy_hint' if selected is None else 'profile_copy_selected_hint') if copying else 'profile_name_hint'
        error_key = ('profile_copy_error' if selected is None else 'profile_copy_selected_error') if copying else (
            'profile_name_error' if selected is None else 'profile_rename_selected_error')
        dialog = QDialog(parent)
        dialog.setWindowTitle(t(title_key))
        dialog.setMinimumWidth(430 if copying else 380)
        layout = QVBoxLayout(dialog)
        if selected is not None and copying:
            source = QLabel(f'{source_name} · {identity}' if source_name else identity, dialog)
            source.setTextFormat(Qt.TextFormat.PlainText)
            source.setWordWrap(True)
            layout.addWidget(source)
        title = QLabel(t('profile_copy_name') if copying else default, dialog)
        layout.addWidget(title)
        field = QLineEdit(default if copying else source_name, dialog)
        field.setPlaceholderText(default)
        field.setClearButtonEnabled(True)
        field.selectAll()
        title.setBuddy(field)
        layout.addWidget(field)
        hint = QLabel(dialog)
        hint.setWordWrap(True)
        layout.addWidget(hint)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel, dialog)
        save = buttons.button(QDialogButtonBox.StandardButton.Save)
        save.setText(t(title_key if copying else 'profile_save_name'))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(t('confirm_no'))
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)

        def validate(text: str) -> None:
            try:
                normalize_profile_label(text)
            except ValueError:
                save.setEnabled(False)
                hint.setText(t('profile_name_invalid', limit=MAX_LABEL_LENGTH))
            else:
                save.setEnabled(True)
                hint.setText(t(hint_key, limit=MAX_LABEL_LENGTH))

        def commit() -> None:
            try:
                name = normalize_profile_label(field.text())
                on_save(name or (default if copying else ''))
            except (OSError, ValueError):
                hint.setText(t(error_key))
                return
            dialog.accept()

        field.textChanged.connect(validate)
        validate(field.text())
        buttons.accepted.connect(commit)
        try:
            self._exec_preferences_dialog(dialog)
        finally:
            dialog.deleteLater()

    def _display_profile_name(self, label: QLabel, directory: Path) -> None:
        default = self._default_profile_name(directory)
        name = profile_label(directory) or default
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setText(label.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, 200))
        label.setAccessibleName(name)
        label.setToolTip(f'<b>{escape(name)}</b><br>{escape(default)}' if name != default else default)

    def _switch_profile(self, parent: QDialog, choices: list[tuple[Path, datetime]] | None = None) -> None:
        if self._progress_lock is None or self.challenge is not None or self._challenge_transition:
            return
        current = None if self._progress_state == 'save_unavailable' else self.record_directory
        if choices is None:
            try:
                choices = local_profiles(self._data_directory, current)
            except OSError:
                QMessageBox.warning(parent, tr(self.language, 'profile_switch'),
                                    tr(self.language, 'profile_switch_error'))
                return
        dialog = ProfileSwitchDialog(parent, self.language, self._data_directory, current, choices,
                                     self.progress_store is not None, self._default_profile_name,
                                     self.board.position_thumbnail, self._export_profile,
                                     self._rename_selected_profile, self._copy_selected_profile,
                                     self._archive_selected_profile,
                                     lambda parent: self._import_profile(parent, activate=False))
        try:
            if self._exec_preferences_dialog(dialog) != QDialog.DialogCode.Accepted:
                return
            selected = dialog.selected
        finally:
            dialog.deleteLater()
        if selected is None or selected.archived:
            return
        if self.progress_store is not None and not self._save_progress():
            QMessageBox.warning(parent, tr(self.language, 'profile_switch'),
                                tr(self.language, 'profile_switch_save_error'))
            return
        try:
            selected.activate(self._data_directory)
        except (OSError, ValueError):
            QMessageBox.warning(parent, tr(self.language, 'profile_switch'),
                                tr(self.language, 'profile_switch_error'))
            return
        self._use_profile(selected.store, selected.profile, selected.game)
        parent.accept()

    def _open_data_folder(self) -> None:
        if (not self.record_directory.is_dir() or not QDesktopServices.openUrl(
                QUrl.fromLocalFile(str(self.record_directory.resolve())))):
            QMessageBox.warning(self, tr(self.language, 'save_folder'),
                                tr(self.language, 'save_folder_error'))

    def _open_statistics(self) -> None:
        if self._progress_state == 'save_locked':
            self._load_readonly_profile()
            self._load_best()
        t = lambda key, **kwargs: tr(self.language, key, **kwargs)
        dialog = QDialog(self)
        dialog.setWindowTitle(t('stats_title'))
        dialog.resize(650, 620)
        dialog.setStyleSheet(DIALOG_STYLE)
        layout = QVBoxLayout(dialog)
        heading_row = QHBoxLayout()
        title = QLabel(t('stats_title'), dialog)
        title.setFont(font(16, True))
        identity = QVBoxLayout()
        identity.setSpacing(2)
        identity.addWidget(title)
        heading_row.addLayout(identity)
        heading_row.addStretch()
        if self.progress_store is not None or self._progress_state == 'save_locked':
            name_label = QLabel(dialog)
            self._display_profile_name(name_label, self.record_directory)
            identity.addWidget(name_label)
        if self._progress_lock is not None and self.challenge is None and not self._challenge_transition:
            if self.progress_store is not None:
                rename = QPushButton(t('profile_rename'), dialog)
                rename.setAutoDefault(False)
                rename.clicked.connect(lambda: self._rename_profile(dialog, name_label))
                heading_row.addWidget(rename)
                copy = QPushButton(t('profile_copy'), dialog)
                copy.setAutoDefault(False)
                def copy_and_close():
                    if self._copy_profile(dialog):
                        dialog.accept()
                copy.clicked.connect(copy_and_close)
                heading_row.addWidget(copy)
            manage = QPushButton(t('profile_manage'), dialog)
            manage.setAutoDefault(False)
            manage.clicked.connect(lambda: self._switch_profile(dialog))
            heading_row.addWidget(manage)
        layout.addLayout(heading_row)
        scroll = QScrollArea(dialog)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget(scroll)
        rows = QVBoxLayout(content)
        totals = {key: sum(row[key] for row in self.profile.stats.values())
                  for key in next(iter(self.profile.stats.values()))}
        completed = sum(bool(row['wins'] or puzzle in self.profile.best_scores)
                        for puzzle, row in self.profile.stats.items())
        def duration(seconds):
            return f'{seconds//3600:02}:{seconds//60%60:02}:{seconds%60:02}'
        metrics = QGridLayout()
        for index, (key, value) in enumerate((('stats_wins', totals['wins']),
                ('stats_completed', f'{completed}/{len(PUZZLES)}'),
                ('stats_unassisted', totals['unassisted_wins']),
                ('stats_optimal', totals['optimal_wins']), ('stats_moves', totals['moves']),
                ('stats_undos', totals['undos']), ('stats_hints', totals['hints']),
                ('stats_completed_time', duration(totals['completed_seconds'])))):
            card = QFrame(content)
            card.setStyleSheet('QFrame{background:#FAEED8;border:1px solid #CFAF80;border-radius:8px;} QLabel{border:0;background:transparent;}')
            column = QVBoxLayout(card)
            name = QLabel(t(key), card)
            wrap_to_available_width(name)
            number = QLabel(str(value), card)
            number.setFont(font(17, True))
            wrap_to_available_width(number)
            column.addWidget(name)
            column.addWidget(number)
            metrics.addWidget(card, index//2, index%2)
        rows.addLayout(metrics)
        summary = QLabel(t('stats_summary', wins=totals['wins']), content)
        wrap_to_available_width(summary)
        rows.addWidget(summary)
        evidence_note = QLabel(t('replay_explanation'), content)
        wrap_to_available_width(evidence_note)
        rows.addWidget(evidence_note)
        for puzzle_id, puzzle in PUZZLES.items():
            card = QFrame(content)
            card.setStyleSheet('QFrame{background:#FAEED8;border:1px solid #CFAF80;border-radius:8px;} QLabel{border:0;background:transparent;}')
            column = QVBoxLayout(card)
            row = self.profile.stats[puzzle.id]
            best = self.profile.best_scores.get(puzzle.id) or RecordStore.for_puzzle(self.record_directory, puzzle.id).load()
            heading = QLabel(('✓ ' if best or row['wins'] else '○ ') + t('puzzle_' + puzzle_id), card)
            heading.setFont(font(12, True))
            wrap_to_available_width(heading)
            column.addWidget(heading)
            best_text = (t('best', steps=best['steps'], time=f"{best['seconds']//60:02}:{best['seconds']%60:02}")
                         if best else t('best_none'))
            if best:
                best_text += '\n' + t('stats_gap', steps=max(0, best['steps'] - puzzle.minimum_steps))
                best_text += ' · ' + t('replay_verified' if puzzle.id in self.profile.best_replays else 'replay_legacy')
            if puzzle.id in self.profile.fastest_seconds:
                best_text += '\n' + t('stats_fastest', time=duration(self.profile.fastest_seconds[puzzle.id]))
            body = QLabel(best_text + '\n' + t('stats_counts', **row), card)
            body.setTextFormat(Qt.TextFormat.PlainText)
            wrap_to_available_width(body)
            column.addWidget(body)
            if best:
                replay = QPushButton(t('replay_open'), card)
                replay.setObjectName('classicReplay_' + puzzle.id)
                path = self.profile.best_replays.get(puzzle.id)
                score = self.profile.best_scores.get(puzzle.id)
                replay.setEnabled(bool(path and score))
                if path and score:
                    evidence = ReplayEvidence(puzzle, path, score['steps'], score['seconds']*1000)
                    replay.clicked.connect(lambda checked=False, e=evidence, name=t('puzzle_' + puzzle_id):
                                           self._open_score_replay(dialog, lambda: (e,), name))
                column.addWidget(replay)
            rows.addWidget(card)
        rows.addStretch()
        scroll.setWidget(content)
        layout.addWidget(scroll)
        status = QLabel(dialog)
        wrap_to_available_width(status)
        retry = None

        def update_status():
            state = self._progress_state
            message = t('save_conflict_detail' if state == 'save_conflict' else state)
            if self._last_saved is not None and state != 'save_conflict':
                message += ' · ' + t('save_last', time=self._last_saved)
            status.setText(message)
            if retry is not None:
                read = state in ('save_invalid', 'save_unavailable')
                retry.setText(t('save_reload' if read else 'save_retry'))
                retry.setVisible(read or state in ('save_conflict', 'save_error'))

        def retry_progress():
            if self._progress_state in ('save_invalid', 'save_unavailable'):
                if self._reload_progress(dialog):
                    dialog.accept()
            elif not self._save_progress(retry_conflict=True) and self._progress_state == 'save_conflict':
                status.setText(t('profile_retry_conflict'))

        if self._progress_timer is not None:
            status_row = QHBoxLayout()
            status_row.addWidget(status, 1)
            if self._progress_lock is not None and self.challenge is None and not self._challenge_transition:
                retry = QPushButton(dialog)
                retry.setAutoDefault(False)
                retry.clicked.connect(retry_progress)
                status_row.addWidget(retry)
            layout.addLayout(status_row)
            update_status()
        buttons = QHBoxLayout()
        folder = QPushButton(t('save_folder'), dialog)
        folder.clicked.connect(self._open_data_folder)
        buttons.addWidget(folder)
        if self.progress_store is not None:
            backup = QPushButton(t('save_backup'), dialog)
            backup.clicked.connect(self._backup_progress)
            buttons.addWidget(backup)
            export = QPushButton(t('profile_export'), dialog)
            export.clicked.connect(lambda: self._export_profile(dialog))
            buttons.addWidget(export)
        if self._progress_lock is not None:
            restore = QPushButton(t('profile_import'), dialog)
            restore.clicked.connect(lambda: self._import_profile(dialog))
            buttons.addWidget(restore)
        if self._progress_state == 'save_invalid' and self._progress_lock is not None:
            recover = QPushButton(t('save_recover'), dialog)
            def recover_and_close():
                if self._recover_progress():
                    dialog.accept()
            recover.clicked.connect(recover_and_close)
            buttons.addWidget(recover)
        buttons.addStretch()
        button = QPushButton(t('dialog_ok'), dialog)
        button.clicked.connect(dialog.accept)
        buttons.addWidget(button)
        layout.addLayout(buttons)
        self._save_status_changed.connect(update_status)
        try:
            self._exec_preferences_dialog(dialog)
        finally:
            self._save_status_changed.disconnect(update_status)
            dialog.deleteLater()

    def _hide_achievement_notice(self):
        self._recent_achievement_ids = ()
        self.achievement_notice.hide()

    def _update_achievement_notice(self):
        if self._recent_achievement_ids:
            names = ' · '.join(tr(self.language, 'ach_' + key) for key in self._recent_achievement_ids)
            self.achievement_notice.setText(tr(self.language, 'achievement_new', names=names))
            self.achievement_notice.show()
            self._achievement_timer.start(6000)

    def _refresh_achievements(self):
        # Never persist counters from a read-only or invalid classic profile.
        if (not self._records_writable or self._progress_lock is None
                or self.progress_store is None or self._save_failed):
            return
        try:
            _, new = AchievementStore(self.record_directory).update(self.profile)
        except (OSError, ValueError):
            self._recent_achievement_ids = ()
            self.achievement_notice.setText(tr(self.language, 'achievement_error'))
            self.achievement_notice.show()
            self._achievement_timer.start(6000)
            return
        if new:
            self._recent_achievement_ids = tuple(a.id for a in ACHIEVEMENTS if a.id in new)
            self._update_achievement_notice()

    def _open_campaign(self):
        if self.challenge is not None or self._challenge_transition:
            return
        t = lambda key, **kw: tr(self.language, key, **kw)
        dialog = QDialog(self)
        dialog.setWindowTitle(t('campaign_title'))
        dialog.setMinimumWidth(380)
        layout = QVBoxLayout(dialog)
        description = QLabel(t('campaign_rules'))
        wrap_to_available_width(description)
        layout.addWidget(description)
        difficulty = QComboBox(dialog)
        for key in DIFFICULTIES:
            difficulty.addItem(t('challenge_' + key), key)
        difficulty.setCurrentIndex(1)
        layout.addWidget(difficulty)
        best_label = QLabel()
        wrap_to_available_width(best_label)
        layout.addWidget(best_label)
        replay = QPushButton(t('replay_open'), dialog)
        replay.setObjectName('campaignScoreReplay')
        layout.addWidget(replay)
        selected = None

        def update_best(_index=0):
            nonlocal selected
            selected = None
            replay.setEnabled(False)
            try:
                store = CampaignRecords(self.record_directory, difficulty.currentData())
                best = store.load()
                ms = best.get('milliseconds', 0)
                text = t('challenge_best', steps=best['steps'], time=f'{self._challenge_time(ms//1000)}.{ms%1000:03}') if best else t('challenge_no_best')
                if best:
                    text += '\n' + self._score_evidence(best)
                if self._has_replay(best):
                    selected = store, best
                    replay.setEnabled(True)
            except (OSError, ValueError):
                text = t('challenge_read_error')
            best_label.setText(text)

        def open_replay():
            if selected is not None:
                store, best = selected
                self._open_score_replay(dialog, lambda: store.load_replay(best),
                                        t('campaign_title') + ' · ' + t('challenge_' + store.difficulty))

        replay.clicked.connect(open_replay)
        difficulty.currentIndexChanged.connect(update_best)
        update_best()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, dialog)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(t('challenge_start'))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(t('confirm_no'))
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if self._exec_preferences_dialog(dialog) != QDialog.DialogCode.Accepted:
            return
        writable = self._records_writable and self._progress_lock is not None
        if not writable and not self._confirm_discard(t('campaign_title'), t('challenge_readonly_confirm')):
            return
        was_running = self.game.running
        if was_running:
            self.game.toggle_pause()
        if not self._save_before_leaving(for_challenge=True):
            if was_running:
                self.game.toggle_pause()
            self._update_stats()
            return
        self._update_stats()
        campaign = CampaignDialog(self, difficulty.currentData(), writable)
        self._exec_preferences_dialog(campaign)
        self._update_stats()

    def _open_practice(self, *, daily: DailyChallengeSpec | None = None,
                       dialog_parent: QWidget | None = None,
                       choose: Callable[[], Puzzle | None] | None = None) -> None:
        if self.challenge is not None or self._challenge_transition:
            return
        if daily is not None and daily.day > date.today():
            return
        with self._pause_for_practice():
            puzzle = choose() if choose is not None else None
            if choose is not None and puzzle is None:
                return
            dialog = PracticePuzzleDialog(self, daily=daily, dialog_parent=dialog_parent, puzzle=puzzle)
            try:
                self._exec_preferences_dialog(dialog)
            finally:
                dialog.deleteLater()

    @contextmanager
    def _pause_for_practice(self):
        was_running = self.game.running
        if was_running:
            self.game.toggle_pause()
            self._update_stats()
        try:
            yield
        finally:
            if was_running:
                self.game.toggle_pause()
                self._update_stats()
            self.board.setFocus()

    def _prompt_practice_code(self, parent: QWidget) -> Puzzle | None:
        dialog = PracticeCodeDialog(parent, self.language)
        try:
            if self._exec_preferences_dialog(dialog) == QDialog.DialogCode.Accepted:
                return dialog.puzzle
            return None
        finally:
            dialog.deleteLater()

    def _open_daily_practice_calendar(self) -> None:
        if self.challenge is not None or self._challenge_transition:
            return
        with self._pause_for_practice():
            dialog = DailyPracticeCalendarDialog(self)
            try:
                self._exec_preferences_dialog(dialog)
            finally:
                dialog.deleteLater()

    def _open_achievements(self) -> None:
        if self.challenge is not None:
            return
        if self._progress_state == 'save_locked':
            self._load_readonly_profile()
        t = lambda key, **kw: tr(self.language, key, **kw)
        store = AchievementStore(self.record_directory)
        error = False
        try:
            unlocked = store.load()
            if self._records_writable and self._progress_lock is not None and self._save_progress():
                unlocked, new = store.update(self.profile)
                if new:
                    self._recent_achievement_ids = tuple(a.id for a in ACHIEVEMENTS if a.id in new)
                    self._update_achievement_notice()
        except (OSError, ValueError, RecursionError):
            unlocked = frozenset()
            error = True
        try:
            progress = achievement_progress(self.profile, self.record_directory)
        except (OSError, ValueError, RecursionError):
            progress = dict.fromkeys((a.id for a in ACHIEVEMENTS), 0)
            error = True
        verified, historical = partition_unlocks(unlocked, progress)
        dialog = QDialog(self)
        dialog.setWindowTitle(t('achievement_title'))
        dialog.setStyleSheet(DIALOG_STYLE)
        dialog.resize(650, 540)
        layout = QVBoxLayout(dialog)
        heading = QLabel(t('achievement_count', done=len(verified), total=len(ACHIEVEMENTS)))
        heading.setFont(font(15, True))
        layout.addWidget(heading)
        meter = QProgressBar(dialog)
        meter.setRange(0, len(ACHIEVEMENTS))
        meter.setValue(len(verified))
        layout.addWidget(meter)
        if historical:
            notice = QLabel(t('achievement_uncorroborated_notice', count=len(historical)))
            wrap_to_available_width(notice)
            layout.addWidget(notice)
        if error:
            layout.addWidget(QLabel(t('achievement_error')))
        scroll = QScrollArea(dialog)
        scroll.setWidgetResizable(True)
        content = QWidget(scroll)
        cards = QGridLayout(content)
        for i, item in enumerate(ACHIEVEMENTS):
            card, box = self._section_card(content)
            earned = item.id in verified
            badge = QLabel()
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            badge.setPixmap(achievement_medal(i, item.tier, earned))
            box.addWidget(badge)
            name = QLabel(t('ach_' + item.id))
            name.setFont(font(12, True))
            wrap_to_available_width(name)
            box.addWidget(name)
            detail = QLabel(t('ach_desc_' + item.id))
            wrap_to_available_width(detail)
            box.addWidget(detail)
            state_key = ('achievement_unlocked' if earned else
                         'achievement_uncorroborated' if item.id in historical else 'achievement_locked')
            state = QLabel(t(state_key) + ('' if earned else
                           f" · {min(progress[item.id], item.target)}/{item.target}"))
            wrap_to_available_width(state)
            box.addWidget(state)
            cards.addWidget(card, i // 2, i % 2)
        scroll.setWidget(content)
        layout.addWidget(scroll)
        done = QPushButton(t('dialog_ok'), dialog)
        done.clicked.connect(dialog.accept)
        layout.addWidget(done)
        self._exec_preferences_dialog(dialog)

    def _open_settings(self) -> None:
        t = lambda key: tr(self.language, key)
        dialog = QDialog(self)
        dialog.setWindowTitle(t('settings'))
        dialog.setMinimumWidth(360)
        dialog.setFont(font(11))
        dialog.setStyleSheet(DIALOG_STYLE)
        layout = QFormLayout(dialog)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(12)
        speed = QComboBox(dialog)
        for key in ('slow', 'normal', 'fast'):
            speed.addItem(t('speed_' + key), key)
        speed.setCurrentIndex(speed.findData(self.animation_speed))
        dim = QSlider(Qt.Orientation.Horizontal, dialog)
        dim.setObjectName('backgroundDimSlider')
        dim.setRange(0, 65)
        dim.setValue(self.background_dim)
        layout.addRow(t('speed_heading'), speed)
        dim_row = QHBoxLayout()
        dim_value = QLabel(f'{dim.value()}%')
        dim.valueChanged.connect(lambda value: dim_value.setText(f'{value}%'))
        dim_row.addWidget(dim, 1)
        dim_row.addWidget(dim_value)
        layout.addRow(t('background_dim'), dim_row)
        opacity = QSlider(Qt.Orientation.Horizontal, dialog)
        opacity.setObjectName('boardOpacitySlider')
        opacity.setRange(0, 100)
        opacity.setValue(self.board_opacity)
        opacity_row = QHBoxLayout()
        opacity_value = QLabel(f'{opacity.value()}%')
        opacity.valueChanged.connect(lambda value: opacity_value.setText(f'{value}%'))
        opacity.valueChanged.connect(self.board.set_board_opacity)
        opacity_row.addWidget(opacity, 1)
        opacity_row.addWidget(opacity_value)
        layout.addRow(t('board_opacity'), opacity_row)
        description = QLabel(t('board_opacity_help'))
        wrap_to_available_width(description)
        layout.addRow(description)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, dialog)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(t('dialog_ok'))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(t('confirm_no'))
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        reset = buttons.addButton(t('restore_defaults'), QDialogButtonBox.ButtonRole.ResetRole)
        reset.clicked.connect(lambda: (speed.setCurrentIndex(speed.findData('normal')), dim.setValue(22), opacity.setValue(100)))
        layout.addRow(buttons)
        try:
            accepted = self._exec_preferences_dialog(dialog) == QDialog.DialogCode.Accepted
        finally:
            # Rejecting the dialog restores the last committed preference.
            self.board.set_board_opacity(self.board_opacity)
        if accepted:
            self.board_opacity = opacity.value()
            self.board.set_board_opacity(self.board_opacity)
            self.settings.setValue('ui/board_opacity', self.board_opacity)
            self.background_dim = dim.value()
            self.background.dim = self.background_dim
            self.background.update()
            self.settings.setValue('ui/background_dim', self.background_dim)
            self.speed_combo.setCurrentIndex(self.speed_combo.findData(speed.currentData()))
            self.settings.sync()

    def _open_about(self) -> None:
        t = lambda key: tr(self.language, key)
        dialog = QDialog(self)
        dialog.setWindowTitle(t('about'))
        layout = QVBoxLayout(dialog)
        title = QLabel(t('main_title') + ' · V' + __version__)
        title.setFont(font(16, True))
        layout.addWidget(title)
        layout.addWidget(QLabel(t('edition')))
        layout.addWidget(QLabel('MIT License · OrangePerfume'))
        # Rich-text anchors otherwise inherit the Windows accent/link color.
        link = QLabel('<a href="https://github.com/OrangePerfume/SanGuoHuaRongDao" '
                      'style="color:#62402B; text-decoration:underline;">GitHub · SanGuoHuaRongDao</a>')
        link.setObjectName('aboutProjectLink')
        link.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse |
                                     Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
        link.setOpenExternalLinks(True)
        layout.addWidget(link)
        button = QPushButton(t('dialog_ok'))
        button.clicked.connect(dialog.accept)
        layout.addWidget(button)
        self._exec_preferences_dialog(dialog)

    def _exec_preferences_dialog(self, dialog: QDialog) -> int:
        if not dialog.styleSheet():
            dialog.setStyleSheet(DIALOG_STYLE)
        was_confirming = self._restart_confirming
        self._restart_confirming = True
        self._win_timer.stop()
        try:
            return dialog.exec()
        finally:
            self._restart_confirming = was_confirming
            self._queue_win_dialog()

    def _make_move(self,index:int,dx:int,dy:int,count:int) -> None:
        old=self.game.positions[index]
        changed=(self.challenge.move((index,), dx, dy, count) if self.challenge is not None
                 else self.game.move(index,dx,dy,count))
        if changed:
            self.board.hide_targets()
            self.board.animate(index,old, completed=self.game.finished)
            if self.challenge is None:
                self._record_move(changed)
                self._update_stats()
                if self.game.finished:
                    self._schedule_win()
        if self.challenge is not None:
            self._update_stats()

    def _make_group_move(self, indices: tuple[int, ...], dx: int, dy: int, count: int) -> None:
        original = {i: self.game.positions[i] for i in indices}
        changed = (self.challenge.move(indices, dx, dy, count) if self.challenge is not None
                   else self.game.move_group(indices, dx, dy, count))
        if changed:
            self.board.hide_targets()
            self.board.animate_group(original, completed=self.game.finished)
            if self.challenge is None:
                self._record_move(len(indices) * changed)
                self._update_stats()
                if self.game.finished:
                    self._schedule_win()
        if self.challenge is not None:
            self._update_stats()

    def _schedule_win(self) -> None:
        """Schedule a single notification for the current completed game."""
        self._win_pending = True
        self._queue_win_dialog()

    def _queue_win_dialog(self) -> None:
        # Start the short post-animation delay only after motion has settled.
        # A speed change can retarget motion, so do not use a fixed duration.
        if (self._win_pending and self.game.finished
                and not self._restart_confirming and not self._challenge_transition and not self.board._motion.starts
                and not self._win_timer.isActive()):
            self._win_timer.start()

    def _cancel_pending_win(self) -> None:
        self._win_pending = False
        self._win_timer.stop()

    def _win(self) -> None:
        if (not self._win_pending or not self.game.finished
                or self._restart_confirming or self.board._motion.starts):
            return
        # Consume the notification before opening a modal nested event loop.
        self._cancel_pending_win()
        self._show_win_dialog()

    def _show_win_dialog(self) -> None:
        seconds=int(self.game.elapsed)
        score_saved = self._records_writable
        if self.progress_store is not None:
            score_saved = self._save_progress() if self._save_failed else True
        elif self._progress_timer is None and score_saved:
            # Standalone non-persistent windows (including existing GUI tests).
            try:
                if self.records.update_best(self.game.steps, seconds):
                    self.best = self.records.load()
            except (OSError, ValueError):
                score_saved = False
        self._update_stats()
        message = tr(self.language, 'win_message', steps=self.game.steps,
                     time=f'{seconds//60:02}:{seconds%60:02}')
        if self._new_best and score_saved:
            message += '\n\n' + tr(self.language, 'win_new_best')
        if not score_saved:
            message += '\n\n' + tr(self.language, 'win_save_error')
        dialog = QMessageBox(self)
        dialog.setStyleSheet(DIALOG_STYLE)
        dialog.setWindowTitle(tr(self.language, 'win_title'))
        dialog.setIcon(QMessageBox.Icon.Information)
        dialog.setText(message)
        dialog.setStandardButtons(QMessageBox.StandardButton.Ok)
        dialog.button(QMessageBox.StandardButton.Ok).setText(tr(self.language, 'dialog_ok'))
        dialog.exec()

    def _undo(self) -> None:
        if self.challenge is not None:
            return
        before = self.game.positions
        if self.game.undo():
            self._cancel_pending_win()
            old_positions = {i: old for i, old in enumerate(before)
                             if old != self.game.positions[i]}
            self.board.clear_selection()
            self.board.animate_group(old_positions)
            if self._records_writable:
                self.profile.add(self.game.puzzle_id, 'undos')
            self._save_progress()
            self._update_stats()

    def _refresh_puzzle_labels(self) -> None:
        puzzle = self.game.layout
        t = lambda key, **kwargs: tr(self.language, key, **kwargs)
        name = t(self.board.title_key or 'puzzle_' + puzzle.id)
        self.random_puzzle_action.setText(t('random_puzzle'))
        self.practice_code_action.setText(t('practice_code_open'))
        self.today_practice_action.setText(t('daily_practice_open_today'))
        self.daily_practice_action.setText(t('daily_practice_by_date'))
        self.puzzle_button.setToolTip(t('puzzle_select_tooltip', name=name))
        self.puzzle_button.setAccessibleName(t('puzzle_select_tooltip', name=name))
        self.chapter_header.setText(t('chapter_title') if puzzle.id == 'classic' else name)
        self.tagline_label.setText(t('puzzle_minimum', steps=puzzle.minimum_steps))
        for puzzle_id, action in self.puzzle_actions.items():
            label = t('puzzle_menu_item', name=t('puzzle_' + puzzle_id),
                      steps=PUZZLES[puzzle_id].minimum_steps)
            completed = bool(self.profile.stats[puzzle_id]['wins'] or puzzle_id in self.profile.best_scores)
            action.setText(label + (t('puzzle_completed_suffix') if completed else ''))
            action.setChecked(puzzle_id == puzzle.id)
        self.board.update()

    def _confirm_discard(self, title: str, message: str, *, parent: QWidget | None = None) -> bool:
        dialog = QMessageBox(self if parent is None else parent)
        dialog.setStyleSheet(DIALOG_STYLE)
        dialog.setWindowTitle(title)
        dialog.setIcon(QMessageBox.Icon.Question)
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText(message)
        dialog.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        dialog.setDefaultButton(QMessageBox.StandardButton.No)
        dialog.button(QMessageBox.StandardButton.Yes).setText(tr(self.language, 'confirm_yes'))
        dialog.button(QMessageBox.StandardButton.No).setText(tr(self.language, 'confirm_no'))
        was_confirming = self._restart_confirming
        self._restart_confirming = True
        self._win_timer.stop()
        try:
            accepted = dialog.exec() == QMessageBox.StandardButton.Yes
        finally:
            self._restart_confirming = was_confirming
        if not accepted:
            self._queue_win_dialog()
        return accepted

    def select_puzzle(self, puzzle_id: str) -> bool:
        if puzzle_id not in PUZZLES:
            raise ValueError('Unknown puzzle')
        if self.challenge is not None or puzzle_id == self.game.puzzle_id:
            return False
        # Restore the old checked action until the player confirms the switch.
        self.puzzle_actions[self.game.puzzle_id].setChecked(True)
        if self.game.steps and not self._confirm_discard(
                tr(self.language, 'puzzle_switch_title'),
                tr(self.language, 'puzzle_switch_confirm',
                   name=tr(self.language, 'puzzle_' + puzzle_id))):
            return False
        self._cancel_pending_win()
        self.game.select_puzzle(puzzle_id)
        self._new_best = False
        self._load_best()
        self._reset_board_display()
        self._refresh_puzzle_labels()
        self._save_progress()
        return True

    def _reset_board_display(self) -> None:
        self._clear_hint()
        self.board.clear_selection()
        self.board.clear_animation()
        self._on_selection_changed(tr(self.language, 'selection_none'))
        self._update_stats()
        self.board.setFocus()

    def _restart(self) -> None:
        if self._challenge_transition:
            return
        if self.challenge is not None:
            if self._confirm_challenge_leave():
                self._start_challenge(self.challenge.spec)
            return
        if self.game.steps and not self._confirm_discard(
                tr(self.language, 'restart_title'), tr(self.language, 'restart_confirm')):
            return
        self._cancel_pending_win()
        self.game.reset()
        self._new_best = False
        self._reset_board_display()
        self._save_progress()

    def _save_before_leaving(self, *, for_challenge: bool) -> bool:
        retry = False
        while self.progress_store is not None and not self._save_progress(retry_conflict=retry):
            choice = self._ask_save_failure(for_challenge=for_challenge)
            if choice == 'discard':
                return True
            if choice == 'copy' and not for_challenge:
                return self._copy_profile(self)
            if choice != 'retry':
                return False
            retry = True
        return True

    def _ask_save_failure(self, for_challenge=False) -> str:
        t = lambda key: tr(self.language, key)
        dialog = QMessageBox(self)
        dialog.setStyleSheet(DIALOG_STYLE)
        dialog.setWindowTitle(t('challenge_title' if for_challenge else 'save_close_title'))
        message = t('challenge_save_before' if for_challenge else 'save_close_message')
        allow_copy = (self._progress_state == 'save_conflict' and not for_challenge and self.challenge is None)
        if allow_copy:
            message = t('profile_copy_on_close')
        elif self._progress_state == 'save_conflict':
            message = t('save_conflict_detail') + '\n\n' + message
        dialog.setText(message)
        dialog.setIcon(QMessageBox.Icon.Warning)
        copy = dialog.addButton(t('profile_copy'), QMessageBox.ButtonRole.ActionRole) if allow_copy else None
        retry = dialog.addButton(t('save_retry'), QMessageBox.ButtonRole.AcceptRole)
        discard = dialog.addButton(t('challenge_start_unsaved' if for_challenge else 'save_discard'), QMessageBox.ButtonRole.DestructiveRole)
        cancel = dialog.addButton(t('confirm_no' if for_challenge else 'save_cancel_close'), QMessageBox.ButtonRole.RejectRole)
        dialog.setDefaultButton(cancel)
        dialog.setEscapeButton(cancel)
        dialog.exec()
        clicked = dialog.clickedButton()
        if copy is not None and clicked == copy:
            return 'copy'
        return 'retry' if clicked == retry else 'discard' if clicked == discard else 'cancel'

    def closeEvent(self, event) -> None:
        if self._challenge_transition:
            event.ignore()
            return
        if self.challenge is not None:
            self._close_challenge_dialog()
            if not self._confirm_challenge_leave():
                event.ignore()
                return
        if self._progress_timer is not None:
            self._progress_timer.stop()
        self._win_timer.stop()
        self._restart_confirming = True
        try:
            if not self._save_before_leaving(for_challenge=False):
                event.ignore()
                if self._progress_timer is not None:
                    self._progress_timer.start()
                return
        finally:
            self._restart_confirming = False
            if self._progress_timer is not None and self._progress_timer.isActive():
                self._queue_win_dialog()
        if self.challenge is not None:
            self._leave_challenge()
        self._cancel_pending_win()
        self.board.clear_win_banner()
        self.progress_store = None
        if self._progress_lock is not None:
            self._progress_lock.unlock()
            self._progress_lock = None
        if self._progress_timer is not None:
            self._records_writable = False
        super().closeEvent(event)

    def _pause(self) -> None:
        if self.challenge is not None:
            return
        self.game.toggle_pause()
        self._save_progress()
        self._update_stats()
        self.board.setFocus()


def achievement_medal(index, tier, earned):
    """Original seal medallions rendered from vector geometry; no external images."""
    glyphs = '初陣悔神百速步勇獨星鼎捷'
    fill, edge = {'bronze': ('#A56A43', '#F1C18A'), 'silver': ('#677985', '#E4E9E8'),
                  'gold': ('#A77A27', '#FFE3A1')}[tier]
    if not earned:
        fill, edge = '#9B9181', '#C9C0AE'
    image = QPixmap(88, 88)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(c(fill))
    painter.setPen(QPen(c(edge), 3))
    path = QPainterPath()
    path.moveTo(44, 4)
    for x, y in ((75, 16), (83, 44), (69, 72), (44, 84), (19, 72), (5, 44), (13, 16)):
        path.lineTo(x, y)
    path.closeSubpath()
    painter.drawPath(path)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(c(edge), 1.3))
    painter.drawEllipse(QRectF(13, 13, 62, 62))
    painter.setFont(font(27, True, True))
    painter.drawText(QRectF(12, 10, 64, 64), int(Qt.AlignmentFlag.AlignCenter), glyphs[index])
    painter.end()
    return image


class PracticeCodeDialog(QDialog):
    def __init__(self, parent: QWidget, language: str):
        super().__init__(parent)
        self.puzzle: Puzzle | None = None
        t = lambda key: tr(language, key)
        self.setWindowTitle(t('practice_code_open'))
        layout = QVBoxLayout(self)
        self.code = QLineEdit(self)
        self.code.setAccessibleName(t('practice_code'))
        prompt = QLabel(t('practice_code_prompt'), self)
        wrap_to_available_width(prompt)
        prompt.setBuddy(self.code)
        layout.addWidget(prompt)
        layout.addWidget(self.code)
        self.error = QLabel(t('practice_code_invalid'), self)
        wrap_to_available_width(self.error)
        self.error.hide()
        layout.addWidget(self.error)
        self.code.textChanged.connect(self.error.hide)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(t('practice_code_open'))
        buttons.button(QDialogButtonBox.StandardButton.Ok).setDefault(True)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(t('confirm_no'))
        paste = buttons.addButton(t('practice_code_paste'), QDialogButtonBox.ButtonRole.ActionRole)
        paste.setAutoDefault(False)
        paste.clicked.connect(self.paste_code)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(420, self.sizeHint().height())
        self.code.setFocus()

    def paste_code(self) -> None:
        self.code.setFocus()
        self.code.selectAll()
        self.code.paste()

    def accept(self) -> None:
        try:
            self.puzzle = puzzle_from_practice_code(self.code.text())
        except ValueError:
            self.error.show()
            self.code.setFocus()
            self.code.selectAll()
            return
        super().accept()


class PracticeCalendar(QCalendarWidget):
    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.checked_dates: set[QDate] = set()

    def set_checked_dates(self, dates: set[QDate]) -> None:
        for day in self.checked_dates - dates:
            self.setDateTextFormat(day, QTextCharFormat())
        completed = QTextCharFormat()
        completed.setBackground(QColor('#F9DBA0'))
        completed.setForeground(QColor('#6A3B15'))
        completed.setFontWeight(QFont.Weight.Bold)
        for day in dates - self.checked_dates:
            self.setDateTextFormat(day, completed)
        self.checked_dates = dates
        self.updateCells()

    def paintCell(self, painter: QPainter, rect: QRect, day: QDate) -> None:
        super().paintCell(painter, rect, day)
        if day in self.checked_dates:
            painter.save()
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor('#BA6516'))
            painter.drawEllipse(QRect(rect.center().x() - 2, rect.bottom() - 5, 5, 5))
            painter.restore()


class DailyPracticeCalendarDialog(QDialog):
    def __init__(self, owner: MainWindow):
        super().__init__(owner)
        self.owner = owner
        self.store = PracticeCheckins(owner.record_directory)
        self.setWindowTitle(self.t('daily_practice_by_date'))
        self.resize(480, 410)
        layout = QVBoxLayout(self)
        prompt = QLabel(self.t('daily_practice_date_prompt'), self)
        wrap_to_available_width(prompt)
        layout.addWidget(prompt)

        self.calendar = PracticeCalendar(self)
        self.calendar.setLocale(QLocale(owner.language.replace('-', '_')))
        self.calendar.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
        self.calendar.setAccessibleName(self.t('daily_practice_by_date'))
        layout.addWidget(self.calendar, 1)
        self.summary = QLabel(self)
        wrap_to_available_width(self.summary)
        layout.addWidget(self.summary)
        self.streaks = QLabel(self)
        wrap_to_available_width(self.streaks)
        self.streaks.setToolTip(self.t('daily_checkin_streak_rule'))
        layout.addWidget(self.streaks)

        today = date.today()
        current = QDate(today.year, today.month, today.day)
        self.day = QDateEdit(current, self)
        self.day.setLocale(self.calendar.locale())
        self.day.setDisplayFormat('yyyy-MM-dd')
        self.day.setKeyboardTracking(False)
        self.day.setAccessibleName(self.t('daily_history_date'))
        self.day.setDateRange(QDate(1, 1, 1), current)
        self.calendar.setDateRange(self.day.minimumDate(), current)
        self.calendar.setSelectedDate(current)
        self.day.dateChanged.connect(self.calendar.setSelectedDate)
        self.calendar.selectionChanged.connect(lambda: self.day.setDate(self.calendar.selectedDate()))
        self.calendar.selectionChanged.connect(self.update_summary)
        self.calendar.currentPageChanged.connect(self.reload_month)
        row = QHBoxLayout()
        row.addWidget(QLabel(self.t('daily_history_date'), self))
        row.addWidget(self.day, 1)
        today_button = QPushButton(self.t('daily_practice_today'), self)
        today_button.setAutoDefault(False)
        today_button.clicked.connect(self.go_today)
        row.addWidget(today_button)
        layout.addLayout(row)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText(self.t('dialog_close'))
        start = buttons.addButton(self.t('daily_practice_start'), QDialogButtonBox.ButtonRole.ActionRole)
        start.setDefault(True)
        start.clicked.connect(self.start_practice)
        buttons.rejected.connect(self.reject)
        self.calendar.activated.connect(self.start_practice)
        layout.addWidget(buttons)
        self.date_limit_timer = QTimer(self, interval=15000)
        self.date_limit_timer.setTimerType(Qt.TimerType.VeryCoarseTimer)
        self.date_limit_timer.timeout.connect(self._sync_date_limit)
        self.reload_month()
        self.reload_streaks(today)

    def t(self, key: str, **kwargs: object) -> str:
        return tr(self.owner.language, key, **kwargs)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._sync_date_limit()
        self.date_limit_timer.start()

    def hideEvent(self, event) -> None:
        self.date_limit_timer.stop()
        super().hideEvent(event)

    def reload_month(self) -> None:
        year, month = self.calendar.yearShown(), self.calendar.monthShown()
        self.read_error = False
        try:
            days = self.store.load_month(year, month)
        except (OSError, ValueError):
            days = frozenset()
            self.read_error = True
        recorded_dates = (QDate(year, month, day) for day in days)
        current = self.calendar.maximumDate()
        self.calendar.set_checked_dates({day for day in recorded_dates if day <= current})
        self.update_summary()

    def update_summary(self) -> None:
        if self.read_error:
            self.summary.setText(self.t('daily_checkin_read_error'))
            return
        month = QDate(self.calendar.yearShown(), self.calendar.monthShown(), 1)
        parts = [self.t('daily_checkin_summary', count=len(self.calendar.checked_dates), days=month.daysInMonth())]
        if self.calendar.selectedDate() in self.calendar.checked_dates:
            parts.append(self.t('daily_checkin_complete'))
        self.summary.setText(' · '.join(parts))

    def reload_streaks(self, today: date) -> None:
        try:
            days = self.store.load_days(today)
        except (OSError, ValueError):
            self.streaks.setText(self.t('daily_checkin_streak_read_error'))
            return
        current, longest = daily_streaks(days, today)
        self.streaks.setText(self.t('daily_checkin_streaks', current=current, longest=longest))

    def _sync_date_limit(self) -> QDate:
        today = date.today()
        current = QDate(today.year, today.month, today.day)
        if current != self.calendar.maximumDate():
            self.day.setMaximumDate(current)
            self.calendar.setMaximumDate(current)
            self.reload_month()
            self.reload_streaks(today)
        return current

    def go_today(self) -> None:
        current = self._sync_date_limit()
        self.calendar.setSelectedDate(current)
        self.calendar.showSelectedDate()

    def start_practice(self) -> None:
        self.day.interpretText()
        day = self.day.date().toPython()
        if day > date.today():
            self.go_today()
            return
        self.owner._open_practice(daily=DailyChallengeSpec(day), dialog_parent=self)
        current = self._sync_date_limit()
        self.reload_month()
        self.reload_streaks(current.toPython())
        self.calendar.setFocus()


class PracticePuzzleDialog(QDialog):
    """An independent practice board with the standard movement and hints."""
    def __init__(self, owner: MainWindow, *, daily: DailyChallengeSpec | None = None,
                 dialog_parent: QWidget | None = None, puzzle: Puzzle | None = None):
        super().__init__(owner if dialog_parent is None else dialog_parent)
        self.owner = owner
        self.daily = daily
        self._checkin_status = None
        self.game = GameModel()
        title_key = 'daily_practice' if daily is not None else 'random_puzzle'
        self.setWindowTitle(self.t(title_key))
        self.resize(720, 760)
        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        if daily is None:
            self.difficulty = QComboBox(self)
            for level in DIFFICULTIES:
                self.difficulty.addItem(self.t('challenge_' + level), level)
            self.difficulty.setCurrentIndex(1)
            controls.addWidget(QLabel(self.t('challenge_difficulty'), self))
            controls.addWidget(self.difficulty)
            next_button = dark_button(self.t('random_next'), '#79532E', self)
            next_button.clicked.connect(self.new_puzzle)
            controls.addWidget(next_button)
        else:
            controls.addWidget(QLabel(self.t('daily_date', date=daily.day.isoformat()), self))
        self.restart_button = dark_button(self.t('random_restart'), '#79532E', self)
        self.restart_button.clicked.connect(self.restart_puzzle)
        controls.addWidget(self.restart_button)
        controls.addStretch()
        layout.addLayout(controls)

        code_row = QHBoxLayout()
        self.code_field = QLineEdit(self)
        self.code_field.setReadOnly(True)
        self.code_field.setAccessibleName(self.t('practice_code'))
        self.copy_code_button = QPushButton(self.t('practice_code_copy'), self)
        self.copy_code_button.setAutoDefault(False)
        self.copy_code_button.clicked.connect(self.copy_puzzle_code)
        code_row.addWidget(QLabel(self.t('practice_code'), self))
        code_row.addWidget(self.code_field, 1)
        code_row.addWidget(self.copy_code_button)
        if daily is None:
            open_button = QPushButton(self.t('practice_code_open'), self)
            open_button.setAutoDefault(False)
            open_button.clicked.connect(self.open_puzzle_code)
            code_row.addWidget(open_button)
        layout.addLayout(code_row)

        self.status = QLabel(self)
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        wrap_to_available_width(self.status)
        layout.addWidget(self.status)
        self.retry_checkin_button = QPushButton(self.t('save_retry'), self)
        self.retry_checkin_button.setAutoDefault(False)
        self.retry_checkin_button.clicked.connect(self._retry_checkin)
        self.retry_checkin_button.hide()
        layout.addWidget(self.retry_checkin_button, alignment=Qt.AlignmentFlag.AlignHCenter)
        self.board = BoardWidget(self.game, self)
        self.board.title_key = title_key
        self.board.set_language(owner.language)
        self.board.set_animation_speed(owner.animation_speed)
        self.board.set_board_opacity(owner.board_opacity)
        self.board.move_requested.connect(lambda index, dx, dy, count: self.move((index,), dx, dy, count))
        self.board.group_move_requested.connect(self.move)
        self.board.animation_settled.connect(self.refresh)
        layout.addWidget(self.board, 1)
        self.hint_text = QLabel(self)
        wrap_to_available_width(self.hint_text)
        self.hint_text.hide()
        layout.addWidget(self.hint_text)

        actions = QHBoxLayout()
        self.undo_button = dark_button(self.t('undo'), '#79532E', self)
        self.undo_button.clicked.connect(self.undo)
        self.hint_button = dark_button(self.t('solution_button'), '#79532E', self)
        self.hint_button.clicked.connect(self.hint)
        return_key = 'challenge_return'
        if isinstance(dialog_parent, DailyPracticeCalendarDialog):
            return_key = 'daily_practice_calendar_back'
        elif daily is not None and dialog_parent is not None:
            return_key = 'daily_practice_back'
        exit_button = QPushButton(self.t(return_key), self)
        exit_button.clicked.connect(self.reject)
        for button in (self.undo_button, self.hint_button, exit_button):
            actions.addWidget(button)
        layout.addLayout(actions)
        for key, button in (('Ctrl+Z', self.undo_button), ('R', self.restart_button)):
            sequence = QKeySequence(key)
            button.setToolTip(sequence.toString(QKeySequence.SequenceFormat.NativeText))
            QShortcut(sequence, self, activated=button.click,
                      context=Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.timer = QTimer(self, interval=250)
        self.timer.timeout.connect(self.refresh)
        self.finished.connect(self.timer.stop)
        self.finished.connect(self.board.clear_win_banner)
        if daily is not None:
            self._select_practice_layout(daily.layout)
        elif puzzle is not None:
            self._select_random_layout(puzzle)
        else:
            self.new_puzzle()
        self.timer.start()

    def t(self, key: str, **kwargs: object) -> str:
        return tr(self.owner.language, key, **kwargs)

    def _confirm_leave(self) -> bool:
        return (not self.game.steps or self.game.finished
                or self.owner._confirm_discard(self.windowTitle(), self.t('practice_leave_confirm'), parent=self))

    def new_puzzle(self) -> None:
        if not self._confirm_leave():
            return
        self._select_random_layout(random_puzzle(self.difficulty.currentData(), previous=self.game.layout))

    def copy_puzzle_code(self) -> None:
        QApplication.clipboard().setText(self.code_field.text())
        self.copy_code_button.setText(self.t('practice_code_copied'))

    def open_puzzle_code(self) -> None:
        puzzle = self.owner._prompt_practice_code(self)
        if puzzle is not None and self._confirm_leave():
            self._select_random_layout(puzzle)

    def _select_random_layout(self, puzzle: Puzzle) -> None:
        self.difficulty.setCurrentIndex(self.difficulty.findData(difficulty_for_steps(puzzle.minimum_steps)))
        self._select_practice_layout(puzzle)

    def _select_practice_layout(self, puzzle: Puzzle) -> None:
        self.game.select_layout(puzzle)
        self.code_field.setText(practice_code(puzzle))
        self.copy_code_button.setText(self.t('practice_code_copy'))
        self._reset_board_display()

    def restart_puzzle(self) -> None:
        if self.game.steps and self._confirm_leave():
            self.game.reset()
            self._reset_board_display()

    def _reset_board_display(self) -> None:
        self._checkin_status = None
        self.board.clear_animation()
        self.board.clear_selection()
        self._clear_hint()
        self.refresh()
        self.board.setFocus()

    def move(self, indices: tuple[int, ...], dx: int, dy: int, count: int) -> None:
        before = self.game.positions
        if self.game.move_group(indices, dx, dy, count):
            self.board.hide_targets()
            self._clear_hint()
            self.board.animate_group({i: before[i] for i in indices}, completed=self.game.finished)
            if self.game.finished and self.daily is not None and self.daily.day == date.today():
                self._record_checkin(self.daily.day)
            self.refresh()

    def _record_checkin(self, day: date) -> None:
        if not self.owner._records_writable or self.owner._progress_lock is None:
            self._checkin_status = 'daily_checkin_readonly'
            return
        try:
            PracticeCheckins(self.owner.record_directory).mark(day)
        except (OSError, ValueError):
            self._checkin_status = 'daily_checkin_write_error'
        else:
            self._checkin_status = 'daily_checkin_complete'

    def _retry_checkin(self) -> None:
        if self.daily is None or not self.game.finished or self._checkin_status != 'daily_checkin_write_error':
            return
        if self.daily.day == date.today():
            self._record_checkin(self.daily.day)
        else:
            self._checkin_status = 'daily_checkin_retry_expired'
        self.refresh()

    def undo(self) -> None:
        before = self.game.positions
        if self.game.undo():
            self._checkin_status = None
            self._clear_hint()
            self.board.clear_selection()
            self.board.animate_group({i: position for i, position in enumerate(before)
                                      if position != self.game.positions[i]})
            self.refresh()
        self.board.setFocus()

    def hint(self) -> None:
        if self.game.finished or self.board._motion.starts:
            return
        hint = next_move(self.game.positions)
        self.board.solution_hint = hint
        self.hint_text.setText(format_hint(self.owner.language, hint))
        self.hint_text.show()
        self.board.update()
        self.board.setFocus()

    def _clear_hint(self) -> None:
        self.board.solution_hint = None
        self.hint_text.hide()
        self.board.update()

    def refresh(self) -> None:
        seconds = int(self.game.elapsed)
        difficulty = difficulty_for_steps(self.game.layout.minimum_steps)
        parts = [self.t('challenge_' + difficulty),
                 self.t('puzzle_minimum', steps=self.game.layout.minimum_steps),
                 self.t('random_progress', steps=self.game.steps, time=self.owner._challenge_time(seconds))]
        if self.game.finished:
            parts.append(self.t('random_completed'))
            if self._checkin_status is not None:
                parts.append(self.t(self._checkin_status))
        self.status.setText(' · '.join(parts))
        self.retry_checkin_button.setVisible(self.game.finished and self._checkin_status == 'daily_checkin_write_error')
        self.undo_button.setEnabled(bool(self.game.history))
        self.restart_button.setEnabled(bool(self.game.steps))
        self.hint_button.setEnabled(not self.game.finished and not self.board._motion.starts)

    def reject(self) -> None:
        if self._confirm_leave():
            super().reject()


class CampaignDialog(QDialog):
    """A campaign uses a separate board and never touches the classic profile."""
    def __init__(self, parent, difficulty, writable):
        super().__init__(parent)
        self.owner = parent
        self.writable = writable
        self.saved = False
        self.save_error = False
        self.clock = PreparationClock()
        self.campaign = CampaignSession(difficulty, self.clock)
        self.setWindowTitle(self.t('campaign_title'))
        self.setStyleSheet(DIALOG_STYLE)
        self.resize(740, 760)
        layout = QVBoxLayout(self)
        self.heading = QLabel()
        self.heading.setFont(font(14, True))
        self.heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.heading)
        self.status = QLabel()
        wrap_to_available_width(self.status)
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.status)
        self.board = BoardWidget(self.campaign.session.game, self)
        self.board.set_language(parent.language)
        self.board.set_animation_speed(parent.animation_speed)
        self.board.setEnabled(False)
        self.board.move_requested.connect(lambda i, dx, dy, count: self.move_group((i,), dx, dy, count))
        self.board.group_move_requested.connect(self.move_group)
        self.board.animation_settled.connect(self.refresh)
        layout.addWidget(self.board, 1)
        row = QHBoxLayout()
        self.next_button = dark_button(self.t('campaign_next'), '#79532E', self)
        self.next_button.clicked.connect(self.advance)
        self.retry = dark_button(self.t('challenge_retry'), '#79532E', self)
        self.retry.clicked.connect(lambda: self.save_result())
        self.exit_button = dark_button(self.t('challenge_return'), '#79532E', self)
        self.exit_button.clicked.connect(self.reject)
        for button in (self.next_button, self.retry, self.exit_button):
            row.addWidget(button)
        layout.addLayout(row)
        self.next_button.hide()
        self.retry.hide()
        self.timer = QTimer(self)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self.refresh)
        self.finished.connect(lambda _code: self.timer.stop())
        self.finished.connect(self.board.clear_win_banner)
        self.refresh()

    def t(self, key, **kw):
        return tr(self.owner.language, key, **kw)

    def showEvent(self, event):
        super().showEvent(event)
        if self.clock.anchor is None:
            QTimer.singleShot(0, self.start_clock)

    def start_clock(self):
        if (self.isVisible() and self.clock.anchor is None
                and self.campaign.poll() == CampaignStatus.ACTIVE):
            self.clock.start()
            self.timer.start()
            self.refresh()
            self.board.setFocus()

    def move_group(self, indices, dx, dy, count):
        if self.clock.anchor is None or self.campaign.poll() != CampaignStatus.ACTIVE:
            return
        session = self.campaign.session
        positions = session.game.positions
        if (not isinstance(indices, tuple)
                or any(type(i) is not int or not 0 <= i < len(positions) for i in indices)):
            return
        before = {i: positions[i] for i in indices}
        if session.move(indices, dx, dy, count):
            self.board.hide_targets()
            self.board.animate_group(before, completed=self.board.game.finished)
        self.refresh()

    def advance(self):
        if self.board._motion.starts:
            return
        clock = PreparationClock()
        if not self.campaign.advance(clock):
            return
        self.clock = clock
        self.board.clear_animation()
        self.board.clear_selection()
        self.board.game = self.campaign.session.game
        self.board.setEnabled(False)
        self.refresh()
        QTimer.singleShot(0, self.start_clock)

    def save_result(self, refresh=True):
        if self.saved or not self.writable or self.campaign.poll() != CampaignStatus.SUCCESS:
            return
        if not self.owner._records_writable or self.owner._progress_lock is None:
            self.save_error = True
            if refresh:
                self.refresh()
            return
        result = self.campaign.result
        try:
            CampaignRecords(self.owner.record_directory, result.difficulty).save_success(self.campaign)
        except (OSError, ValueError):
            self.save_error = True
        else:
            self.saved = True
            self.save_error = False
            self.owner._refresh_achievements()
        if refresh:
            self.refresh()

    def refresh(self):
        state = self.campaign.poll()
        session = self.campaign.session
        index = CAMPAIGN_PUZZLES.index(session.spec.puzzle) + 1
        self.heading.setText(self.t('campaign_stage', stage=index, total=len(CAMPAIGN_PUZZLES),
                                    puzzle=self.t('puzzle_' + session.spec.puzzle)))
        parts = [self.t('challenge_' + session.spec.difficulty),
                 self.t('challenge_remaining_time', remaining=self.owner._challenge_time(session.remaining_time)),
                 self.t('challenge_remaining_steps', remaining=session.remaining_steps),
                 self.t('challenge_' + session.status)]
        if self.campaign.result:
            result = self.campaign.result
            ms = result.milliseconds
            parts.append(self.t('campaign_total', steps=result.steps, time=f'{self.owner._challenge_time(ms//1000)}.{ms%1000:03}'))
            if not self.saved and not self.save_error and self.writable:
                self.save_result(refresh=False)
        if not self.writable:
            parts.append(self.t('challenge_readonly'))
        if self.save_error:
            parts.append(self.t('challenge_record_error'))
        self.status.setText(' · '.join(parts))
        self.board.challenge_budget = session.remaining_steps
        if state != CampaignStatus.ACTIVE:
            self.timer.stop()
            if self.board._selected:
                self.board.clear_selection()
            self.board._pressed_index = self.board._pressed_pos = self.board._preview = None
            self.board.hide_targets()
        self.board.setEnabled(self.clock.anchor is not None and state == CampaignStatus.ACTIVE)
        self.next_button.setVisible(state == CampaignStatus.BETWEEN and not self.board._motion.starts)
        self.retry.setVisible(self.save_error and self.writable)
        self.board.update()

    def reject(self):
        state = self.campaign.poll()
        if state in (CampaignStatus.ACTIVE, CampaignStatus.BETWEEN) or self.save_error:
            if not self.owner._confirm_discard(self.t('campaign_title'), self.t('challenge_unsaved_confirm' if self.save_error else 'challenge_leave_confirm')):
                return
        self.campaign.abandon()
        self.timer.stop()
        super().reject()


def run() -> int:
    app=QApplication.instance() or QApplication([])
    app.setApplicationName('SanGuoHuaRongDao')
    app.setOrganizationName('HuaRongDao')
    app.setFont(font(11))
    window=MainWindow()
    window.enable_progress()
    window.show()
    return app.exec()
