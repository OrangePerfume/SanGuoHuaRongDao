"""Offline layouts with exact single-piece, single-cell solution distances."""
from __future__ import annotations

from datetime import date
from functools import cache
from hashlib import sha256
from secrets import randbelow

from .core import BOARD_W, PIECES, canonical, solution_distances
from .puzzles import DIFFICULTIES, PUZZLES, Puzzle

DAILY_RULE_VERSION = 1
_PRACTICE_CODE_PREFIX = 'HRD1-'
_MINIMUM_STEPS = (12, 36, 66, 96)
_Layout = tuple[tuple[int, ...], int]


def difficulty_for_steps(steps: int) -> str:
    """Classify a generated layout using its shortest solution length."""
    for minimum, difficulty in reversed(tuple(zip(_MINIMUM_STEPS, DIFFICULTIES, strict=True))):
        if steps >= minimum:
            return difficulty
    raise ValueError('Invalid generated puzzle distance')


def _mirror(positions: tuple[int, ...]) -> tuple[int, ...]:
    return canonical(tuple(
        row * BOARD_W + BOARD_W - column - piece.w
        for piece, pos in zip(PIECES, positions)
        for row, column in (divmod(pos, BOARD_W),)
    ))


def _daily_order(layout: _Layout) -> tuple[bytes, tuple[int, ...]]:
    positions, _ = layout
    # The order and date offset define the schedule for this rule version.
    digest = sha256(f'huarongdao-daily-r{DAILY_RULE_VERSION}:'.encode('ascii') + bytes(positions))
    return digest.digest(), positions


@cache
def _catalogue() -> tuple[dict[str, list[_Layout]], tuple[_Layout, ...]]:
    classic = {canonical(puzzle.positions) for puzzle in PUZZLES.values()}
    classic.update(_mirror(puzzle.positions) for puzzle in PUZZLES.values())
    pools: dict[str, list[_Layout]] = {difficulty: [] for difficulty in DIFFICULTIES}
    for positions, steps in solution_distances().items():
        if steps < _MINIMUM_STEPS[0] or positions in classic or positions > _mirror(positions):
            continue
        pools[difficulty_for_steps(steps)].append((positions, steps))
    daily = tuple(sorted(pools['standard'] + pools['expert'], key=_daily_order))
    return pools, daily


def _puzzle(layout: _Layout) -> Puzzle:
    positions, steps = layout
    return Puzzle(f'generated-r{DAILY_RULE_VERSION}-{bytes(positions).hex()}', positions, steps)


def daily_puzzle(day: date) -> Puzzle:
    """Use a supplied calendar date; consecutive dates traverse a fixed deck."""
    if type(day) is not date:
        raise ValueError('A calendar date is required')
    _, daily = _catalogue()
    return _puzzle(daily[(day.toordinal() - 1) % len(daily)])


def random_puzzle(difficulty: str, *, previous: Puzzle | None = None) -> Puzzle:
    """Choose a solvable single-horizontal layout of the requested difficulty."""
    if difficulty not in DIFFICULTIES:
        raise ValueError('Invalid generated puzzle difficulty')
    pools, _ = _catalogue()
    pool = pools[difficulty]
    index = randbelow(len(pool))
    puzzle = _puzzle(pool[index])
    if previous == puzzle:
        index = (index + 1 + randbelow(len(pool) - 1)) % len(pool)
        puzzle = _puzzle(pool[index])
    return puzzle


def practice_code(puzzle: Puzzle) -> str:
    """Encode the opening of a generated puzzle for offline sharing."""
    opening = bytes(puzzle.positions)
    check = sha256(opening).hexdigest()[:4]
    return _PRACTICE_CODE_PREFIX + f'{opening.hex()}-{check}'.upper()


def puzzle_from_practice_code(code: str) -> Puzzle:
    """Reopen an exact layout from the verified random-practice catalogue."""
    normalized = code.strip().upper()
    prefix, separator, payload = normalized.partition('-')
    encoded, checksum_separator, check = payload.partition('-')
    if (prefix + separator != _PRACTICE_CODE_PREFIX or not checksum_separator
            or len(encoded) != 2 * len(PIECES) or len(check) != 4):
        raise ValueError('Invalid practice code format')
    opening = bytes.fromhex(encoded)
    if len(opening) != len(PIECES) or sha256(opening).hexdigest()[:4].upper() != check:
        raise ValueError('Invalid practice code checksum')
    positions = tuple(opening)
    steps = solution_distances().get(positions)
    if steps is None or steps < _MINIMUM_STEPS[0]:
        raise ValueError('Invalid practice layout')
    layout = (positions, steps)
    pools, _ = _catalogue()
    if layout not in pools[difficulty_for_steps(steps)]:
        raise ValueError('Layout is outside the practice catalogue')
    return _puzzle(layout)
