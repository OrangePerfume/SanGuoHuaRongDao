"""Export a portable copy and switch profiles only after a validated import."""
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from functools import partial
import os
from pathlib import Path
import re
import shutil
import tempfile
from uuid import uuid4
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile
from zlib import error as DeflateError

from .achievements import AchievementStore
from .campaign import CampaignRecords
from .challenge import DailyChallengeSpec, DIFFICULTIES, challenge_specs
from .challenge_records import ChallengeRecords
from .model import GameModel
from .practice_checkins import PracticeCheckins
from .progress import MAX_BYTES as PROGRESS_BYTES, Profile, ProgressStore
from .puzzles import PUZZLES
from .records import RecordStore

ARCHIVE_SUFFIX = '.hrdsave'
_MANIFEST = b'{"format":"SanGuoHuaRongDao","schema":1}\n'
_MAX_ARCHIVE_BYTES = 32 * 1024 * 1024
_MAX_RECORD_BYTES = 4096
_MAX_ENTRIES = 10_000
_ACTIVE = 'active-profile'
_PROGRESS = 'progress.json'


@dataclass(frozen=True)
class ImportPreview:
    puzzle: str
    steps: int
    seconds: int
    best_scores: int
    challenges: int
    campaigns: int
    achievements: int
    checkins: int


def active_record_directory(root: Path) -> Path:
    """The original flat layout remains active until the first import."""
    try:
        with (root / _ACTIVE).open('rb') as stream:
            stored = stream.read(128)
    except FileNotFoundError:
        return root
    if not re.fullmatch(rb'profile-[a-f0-9]{32}\n', stored):
        raise ValueError('Invalid active profile')
    directory = root / stored.strip().decode('ascii')
    if not directory.is_dir() or directory.resolve() != root.resolve() / directory.name:
        raise ValueError('Missing active profile directory')
    return directory


@contextmanager
def _atomic_file(path: Path):
    temp = None
    try:
        with tempfile.NamedTemporaryFile(mode='w+b', dir=path.parent, delete=False) as stream:
            temp = Path(stream.name)
            yield stream
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
        temp = None
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def _legacy_score(store: RecordStore) -> None:
    if not store.load():
        raise ValueError('Invalid classic score')


def _record_readers(directory: Path) -> dict[str, Callable]:
    readers = {}
    for puzzle in PUZZLES:
        score = RecordStore.for_puzzle(directory, puzzle)
        readers[score.path.name] = partial(_legacy_score, score)
    for spec in challenge_specs():
        challenge = ChallengeRecords(directory, spec)
        readers[challenge.path.name] = challenge.load
    for difficulty in DIFFICULTIES:
        campaign = CampaignRecords(directory, difficulty)
        readers[campaign.path.name] = campaign.load
    achievement = AchievementStore(directory)
    readers[achievement.path.name] = achievement.load
    return readers


def _record_reader(directory: Path, readers: dict[str, Callable], name: str) -> Callable | None:
    if name in readers:
        return readers[name]
    month = re.fullmatch(r'practice-checkins-v1-([0-9]{4}-[0-9]{2})\.json', name)
    daily = re.fullmatch(rf'challenge-daily-r{DailyChallengeSpec.rule_version}-([0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}})\.json',
                         name)
    try:
        if month:
            day = date.fromisoformat(f'{month[1]}-01')
            return partial(PracticeCheckins(directory).load_month, day.year, day.month)
        if daily:
            return ChallengeRecords(directory, DailyChallengeSpec(date.fromisoformat(daily[1]))).load
    except ValueError:
        return None
    return None


def export_profile(destination: Path, directory: Path, game: GameModel, profile: Profile) -> None:
    if destination.suffix.lower() != ARCHIVE_SUFFIX:
        raise ValueError('Invalid backup file extension')
    readers = _record_readers(directory)
    with tempfile.TemporaryDirectory() as work:
        snapshot = ProgressStore(Path(work) / _PROGRESS)
        snapshot.save(game, profile)
        total_bytes = len(_MANIFEST) + snapshot.path.stat().st_size
        count = 2
        with _atomic_file(destination) as stream, ZipFile(stream, 'w', ZIP_DEFLATED) as package:
            package.writestr('manifest.json', _MANIFEST)
            package.write(snapshot.path, _PROGRESS)
            for path in sorted(directory.iterdir()):
                reader = _record_reader(directory, readers, path.name)
                if reader is None:
                    continue
                if not path.is_file() or path.is_symlink():
                    raise ValueError('Invalid local record path')
                with path.open('rb') as record:
                    data = record.read(_MAX_RECORD_BYTES + 1)
                total_bytes += len(data)
                count += 1
                if len(data) > _MAX_RECORD_BYTES or total_bytes > _MAX_ARCHIVE_BYTES or count > _MAX_ENTRIES:
                    raise ValueError('Backup exceeds storage limits')
                reader()
                package.writestr(path.name, data)


def _write_staged_record(path: Path, data: bytes) -> None:
    with path.open('xb') as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def _stage_archive(source: Path, folder: Path) -> dict[str, int]:
    readers = _record_readers(folder)
    record_counts = {}
    with source.open('rb') as stream:
        if os.fstat(stream.fileno()).st_size > _MAX_ARCHIVE_BYTES + 2 * 1024 * 1024:
            raise ValueError('Backup file too large')
        with ZipFile(stream) as package:
            entries = package.infolist()
            names = {entry.filename for entry in entries}
            if (len(entries) > _MAX_ENTRIES or len(names) != len(entries)
                    or sum(entry.file_size for entry in entries) > _MAX_ARCHIVE_BYTES
                    or not {'manifest.json', _PROGRESS} <= names):
                raise ValueError('Invalid backup member list')
            for entry in entries:
                name = entry.filename
                limit = PROGRESS_BYTES if name == _PROGRESS else _MAX_RECORD_BYTES
                if (entry.file_size > limit or entry.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
                        or entry.flag_bits & 1):
                    raise ValueError('Unsupported backup member')
                if name == 'manifest.json':
                    if package.read(entry) != _MANIFEST:
                        raise ValueError('Unsupported backup format')
                    continue
                reader = None if name == _PROGRESS else _record_reader(folder, readers, name)
                if name != _PROGRESS and reader is None:
                    raise ValueError('Unknown backup member')
                _write_staged_record(folder / name, package.read(entry))
                if reader is not None:
                    record_counts[name] = len(reader() or ())
    return record_counts


def import_profile(source: Path, root: Path, *, confirm: Callable[[ImportPreview], bool] | None = None
                   ) -> tuple[ProgressStore, Profile, GameModel] | None:
    """Validate first and publish the profile after confirmation under the write lock."""
    folder = root / f'profile-{uuid4().hex}'
    folder.mkdir()
    activated = False
    try:
        record_counts = {}
        if source.suffix.lower() == '.json':
            with source.open('rb') as stream:
                raw = stream.read(PROGRESS_BYTES + 1)
            if len(raw) > PROGRESS_BYTES:
                raise ValueError('Legacy save too large')
            _write_staged_record(folder / _PROGRESS, raw)
        else:
            record_counts = _stage_archive(source, folder)
        store = ProgressStore(folder / _PROGRESS)
        game = GameModel()
        profile = store.load(game, require_file=True)
        profile.import_legacy_scores(folder)
        if confirm is not None:
            preview = ImportPreview(
                puzzle=game.puzzle_id, steps=game.steps, seconds=int(game.elapsed),
                best_scores=len(profile.best_scores),
                challenges=sum(name.startswith('challenge-') for name in record_counts),
                campaigns=sum(name.startswith('campaign-') for name in record_counts),
                achievements=record_counts.get(AchievementStore(folder).path.name, 0),
                checkins=sum(size for name, size in record_counts.items() if name.startswith('practice-checkins-')),
            )
            if not confirm(preview):
                return None
        profile.sync_legacy_scores(folder)
        with _atomic_file(root / _ACTIVE) as stream:
            stream.write(f'{folder.name}\n'.encode('ascii'))
        activated = True
    except (OSError, ValueError, BadZipFile, RuntimeError, EOFError, DeflateError) as exc:
        raise ValueError('Could not import profile') from exc
    finally:
        if not activated:
            shutil.rmtree(folder, ignore_errors=True)
    return store, profile, game
