"""Portable backups and switching between records kept on this computer."""
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from functools import partial
from hashlib import sha256
from itertools import chain
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile
from typing import BinaryIO
from uuid import uuid4
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo
from zlib import error as DeflateError

from .achievements import AchievementStore, achievement_progress, partition_unlocks
from .campaign import CampaignRecords
from .challenge import DailyChallengeSpec, DIFFICULTIES, challenge_specs
from .challenge_records import ChallengeRecords, MAX_BYTES as CHALLENGE_BYTES
from .model import GameModel
from .practice_checkins import PracticeCheckins
from .progress import MAX_BYTES as PROGRESS_BYTES, Profile, ProgressStore
from .puzzles import PUZZLES
from .records import RecordStore
from .storage_io import open_regular_file, regular_or_missing

ARCHIVE_SUFFIX = '.hrdsave'
_MANIFEST_NAME = 'manifest.json'
_MANIFEST = b'{"format":"SanGuoHuaRongDao","schema":1}\n'
_MAX_ARCHIVE_BYTES = 32 * 1024 * 1024
_MAX_RECORD_BYTES = 4096
_MAX_ENTRIES = 10_000
_ACTIVE = 'active-profile'
_PROGRESS = 'progress.json'
_PROFILE_NAME = re.compile(r'profile-[a-f0-9]{32}')
_LABEL_FILE = 'profile-name.txt'
_ARCHIVED_FILE = 'profile-archived'
MAX_LABEL_LENGTH = 24


def _record_limit(name: str) -> int:
    if name == _PROGRESS:
        return PROGRESS_BYTES
    return CHALLENGE_BYTES if name.startswith('challenge-') else _MAX_RECORD_BYTES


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
    unverified_achievements: int = 0


def _check_imported_directory(root: Path, directory: Path) -> None:
    if directory.parent != root or not _PROFILE_NAME.fullmatch(directory.name):
        raise ValueError('Invalid profile directory')
    if not directory.is_dir() or directory.resolve() != root.resolve() / directory.name:
        raise ValueError('Missing or redirected profile directory')


def active_record_directory(root: Path) -> Path:
    """The original records are active whenever there is no import marker."""
    marker = root / _ACTIVE
    try:
        mode = marker.lstat().st_mode
    except FileNotFoundError:
        return root
    if not stat.S_ISREG(mode):
        raise ValueError('Invalid active profile marker')
    with open_regular_file(marker) as stream:
        stored = stream.read(128)
    if not stored.endswith(b'\n'):
        raise ValueError('Invalid active profile')
    name = stored[:-1].decode('ascii')
    if not _PROFILE_NAME.fullmatch(name):
        raise ValueError('Invalid active profile')
    directory = root / name
    _check_imported_directory(root, directory)
    return directory


def _local_progress(root: Path, directory: Path) -> Path:
    if directory != root:
        _check_imported_directory(root, directory)
    path = directory / _PROGRESS
    if path.is_symlink() or not path.is_file():
        raise ValueError('Missing or redirected save')
    return path


def _iter_profiles(root: Path, current: Path | None) -> Iterator[tuple[Path, datetime]]:
    candidates = (entry for entry in root.iterdir() if _PROFILE_NAME.fullmatch(entry.name))
    for directory in chain((root,), candidates):
        if directory == current:
            continue
        try:
            modified = _local_progress(root, directory).stat().st_mtime
            yield directory, datetime.fromtimestamp(modified)
        except (OSError, ValueError, OverflowError):
            continue


def has_local_profiles(root: Path, current: Path | None) -> bool:
    """Check for another available local record without loading its board."""
    return next(_iter_profiles(root, current), None) is not None


def local_profiles(root: Path, current: Path | None) -> list[tuple[Path, datetime]]:
    """List previous saves without parsing all their move histories."""
    choices = list(_iter_profiles(root, current))
    choices.sort(key=lambda item: (item[1], item[0].name), reverse=True)
    return choices


def profile_archived(directory: Path) -> bool:
    """A local-only marker hides a record without moving or changing its data."""
    path = directory / _ARCHIVED_FILE
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(mode):
        raise ValueError('Invalid archive marker')
    return True


@dataclass(frozen=True)
class LocalProfilePreview:
    store: ProgressStore
    profile: Profile
    game: GameModel
    name: str
    modified_ns: int
    legacy_scores: dict[str, dict[str, int]]
    archived: bool

    @property
    def modified(self) -> datetime:
        return datetime.fromtimestamp(self.modified_ns // 1_000_000_000)

    def verify(self, root: Path) -> None:
        """Check the displayed metadata as well as the board, without replaying the game twice."""
        directory = self.store.path.parent
        path = _local_progress(root, directory)
        if (path != self.store.path or path.stat().st_mtime_ns != self.modified_ns
                or profile_label(directory) != self.name
                or profile_archived(directory) != self.archived
                or Profile.read_legacy_scores(directory) != self.legacy_scores
                or not self.store.matches_loaded_file()):
            raise ValueError('The selected record changed after preview')

    def activate(self, root: Path) -> None:
        self.verify(root)
        if self.archived:
            raise ValueError('Restore the archived record before switching')
        _set_active_directory(root, self.store.path.parent)


def preview_local_profile(root: Path, directory: Path) -> LocalProfilePreview:
    store = ProgressStore(_local_progress(root, directory))
    modified_ns = store.path.stat().st_mtime_ns
    game = GameModel()
    profile = store.load(game, require_file=True)
    scores = profile.import_legacy_scores(directory)
    if store.path.stat().st_mtime_ns != modified_ns:
        raise ValueError('The selected save changed while loading')
    return LocalProfilePreview(store, profile, game, profile_label(directory), modified_ns, scores,
                               profile_archived(directory))


def load_local_profile(root: Path, directory: Path) -> tuple[ProgressStore, Profile, GameModel]:
    preview = preview_local_profile(root, directory)
    return preview.store, preview.profile, preview.game


@contextmanager
def _atomic_file(path: Path):
    temp = None
    try:
        with tempfile.NamedTemporaryFile(mode='w+b', dir=path.parent, delete=False) as stream:
            temp = Path(stream.name)
            yield stream
            stream.flush()
            os.fsync(stream.fileno())
        regular_or_missing(path)
        os.replace(temp, path)
        temp = None
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def _set_active_directory(root: Path, directory: Path) -> None:
    if directory == root:
        # V1.2.0 and earlier use the absence of a marker for the original save.
        marker = root / _ACTIVE
        regular_or_missing(marker)
        marker.unlink(missing_ok=True)
    else:
        with _atomic_file(root / _ACTIVE) as stream:
            stream.write(f'{directory.name}\n'.encode('ascii'))


def normalize_profile_label(text: str) -> str:
    label = text.strip()
    if len(label) > MAX_LABEL_LENGTH or not label.isprintable():
        raise ValueError('Invalid record name')
    return label


def profile_label(directory: Path) -> str:
    """A local display name is optional and independent of the portable save."""
    path = directory / _LABEL_FILE
    try:
        if path.is_symlink() or not path.is_file():
            return ''
        with open_regular_file(path) as stream:
            raw = stream.read(MAX_LABEL_LENGTH * 4 + 1)
        if len(raw) > MAX_LABEL_LENGTH * 4:
            return ''
        return normalize_profile_label(raw.decode('utf-8'))
    except (OSError, ValueError):
        return ''


def local_profile_metadata(root: Path, directory: Path) -> tuple[str, bool]:
    """Read list metadata only after checking the cached directory is still local."""
    _local_progress(root, directory)
    return profile_label(directory), profile_archived(directory)


def _write_profile_label(directory: Path, label: str, *, verify: Callable[[], None] | None = None) -> None:
    if verify is not None:
        verify()
    path = directory / _LABEL_FILE
    if not label:
        regular_or_missing(path)
        path.unlink(missing_ok=True)
        return
    with _atomic_file(path) as stream:
        stream.write(label.encode('utf-8'))
        if verify is not None:
            verify()


def rename_profile(root: Path, directory: Path, text: str) -> None:
    """Only the window holding the root lock can rename its active record."""
    label = normalize_profile_label(text)
    if directory != active_record_directory(root):
        raise ValueError('The active record has changed')
    _write_profile_label(directory, label)


def rename_local_profile(root: Path, preview: LocalProfilePreview, text: str) -> None:
    """Rename the exact previewed record under the root lock; never activate it."""
    label = normalize_profile_label(text)
    _write_profile_label(preview.store.path.parent, label, verify=partial(preview.verify, root))


def set_local_profile_archived(root: Path, preview: LocalProfilePreview, archived: bool) -> None:
    """Change only the local visibility marker, under the root write lock."""
    directory = preview.store.path.parent

    def verify() -> None:
        preview.verify(root)
        if archived and directory == active_record_directory(root):
            raise ValueError('The current record cannot be archived')

    verify()
    if archived == preview.archived:
        return
    path = directory / _ARCHIVED_FILE
    if archived:
        with _atomic_file(path) as stream:
            stream.write(b'1\n')
            verify()
    else:
        # Do not touch the board or any score files when restoring visibility.
        path.unlink()


def activate_local_profile(root: Path, store: ProgressStore) -> None:
    """Called under the root write lock after the player has confirmed the preview."""
    directory = store.path.parent
    if store.path != _local_progress(root, directory) or not store.matches_loaded_file():
        raise ValueError('The selected save has changed')
    if profile_archived(directory):
        raise ValueError('Restore the archived record before switching')
    _set_active_directory(root, directory)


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


def _stage_snapshot(directory: Path, folder: Path, game: GameModel, profile: Profile,
                    *, durable: bool) -> tuple[ProgressStore, list[Path]]:
    """Use the live board and validate exactly the side records being copied."""
    snapshot = ProgressStore(folder / _PROGRESS)
    snapshot.save(game, profile)
    readers = _record_readers(folder)
    total_bytes = len(_MANIFEST) + snapshot.path.stat().st_size
    records = [snapshot.path]
    for path in sorted(directory.iterdir()):
        reader = _record_reader(folder, readers, path.name)
        if reader is None:
            continue
        if not path.is_file() or path.is_symlink():
            raise ValueError('Invalid local record path')
        with open_regular_file(path) as record:
            data = record.read(_record_limit(path.name) + 1)
        total_bytes += len(data)
        staged = folder / path.name
        records.append(staged)
        if len(data) > _record_limit(path.name) or total_bytes > _MAX_ARCHIVE_BYTES or len(records) + 1 > _MAX_ENTRIES:
            raise ValueError('Backup exceeds storage limits')
        _write_staged_record(staged, data, durable=durable)
        with open_regular_file(staged) as record:
            if record.read(len(data) + 1) != data:
                raise OSError('Incomplete local record copy')
        reader()
    return snapshot, records


def _checked_records(package: ZipFile) -> list[ZipInfo]:
    """Apply the same format and size checks to imports and newly written archives."""
    entries = package.infolist()
    names = {entry.filename for entry in entries}
    if (len(entries) > _MAX_ENTRIES or len(names) != len(entries)
            or sum(entry.file_size for entry in entries) > _MAX_ARCHIVE_BYTES
            or not {_MANIFEST_NAME, _PROGRESS} <= names):
        raise ValueError('Invalid backup member list')
    for entry in entries:
        limit = _record_limit(entry.filename)
        if (entry.file_size > limit or entry.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
                or entry.flag_bits & 1):
            raise ValueError('Unsupported backup member')
    if package.read(_MANIFEST_NAME) != _MANIFEST:
        raise ValueError('Unsupported backup format')
    return [entry for entry in entries if entry.filename != _MANIFEST_NAME]


def _verify_export(stream: BinaryIO, records: list[Path]) -> None:
    """Compare the finished archive with the validated files before replacing the destination."""
    stream.flush()
    stream.seek(0)
    try:
        with ZipFile(stream) as package:
            entries = _checked_records(package)
            if {entry.filename for entry in entries} != {path.name for path in records}:
                raise ValueError('Backup entries differ from the original')
            for path in records:
                data = package.read(path.name)
                with open_regular_file(path) as staged:
                    if staged.read(len(data) + 1) != data:
                        raise ValueError('Backup content differs from the original')
    except (BadZipFile, RuntimeError, EOFError, DeflateError) as exc:
        raise ValueError('Could not verify backup') from exc


def _side_record_fingerprints(records: list[Path]) -> dict[str, bytes]:
    """Remember validated side records even if legacy score mirrors are later synced."""
    fingerprints = {}
    for path in records:
        if path.name == _PROGRESS:
            continue
        with open_regular_file(path) as stream:
            data = stream.read(_record_limit(path.name) + 1)
        if len(data) > _record_limit(path.name):
            raise ValueError('Staged record exceeds storage limits')
        fingerprints[path.name] = sha256(data).digest()
    return fingerprints


def _verify_local_side_records(directory: Path, fingerprints: dict[str, bytes]) -> None:
    """Reject changes to known side records while a saved record is being exported."""
    remaining = dict(fingerprints)
    readers = _record_readers(directory)
    for path in directory.iterdir():
        if _record_reader(directory, readers, path.name) is None:
            continue
        expected = remaining.pop(path.name, None)
        if expected is None or path.is_symlink() or not path.is_file():
            raise ValueError('Local record list changed during export')
        with open_regular_file(path) as source:
            if sha256(source.read(_record_limit(path.name) + 1)).digest() != expected:
                raise ValueError('Local record content changed during export')
    if remaining:
        raise ValueError('Local records disappeared during export')


def _export_snapshot(destination: Path, directory: Path, game: GameModel, profile: Profile,
                     *, verify_source: Callable[[], None] | None = None) -> None:
    if destination.suffix.lower() != ARCHIVE_SUFFIX:
        raise ValueError('Invalid backup file extension')
    if verify_source is not None:
        verify_source()
    with tempfile.TemporaryDirectory() as work:
        folder = Path(work)
        snapshot, records = _stage_snapshot(directory, folder, game, profile, durable=False)
        snapshot.verify_saved_snapshot()
        with _atomic_file(destination) as stream:
            with ZipFile(stream, 'w', ZIP_DEFLATED) as package:
                package.writestr(_MANIFEST_NAME, _MANIFEST)
                for path in sorted(records):
                    package.write(path, path.name)
            _verify_export(stream, records)
            if verify_source is not None:
                _verify_local_side_records(directory, _side_record_fingerprints(records))
                verify_source()


def export_profile(destination: Path, directory: Path, game: GameModel, profile: Profile) -> None:
    _export_snapshot(destination, directory, game, profile)


def export_local_profile(destination: Path, root: Path, preview: LocalProfilePreview) -> None:
    """Back up a selected, saved board without activating it or saving the live game."""
    _export_snapshot(destination, preview.store.path.parent, preview.game, preview.profile,
                     verify_source=partial(preview.verify, root))


def _write_staged_record(path: Path, data: bytes, *, durable: bool = True) -> None:
    with path.open('xb') as stream:
        stream.write(data)
        if durable:
            stream.flush()
            os.fsync(stream.fileno())


def _write_verified_record(path: Path, data: bytes, *, durable: bool = True) -> None:
    _write_staged_record(path, data, durable=durable)
    with open_regular_file(path) as stream:
        if stream.read(len(data) + 1) != data:
            raise OSError('Staged record differs from the imported data')


def _stage_archive(source: Path, folder: Path) -> dict[str, int]:
    readers = _record_readers(folder)
    record_counts = {}
    with open_regular_file(source, follow_symlinks=True) as stream:
        if os.fstat(stream.fileno()).st_size > _MAX_ARCHIVE_BYTES + 2 * 1024 * 1024:
            raise ValueError('Backup file too large')
        with ZipFile(stream) as package:
            for entry in _checked_records(package):
                name = entry.filename
                reader = None if name == _PROGRESS else _record_reader(folder, readers, name)
                if name != _PROGRESS and reader is None:
                    raise ValueError('Unknown backup member')
                _write_verified_record(folder / name, package.read(entry))
                if reader is not None:
                    record_counts[name] = len(reader() or ())
    return record_counts


def import_profile(source: Path, root: Path, *, confirm: Callable[[ImportPreview], bool] | None = None,
                   activate: bool = True,
                   ) -> tuple[ProgressStore, Profile, GameModel] | None:
    """Validate first and publish the profile after confirmation under the write lock."""
    def prepare(folder: Path) -> dict[str, int]:
        if source.suffix.lower() == '.json':
            with open_regular_file(source, follow_symlinks=True) as stream:
                raw = stream.read(PROGRESS_BYTES + 1)
            if len(raw) > PROGRESS_BYTES:
                raise ValueError('Legacy save too large')
            _write_verified_record(folder / _PROGRESS, raw)
            return {}
        return _stage_archive(source, folder)

    return _create_profile(root, prepare, confirm=confirm, activate=activate)


def save_profile_copy(root: Path, directory: Path, game: GameModel, profile: Profile,
                      name: str) -> tuple[ProgressStore, Profile, GameModel]:
    """Save and select an independent record without committing to the source."""
    label = normalize_profile_label(name)
    if directory != active_record_directory(root):
        raise ValueError('The active record has changed')

    def prepare(folder: Path) -> dict[str, int]:
        snapshot, _ = _stage_snapshot(directory, folder, game, profile, durable=True)
        snapshot.verify_saved_snapshot()
        if label:
            _write_verified_record(folder / _LABEL_FILE, label.encode('utf-8'))
        return {}

    result = _create_profile(root, prepare, expected_active=directory)
    assert result is not None  # Only an import preview can be cancelled.
    return result


def copy_local_profile(root: Path, preview: LocalProfilePreview, name: str) -> Path:
    """Create an independent copy of a previously saved board without activating it."""
    label = normalize_profile_label(name)
    directory = preview.store.path.parent
    preview.verify(root)
    fingerprints: dict[str, bytes] = {}

    def prepare(folder: Path) -> dict[str, int]:
        snapshot, records = _stage_snapshot(directory, folder, preview.game, preview.profile, durable=True)
        snapshot.verify_saved_snapshot()
        fingerprints.update(_side_record_fingerprints(records))
        _verify_local_side_records(directory, fingerprints)
        preview.verify(root)
        if label:
            _write_verified_record(folder / _LABEL_FILE, label.encode('utf-8'))
        return {}

    def verify_source() -> None:
        _verify_local_side_records(directory, fingerprints)
        preview.verify(root)

    result = _create_profile(root, prepare, activate=False, before_publish=verify_source)
    assert result is not None
    return result[0].path.parent


def _staged_fingerprints(folder: Path) -> dict[str, bytes]:
    """Check the complete, bounded staging directory, including the board and local name."""
    readers = _record_readers(folder)
    fingerprints = {}
    total_bytes = len(_MANIFEST)
    archive_count = 1  # Manifest is included in the portable archive, the local name is not.
    for path in folder.iterdir():
        name = path.name
        if name not in (_PROGRESS, _LABEL_FILE) and _record_reader(folder, readers, name) is None:
            raise ValueError('Unexpected staged file')
        if not stat.S_ISREG(path.lstat().st_mode):
            raise ValueError('Invalid staged file')
        limit = _record_limit(name)
        if name == _LABEL_FILE:
            limit = MAX_LABEL_LENGTH * 4
        with open_regular_file(path) as stream:
            data = stream.read(limit + 1)
        if name != _LABEL_FILE:
            total_bytes += len(data)
            archive_count += 1
        if len(data) > limit or total_bytes > _MAX_ARCHIVE_BYTES or archive_count > _MAX_ENTRIES:
            raise ValueError('Staged profile exceeds storage limits')
        fingerprints[name] = sha256(data).digest()
    if _PROGRESS not in fingerprints:
        raise ValueError('Missing staged board')
    return fingerprints


def _verify_profile_publication(folder: Path, before: dict[str, bytes], profile: Profile) -> None:
    """Allow only the intended legacy score mirror updates after validation."""
    after = _staged_fingerprints(folder)
    mirrors = {RecordStore.for_puzzle(folder, puzzle).path.name for puzzle in PUZZLES}
    if ({name: digest for name, digest in before.items() if name not in mirrors}
            != {name: digest for name, digest in after.items() if name not in mirrors}):
        raise ValueError('Staged records changed before publication')
    expected_mirrors = {RecordStore.for_puzzle(folder, puzzle).path.name for puzzle in profile.best_scores}
    if (set(after) & mirrors != expected_mirrors
            or Profile.read_legacy_scores(folder) != profile.best_scores):
        raise ValueError('Staged best scores differ from the preview')


def _create_profile(root: Path, prepare: Callable[[Path], dict[str, int]], *,
                    confirm: Callable[[ImportPreview], bool] | None = None,
                    expected_active: Path | None = None, activate: bool = True,
                    before_publish: Callable[[], None] | None = None) -> tuple[ProgressStore, Profile, GameModel] | None:
    # Never expose an incomplete record in the switcher.
    profile_id = uuid4().hex
    folder = root / f'.import-{profile_id}'
    folder.mkdir()
    published = False
    try:
        record_counts = prepare(folder)
        fingerprints = _staged_fingerprints(folder)
        store = ProgressStore(folder / _PROGRESS)
        game = GameModel()
        profile = store.load(game, require_file=True)
        profile.import_legacy_scores(folder)
        if confirm is not None:
            achievement_store = AchievementStore(folder)
            if achievement_store.path.name in record_counts:
                verified, historical = partition_unlocks(
                    achievement_store.load(), achievement_progress(profile, folder))
            else:
                verified = historical = frozenset()
            preview = ImportPreview(
                puzzle=game.puzzle_id, steps=game.steps, seconds=int(game.elapsed),
                best_scores=len(profile.best_scores),
                challenges=sum(name.startswith('challenge-') for name in record_counts),
                campaigns=sum(name.startswith('campaign-') for name in record_counts),
                achievements=len(verified),
                unverified_achievements=len(historical),
                checkins=sum(size for name, size in record_counts.items() if name.startswith('practice-checkins-')),
            )
            if not confirm(preview):
                return None
            if _staged_fingerprints(folder) != fingerprints:
                raise ValueError('Staged records changed while awaiting confirmation')
        profile.sync_legacy_scores(folder)
        if expected_active is not None and active_record_directory(root) != expected_active:
            raise ValueError('The active record has changed')
        if before_publish is not None:
            before_publish()
        _verify_profile_publication(folder, fingerprints, profile)
        target = root / f'profile-{profile_id}'
        if target.exists() or target.is_symlink():
            raise ValueError('Profile identifier already exists')
        folder = folder.rename(target)
        store.path = folder / _PROGRESS
        if activate:
            _set_active_directory(root, folder)
        published = True
    except (OSError, ValueError, BadZipFile, RuntimeError, EOFError, DeflateError) as exc:
        raise ValueError('Could not create profile') from exc
    finally:
        if not published:
            shutil.rmtree(folder, ignore_errors=True)
    return store, profile, game
