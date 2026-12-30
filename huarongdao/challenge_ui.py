"""Presentation-layer helpers; never modify the challenge rule engine or schema."""
from __future__ import annotations

from collections.abc import Iterable
from datetime import date
import os
import stat
import tempfile
import time
from pathlib import Path

from .challenge import DailyChallengeSpec, challenge_specs
from .challenge_records import ChallengeRecords, InvalidChallengeRecord
from .generated_puzzles import DAILY_RULE_VERSION


class PreparationClock:
    """Freeze only before the UI is ready; after start, use the real clock."""
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.anchor = None

    def start(self):
        if self.anchor is None:
            self.anchor = self.clock()

    def __call__(self):
        return 0.0 if self.anchor is None else max(0.0, self.clock() - self.anchor)


def invalid_record_version(store: ChallengeRecords) -> tuple[int, ...] | None:
    """Identify the exact invalid regular file shown in a recovery confirmation."""
    def version():
        try:
            info = store.path.lstat()
        except FileNotFoundError:
            return None
        if not stat.S_ISREG(info.st_mode):
            raise OSError('The challenge record is not a regular file')
        return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns

    before = version()
    if before is None:
        return None
    try:
        store.load()
    except InvalidChallengeRecord:
        if version() == before:
            return before
        raise OSError('Challenge record changed during validation')
    return None


def archive_invalid_record(store: ChallengeRecords, *, expected: tuple[int, ...] | None = None) -> Path | None:
    """Caller holds the single writer lock. Archive only the confirmed invalid version."""
    version = invalid_record_version(store)
    if expected is not None and expected != version:
        raise OSError('Challenge record changed during recovery confirmation')
    if version is None:
        return None
    folder = Path(tempfile.mkdtemp(prefix='challenge-backup-', dir=store.path.parent))
    backup = folder / store.path.name
    try:
        if invalid_record_version(store) != version:
            raise OSError('Challenge record changed before recovery')
        os.replace(store.path, backup)
    except OSError:
        folder.rmdir()
        raise
    return backup


def read_challenge_overview(directory):
    """Read only known combinations; distinguish missing from unreadable records."""
    result = []
    for spec in challenge_specs():
        try:
            best = ChallengeRecords(directory, spec).load()
        except (OSError, ValueError):
            best = None
        result.append((spec, best))
    return result


def read_daily_overview(directory: Path) -> list[tuple[DailyChallengeSpec, dict[str, int] | None]]:
    """Read saved daily bests newest first and retain unreadable dates in the list."""
    try:
        paths = list(directory.iterdir())
    except FileNotFoundError:
        return []
    prefix = f'challenge-daily-r{DAILY_RULE_VERSION}-'
    records = []
    for path in paths:
        name = path.name
        if not name.startswith(prefix) or not name.endswith('.json'):
            continue
        day_text = name[len(prefix):-len('.json')]
        try:
            day = date.fromisoformat(day_text)
        except ValueError:
            continue
        if day_text != day.isoformat():
            continue
        spec = DailyChallengeSpec(day)
        try:
            best = ChallengeRecords(directory, spec).load()
        except (OSError, InvalidChallengeRecord):
            best = None
        if best or best is None:
            records.append((spec, best))
    return sorted(records, key=lambda record: record[0].day, reverse=True)


def daily_streaks(completed_days: Iterable[date], today: date) -> tuple[int, int]:
    """Return the current and longest runs of consecutive completed dates."""
    last = run = longest = 0
    for day in sorted({day.toordinal() for day in completed_days if day <= today}):
        run = run + 1 if day == last + 1 else 1
        longest = max(longest, run)
        last = day
    current = run if today.toordinal() - last <= 1 else 0
    return current, longest
