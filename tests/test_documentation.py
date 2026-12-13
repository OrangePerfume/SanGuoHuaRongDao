"""Keep the primary Traditional Chinese documents aligned with the packaged version."""
from pathlib import Path
import unittest
from huarongdao import __version__

ROOT = Path(__file__).resolve().parents[1]

class DocumentationTests(unittest.TestCase):
    def test_root_has_primary_traditional_chinese_documents(self):
        headings = {
            "README.md": "三國華容道",
            "CHANGELOG.md": "更新紀錄",
            "CONTRIBUTING.md": "貢獻指南",
            "THIRD_PARTY_NOTICES.md": "第三方元件與授權聲明",
        }
        for name, heading in headings.items():
            with self.subTest(name=name):
                body = (ROOT / name).read_text(encoding="utf-8")
                self.assertTrue(body.startswith(f"# {heading}"))
                for locale in ("zh-TW", "en"):
                    entry = (ROOT / "docs" / locale / name).read_text(encoding="utf-8")
                    self.assertIn(f"](../../{name})", entry)

    def test_version_and_release_note_consistency(self):
        self.assertIn(f"（V{__version__}）", (ROOT / "README.md").read_text(encoding="utf-8"))
        self.assertIn(f"## V{__version__}\n", (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))
        version_title = (ROOT / "RELEASE_NEXT_VERSION.txt").read_text(encoding="utf-8").strip()
        note_path = Path(".github", "release-notes", f"v{__version__}.md")
        notes = (ROOT / note_path).read_text(encoding="utf-8")
        self.assertTrue(notes.startswith(f"# {version_title}\n"))
        for locale in ("zh-TW", "en"):
            entry = ROOT / "docs" / locale / "release-notes" / note_path.name
            self.assertIn(f"](../../../{note_path.as_posix()})", entry.read_text(encoding="utf-8"))

    def test_no_stale_repository_owner_in_documents(self):
        body = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("OrangePerfume/SanGuoHuaRongDao", body)

    def test_public_license_is_available(self):
        license= (ROOT/"LICENSE").read_text(encoding="utf-8")
        self.assertIn("MIT License",license)
        self.assertIn("OrangePerfume",license)

if __name__ == "__main__":
    unittest.main()
