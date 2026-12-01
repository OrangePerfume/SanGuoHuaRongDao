"""Run the packaged EXE offscreen; preserve its traceback on failure."""
import os
from pathlib import Path
import subprocess
import sys


def check(exe: Path, log: Path) -> None:
    exe = exe.resolve(strict=True)
    log = log.resolve()
    log.parent.mkdir(parents=True, exist_ok=True)
    # Remove stale diagnostics, so an earlier pass cannot mask this run.
    log.unlink(missing_ok=True)
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen', HRD_SMOKE_LOG=str(log))
    try:
        subprocess.run([str(exe), '--smoke-test'], env=env, check=True, timeout=120)
    except (subprocess.SubprocessError, OSError):
        if log.is_file():
            print(log.read_text(encoding='utf-8', errors='replace'), file=sys.stderr)
        print(f'Frozen executable smoke test failed. Diagnostics: {log}', file=sys.stderr)
        raise
    if not log.is_file() or log.read_text(encoding='utf-8').strip() != 'EXE_SMOKE: exit=0':
        raise RuntimeError(f'Missing or invalid smoke-test success marker: {log}')
    print(f'Frozen executable smoke test passed. Diagnostics: {log}')


if __name__ == '__main__':
    check(Path(sys.argv[1]), Path('build/frozen-smoke.log'))
