"""Local build diagnostics must not conceal early Windows failures."""
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]


class LocalBuildTests(unittest.TestCase):
    def test_wrapper_preserves_failure_status_and_pauses_by_default(self):
        source = (ROOT / 'build.cmd').read_text(encoding='ascii')
        self.assertIn('call :build\nset "RC=%ERRORLEVEL%"', source)
        failure = source.split(':finish_failed\n', 1)[-1].split('\n:build\n', 1)[0]
        self.assertIn('if "%NO_PAUSE%"=="0" pause', failure)
        self.assertIn('exit /b %RC%', failure)
        self.assertIn('--no-pause', source)
        self.assertIn('DisableDelayedExpansion', source)

    def test_build_phases_and_strict_gate_remain_ordered(self):
        source = (ROOT / 'build.cmd').read_text(encoding='ascii')
        phases = ('Install game and build dependencies', 'Strict unit and Qt GUI tests',
                  'PyInstaller executable build', 'Frozen EXE smoke test',
                  'Measure executable size')
        indices = [source.index(f'set "STAGE={phase}"') for phase in phases]
        self.assertEqual(indices, sorted(indices))
        self.assertIn('tools/run_tests.py --require-qt', source)
        self.assertIn('if errorlevel 1 goto :failed', source)
        self.assertIn('echo [ERROR] %STAGE% failed, exit %FAIL_RC%', source)

    @unittest.skipUnless(os.name == 'nt', 'Requires Windows cmd.exe')
    def test_early_log_directory_failure_returns_nonzero_without_building(self):
        with TemporaryDirectory(prefix='hrd local build ') as td:
            root = Path(td)
            shutil.copyfile(ROOT / 'build.cmd', root / 'build.cmd')
            (root / 'build').write_text('not a directory', encoding='ascii')
            result = subprocess.run(['cmd.exe', '/d', '/c', 'build.cmd', '--no-pause'],
                                    cwd=root, capture_output=True, timeout=20)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b'Initialize build log', result.stdout)
            self.assertFalse((root / 'dist').exists())

    def test_log_initialization_checks_directory_and_resets_stale_status(self):
        source = (ROOT / 'build.cmd').read_text(encoding='ascii')
        self.assertIn('call :initialize_log\nif errorlevel 1 exit /b 1', source)
        init = source.split('\n:initialize_log\n', 1)[1].split('\n:stage\n', 1)[0]
        self.assertIn('if exist "build\\" goto :log_directory_ready', init)
        self.assertIn('if exist "build" (', init)
        self.assertNotIn('build\\NUL', source)
        self.assertIn('ver >nul\n>"%LOG%" echo', init)
        self.assertTrue(init.rstrip().endswith('exit /b 0'))

    @unittest.skipUnless(os.name == 'nt', 'Requires Windows cmd.exe')
    def test_log_initialization_with_missing_or_existing_directory(self):
        source = (ROOT / 'build.cmd').read_text(encoding='ascii')
        init = source.split('\n:initialize_log\n', 1)[1].split('\n:stage\n', 1)[0]
        # Execute the exact production initialization subroutine under cmd.exe,
        # without starting another full build or recursively running the tests.
        harness = ('@echo off\nsetlocal EnableExtensions DisableDelayedExpansion\n'
                   'call :set_failure\ncall :initialize_log\nexit /b %ERRORLEVEL%\n'
                   ':set_failure\nexit /b 1\n:initialize_log\n' + init)
        with TemporaryDirectory(prefix='hrd log init ') as td:
            root = Path(td)
            (root / 'check.cmd').write_bytes(harness.replace('\n', '\r\n').encode('ascii'))
            for existing in (False, True):
                with self.subTest(existing=existing):
                    self.assertEqual((root / 'build').exists(), existing)
                    result = subprocess.run(['cmd.exe', '/d', '/c', 'check.cmd'], cwd=root,
                                            capture_output=True, timeout=20)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertIn('SanGuoHuaRongDao build',
                                  (root / 'build' / 'build.log').read_text(encoding='utf-8', errors='replace'))
                    self.assertNotIn(b'already exists', result.stdout + result.stderr)
            # A real file collision must still be a hard failure.
            shutil.rmtree(root / 'build')
            (root / 'build').write_text('keep me', encoding='ascii')
            result = subprocess.run(['cmd.exe', '/d', '/c', 'check.cmd'], cwd=root,
                                    capture_output=True, timeout=20)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual((root / 'build').read_text(encoding='ascii'), 'keep me')
