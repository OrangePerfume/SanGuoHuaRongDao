"""Read-only playback with an isolated board, clock and action timeline."""
from PySide6.QtCore import QSignalBlocker, QTimer, Qt
from PySide6.QtWidgets import (
    QComboBox, QDialog, QHBoxLayout, QLabel, QPushButton, QSlider, QVBoxLayout,
)

from .dialog_theme import DIALOG_STYLE
from .i18n import tr
from .model import GameModel
from .puzzles import PUZZLES
from .replay import InvalidReplay, ReplayEvidence, build_timeline


class ReplayDialog(QDialog):
    def __init__(self, parent, language, board_factory, stages: tuple[ReplayEvidence, ...],
                 title: str):
        if len(stages) not in (1, 3):
            raise InvalidReplay('Invalid stage count')
        # Check every stage before showing any part of a campaign.
        timelines = tuple(build_timeline(stage) for stage in stages)
        super().__init__(parent)
        self.language = language
        self.stages = stages
        self.timelines = timelines
        self.stage_index = self.index = 0
        self.setWindowTitle(self.t('replay_open') + ' · ' + title)
        self.setStyleSheet(DIALOG_STYLE)
        self.resize(640, 690)
        self.setMinimumWidth(460)
        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        layout.addLayout(top)
        self.stage_combo = QComboBox(self)
        self.stage_combo.setObjectName('replayStage')
        if len(stages) > 1:
            for index, stage in enumerate(stages):
                name = self.t('puzzle_' + stage.layout.id)
                self.stage_combo.addItem(f'{index+1}/{len(stages)} · {name}')
            top.addWidget(self.stage_combo, 1)
        else:
            self.stage_combo.hide()
        self.score = QLabel(self)
        self.score.setWordWrap(True)
        self.score.setMinimumHeight(2*self.score.fontMetrics().lineSpacing()+4)
        self.score.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.score)
        self.game = GameModel()
        self.board = board_factory(self.game, self)
        self.board.compact_playback = True
        self.board.set_language(language)
        self.board.setMinimumSize(300, 342)
        self.board.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.board.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.board.setMouseTracking(False)
        layout.addWidget(self.board, 1)
        self.progress = QLabel(self)
        self.progress.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.progress)
        self.seek = QSlider(Qt.Orientation.Horizontal, self)
        self.seek.setObjectName('replaySeek')
        self.seek.setAccessibleName(self.t('replay_position'))
        layout.addWidget(self.seek)
        controls = QHBoxLayout()
        self.first = QPushButton(self.t('replay_first'), self)
        self.previous = QPushButton(self.t('replay_previous'), self)
        self.play = QPushButton(self.t('replay_play'), self)
        self.next = QPushButton(self.t('replay_next'), self)
        for button in (self.first, self.previous, self.play, self.next):
            button.setAutoDefault(False)
            controls.addWidget(button)
        layout.addLayout(controls)
        top.addStretch()
        speed_label = QLabel(self.t('replay_speed'), self)
        self.speed = QComboBox(self)
        self.speed.setObjectName('replaySpeed')
        speed_label.setBuddy(self.speed)
        for factor, interval, animation in (('0.5×', 960, 'slow'), ('1×', 480, 'normal'),
                                            ('2×', 240, 'fast'), ('4×', 120, 'fast')):
            self.speed.addItem(factor, (interval, animation))
        self.speed.setCurrentIndex(1)
        top.addWidget(speed_label)
        top.addWidget(self.speed)
        close = QPushButton(self.t('dialog_ok'), self)
        close.setAutoDefault(False)
        close.clicked.connect(self.accept)
        top.addWidget(close)
        note = QLabel(self.t('replay_playback_note'), self)
        note.setWordWrap(True)
        note.setMinimumHeight(3*note.fontMetrics().lineSpacing()+3)
        layout.addWidget(note)
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.advance)
        self.stage_combo.currentIndexChanged.connect(self.select_stage)
        self.seek.sliderPressed.connect(self.pause)
        self.seek.valueChanged.connect(self.goto)
        self.first.clicked.connect(lambda: self.goto(0))
        self.previous.clicked.connect(lambda: self.goto(self.index - 1))
        self.next.clicked.connect(lambda: self.goto(self.index + 1))
        self.play.clicked.connect(self.toggle_play)
        self.speed.currentIndexChanged.connect(self.set_speed)
        self.set_speed()
        self.select_stage(0)

    def t(self, key, **kwargs):
        return tr(self.language, key, **kwargs)

    @property
    def frames(self):
        return self.timelines[self.stage_index]

    def select_stage(self, index):
        self.pause()
        self.stage_index = index
        stage = self.stages[index]
        self.game.select_layout(stage.layout)
        self.board.title_key = None if stage.layout.id in PUZZLES else 'challenge_daily'
        seconds, fraction = divmod(stage.milliseconds, 1000)
        time = f'{seconds//60:02}:{seconds%60:02}'
        if stage.single_cell:
            time += f'.{fraction:03}'
        self.score.setText(self.t('replay_recorded', steps=stage.steps, time=time,
                                  minimum=stage.layout.minimum_steps)
                           + '\n' + self.t('stats_gap', steps=stage.steps-stage.layout.minimum_steps))
        with QSignalBlocker(self.seek):
            self.seek.setRange(0, len(self.frames)-1)
        self._display(0)

    def _display(self, index, *, animate=False):
        index = max(0, min(index, len(self.frames)-1))
        old = self.game.positions
        frame = self.frames[index]
        self.game.positions, self.game.steps = frame.positions, frame.steps
        self.index = index
        if animate:
            self.board.animate_group({i: p for i, p in enumerate(old) if p != frame.positions[i]})
        else:
            self.board.clear_animation()
        with QSignalBlocker(self.seek):
            self.seek.setValue(index)
        self.progress.setText(self.t('replay_progress', action=index, total=len(self.frames)-1,
                                     steps=frame.steps, maximum=self.stages[self.stage_index].steps))
        self.first.setEnabled(index > 0)
        self.previous.setEnabled(index > 0)
        self.next.setEnabled(index < len(self.frames)-1)

    def goto(self, index):
        self.pause()
        self._display(index)

    def pause(self):
        self.timer.stop()
        self.board.clear_animation()
        self.play.setText(self.t('replay_play'))

    def set_speed(self, _index=0):
        interval, animation = self.speed.currentData()
        self.board.clear_animation()
        self.board.set_animation_speed(animation)
        self.timer.setInterval(interval)

    def toggle_play(self):
        if self.timer.isActive():
            self.pause()
            return
        if self.index == len(self.frames)-1:
            self._display(0)
        self.play.setText(self.t('replay_pause'))
        self.timer.start()

    def advance(self):
        if not self.timer.isActive():
            return
        if self.index < len(self.frames)-1:
            self.board.clear_animation()
            self._display(self.index + 1, animate=True)
        if self.index == len(self.frames)-1:
            self.timer.stop()
            self.play.setText(self.t('replay_play'))

    def done(self, result):
        self.pause()
        super().done(result)
