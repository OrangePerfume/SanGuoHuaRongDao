"""Keep packaged smoke-test failures visible without native exception popups."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import subprocess
import sys
import unittest

from tools.check_frozen import check

ROOT = Path(__file__).resolve().parents[1]


class FrozenDiagnosticsTests(unittest.TestCase):
    def test_frozen_runner_requires_fresh_success_marker(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            exe = root / 'game.exe'
            exe.touch()
            log = root / 'smoke.log'
            log.write_text('EXE_SMOKE: exit=0\n')
            with patch('tools.check_frozen.subprocess.run'):
                with self.assertRaisesRegex(RuntimeError, 'success marker'):
                    check(exe, log)
            def good(args, **kwargs):
                self.assertEqual(args[1:], ['--smoke-test'])
                self.assertEqual(kwargs['env']['QT_QPA_PLATFORM'], 'offscreen')
                self.assertTrue(kwargs['check'])
                self.assertEqual(kwargs['timeout'], 120)
                Path(kwargs['env']['HRD_SMOKE_LOG']).write_text('EXE_SMOKE: exit=0\n')
            with patch('tools.check_frozen.subprocess.run', side_effect=good):
                check(exe, log)

    def test_nonzero_exit_is_not_accepted_even_with_success_marker(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            exe = root / 'game.exe'
            exe.touch()
            log = root / 'smoke.log'
            def fail(*args, **kwargs):
                log.write_text('EXE_SMOKE: exit=0\n')
                raise subprocess.CalledProcessError(1, args[0])
            with patch('tools.check_frozen.subprocess.run', side_effect=fail):
                with self.assertRaises(subprocess.CalledProcessError):
                    check(exe, log)

    def test_smoke_entry_writes_traceback_and_returns_failure(self):
        from main import smoke_entry
        with TemporaryDirectory() as td:
            log = Path(td) / 'smoke.log'
            with patch.dict('os.environ', {'HRD_SMOKE_LOG': str(log)}):
                with patch('main.smoke_test', side_effect=RuntimeError('Horizontal overflow')):
                    self.assertEqual(smoke_entry(), 1)
                    self.assertIn('RuntimeError: Horizontal overflow', log.read_text(encoding='utf-8'))
                with patch('main.smoke_test', return_value=0):
                    self.assertEqual(smoke_entry(), 0)
                    self.assertEqual(log.read_text(encoding='utf-8').strip(), 'EXE_SMOKE: exit=0')

    def test_local_build_uses_offscreen_and_retains_logs(self):
        build = (ROOT / 'build.cmd').read_text(encoding='utf-8')
        self.assertIn('set "QT_QPA_PLATFORM=offscreen"', build)
        self.assertIn('build\\build.log', build)
        self.assertIn('tools/run_tests.py --require-qt', build)
        self.assertNotIn('tools/package_windows.py', build)
        self.assertLess(build.index('tools/check_frozen.py'), build.index('[SUCCESS]'))
        self.assertIn('--exe-only', build)

    def test_qt_callback_error_cannot_report_success(self):
        from main import smoke_entry
        def callback_failure():
            try:
                raise RuntimeError('Qt slot failed')
            except RuntimeError:
                sys.excepthook(*sys.exc_info())
            return 0
        with TemporaryDirectory() as td:
            log = Path(td) / 'smoke.log'
            old_hook = sys.excepthook
            with patch.dict('os.environ', {'HRD_SMOKE_LOG': str(log)}), patch('main.smoke_test', side_effect=callback_failure):
                self.assertEqual(smoke_entry(), 1)
            self.assertIs(sys.excepthook, old_hook)
            self.assertIn('RuntimeError: Qt slot failed', log.read_text(encoding='utf-8'))
            self.assertNotIn('EXE_SMOKE: exit=0', log.read_text(encoding='utf-8'))
