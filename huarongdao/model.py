"""无 GUI 依赖的游戏会话模型：计步、撤销、暂停和通关。"""
from __future__ import annotations

from dataclasses import dataclass, field
import time
from typing import Callable

from .core import START, shifted, shifted_group, valid, won
from .puzzles import DEFAULT_PUZZLE, PUZZLES, Puzzle


@dataclass
class GameModel:
    clock: Callable[[], float] = time.monotonic
    positions: tuple[int, ...] = START
    history: list[tuple[int, ...]] = field(default_factory=list)
    history_costs: list[int] = field(default_factory=list)
    steps: int = 0
    paused: bool = False
    _elapsed: float = 0.0
    _running_since: float | None = None
    _layout: Puzzle = field(default=PUZZLES[DEFAULT_PUZZLE], init=False)

    undo_count: int = field(default=0, init=False)
    hint_count: int = field(default=0, init=False)
    completion_recorded: bool = field(default=False, init=False)

    @property
    def finished(self) -> bool:
        return won(self.positions)

    @property
    def running(self) -> bool:
        return self._running_since is not None

    @property
    def elapsed(self) -> float:
        if self._running_since is None:
            return self._elapsed
        return self._elapsed + max(0.0, self.clock() - self._running_since)

    @property
    def layout(self) -> Puzzle:
        return self._layout

    @property
    def puzzle_id(self) -> str:
        return self.layout.id

    def select_puzzle(self, puzzle_id: str) -> None:
        if puzzle_id not in PUZZLES:
            raise ValueError("Unknown puzzle")
        self.select_layout(PUZZLES[puzzle_id])

    def select_layout(self, layout: Puzzle) -> None:
        """Start a validated opening, including a generated one."""
        if (not isinstance(layout, Puzzle) or not isinstance(layout.id, str) or not layout.id
                or type(layout.minimum_steps) is not int or layout.minimum_steps < 1
                or not isinstance(layout.positions, tuple)
                or any(type(pos) is not int for pos in layout.positions)
                or not valid(layout.positions) or won(layout.positions)):
            raise ValueError("Invalid puzzle layout")
        self._layout = layout
        self.reset()

    def reset(self) -> None:
        self.positions = self.layout.positions
        self.history.clear()
        self.history_costs.clear()
        self.steps = 0
        self.paused = False
        self._elapsed = 0.0
        self._running_since = None
        self.undo_count = self.hint_count = 0
        self.completion_recorded = False

    def move(self, piece_index: int, dx: int, dy: int, count: int = 1) -> int:
        """沿单轴移动至多 count 格；每移动一格计一步，支持逐格撤销。"""
        if self.paused or self.finished or not isinstance(count, int) or count < 1:
            return 0
        moved = 0
        for _ in range(count):
            after = shifted(self.positions, piece_index, dx, dy)
            if after is None:
                break
            if self._running_since is None:
                self._running_since = self.clock()
            self.history.append(self.positions)
            self.history_costs.append(1)
            self.positions = after
            self.steps += 1
            moved += 1
            if self.finished:
                self._freeze_time()
                break
        return moved

    def move_group(self, indices: tuple[int, ...], dx: int, dy: int,
                   count: int = 1) -> int:
        """多选同步平移，全部合法才移动；一次操作为一个撤销单元。

        返回实际移动的格数；每格每枚棋子各计一步，避免批量操作绕过计分。
        """
        if (self.paused or self.finished or type(count) is not int or count < 1 or
                not isinstance(indices, (tuple, list)) or not indices):
            return 0
        if len(indices) == 1:
            return self.move(indices[0], dx, dy, count)
        original = self.positions
        candidate = original
        moved = 0
        for _ in range(count):
            after = shifted_group(candidate, indices, dx, dy)
            if after is None:
                break
            candidate = after
            moved += 1
            if won(candidate):
                break
        if not moved:
            return 0
        if self._running_since is None:
            self._running_since = self.clock()
        self.history.append(original)
        step_cost = len(indices) * moved
        self.history_costs.append(step_cost)
        self.positions = candidate
        self.steps += step_cost
        if self.finished:
            self._freeze_time()
        return moved

    def undo(self) -> bool:
        if not self.history or self.paused:
            return False
        self.undo_count += 1
        self.positions = self.history.pop()
        self.steps -= self.history_costs.pop()
        if self._running_since is None and self.steps > 0:
            self._running_since = self.clock()
        if self.steps == 0:
            self._elapsed = 0.0
            self._running_since = None
        return True

    def _freeze_time(self) -> None:
        if self._running_since is not None:
            self._elapsed += max(0.0, self.clock() - self._running_since)
            self._running_since = None

    def toggle_pause(self) -> bool:
        if self.finished or not self.running and not self.paused:
            # 游戏尚未开始时无需暂停。
            return self.paused
        if self.paused:
            self.paused = False
            self._running_since = self.clock()
        else:
            self._freeze_time()
            self.paused = True
        return self.paused

    def replace_for_test(self, positions: tuple[int, ...]) -> None:
        """仅用于测试加载布局的规则检查，不用于读取外部存档。"""
        if not valid(positions):
            raise ValueError("棋局无效")
        self.positions = positions
        self.history.clear()
        self.history_costs.clear()
        self.steps = 0
        self.paused = False
        self._elapsed = 0
        self._running_since = None
        self.undo_count = self.hint_count = 0
        self.completion_recorded = False
