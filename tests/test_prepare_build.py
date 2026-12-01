from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from huarongdao import __version__
from tools.prepare_build import archive_previous


class PrepareBuildTests(unittest.TestCase):
    def test_archive_only_current_outputs_and_keep_older_versions(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            dist = root / 'dist'
            dist.mkdir()
            names = ('SanGuoHuaRongDao.exe', f'SanGuoHuaRongDao-v{__version__}-win-x64.zip')
            for name in names + ('unrelated.txt', 'SanGuoHuaRongDao-v0.1.0-win-x64.zip'):
                (dist / name).write_text(name)
            backup = archive_previous(dist, root / 'build', __version__)
            for name in names:
                self.assertFalse((dist / name).exists())
                self.assertEqual((backup / name).read_text(), name)
            self.assertTrue((dist / 'unrelated.txt').exists())
            self.assertTrue((dist / 'SanGuoHuaRongDao-v0.1.0-win-x64.zip').exists())
            self.assertIsNone(archive_previous(dist, root / 'build', __version__))

    def test_unexpected_directory_is_not_moved(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            dist = root / 'dist'
            dist.mkdir()
            exe = dist / 'SanGuoHuaRongDao.exe'
            exe.mkdir()
            with self.assertRaises(ValueError):
                archive_previous(dist, root / 'build', __version__)
            self.assertTrue(exe.is_dir())

    def test_build_prepares_output_before_tests_and_build(self):
        source = (Path(__file__).resolve().parents[1] / 'build.cmd').read_text()
        self.assertLess(source.index('tools/prepare_build.py'), source.index('tools/run_tests.py'))
        self.assertLess(source.index('tools/prepare_build.py'), source.index('-m PyInstaller'))
        self.assertIn('--exe-only', source)
