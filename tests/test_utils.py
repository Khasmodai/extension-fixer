"""Unit tests for MIME mapping, extension equivalence, and path helpers."""

from __future__ import annotations

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from core.utils import (  # noqa: E402
    get_extension_for_mime,
    get_file_extension,
    is_synonym,
    normalize_mime,
    replace_file_extension,
)


class TestUtils(unittest.TestCase):
    def test_normalize_and_mime_lookup(self) -> None:
        self.assertEqual(normalize_mime("text/plain; charset=utf-8"), "text/plain")
        self.assertEqual(get_extension_for_mime("text/x-script.python; charset=us-ascii"), ".py")
        self.assertEqual(get_extension_for_mime("image/jpeg"), ".jpg")
        self.assertEqual(
            get_extension_for_mime("application/vnd.oasis.opendocument.text"),
            ".odt",
        )
        self.assertEqual(get_extension_for_mime("application/zstd"), ".zst")
        self.assertEqual(get_extension_for_mime("audio/vnd.wave"), ".wav")
        self.assertEqual(get_extension_for_mime(""), "")

    def test_symmetric_synonyms_are_transitive(self) -> None:
        self.assertTrue(is_synonym(".cpp", ".c"))
        self.assertTrue(is_synonym(".c", ".hpp"))
        self.assertTrue(is_synonym(".jfif", ".jpeg"))
        self.assertTrue(is_synonym(".jpeg", ".jpg"))
        self.assertTrue(is_synonym(".yml", ".yaml"))
        self.assertTrue(is_synonym(".tif", ".tiff"))

    def test_directional_container_compatibility(self) -> None:
        # Specialized ZIP formats must be accepted when libmagic reports generic .zip
        for ext in (".whl", ".jar", ".cbz", ".xpi", ".apk", ".epub", ".docx", ".odt"):
            self.assertTrue(is_synonym(ext, ".zip"), f"{ext} should be valid for .zip")

        # Conversely, a generic .zip file detected specifically as .epub or .docx IS a mismatch
        self.assertFalse(is_synonym(".zip", ".epub"))
        self.assertFalse(is_synonym(".zip", ".docx"))

        # Other container specializations
        self.assertTrue(is_synonym(".cbr", ".rar"))
        self.assertTrue(is_synonym(".ipynb", ".json"))
        self.assertTrue(is_synonym(".svg", ".xml"))
        self.assertTrue(is_synonym(".ui", ".xml"))
        self.assertTrue(is_synonym(".gpkg", ".sqlite"))
        self.assertTrue(is_synonym(".dng", ".tiff"))
        self.assertFalse(is_synonym(".tiff", ".dng"))

    def test_compound_and_dotfile_extensions(self) -> None:
        self.assertEqual(get_file_extension("archive.tar.gz"), ".tar.gz")
        self.assertEqual(get_file_extension("PACKAGE.PKG.TAR.ZST"), ".pkg.tar.zst")
        self.assertEqual(get_file_extension(".hidden.tar.gz"), ".tar.gz")

        # A hidden file literally named '.tar.gz' treats '.tar' as its dotfile stem and '.gz' as suffix
        # rather than stripping the entire filename into an empty stem.
        self.assertEqual(get_file_extension(".tar.gz"), ".gz")
        self.assertEqual(replace_file_extension(".tar.gz", ".sh"), ".tar.sh")

        self.assertEqual(get_file_extension(".bashrc"), "")
        self.assertEqual(replace_file_extension("/tmp/.bashrc", ".sh"), "/tmp/.bashrc.sh")

        self.assertEqual(replace_file_extension("archive.tar.gz", ".png"), "archive.png")
        self.assertEqual(replace_file_extension("photo.", ".jpg"), "photo.jpg")
        self.assertEqual(replace_file_extension("photo..", ".jpg"), "photo.jpg")


if __name__ == "__main__":
    unittest.main()
