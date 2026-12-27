from pathlib import Path
import unittest
from zlib import crc32

from PySide6.QtGui import QImageReader

ASSETS = Path(__file__).resolve().parents[1] / 'huarongdao' / 'assets'


class AssetsTests(unittest.TestCase):
    def _check_png_chunks(self, path):
        # Qt may tolerate a missing end marker or a corrupt ancillary chunk.
        # Retain the PNG checksum checks in addition to decoding the pixels.
        with path.open('rb') as stream:
            self.assertEqual(stream.read(8), b'\x89PNG\r\n\x1a\n')
            while True:
                size = stream.read(4)
                self.assertEqual(len(size), 4, 'Missing PNG end marker')
                length = int.from_bytes(size, 'big')
                self.assertLessEqual(length, path.stat().st_size - stream.tell() - 8)
                chunk = stream.read(4 + length)
                self.assertEqual(stream.read(4), crc32(chunk).to_bytes(4, 'big'), chunk[:4])
                if chunk[:4] == b'IEND':
                    self.assertEqual(length, 0)
                    return

    def test_all_portraits_present_and_readable(self):
        for name in ('caocao', 'guanyu', 'zhangfei', 'zhaoyun', 'machao', 'huangzhong', 'soldier'):
            with self.subTest(name=name):
                path = ASSETS / 'portraits' / f'{name}.png'
                self.assertTrue(path.is_file())
                self._check_png_chunks(path)
                reader = QImageReader(str(path))
                reader.setDecideFormatFromContent(True)
                self.assertEqual(bytes(reader.format()), b'png')
                image = reader.read()
                self.assertFalse(image.isNull(), reader.errorString())
                self.assertGreaterEqual(image.width(), 250)
                self.assertGreaterEqual(image.height(), 250)

    def test_visual_textures_and_icon_present(self):
        for name in ('wood_board.jpg','wood_dark.jpg','red_cliffs.jpg','parchment.jpg','icon.png','icon.ico'):
            with self.subTest(name=name):
                self.assertTrue((ASSETS/name).is_file())

if __name__=='__main__':
    unittest.main()
