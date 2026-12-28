"""Search and preview local saves without changing the active game."""
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, QSortFilterProxyModel, Qt
from PySide6.QtGui import QPixmap, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QStackedWidget, QVBoxLayout, QWidget,
)

from .i18n import tr
from .profile_transfer import LocalProfilePreview, local_profile_metadata, local_profiles, preview_local_profile

_SEARCH_ROLE = Qt.ItemDataRole.UserRole + 1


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
                 default_name: Callable[[Path], str], render_board: Callable[[tuple[int, ...]], QPixmap],
                 export_record: Callable[[QDialog, LocalProfilePreview], None],
                 rename_record: Callable[[QDialog, LocalProfilePreview], None],
                 copy_record: Callable[[QDialog, LocalProfilePreview], None],
                 archive_record: Callable[[QDialog, LocalProfilePreview], None],
                 import_record: Callable[[QDialog], Path | None]):
        super().__init__(parent)
        self.root, self.current = root, current
        self.default_name, self.render_board = default_name, render_board
        self.language = language
        self.selected: LocalProfilePreview | None = None
        self._last_directory: Path | None = None
        self.entries: list[tuple[Path, str, bool | None]] = []
        self._choices: list[tuple[Path, datetime]] = []
        self.setWindowTitle(self.t('profile_manage'))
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
        self.filtered.setFilterRole(_SEARCH_ROLE)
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
        order_row = QHBoxLayout()
        view_label = QLabel(self.t('profile_view'), self)
        self.view_mode = QComboBox(self)
        view_label.setBuddy(self.view_mode)
        for mode in ('normal', 'archived', 'all'):
            self.view_mode.addItem(self.t('profile_view_' + mode), mode)
        order_row.addWidget(view_label)
        order_row.addWidget(self.view_mode, 1)
        order_label = QLabel(self.t('profile_sort'), self)
        self.sort_order = QComboBox(self)
        order_label.setBuddy(self.sort_order)
        for order in ('newest', 'oldest', 'name'):
            self.sort_order.addItem(self.t('profile_sort_' + order), order)
        order_row.addWidget(order_label)
        order_row.addWidget(self.sort_order, 1)
        layout.addLayout(order_row)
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
        self.record_id = QLabel(self)
        self.record_id.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        for item in (self.title, self.progress, self.stats, self.saved, self.record_id):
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
        actions = QGridLayout()
        self.rename_button = QPushButton(self.t('profile_rename_selected'), self)
        self.copy_button = QPushButton(self.t('profile_copy_selected'), self)
        self.export_button = QPushButton(self.t('profile_export_selected'), self)
        self.archive_button = QPushButton(self.t('profile_archive_selected'), self)
        self.export_button.setToolTip(self.t('profile_export_selected_hint'))
        for index, (button, action) in enumerate(((self.rename_button, rename_record), (self.copy_button, copy_record),
                                                  (self.export_button, export_record), (self.archive_button, archive_record))):
            button.setAutoDefault(False)
            button.clicked.connect(lambda checked=False, callback=action: self._run_selected(callback))
            actions.addWidget(button, index // 2, index % 2)
        actions.setColumnStretch(0, 1)
        actions.setColumnStretch(1, 1)
        layout.addLayout(actions)
        self.confirm_text = self.t('profile_switch_confirm' if writable else 'profile_switch_readonly')
        self.note = QLabel(self.confirm_text, self)
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        self.import_button = buttons.addButton(self.t('profile_import_local'), QDialogButtonBox.ButtonRole.ActionRole)
        self.import_button.setAutoDefault(False)
        self.import_button.setToolTip(self.t('profile_import_local_hint'))
        self.import_button.clicked.connect(lambda: self._import_local(import_record))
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
        self.sort_order.currentIndexChanged.connect(self._resort)
        self.view_mode.currentIndexChanged.connect(self._change_view)
        self._populate(choices, initial=True)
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

    def _populate(self, choices: list[tuple[Path, datetime]], *, initial: bool = False,
                  choose_first: bool = False) -> None:
        self._choices = list(choices)
        previous = self._last_directory
        rows = []
        for directory, modified in choices:
            try:
                name, archived = local_profile_metadata(self.root, directory)
            except (OSError, ValueError):
                # Keep invalid metadata visible so it is not silently hidden from the player.
                name, archived = '', None
            rows.append((directory, modified, name, self.default_name(directory), archived))
        archived_count = sum(item[4] is True for item in rows)
        counts = (len(rows) - archived_count, archived_count, len(rows))
        with QSignalBlocker(self.view_mode):
            for index, count in enumerate(counts):
                mode = self.view_mode.itemData(index)
                self.view_mode.setItemText(index, f"{self.t('profile_view_' + mode)} ({count})")
            if initial and archived_count and counts[0] == 0:
                self.view_mode.setCurrentIndex(self.view_mode.findData('archived'))
        view = self.view_mode.currentData()
        if view != 'all':
            rows = [item for item in rows if (item[4] is True) == (view == 'archived')]
        order = self.sort_order.currentData()
        if order == 'name':
            rows.sort(key=lambda item: ((item[2] or item[3]).casefold(), item[0].name))
        elif order == 'oldest':
            rows.sort(key=lambda item: item[1])
        # local_profiles supplies newest-first order, including its stable tie-breaker.
        with QSignalBlocker(self.selector):
            self.source.clear()
            self.entries.clear()
            widest = 0
            preserve = -1
            for directory, _, name, default, archived in rows:
                caption = f'{name} · {default}' if name else default
                if archived:
                    caption += f" · {self.t('profile_archived_tag')}"
                if directory == previous:
                    preserve = len(self.entries)
                self.entries.append((directory, name, archived))
                item = QStandardItem(caption)
                # Keep the short, familiar ID in the caption; index the full ID too.
                item.setData(caption if directory == self.root else f'{caption} {directory.name}', _SEARCH_ROLE)
                self.source.appendRow(item)
                widest = max(widest, self.selector.fontMetrics().horizontalAdvance(caption))
            self.selector.setMinimumWidth(widest + 52)
            self.setMinimumWidth(max(568, self.selector.minimumWidth() + 32))
            # Refresh must not silently substitute a different record, even a namesake.
            self._select(preserve, fallback=choose_first or previous is None)
        self._preview()

    def _resort(self) -> None:
        self._populate(self._choices)

    def _change_view(self) -> None:
        self._populate(self._choices, choose_first=True)

    def _run_selected(self, callback: Callable[[QDialog, LocalProfilePreview], None]) -> None:
        if self.selected is not None:
            callback(self, self.selected)
            # Return to the exact selection if it still matches the filter.
            # A rename, copy, or a file change during a nested dialog may have changed the list.
            self.reload()

    def _import_local(self, callback: Callable[[QDialog], Path | None]) -> None:
        directory = callback(self)
        if directory is None:
            return
        self._last_directory = directory
        with QSignalBlocker(self.search), QSignalBlocker(self.view_mode), QSignalBlocker(self.selector):
            self.search.clear()
            self.filtered.setFilterFixedString('')
            self.view_mode.setCurrentIndex(self.view_mode.findData('normal'))
        self.reload()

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
            preferred = next((i for i, (path, _, _) in enumerate(self.entries)
                              if path == self._last_directory), -1)
        with QSignalBlocker(self.selector):
            self.filtered.setFilterFixedString(text.strip())
            self._select(preferred, fallback=True)
        if previous != self._source_row() or self.selected is None:
            self._preview()

    def _preview(self) -> None:
        self.selected = None
        self.switch.setEnabled(False)
        self.rename_button.setEnabled(False)
        self.copy_button.setEnabled(False)
        self.export_button.setEnabled(False)
        self.archive_button.setEnabled(False)
        self.archive_button.setText(self.t('profile_archive_selected'))
        self.panel.setCurrentWidget(self.message)
        self.note.setText(self.t('profile_search_help'))
        self.thumbnail.clear()
        self.thumbnail.setAccessibleName('')
        self.record_id.hide()
        for item in (self.title, self.progress, self.stats, self.saved, self.record_id):
            item.clear()
        row = self._source_row()
        if row < 0:
            if self.filtered.rowCount():
                self.message.setText(self.t('profile_selection_lost'))
                self.note.setText(self.t('profile_reselect'))
            else:
                key = 'profile_no_match' if self.entries else ('profile_view_empty' if self._choices else 'profile_empty')
                self.message.setText(self.t(key))
            return
        directory, name, archived = self.entries[row]
        self._last_directory = directory
        if archived is None:
            self.message.setText(self.t('profile_archive_invalid'))
            return
        try:
            preview = preview_local_profile(self.root, directory)
            modified = preview.modified.strftime('%Y-%m-%d %H:%M:%S')
        except (OSError, ValueError, OverflowError):
            self.message.setText(self.t('profile_switch_invalid'))
            return
        if preview.name != name or preview.archived != archived:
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
        if directory != self.root:
            self.record_id.setText(self.t('profile_full_id', code=directory.name.removeprefix('profile-').upper()))
            self.record_id.show()
        self.thumbnail.setPixmap(self.render_board(game.positions))
        self.thumbnail.setAccessibleName(f'{title} · {self.progress.text()}')
        self.message.clear()
        self.panel.setCurrentIndex(0)
        self.note.setText(self.t('profile_archived_note') if preview.archived else self.confirm_text)
        self.selected = preview
        self.switch.setEnabled(not preview.archived)
        self.rename_button.setEnabled(True)
        self.copy_button.setEnabled(True)
        self.export_button.setEnabled(True)
        self.archive_button.setText(self.t('profile_unarchive_selected' if preview.archived else 'profile_archive_selected'))
        self.archive_button.setEnabled(True)
