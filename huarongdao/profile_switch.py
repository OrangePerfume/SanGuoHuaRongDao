"""Search and preview local saves without changing the active game."""
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, QSortFilterProxyModel, Qt
from PySide6.QtGui import QPixmap, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QStackedWidget, QVBoxLayout, QWidget,
)

from .i18n import tr
from .profile_transfer import LocalProfilePreview, local_profiles, preview_local_profile, profile_label


class _SearchField(QLineEdit):
    def __init__(self, selector: QComboBox, parent: QWidget):
        super().__init__(parent)
        self.selector = selector

    def keyPressEvent(self, event):
        # Typing Enter in search must neither activate a save nor dismiss the dialog.
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.selector.setFocus()
        elif event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            offset = 1 if event.key() == Qt.Key.Key_Down else -1
            index = self.selector.currentIndex() + offset
            if 0 <= index < self.selector.count():
                self.selector.setCurrentIndex(index)
        else:
            super().keyPressEvent(event)


class ProfileSwitchDialog(QDialog):
    def __init__(self, parent: QWidget, language: str, root: Path, current: Path | None,
                 choices: list[tuple[Path, datetime]], writable: bool,
                 default_name: Callable[[Path], str], render_board: Callable[[tuple[int, ...]], QPixmap]):
        super().__init__(parent)
        self.root, self.current = root, current
        self.default_name, self.render_board = default_name, render_board
        self.language = language
        self.selected: LocalProfilePreview | None = None
        self._last_directory: Path | None = None
        self.entries: list[tuple[Path, str]] = []
        self.setWindowTitle(self.t('profile_switch'))
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.setContentsMargins(16, 14, 16, 14)

        header = QHBoxLayout()
        self.selector = QComboBox(self)
        self.selector.setPlaceholderText(self.t('profile_reselect'))
        self.selector.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.source = QStandardItemModel(self)
        self.filtered = QSortFilterProxyModel(self)
        self.filtered.setSourceModel(self.source)
        self.filtered.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.selector.setModel(self.filtered)
        label = QLabel(self.t('profile_select'), self)
        label.setBuddy(self.selector)
        header.addWidget(label)
        header.addStretch()
        self.count = QLabel(self)
        header.addWidget(self.count)
        layout.addLayout(header)

        row = QHBoxLayout()
        self.search = _SearchField(self.selector, self)
        self.search.setPlaceholderText(self.t('profile_search'))
        self.search.setAccessibleName(self.t('profile_search'))
        self.search.setClearButtonEnabled(True)
        row.addWidget(self.search, 1)
        refresh = QPushButton(self.t('profile_refresh'), self)
        refresh.setAutoDefault(False)
        refresh.clicked.connect(self.reload)
        row.addWidget(refresh)
        layout.addLayout(row)
        layout.addWidget(self.selector)

        self.panel = QStackedWidget(self)
        content = QWidget(self.panel)
        details = QHBoxLayout(content)
        details.setContentsMargins(0, 0, 0, 0)
        details.setSpacing(18)
        self.thumbnail = QLabel(self)
        self.thumbnail.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.thumbnail.setFixedSize(204, 252)
        details.addWidget(self.thumbnail)
        summary = QVBoxLayout()
        summary.setSpacing(12)
        summary.addStretch()
        self.title = QLabel(self)
        title_font = self.title.font()
        title_font.setBold(True)
        title_font.setPointSize(15)
        self.title.setFont(title_font)
        self.progress = QLabel(self)
        self.stats = QLabel(self)
        self.saved = QLabel(self)
        for item in (self.title, self.progress, self.stats, self.saved):
            item.setTextFormat(Qt.TextFormat.PlainText)
            item.setWordWrap(True)
            summary.addWidget(item)
        summary.addStretch()
        details.addLayout(summary, 1)
        self.panel.addWidget(content)
        self.message = QLabel(self.panel)
        self.message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message.setWordWrap(True)
        self.message.setFont(title_font)
        self.panel.addWidget(self.message)
        layout.addWidget(self.panel)
        self.confirm_text = self.t('profile_switch_confirm' if writable else 'profile_switch_readonly')
        self.note = QLabel(self.confirm_text, self)
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        self.switch = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.switch.setText(self.t('profile_switch'))
        self.switch.setAutoDefault(False)
        cancel = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        cancel.setText(self.t('confirm_no'))
        cancel.setDefault(True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.selector.currentIndexChanged.connect(self._preview)
        self.search.textChanged.connect(self._filter)
        self._populate(choices)
        self.search.setFocus()

    def t(self, key: str, **kwargs) -> str:
        return tr(self.language, key, **kwargs)

    def reload(self) -> None:
        try:
            choices = local_profiles(self.root, self.current)
        except OSError:
            self._populate([])
            self.message.setText(self.t('profile_switch_invalid'))
        else:
            self._populate(choices)

    def _populate(self, choices: list[tuple[Path, datetime]]) -> None:
        previous = self._last_directory
        with QSignalBlocker(self.selector):
            self.source.clear()
            self.entries.clear()
            widest = 0
            preserve = -1
            for directory, _ in choices:
                name = profile_label(directory)
                default = self.default_name(directory)
                caption = f'{name} · {default}' if name else default
                if directory == previous:
                    preserve = len(self.entries)
                self.entries.append((directory, name))
                self.source.appendRow(QStandardItem(caption))
                widest = max(widest, self.selector.fontMetrics().horizontalAdvance(caption))
            self.selector.setMinimumWidth(widest + 52)
            self.setMinimumWidth(max(568, self.selector.minimumWidth() + 32))
            # Refresh must not silently substitute a different record, even a namesake.
            self._select(preserve, fallback=previous is None)
        self._preview()

    def _source_row(self) -> int:
        index = self.filtered.index(self.selector.currentIndex(), 0)
        return self.filtered.mapToSource(index).row()

    def _select(self, previous: int, *, fallback: bool) -> None:
        row = self.filtered.mapFromSource(self.source.index(previous, 0)).row()
        count = self.filtered.rowCount()
        if row < 0 and count and fallback:
            row = 0
        self.selector.setCurrentIndex(row)
        self.selector.setEnabled(bool(count))
        self.count.setText(self.t('profile_matches', matches=count, total=len(self.entries)))

    def _filter(self, text: str) -> None:
        # Keep the selection by source row, even if a filter changes its visible index.
        previous = self._source_row()
        preferred = previous
        if preferred < 0 and self._last_directory is not None:
            preferred = next((i for i, (path, _) in enumerate(self.entries)
                              if path == self._last_directory), -1)
        with QSignalBlocker(self.selector):
            self.filtered.setFilterFixedString(text.strip())
            self._select(preferred, fallback=True)
        if previous != self._source_row() or self.selected is None:
            self._preview()

    def _preview(self) -> None:
        self.selected = None
        self.switch.setEnabled(False)
        self.panel.setCurrentWidget(self.message)
        self.note.setText(self.t('profile_search_help'))
        self.thumbnail.clear()
        self.thumbnail.setAccessibleName('')
        for item in (self.title, self.progress, self.stats, self.saved):
            item.clear()
        row = self._source_row()
        if row < 0:
            if self.filtered.rowCount():
                self.message.setText(self.t('profile_selection_lost'))
                self.note.setText(self.t('profile_reselect'))
            else:
                self.message.setText(self.t('profile_no_match' if self.entries else 'profile_empty'))
            return
        directory, name = self.entries[row]
        self._last_directory = directory
        try:
            preview = preview_local_profile(self.root, directory)
            modified = preview.modified.strftime('%Y-%m-%d %H:%M:%S')
        except (OSError, ValueError, OverflowError):
            self.message.setText(self.t('profile_switch_invalid'))
            return
        if preview.name != name:
            self.message.setText(self.t('profile_changed'))
            return
        game, profile = preview.game, preview.profile
        title = self.t('puzzle_' + game.puzzle_id)
        state = 'profile_finished' if game.finished else ('profile_playing' if game.steps else 'profile_opening')
        seconds = int(game.elapsed)
        progress = self.t('profile_progress', steps=game.steps, time=f'{seconds//60:02}:{seconds%60:02}')
        self.title.setText(title)
        self.progress.setText(f'{self.t(state)} · {progress}')
        self.stats.setText(self.t('profile_switch_stats', best=len(profile.best_scores),
                                  wins=sum(item['wins'] for item in profile.stats.values())))
        self.saved.setText(self.t('profile_last_saved', time=modified))
        self.thumbnail.setPixmap(self.render_board(game.positions))
        self.thumbnail.setAccessibleName(f'{title} · {self.progress.text()}')
        self.message.clear()
        self.panel.setCurrentIndex(0)
        self.note.setText(self.confirm_text)
        self.selected = preview
        self.switch.setEnabled(True)
