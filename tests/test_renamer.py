"""Integration tests for RenamerThread covering swaps, cycles, conflicts, and cancellation."""

from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PySide6 import QtCore, QtWidgets  # noqa: E402

from core.renamer import (  # noqa: E402
    ConflictRequest,
    ConflictResponse,
    RenameTask,
    RenamerThread,
)


class TestRenamer(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def _run_renamer(
        self,
        tasks: list[RenameTask],
        conflict_handler=None,
    ) -> tuple[list[tuple], list[tuple], list[tuple], bool, list[str]]:
        renamed = []
        skipped = []
        failed = []
        done_info = []

        loop = QtCore.QEventLoop()
        thread = RenamerThread(tasks)
        thread.file_renamed.connect(
            lambda r, p, n, e, o: renamed.append((r, p, n, e, o))
        )
        thread.file_skipped.connect(lambda r, reason: skipped.append((r, reason)))
        thread.file_failed.connect(lambda r, err: failed.append((r, err)))
        if conflict_handler is not None:
            thread.conflict_detected.connect(conflict_handler)
        else:
            thread.conflict_detected.connect(
                lambda req: req.resolve(ConflictResponse.SKIP)
            )
        thread.rename_finished.connect(
            lambda cancelled, errs: (done_info.append((cancelled, errs)), loop.quit())
        )
        thread.start()
        loop.exec()
        cancelled, errs = done_info[0]
        return renamed, skipped, failed, cancelled, errs

    def test_swapped_extensions_two_way_cycle_preserves_both_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # photo.png has JPEG payload; photo.jpg has PNG payload
            p_png = root / "photo.png"
            p_jpg = root / "photo.jpg"
            p_png.write_bytes(b"JPEG_PAYLOAD")
            p_jpg.write_bytes(b"PNG_PAYLOAD")

            conflicts_triggered = []
            tasks = [
                RenameTask(row=0, filepath=p_png, true_ext=".jpg"),
                RenameTask(row=1, filepath=p_jpg, true_ext=".png"),
            ]
            renamed, skipped, failed, cancelled, _ = self._run_renamer(
                tasks,
                conflict_handler=lambda req: (
                    conflicts_triggered.append(req),
                    req.resolve(ConflictResponse.OVERWRITE),
                ),
            )

            self.assertFalse(cancelled)
            self.assertEqual(len(conflicts_triggered), 0)
            self.assertEqual(len(renamed), 2)
            self.assertEqual(len(skipped), 0)
            self.assertEqual(len(failed), 0)

            self.assertEqual((root / "photo.jpg").read_bytes(), b"JPEG_PAYLOAD")
            self.assertEqual((root / "photo.png").read_bytes(), b"PNG_PAYLOAD")

    def test_three_way_cycle_preserves_all_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            f1 = root / "item.jpg"
            f2 = root / "item.png"
            f3 = root / "item.gif"
            f1.write_bytes(b"ACTUALLY_PNG")
            f2.write_bytes(b"ACTUALLY_GIF")
            f3.write_bytes(b"ACTUALLY_JPG")

            tasks = [
                RenameTask(row=0, filepath=f1, true_ext=".png"),
                RenameTask(row=1, filepath=f2, true_ext=".gif"),
                RenameTask(row=2, filepath=f3, true_ext=".jpg"),
            ]
            renamed, _, failed, cancelled, _ = self._run_renamer(tasks)
            self.assertFalse(cancelled)
            self.assertEqual(len(renamed), 3)
            self.assertEqual(len(failed), 0)
            self.assertEqual((root / "item.png").read_bytes(), b"ACTUALLY_PNG")
            self.assertEqual((root / "item.gif").read_bytes(), b"ACTUALLY_GIF")
            self.assertEqual((root / "item.jpg").read_bytes(), b"ACTUALLY_JPG")

    def test_broken_symlink_conflict_and_append_numbering(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "doc.bin"
            src.write_bytes(b"PDF_BYTES")

            # Existing broken symlink at doc.pdf must NOT be silently overwritten!
            broken_target = root / "doc.pdf"
            broken_target.symlink_to(root / "nonexistent_target")

            conflicts: list[ConflictRequest] = []

            def on_conflict(req: ConflictRequest) -> None:
                conflicts.append(req)
                req.resolve(ConflictResponse.APPEND)

            renamed, _, _, _, _ = self._run_renamer(
                [RenameTask(row=0, filepath=src, true_ext=".pdf")],
                conflict_handler=on_conflict,
            )
            self.assertEqual(len(conflicts), 1)
            self.assertTrue(broken_target.is_symlink())
            self.assertEqual(len(renamed), 1)
            self.assertEqual(renamed[0][2], "doc_1.pdf")
            self.assertEqual((root / "doc_1.pdf").read_bytes(), b"PDF_BYTES")

    def test_directory_conflict_flags_target_is_dir_and_cancel_leaves_no_temp_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            f1 = root / "alpha.bin"
            f2 = root / "beta.jpg"
            f3 = root / "beta.png"
            f1.write_bytes(b"DATA1")
            f2.write_bytes(b"DATA2")
            f3.write_bytes(b"DATA3")

            # Create a real directory at alpha.jpg
            (root / "alpha.jpg").mkdir()

            observed_is_dir = []

            def on_conflict(req: ConflictRequest) -> None:
                observed_is_dir.append(req.target_is_dir)
                req.resolve(ConflictResponse.CANCEL)

            tasks = [
                RenameTask(row=0, filepath=f1, true_ext=".jpg"),
                RenameTask(row=1, filepath=f2, true_ext=".png"),
                RenameTask(row=2, filepath=f3, true_ext=".jpg"),
            ]
            _, _, _, cancelled, _ = self._run_renamer(tasks, conflict_handler=on_conflict)

            self.assertTrue(cancelled)
            self.assertEqual(observed_is_dir, [True])
            # Verify staged beta files were cleanly rolled back and no .tmp files exist
            leftovers = [p.name for p in root.iterdir() if ".extfix-" in p.name]
            self.assertEqual(leftovers, [])
            self.assertEqual(f2.read_bytes(), b"DATA2")
            self.assertEqual(f3.read_bytes(), b"DATA3")


if __name__ == "__main__":
    unittest.main()
