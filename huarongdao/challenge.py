"""Deterministic offline challenge rules, independent of the classic profile."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
import time
from typing import Callable, ClassVar

from .core import BOARD_H, PIECES, shifted_group, won
from .generated_puzzles import DAILY_RULE_VERSION, daily_puzzle, difficulty_for_steps
from .model import GameModel
from .replay import MAX_REPLAY_ACTIONS, encode_action, encode_replay
from .puzzles import DEFAULT_PUZZLE, DIFFICULTIES, PUZZLES, Puzzle

# Legacy modes remain the V0.10 UI contract until the new UI is integrated.
MODES = ('time', 'steps')
AVAILABLE_MODES = (*MODES, 'dual', 'no_regret')
RULE_VERSION = 1
STEP_RATIOS = ((2, 1), (3, 2), (6, 5), (1, 1))
CLASSIC_SECONDS = (900, 600, 300, 180)
_NS = 1_000_000_000


def difficulties_for(mode: str) -> tuple[str, ...]:
    if mode not in AVAILABLE_MODES:
        raise ValueError('Invalid challenge mode')
    return ('standard',) if mode == 'no_regret' else DIFFICULTIES


def challenge_specs():
    for puzzle in PUZZLES:
        for mode in AVAILABLE_MODES:
            for difficulty in difficulties_for(mode):
                yield ChallengeSpec(puzzle, mode, difficulty)


class ChallengeStatus(StrEnum):
    ACTIVE = 'active'
    SUCCESS = 'success'
    TIMEOUT = 'timeout'
    EXHAUSTED = 'exhausted'
    ABANDONED = 'abandoned'


@dataclass(frozen=True)
class ChallengeSpec:
    puzzle: str
    mode: str
    difficulty: str
    rule_version: int = RULE_VERSION

    def __post_init__(self):
        if (not isinstance(self.puzzle, str) or self.puzzle not in PUZZLES
                or self.mode not in AVAILABLE_MODES or self.difficulty not in difficulties_for(self.mode)
                or type(self.rule_version) is not int or self.rule_version != RULE_VERSION):
            raise ValueError('Invalid challenge')

    @property
    def layout(self) -> Puzzle:
        return PUZZLES[self.puzzle]

    @property
    def step_limit(self) -> int | None:
        if self.mode not in ('steps', 'dual'):
            return None
        n, d = STEP_RATIOS[DIFFICULTIES.index(self.difficulty)]
        return (self.layout.minimum_steps * n + d - 1) // d

    @property
    def time_limit(self) -> int | None:
        if self.mode not in ('time', 'dual'):
            return None
        base = PUZZLES[DEFAULT_PUZZLE].minimum_steps * 15
        scaled = CLASSIC_SECONDS[DIFFICULTIES.index(self.difficulty)] * self.layout.minimum_steps
        return max(60, ((scaled + base - 1) // base) * 15)

    @property
    def limit(self) -> int | None:
        # Retain the existing single-constraint GUI interface.
        return self.step_limit if self.step_limit is not None else self.time_limit


@dataclass(frozen=True)
class DailyChallengeSpec:
    day: date
    layout: Puzzle = field(init=False)
    mode: ClassVar[str] = 'daily'
    rule_version: ClassVar[int] = DAILY_RULE_VERSION
    step_limit: ClassVar[None] = None
    time_limit: ClassVar[None] = None

    def __post_init__(self):
        object.__setattr__(self, 'layout', daily_puzzle(self.day))

    @property
    def puzzle(self) -> str:
        return self.layout.id

    @property
    def difficulty(self) -> str:
        return difficulty_for_steps(self.layout.minimum_steps)


@dataclass(frozen=True)
class ChallengeResult:
    spec: ChallengeSpec | DailyChallengeSpec
    status: ChallengeStatus
    steps: int
    milliseconds: int
    positions: tuple[int, ...]
    replay: str | None = None


def stars_for(spec: ChallengeSpec | DailyChallengeSpec, steps: int, milliseconds: int) -> int:
    """Derive a rating from a valid successful result, not an editable field.

    Time: 3 <= 50%, 2 <= 75% of the time cap. Move efficiency:
    3 at theoretical minimum, 2 within 120%. Dual requires both.
    """
    minimum = spec.layout.minimum_steps
    if (type(steps) is not int or steps < minimum or type(milliseconds) is not int
            or milliseconds < 0 or (spec.step_limit is not None and steps > spec.step_limit)
            or (spec.time_limit is not None and milliseconds >= spec.time_limit * 1000)):
        return 0
    move_stars = 3 if steps == minimum else 2 if steps <= (minimum * 6 + 4) // 5 else 1
    if spec.time_limit is None:
        return move_stars
    cap = spec.time_limit * 1000
    time_stars = 3 if milliseconds * 2 <= cap else 2 if milliseconds * 4 <= cap * 3 else 1
    return min(move_stars, time_stars) if spec.mode == 'dual' else time_stars


class ChallengeSession:
    """Single-threaded session; GUI model is a projection, never the authority.

    Only accepted legal moves advance the private state. Terminal results are
    frozen once. Deadlines are sampled before committing each single-cell move.
    """
    def __init__(self, spec: ChallengeSpec | DailyChallengeSpec,
                 clock: Callable[[], float] = time.monotonic):
        self._spec = spec
        self._clock = clock
        self._game = GameModel(clock=clock)
        self._game.select_layout(spec.layout)
        self._positions = self._game.positions
        self._steps = 0
        self._start = self._now()
        self._last = self._start
        self._result: ChallengeResult | None = None
        self._moves: bytearray | None = bytearray()

    def _now(self) -> int:
        return round(self._clock() * _NS)

    def _sample(self) -> int:
        self._last = max(self._last, self._now())
        return self._last

    @property
    def spec(self) -> ChallengeSpec | DailyChallengeSpec:
        return self._spec

    @property
    def game(self) -> GameModel:
        return self._game

    @property
    def result(self) -> ChallengeResult | None:
        return self._result

    @property
    def status(self) -> ChallengeStatus:
        return ChallengeStatus.ACTIVE if self._result is None else self._result.status

    @property
    def elapsed(self) -> float:
        if self._result is not None:
            return self._result.milliseconds / 1000
        return (self._sample() - self._start) / _NS

    @property
    def remaining_steps(self) -> int | None:
        limit = self.spec.step_limit
        return None if limit is None else max(0, limit - self._steps)

    @property
    def remaining_time(self) -> int | None:
        limit = self.spec.time_limit
        if limit is None:
            return None
        elapsed_ns = (self._result.milliseconds * 1_000_000 if self._result is not None
                      else self._sample() - self._start)
        return max(0, (limit * _NS - elapsed_ns + _NS - 1) // _NS)

    @property
    def remaining(self) -> int | None:
        return self.remaining_steps if self.spec.step_limit is not None else self.remaining_time

    def _finish(self, status: ChallengeStatus, now: int) -> None:
        if self._result is None:
            evidence = (encode_replay(self._moves) if status == ChallengeStatus.SUCCESS
                        and self._moves else None)
            self._result = ChallengeResult(self.spec, status, self._steps,
                                           (now - self._start) // 1_000_000, self._positions, evidence)
            self._moves = None

    def _projection_matches(self) -> bool:
        g = self._game
        return (g.layout == self.spec.layout and g.positions == self._positions
                and type(g.steps) is int and g.steps == self._steps and not g.paused
                and not g.history and not g.history_costs and not g.undo_count and not g.hint_count)

    def _restore_projection(self) -> None:
        g = self._game
        g.select_layout(self.spec.layout)
        g.positions, g.steps = self._positions, self._steps

    def _check(self, now: int) -> ChallengeStatus:
        # The existing GUI may read GameModel. Accidental outside mutations
        # invalidate an active challenge and cannot fabricate a valid result.
        if not self._projection_matches():
            self._restore_projection()
            self._finish(ChallengeStatus.ABANDONED, now)
        if self._result is None:
            limit = self.spec.time_limit
            if limit is not None and now - self._start >= limit * _NS:
                self._finish(ChallengeStatus.TIMEOUT, self._start + limit * _NS)
            elif won(self._positions):
                self._finish(ChallengeStatus.SUCCESS, now)
            elif self.spec.step_limit is not None and self._steps >= self.spec.step_limit:
                self._finish(ChallengeStatus.EXHAUSTED, now)
        return self.status

    def poll(self) -> ChallengeStatus:
        return self._check(self._sample())

    def move(self, indices: tuple[int, ...], dx: int, dy: int, count: int = 1) -> int:
        if (self.poll() != ChallengeStatus.ACTIVE or type(count) is not int or count < 1
                or not isinstance(indices, tuple) or not 1 <= len(indices) <= len(PIECES)
                or any(type(i) is not int or not 0 <= i < len(PIECES) for i in indices)
                or len(set(indices)) != len(indices)
                or type(dx) is not int or type(dy) is not int or abs(dx) + abs(dy) != 1):
            return 0
        moved = 0
        for _ in range(min(count, BOARD_H)):
            if self.poll() != ChallengeStatus.ACTIVE:
                break
            if self.spec.step_limit is not None and self.remaining_steps < len(indices):
                break
            after = shifted_group(self._positions, indices, dx, dy)
            if after is None:
                break
            # Do not commit a move whose validation crossed the deadline.
            now = self._sample()
            if self._check(now) != ChallengeStatus.ACTIVE:
                break
            if self._moves is not None:
                if len(self._moves) >= 2 * MAX_REPLAY_ACTIONS:
                    # Long attempts remain playable, without unbounded memory.
                    self._moves = None
                else:
                    self._moves.extend(encode_action(indices, dx, dy))
            self._positions, self._steps = after, self._steps + len(indices)
            self._game.positions, self._game.steps = self._positions, self._steps
            moved += 1
            if self._check(now) != ChallengeStatus.ACTIVE:
                break
        return moved

    def abandon(self) -> None:
        now = self._sample()
        self._check(now)
        self._finish(ChallengeStatus.ABANDONED, now)
