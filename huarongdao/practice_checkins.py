"""Local monthly practice check-ins, independent of challenge scores."""
from calendar import monthrange
from datetime import date
import json
import os
from pathlib import Path
import re
import tempfile

from .storage_io import open_regular_file, regular_or_missing
from .records import _unique_fields


class PracticeCheckins:
    """Write only while holding the application's progress lock."""

    def __init__(self, directory: Path):
        self.directory = Path(directory)

    def _path(self, year: int, month: int) -> Path:
        return self.directory / f'practice-checkins-v1-{year:04d}-{month:02d}.json'

    @staticmethod
    def _read_raw(path: Path) -> bytes | None:
        try:
            with open_regular_file(path) as source:
                return source.read(1025)
        except FileNotFoundError:
            return None

    def load_month(self, year: int, month: int) -> frozenset[int]:
        return self._parse(self._read_raw(self._path(year, month)), year, month)

    @staticmethod
    def _parse(raw: bytes | None, year: int, month: int) -> frozenset[int]:
        if raw is None:
            return frozenset()
        if len(raw) > 1024:
            raise ValueError('Practice check-in file too large')
        try:
            data = json.loads(raw, object_pairs_hook=_unique_fields)
        except (ValueError, RecursionError) as exc:
            raise ValueError('Invalid practice check-in file') from exc
        if (not isinstance(data, dict) or set(data) != {'schema', 'month', 'days'}
                or type(data['schema']) is not int or data['schema'] != 1
                or data['month'] != f'{year:04d}-{month:02d}'):
            raise ValueError('Invalid practice check-in month')
        days = data['days']
        if (not isinstance(days, list) or any(type(day) is not int or not 1 <= day <= monthrange(year, month)[1]
                                             for day in days) or len(set(days)) != len(days)):
            raise ValueError('Invalid practice check-in days')
        return frozenset(days)

    def load_days(self, through: date) -> set[date]:
        """Read existing monthly records up to and including the supplied date."""
        try:
            paths = list(self.directory.iterdir())
        except FileNotFoundError:
            return set()
        days = set()
        last_month = through.replace(day=1)
        for path in paths:
            match = re.fullmatch(r'practice-checkins-v1-([0-9]{4}-[0-9]{2})\.json', path.name)
            if not match:
                continue
            try:
                month = date.fromisoformat(f'{match[1]}-01')
            except ValueError:
                continue
            if month > last_month:
                continue
            for day in self.load_month(month.year, month.month):
                completed = month.replace(day=day)
                if completed <= through:
                    days.add(completed)
        return days

    def mark(self, day: date) -> bool:
        target = self._path(day.year, day.month)
        original = self._read_raw(target)
        days = self._parse(original, day.year, day.month)
        if day.day in days:
            return False
        self.directory.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=self.directory,
                                             prefix='.practice-checkins-', suffix='.tmp', delete=False) as stream:
                temporary = Path(stream.name)
                json.dump({'schema': 1, 'month': day.isoformat()[:7], 'days': sorted(days | {day.day})}, stream)
                stream.flush()
                os.fsync(stream.fileno())
            regular_or_missing(target)
            if self._read_raw(target) != original:
                raise OSError('Practice check-in file changed during write')
            os.replace(temporary, target)
        finally:
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass
        return True
