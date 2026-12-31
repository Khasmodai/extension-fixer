"""Integration tests for FileDiscoveryThread and multi-threaded ScannerManager."""

from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import magic  # noqa: E402
from PySide6 import QtCore, QtWidgets  # noqa: E402

from core.models import FileStatus, FileTableModel  # noqa: E402
from core.scanner import (  # noqa: E402
    FileDiscoveryThread,
    ScannerManager,
    analyze_single_file,
)

PNG_HEADER = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
JPEG_HEADER = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"


class TestScanner(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def test_discovery_excludes_symlink_dirs_and_fifos(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subdir = root / "subdir"
            subdir.mkdir()
            (root / "valid.png").write_bytes(PNG_HEADER)
            (subdir / "nested.jpg").write_bytes(JPEG_HEADER)
            (root / ".hidden_file").write_text("secret", encoding="utf-8")

            # Symlink to directory (must NOT be emitted as a file item)
            (root / "dir_link").symlink_to(subdir)

            # Raw FIFO and symlink to FIFO (must NOT be emitted or hang)
            fifo_path = root / "named_pipe"
            os.mkfifo(fifo_path)
            (root / "fifo_link").symlink_to(fifo_path)

            # Broken symlink & symlink loop (should be emitted safely so comparison flags them)
            (root / "broken_link.png").symlink_to(root / "does_not_exist.png")
            loop_a = root / "loop_a"
            loop_b = root / "loop_b"
            loop_a.symlink_to(loop_b)
            loop_b.symlink_to(loop_a)

            discovered = []
            loop = QtCore.QEventLoop()
            thread = FileDiscoveryThread(root, recursive=True, process_hidden=False)
            thread.files_found.connect(discovered.extend)
            thread.discovery_finished.connect(lambda _: loop.quit())
            thread.start()
            loop.exec()
            thread.wait()

            names = {item.filename for item in discovered}
            self.assertIn("valid.png", names)
            self.assertIn("nested.jpg", names)
            self.assertIn("broken_link.png", names)
            self.assertIn("loop_a", names)
            self.assertNotIn("dir_link", names)
            self.assertNotIn("named_pipe", names)
            self.assertNotIn("fifo_link", names)
            self.assertNotIn(".hidden_file", names)

    def test_analyze_single_file_and_parallel_scanner_manager(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            good_png = root / "good.png"
            good_png.write_bytes(PNG_HEADER)

            misnamed_jpg = root / "wrong.png"
            misnamed_jpg.write_bytes(JPEG_HEADER)

            empty_file = root / "empty.txt"
            empty_file.write_bytes(b"")

            py_script = root / "script.py"
            py_script.write_text("#!/usr/bin/env python3\nprint('hello')\n", encoding="utf-8")

            # Plain text with C-style comment that triggers libmagic text/x-c heuristic
            c_like_note = root / "notes.txt"
            c_like_note.write_text("/* Important note */\n#include <stdio.h>\nint main() { return 0; }\n", encoding="utf-8")

            real_c_file = root / "main.c"
            real_c_file.write_text("/* C program */\n#include <stdio.h>\nint main() { return 0; }\n", encoding="utf-8")

            broken_link = root / "broken.jpg"
            broken_link.symlink_to(root / "missing.jpg")

            cookie = magic.Magic(mime=True)
            self.assertEqual(analyze_single_file(good_png, ".png", True, cookie)[1], FileStatus.GOOD)
            ext, status, _, _ = analyze_single_file(misnamed_jpg, ".png", True, cookie)
            self.assertEqual((ext, status), (".jpg", FileStatus.MISMATCH))
            self.assertEqual(analyze_single_file(empty_file, ".txt", True, cookie)[1], FileStatus.EMPTY)
            self.assertEqual(analyze_single_file(py_script, ".py", True, cookie)[1], FileStatus.GOOD)
            self.assertEqual(analyze_single_file(c_like_note, ".txt", True, cookie)[1], FileStatus.TEXT)
            self.assertEqual(analyze_single_file(real_c_file, ".c", True, cookie)[1], FileStatus.GOOD)
            self.assertEqual(analyze_single_file(broken_link, ".jpg", False, cookie)[1], FileStatus.SKIPPED)
            self.assertEqual(analyze_single_file(broken_link, ".jpg", True, cookie)[1], FileStatus.UNKNOWN)

            # Verify full ScannerManager run with multiple worker threads
            model = FileTableModel()
            loop = QtCore.QEventLoop()
            discovery = FileDiscoveryThread(root, recursive=True, process_hidden=False)
            discovery.files_found.connect(model.add_files)
            discovery.discovery_finished.connect(lambda _: loop.quit())
            discovery.start()
            loop.exec()

            scan_loop = QtCore.QEventLoop()
            manager = ScannerManager(model, thread_count=4)
            manager.scan_completed.connect(lambda _: scan_loop.quit())
            manager.start_comparison(process_symlinks=True)
            scan_loop.exec()

            by_name = {f.filename: f for f in model.files}
            self.assertEqual(by_name["good.png"].status, FileStatus.GOOD)
            self.assertEqual(by_name["wrong.png"].status, FileStatus.MISMATCH)
            self.assertEqual(by_name["wrong.png"].true_ext, ".jpg")
            self.assertEqual(by_name["empty.txt"].status, FileStatus.EMPTY)
            self.assertEqual(by_name["script.py"].status, FileStatus.GOOD)


if __name__ == "__main__":
    unittest.main()
