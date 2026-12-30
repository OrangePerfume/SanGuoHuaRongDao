"""本地最佳成绩记录；异常时不影响游戏主流程。"""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile

from .storage_io import open_regular_file, regular_or_missing
from .puzzles import DEFAULT_PUZZLE, PUZZLES


# A legitimate score contains only two small integers. Limit untrusted local
# file reads before decoding or parsing, and reject unrealistic integer sizes.
MAX_RECORD_BYTES = 4096
MAX_RECORD_VALUE = (1 << 63) - 1


def _valid_score(steps: object, seconds: object, *, minimum_steps: int = 1) -> bool:
    return (type(steps) is int and minimum_steps <= steps <= MAX_RECORD_VALUE
            and type(seconds) is int and 0 <= seconds <= MAX_RECORD_VALUE)


def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate record field')
        result[key] = value
    return result


def _score_from_bytes(raw: bytes, minimum_steps: int) -> dict[str, int]:
    if len(raw) > MAX_RECORD_BYTES:
        return {}
    try:
        data = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique_fields)
        if isinstance(data, dict) and _valid_score(data.get('steps'), data.get('seconds'),
                                                    minimum_steps=minimum_steps):
            return {'steps': data['steps'], 'seconds': data['seconds']}
    except (ValueError, TypeError, UnicodeError, RecursionError):
        pass
    return {}


class RecordStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        # Both the original filename and the per-puzzle mirrors must apply
        # the same lower bound; unrecognised filenames are never used by the game.
        self.minimum_steps = next((p.minimum_steps for p in PUZZLES.values()
            if self.path.name == ('best.json' if p.id == DEFAULT_PUZZLE else f'best-{p.id}.json')), 1)

    @classmethod
    def for_puzzle(cls, directory: Path, puzzle_id: str) -> RecordStore:
        if puzzle_id not in PUZZLES:
            raise ValueError("Unknown puzzle")
        # Preserve the original classic score without migration or overwriting it.
        filename = 'best.json' if puzzle_id == DEFAULT_PUZZLE else f'best-{puzzle_id}.json'
        return cls(Path(directory) / filename)

    def _read_raw(self) -> bytes | None:
        try:
            with open_regular_file(self.path) as source:
                return source.read(MAX_RECORD_BYTES + 1)
        except FileNotFoundError:
            return None

    def load(self) -> dict[str, int]:
        try:
            raw = self._read_raw()
            return _score_from_bytes(raw, self.minimum_steps) if raw is not None else {}
        except OSError:
            return {}

    def update_best(self, steps: int, seconds: int) -> bool:
        if not _valid_score(steps, seconds, minimum_steps=self.minimum_steps):
            raise ValueError("非法成绩")
        original = self._read_raw()
        old = _score_from_bytes(original, self.minimum_steps) if original is not None else {}
        if old and (steps, seconds) >= (old["steps"], old["seconds"]):
            return False
        if original is not None and len(original) > MAX_RECORD_BYTES:
            raise ValueError('Oversized score must be preserved for recovery')
        self.path.parent.mkdir(parents=True, exist_ok=True)
        target = self.path
        tmp_path: str | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=target.parent,
                prefix=".record-", suffix=".tmp", delete=False,
            ) as f:
                tmp_path = f.name
                json.dump({"steps": steps, "seconds": seconds}, f, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
            regular_or_missing(target)
            if self._read_raw() != original:
                raise OSError('Best score changed during write')
            if original is not None and not old:
                # A legitimate completion may replace a rejected bounded score,
                # but retain the exact old file for inspection or recovery.
                backup_dir = Path(tempfile.mkdtemp(prefix='score-backup-', dir=target.parent))
                backup = backup_dir / target.name
                try:
                    with backup.open('xb') as stream:
                        stream.write(original)
                        stream.flush()
                        os.fsync(stream.fileno())
                    if backup.read_bytes() != original or self._read_raw() != original:
                        raise OSError('Could not preserve rejected score')
                except (OSError, ValueError):
                    backup.unlink(missing_ok=True)
                    backup_dir.rmdir()
                    raise
            os.replace(tmp_path, target)
        finally:
            if tmp_path is not None:
                try:
                    Path(tmp_path).unlink(missing_ok=True)
                except OSError:
                    pass
        return True
