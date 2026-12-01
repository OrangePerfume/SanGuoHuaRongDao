"""Archive the previous output before a new local build can create artifacts."""
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from huarongdao import __version__


def archive_previous(dist: Path, backup_root: Path, version: str) -> Path | None:
    # Only the current version's release and its executable are managed here.
    # Keep other versions and unrelated files in dist untouched.
    paths = [dist / 'SanGuoHuaRongDao.exe',
             dist / f'SanGuoHuaRongDao-v{version}-win-x64.zip']
    existing = [p for p in paths if p.exists() or p.is_symlink()]
    if not existing:
        return None
    if any(not p.is_file() or p.is_symlink() for p in existing):
        raise ValueError('Unexpected previous build output type')
    backup_root.mkdir(parents=True, exist_ok=True)
    backup = Path(tempfile.mkdtemp(prefix='previous-', dir=backup_root))
    # Same-volume move in the project directory; an unsuccessful move aborts
    # the build. Any already moved files remain available in the backup.
    print(f'Previous build output: {backup}', flush=True)
    for source in existing:
        source.replace(backup / source.name)
    return backup


if __name__ == '__main__':
    archive_previous(ROOT / 'dist', ROOT / 'build', __version__)
