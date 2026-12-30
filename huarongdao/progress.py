"""Bounded, versioned local session snapshots and achievement-ready statistics."""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import shutil
import stat
import tempfile
from dataclasses import dataclass, field

from .core import BOARD_W, BOARD_H, PIECES, shifted_group, valid, won
from .model import GameModel
from .puzzles import PUZZLES
from .records import RecordStore, _unique_fields, _valid_score
from .replay import InvalidReplay, classic_replay, verify_replay
from .storage_io import open_regular_file

SCHEMA = 1
MAX_BYTES = 2 * 1024 * 1024
MAX_HISTORY = 20_000
MAX_COUNTER = (1 << 53) - 1
MAX_ELAPSED = 10 * 365 * 24 * 60 * 60
LEGACY_COUNTERS = ('moves', 'undos', 'hints', 'wins', 'unassisted_wins', 'optimal_wins')
COUNTERS = (*LEGACY_COUNTERS, 'completed_seconds')


class InvalidProgress(ValueError):
    """An unreadable or unsupported progress file; preserve it for recovery."""


class ProgressConflict(OSError):
    """Another program changed the live save after it was opened."""


def _same_contents(original: Path, backup: Path) -> bool:
    # An invalid save can be larger than MAX_BYTES. Compare it in bounded blocks.
    with open_regular_file(original) as source, open_regular_file(backup) as target:
        while block := source.read(64 * 1024):
            if block != target.read(len(block)):
                return False
        return not target.read(1)


def _counter(value: object) -> int:
    if type(value) is not int or not 0 <= value <= MAX_COUNTER:
        raise InvalidProgress('Invalid counter')
    return value


def _positions(value: object) -> tuple[int, ...]:
    if not isinstance(value, list) or len(value) != len(PIECES):
        raise InvalidProgress('Invalid board length')
    if any(type(pos) is not int or not 0 <= pos < BOARD_W * BOARD_H for pos in value):
        raise InvalidProgress('Invalid board cell')
    board = tuple(value)
    if not valid(board):
        raise InvalidProgress('Invalid board')
    return board


def _transition_cost(before: tuple[int, ...], after: tuple[int, ...]) -> int:
    """Validate an undo unit, including every intermediate group position."""
    if won(before):
        raise InvalidProgress('History continues after completion')
    changed = tuple(i for i, (a, b) in enumerate(zip(before, after)) if a != b)
    if not changed:
        raise InvalidProgress('Empty history action')
    i = changed[0]
    dx = after[i] % BOARD_W - before[i] % BOARD_W
    dy = after[i] // BOARD_W - before[i] // BOARD_W
    count = abs(dx) + abs(dy)
    if not count or (dx and dy) or (len(changed) == 1 and count != 1):
        raise InvalidProgress('Invalid move distance')
    if shifted_group(before, changed, dx // count, dy // count, count) != after:
        raise InvalidProgress('Illegal move in history')
    # A group action stops immediately upon reaching the goal.
    if any(won(shifted_group(before, changed, dx // count, dy // count, n))
           for n in range(1, count)):
        raise InvalidProgress('Move continues after completion')
    return count * len(changed)


def snapshot(game: GameModel) -> dict:
    # As with cumulative statistics, resuming at a format limit must not
    # produce a record that the next launch will reject.
    elapsed = game.elapsed
    if not math.isfinite(elapsed) or elapsed < 0:
        raise InvalidProgress('Invalid elapsed time')
    return {'puzzle': game.puzzle_id, 'positions': list(game.positions),
            'history': [list(p) for p in game.history], 'costs': list(game.history_costs),
            'steps': game.steps, 'elapsed': min(elapsed, MAX_ELAPSED),
            'undo_count': min(game.undo_count, MAX_COUNTER), 'hint_count': min(game.hint_count, MAX_COUNTER),
            'completion_recorded': game.completion_recorded}


def restore_snapshot(game: GameModel, data: object) -> None:
    """Validate completely before mutating the live model. Never restore wall-clock time."""
    if not isinstance(data, dict):
        raise InvalidProgress('Invalid snapshot')
    puzzle = data.get('puzzle')
    if not isinstance(puzzle, str) or puzzle not in PUZZLES:
        raise InvalidProgress('Unknown puzzle')
    board = _positions(data.get('positions'))
    raw_history, raw_costs = data.get('history'), data.get('costs')
    if (not isinstance(raw_history, list) or not isinstance(raw_costs, list)
            or len(raw_history) != len(raw_costs) or len(raw_history) > MAX_HISTORY):
        raise InvalidProgress('Invalid history length')
    history = [_positions(p) for p in raw_history]
    costs = [_counter(c) for c in raw_costs]
    steps = _counter(data.get('steps'))
    if (history[0] if history else board) != PUZZLES[puzzle].positions:
        raise InvalidProgress('History does not start at the opening')
    for before, after, cost in zip(history, history[1:] + [board], costs):
        if _transition_cost(before, after) != cost:
            raise InvalidProgress('Invalid history cost')
    if sum(costs) != steps:
        raise InvalidProgress('Invalid step total')
    elapsed = data.get('elapsed')
    if (type(elapsed) not in (int, float) or not 0 <= elapsed <= MAX_ELAPSED
            or not math.isfinite(elapsed) or (not steps and elapsed != 0)):
        raise InvalidProgress('Invalid elapsed time')
    undos, hints = _counter(data.get('undo_count')), _counter(data.get('hint_count'))
    recorded = data.get('completion_recorded')
    if type(recorded) is not bool:
        raise InvalidProgress('Invalid completion marker')
    game.select_puzzle(puzzle)
    game.positions, game.history, game.history_costs = board, history, costs
    game.steps, game._elapsed = steps, float(elapsed)
    game.paused = bool(steps and not game.finished)
    game._running_since = None
    game.undo_count, game.hint_count, game.completion_recorded = undos, hints, recorded


@dataclass
class Profile:
    """Counters for actual play since this schema was introduced; no invented legacy wins."""
    stats: dict[str, dict[str, int]] = field(default_factory=lambda: {
        puzzle: dict.fromkeys(COUNTERS, 0) for puzzle in PUZZLES})

    best_scores: dict[str, dict[str, int]] = field(default_factory=dict)
    fastest_seconds: dict[str, int] = field(default_factory=dict)
    best_replays: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_data(cls, data: object, best_scores: object = None,
                  fastest_seconds: object = None, best_replays: object = None) -> Profile:
        if not isinstance(data, dict) or set(data) != set(PUZZLES):
            raise InvalidProgress('Invalid statistics puzzle keys')
        values = {}
        for puzzle, row in data.items():
            if not isinstance(row, dict) or set(row) not in (set(COUNTERS), set(LEGACY_COUNTERS)):
                raise InvalidProgress('Invalid statistics counters')
            values[puzzle] = {key: _counter(row.get(key, 0)) for key in COUNTERS}
            if not 0 <= row['optimal_wins'] <= row['unassisted_wins'] <= row['wins']:
                raise InvalidProgress('Invalid completion counts')
            # Cumulative moves are recorded even if the attempt is later undone.
            # Respect saturation of the existing counters and old score-only
            # files (which never fabricate cumulative wins).
            if row['moves'] < min(MAX_COUNTER, row['wins'] * PUZZLES[puzzle].minimum_steps):
                raise InvalidProgress('Insufficient cumulative moves for recorded wins')
            if row['undos'] > row['moves']:
                raise InvalidProgress('Invalid cumulative undo count')
        profile = cls(values)
        if best_scores is not None:
            if not isinstance(best_scores, dict) or not set(best_scores) <= set(PUZZLES):
                raise InvalidProgress('Invalid best score keys')
            for puzzle, score in best_scores.items():
                if (not isinstance(score, dict) or set(score) != {'steps', 'seconds'}
                        or not _valid_score(score['steps'], score['seconds'],
                                            minimum_steps=PUZZLES[puzzle].minimum_steps)):
                    raise InvalidProgress('Invalid best score')
                profile.best_scores[puzzle] = dict(score)
        if fastest_seconds is not None:
            if not isinstance(fastest_seconds, dict) or not set(fastest_seconds) <= set(PUZZLES):
                raise InvalidProgress('Invalid fastest time keys')
            for puzzle, seconds in fastest_seconds.items():
                if not values[puzzle]['wins'] or _counter(seconds) > MAX_ELAPSED:
                    raise InvalidProgress('Invalid fastest time')
                profile.fastest_seconds[puzzle] = seconds
        if best_replays is not None:
            if not isinstance(best_replays, dict) or not set(best_replays) <= set(profile.best_scores):
                raise InvalidProgress('Invalid best replay keys')
            for puzzle, replay in best_replays.items():
                try:
                    verify_replay(PUZZLES[puzzle], replay, profile.best_scores[puzzle]['steps'])
                except InvalidReplay as exc:
                    raise InvalidProgress('Invalid best score replay') from exc
                profile.best_replays[puzzle] = replay
        return profile

    def remember_best(self, puzzle: str, steps: int, seconds: int, *,
                      replay: str | None = None) -> bool:
        if puzzle not in PUZZLES or not _valid_score(steps, seconds, minimum_steps=PUZZLES[puzzle].minimum_steps):
            raise InvalidProgress('Invalid best score')
        if replay is not None:
            try:
                verify_replay(PUZZLES[puzzle], replay, steps)
            except InvalidReplay as exc:
                raise InvalidProgress('Invalid best score replay') from exc
        old = self.best_scores.get(puzzle)
        if old and (steps, seconds) >= (old['steps'], old['seconds']):
            if (steps, seconds) == (old['steps'], old['seconds']) and replay is not None:
                self.best_replays.setdefault(puzzle, replay)
            return False
        self.best_scores[puzzle] = {'steps': steps, 'seconds': seconds}
        if replay is None:
            self.best_replays.pop(puzzle, None)  # A better legacy score cannot inherit an unrelated path.
        else:
            self.best_replays[puzzle] = replay
        return True

    @staticmethod
    def read_legacy_scores(directory: Path) -> dict[str, dict[str, int]]:
        return {puzzle: score for puzzle in PUZZLES
                if (score := RecordStore.for_puzzle(directory, puzzle).load())}

    def import_legacy_scores(self, directory: Path) -> dict[str, dict[str, int]]:
        scores = self.read_legacy_scores(directory)
        for puzzle, score in scores.items():
            self.remember_best(puzzle, **score)
        return scores

    def sync_legacy_scores(self, directory: Path) -> None:
        # The versioned progress file is authoritative after its atomic commit.
        # Legacy best files are idempotent mirrors; retry after interruption.
        for puzzle, score in self.best_scores.items():
            RecordStore.for_puzzle(directory, puzzle).update_best(**score)

    def add(self, puzzle: str, key: str, amount: int = 1) -> None:
        if type(amount) is not int or amount < 0:
            raise ValueError('Invalid counter increment')
        row = self.stats[puzzle]
        row[key] = min(MAX_COUNTER, row[key] + amount)

    def record_completion(self, game: GameModel) -> bool:
        if (not game.finished or game.completion_recorded or game.puzzle_id not in PUZZLES
                or game.steps < PUZZLES[game.puzzle_id].minimum_steps):
            return False
        try:
            classic_replay(game)
        except InvalidReplay:
            return False
        game.completion_recorded = True
        self.add(game.puzzle_id, 'wins')
        seconds = min(MAX_ELAPSED, int(game.elapsed))
        self.add(game.puzzle_id, 'completed_seconds', seconds)
        previous = self.fastest_seconds.get(game.puzzle_id, seconds)
        self.fastest_seconds[game.puzzle_id] = min(previous, seconds)
        if not game.undo_count and not game.hint_count:
            self.add(game.puzzle_id, 'unassisted_wins')
            if game.steps == PUZZLES[game.puzzle_id].minimum_steps:
                self.add(game.puzzle_id, 'optimal_wins')
        return True


class ProgressStore:
    """One atomic document keeps the active attempt and aggregate statistics together."""
    def __init__(self, path: Path):
        self.path = Path(path)
        self._last_raw: bytes | None = None
        self._expect_missing = False

    def load(self, game: GameModel, *, require_file: bool = False) -> Profile:
        try:
            with open_regular_file(self.path) as stream:
                raw = stream.read(MAX_BYTES + 1)
        except FileNotFoundError:
            if require_file:
                raise
            self._last_raw = None
            self._expect_missing = True
            return Profile()
        if len(raw) > MAX_BYTES:
            raise InvalidProgress('Progress file too large')
        try:
            data = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique_fields)
            if not isinstance(data, dict) or type(data.get('schema')) is not int or data['schema'] != SCHEMA:
                raise InvalidProgress('Unsupported progress schema')
            profile = Profile.from_data(data.get('stats'), data.get('best_scores'), data.get('fastest_seconds'), data.get('best_replays'))
            restore_snapshot(game, data.get('active'))
            self._last_raw = raw
            self._expect_missing = False
            return profile
        except (ValueError, TypeError, RecursionError, OverflowError) as exc:
            raise InvalidProgress('Invalid progress file') from exc

    def matches_loaded_file(self) -> bool:
        """Check that the player is still selecting the exact snapshot they saw."""
        if self._last_raw is None:
            return False
        with open_regular_file(self.path) as stream:
            return stream.read(MAX_BYTES + 1) == self._last_raw

    def _check_before_save(self) -> None:
        # A moved file can be recreated. Never overwrite a different file left in its place.
        try:
            mode = self.path.lstat().st_mode
        except FileNotFoundError:
            return
        if not stat.S_ISREG(mode):
            raise ProgressConflict('The save is not a regular file')
        if self._last_raw is None and not self._expect_missing:
            return
        if not self.matches_loaded_file():
            raise ProgressConflict('The save has changed on disk')

    def verify_saved_snapshot(self) -> None:
        """Read back a staged snapshot before publishing it as a backup or replacement."""
        check = ProgressStore(self.path)
        check.load(GameModel(), require_file=True)
        if check._last_raw != self._last_raw:
            raise OSError('The staged snapshot differs from the saved game')

    def backup(self, game: GameModel, profile: Profile) -> Path:
        """Write a self-contained, uniquely named snapshot without replacing the live save."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        directory = Path(tempfile.mkdtemp(prefix='progress-backup-', dir=self.path.parent))
        backup = ProgressStore(directory / self.path.name)
        try:
            backup.save(game, profile)
            backup.verify_saved_snapshot()
        except (OSError, ValueError):
            shutil.rmtree(directory, ignore_errors=True)
            raise
        return backup.path

    def invalid_version(self) -> tuple[int, ...]:
        """Only offer a reset for a regular file which is still unreadable as a save."""
        def version():
            if self.path.is_symlink() or not self.path.is_file():
                raise ProgressConflict('The invalid save is missing or redirected')
            info = self.path.stat()
            return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns

        before = version()
        try:
            ProgressStore(self.path).load(GameModel(), require_file=True)
        except InvalidProgress:
            if before == version():
                return before
        raise ProgressConflict('The save has changed or is now readable')

    def archive_invalid(self, *, expected: tuple[int, ...] | None = None,
                        restart: Profile | None = None) -> Path:
        """Under the write lock, archive only the invalid file the player confirmed.

        For a restart, prepare both files first. A failed write must leave the
        live path in place, particularly for imported records that require it.
        """
        version = self.invalid_version()
        if expected is not None and expected != version:
            raise ProgressConflict('The invalid save changed during confirmation')
        directory = Path(tempfile.mkdtemp(prefix='progress-recovery-', dir=self.path.parent))
        backup = directory / self.path.name
        try:
            if restart is None:
                os.replace(self.path, backup)
                self._last_raw = None
                self._expect_missing = True
            else:
                replacement = ProgressStore(directory / 'restart.tmp')
                replacement.save(GameModel(), restart)
                with open_regular_file(self.path) as source, backup.open('xb') as target:
                    shutil.copyfileobj(source, target)
                    target.flush()
                    os.fsync(target.fileno())
                copied = _same_contents(self.path, backup)
                replacement.verify_saved_snapshot()
                if version != self.invalid_version():
                    raise ProgressConflict('The invalid save changed while being backed up')
                if not copied:
                    raise OSError('Recovery copy does not match the original')
                os.replace(replacement.path, self.path)
                self._last_raw = replacement._last_raw
                self._expect_missing = False
        except (OSError, ValueError):
            shutil.rmtree(directory, ignore_errors=True)
            raise
        return backup

    def save(self, game: GameModel, profile: Profile) -> bool:
        if len(game.history) > MAX_HISTORY:
            raise InvalidProgress('History exceeds storage limit')
        Profile.from_data(profile.stats, profile.best_scores, profile.fastest_seconds, profile.best_replays)
        raw = json.dumps({'schema': SCHEMA, 'active': snapshot(game), 'stats': profile.stats, 'best_scores': profile.best_scores,
                          'fastest_seconds': profile.fastest_seconds, 'best_replays': profile.best_replays},
                         ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode('utf-8')
        if len(raw) > MAX_BYTES:
            raise InvalidProgress('Progress file too large')
        if raw == self._last_raw and self.path.is_file():
            self._check_before_save()
            return False
        try:
            mode = self.path.lstat().st_mode
        except FileNotFoundError:
            pass
        else:
            if not stat.S_ISREG(mode):
                raise ProgressConflict('The save is not a regular file')
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(mode='wb', dir=self.path.parent,
                                             prefix='.progress-', suffix='.tmp', delete=False) as stream:
                tmp = Path(stream.name)
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            self._check_before_save()
            os.replace(tmp, self.path)
            self._last_raw = raw
            self._expect_missing = False
            return True
        finally:
            if tmp is not None:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
