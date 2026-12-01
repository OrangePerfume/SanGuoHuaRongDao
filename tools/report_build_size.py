"""Display measured Windows build sizes; no guesswork or dependency trimming."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys


def size_report(folder: Path, executable: Path, archive: Path | None = None) -> dict[str, int]:
    if not folder.is_dir() or not executable.is_file():
        raise FileNotFoundError(f"Build output missing: {folder} / {executable}")
    results = {
        "exe": executable.stat().st_size,
        "directory": sum(item.stat().st_size for item in folder.rglob('*') if item.is_file()),
    }
    if archive is not None:
        if not archive.is_file():
            raise FileNotFoundError(f"Archive missing: {archive}")
        results["zip"] = archive.stat().st_size
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dir', type=Path)
    parser.add_argument('--exe-only', action='store_true', help='Measure only the local executable')
    parser.add_argument('--exe', required=True, type=Path)
    archive_args = parser.add_mutually_exclusive_group()
    archive_args.add_argument('--zip', type=Path)
    archive_args.add_argument('--zip-dir', type=Path, help='Report the versioned release ZIP in this directory')
    options = parser.parse_args()
    if options.exe_only:
        if options.dir is not None or options.zip is not None or options.zip_dir is not None:
            parser.error('--exe-only cannot be combined with directory or ZIP options')
        print(f'Windows executable size (measured): {options.exe.stat().st_size:,} bytes')
        return
    if options.dir is None:
        parser.error('--dir is required unless --exe-only is used')
    if options.zip_dir is not None:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from huarongdao import __version__
        options.zip = options.zip_dir / f'SanGuoHuaRongDao-v{__version__}-win-x64.zip'
    print('Windows build sizes (measured):')
    for key, value in size_report(options.dir, options.exe, options.zip).items():
        print(f'  {key}: {value:,} bytes ({value / 1024 / 1024:.2f} MiB)')


if __name__ == '__main__':
    main()
