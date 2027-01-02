"""Bounded, versioned move evidence; legality, not proof of human play or time."""
from __future__ import annotations

import base64
import binascii
from functools import lru_cache
from dataclasses import dataclass

from .core import BOARD_W, BOARD_H, PIECES, shifted_group, won, valid
from .puzzles import PUZZLES, Puzzle

# Each action is one 16-bit word: ten piece bits, two direction bits,
# two distance-minus-one bits, two reserved bits. No compressed payloads.
MAX_REPLAY_ACTIONS = 20_000
MAX_REPLAY_TEXT = ((2 * MAX_REPLAY_ACTIONS + 2) // 3) * 4
DIRECTIONS = ((1, 0), (-1, 0), (0, 1), (0, -1))
_MASK = (1 << len(PIECES)) - 1


class InvalidReplay(ValueError):
    pass


class ScoreSummary(dict):
    """The stable two-field score mapping plus a presentation-only evidence state."""
    def __init__(self, score: dict, replay_status: str):
        super().__init__(score)
        self.replay_status = replay_status
        self.source_digest: bytes | None = None


def encode_action(indices: tuple[int, ...], dx: int, dy: int, count: int = 1) -> bytes:
    if (not indices or len(set(indices)) != len(indices)
            or any(type(i) is not int or not 0 <= i < len(PIECES) for i in indices)
            or type(dx) is not int or type(dy) is not int or (dx, dy) not in DIRECTIONS
            or type(count) is not int or not 1 <= count < BOARD_H
            or (len(indices) == 1 and count != 1)):
        raise InvalidReplay('Invalid replay action')
    word = sum(1 << i for i in indices) | (DIRECTIONS.index((dx, dy)) << 10) | ((count - 1) << 12)
    return word.to_bytes(2, 'little')


def encode_replay(raw: bytes | bytearray) -> str:
    if not raw or len(raw) % 2 or len(raw) > 2 * MAX_REPLAY_ACTIONS:
        raise InvalidReplay('Invalid replay size')
    return base64.b64encode(raw).decode('ascii')


def _decode(raw: bytes, single_cell: bool):
    for offset in range(0, len(raw), 2):
        word = raw[offset] | (raw[offset + 1] << 8)
        mask = word & _MASK
        count = ((word >> 12) & 3) + 1
        if word >> 14 or not mask or (single_cell and count != 1) or (mask.bit_count() == 1 and count != 1):
            raise InvalidReplay('Invalid replay action flags')
        indices = tuple(i for i in range(len(PIECES)) if mask & (1 << i))
        yield indices, *DIRECTIONS[(word >> 10) & 3], count


@dataclass(frozen=True, slots=True)
class ReplayEvidence:
    layout: Puzzle
    text: str
    steps: int
    milliseconds: int
    single_cell: bool = False


@dataclass(frozen=True, slots=True)
class ReplayFrame:
    positions: tuple[int, ...]
    steps: int


def _replayed_steps_uncached(layout: Puzzle, text: str, single_cell: bool,
                             frames: list[ReplayFrame] | None = None) -> int:
    """Use the same legality checks with or without a visible timeline."""
    try:
        raw = base64.b64decode(text, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise InvalidReplay('Invalid replay encoding') from exc
    if encode_replay(raw) != text:
        raise InvalidReplay('Non-canonical replay')
    board, steps = layout.positions, 0
    if frames is not None:
        frames.append(ReplayFrame(board, steps))
    for indices, dx, dy, count in _decode(raw, single_cell):
        for _ in range(count):
            if won(board):
                raise InvalidReplay('Replay continues after completion')
            after = shifted_group(board, indices, dx, dy)
            if after is None:
                raise InvalidReplay('Illegal replay move')
            board = after
            steps += len(indices)
        if frames is not None:
            frames.append(ReplayFrame(board, steps))
    if not won(board):
        raise InvalidReplay('Replay does not reach the goal')
    return steps


@lru_cache(maxsize=32)
def _replayed_steps(layout: Puzzle, text: str, single_cell: bool) -> int:
    return _replayed_steps_uncached(layout, text, single_cell)


def _validate_evidence(layout: Puzzle, text: object, steps: int) -> None:
    if (type(text) is not str or not 0 < len(text) <= MAX_REPLAY_TEXT
            or type(steps) is not int or steps < layout.minimum_steps):
        raise InvalidReplay('Invalid replay evidence')


def verify_replay(layout: Puzzle, text: object, steps: int, *, single_cell: bool = False) -> None:
    _validate_evidence(layout, text, steps)
    if _replayed_steps(layout, text, single_cell) != steps:
        raise InvalidReplay('Replay step total differs from score')


def build_timeline(evidence: ReplayEvidence) -> tuple[ReplayFrame, ...]:
    """One frame per action plus the opening. Only materialize the selected score."""
    _validate_evidence(evidence.layout, evidence.text, evidence.steps)
    if type(evidence.milliseconds) is not int or evidence.milliseconds < 0:
        raise InvalidReplay('Invalid recorded time')
    frames = []
    steps = _replayed_steps_uncached(evidence.layout, evidence.text, evidence.single_cell, frames)
    if steps != evidence.steps:
        raise InvalidReplay('Replay step total differs from score')
    return tuple(frames)


def classic_replay(game) -> str:
    """Encode the surviving undo units of a completed classic board, without inventing past actions."""
    layout = PUZZLES.get(game.puzzle_id)
    if (layout is None or game.layout != layout or not game.finished
            or not 0 < len(game.history) <= MAX_REPLAY_ACTIONS
            or len(game.history_costs) != len(game.history)
            or game.history[0] != layout.positions):
        raise InvalidReplay('Invalid classic completion history')
    raw = bytearray()
    for before, after, cost in zip(game.history, (*game.history[1:], game.positions), game.history_costs):
        if (not isinstance(before, tuple) or not isinstance(after, tuple)
                or any(type(p) is not int for p in (*before, *after)) or not valid(after) or won(before)):
            raise InvalidReplay('Invalid history board')
        indices = tuple(i for i, (a, b) in enumerate(zip(before, after)) if a != b)
        if not indices:
            raise InvalidReplay('Empty history action')
        i = indices[0]
        dx = after[i] % BOARD_W - before[i] % BOARD_W
        dy = after[i] // BOARD_W - before[i] // BOARD_W
        n = abs(dx) + abs(dy)
        if not n or (dx and dy) or type(cost) is not int or n * len(indices) != cost:
            raise InvalidReplay('Invalid history cost')
        raw.extend(encode_action(indices, dx // n, dy // n, n))
        if shifted_group(before, indices, dx // n, dy // n, n) != after:
            raise InvalidReplay('Illegal history transition')
    text = encode_replay(raw)
    verify_replay(layout, text, game.steps)
    return text
