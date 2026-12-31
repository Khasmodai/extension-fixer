"""Unit tests for FileTableModel, O(1) checked counter, and NaturalSortProxyModel."""

from __future__ import annotations

import os
from pathlib import Path
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PySide6 import QtCore, QtTest, QtWidgets  # noqa: E402

from core.models import (  # noqa: E402
    FileItem,
    FileStatus,
    FileTableModel,
    NaturalSortProxyModel,
)


class TestModels(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def test_qt_flat_table_contract_and_flags(self) -> None:
        model = FileTableModel()
        tester = QtTest.QAbstractItemModelTester(
            model, QtTest.QAbstractItemModelTester.FailureReportingMode.Fatal
        )
        self.assertIsNotNone(tester)
        model.add_files([
            FileItem(Path("/tmp/a.png"), ".png"),
            FileItem(Path("/tmp/b.jpg"), ".jpg"),
        ])

        self.assertEqual(model.rowCount(), 2)
        self.assertEqual(model.columnCount(), 7)

        valid_parent = model.index(0, 0)
        self.assertEqual(model.rowCount(valid_parent), 0)
        self.assertEqual(model.columnCount(valid_parent), 0)
        self.assertEqual(model.flags(QtCore.QModelIndex()), QtCore.Qt.ItemFlag.NoItemFlags)

    def test_checked_mismatch_counter_and_error_metadata_preservation(self) -> None:
        model = FileTableModel()
        model.add_files([
            FileItem(Path("/tmp/f1.png"), ".png"),
            FileItem(Path("/tmp/f2.png"), ".png"),
            FileItem(Path("/tmp/f3.jpg"), ".jpg"),
        ])
        self.assertEqual(model.checked_mismatch_count, 0)

        model.apply_scan_results([
            (0, ".jpg", FileStatus.MISMATCH, "image/jpeg", ""),
            (1, ".gif", FileStatus.MISMATCH, "image/gif", ""),
            (2, ".jpg", FileStatus.GOOD, "image/jpeg", ""),
        ])
        self.assertEqual(model.checked_mismatch_count, 2)

        # Uncheck row 0 via setData
        idx0 = model.index(0, 0)
        self.assertTrue(
            model.setData(
                idx0,
                QtCore.Qt.CheckState.Unchecked,
                QtCore.Qt.ItemDataRole.CheckStateRole,
            )
        )
        self.assertEqual(model.checked_mismatch_count, 1)

        # Invert selection -> row 0 checked, row 1 unchecked -> count remains 1
        model.modify_selection(None)
        self.assertEqual(model.checked_mismatch_count, 1)
        self.assertTrue(model.files[0].checked)
        self.assertFalse(model.files[1].checked)

        # Select all -> 2
        model.modify_selection(True)
        self.assertEqual(model.checked_mismatch_count, 2)

        # Fail row 0 during rename: preserves true_ext & mime_type while decrementing checked count
        model.fail_file(0, "Permission denied")
        self.assertEqual(model.checked_mismatch_count, 1)
        self.assertEqual(model.files[0].status, FileStatus.ERROR)
        self.assertEqual(model.files[0].true_ext, ".jpg")
        self.assertEqual(model.files[0].mime_type, "image/jpeg")
        status_tooltip = model.data(model.index(0, 1), QtCore.Qt.ItemDataRole.ToolTipRole)
        self.assertIn("Permission denied", status_tooltip)

        # Rename row 1 -> count drops to 0
        model.rename_file(1, Path("/tmp/f2.gif"), "f2.gif", ".gif")
        self.assertEqual(model.checked_mismatch_count, 0)

    def test_natural_sort_and_mismatch_filter(self) -> None:
        model = FileTableModel()
        model.add_files([
            FileItem(Path("/tmp/file10.jpg"), ".jpg"),
            FileItem(Path("/tmp/file2.jpg"), ".jpg"),
            FileItem(Path("/tmp/file1.jpg"), ".jpg"),
        ])
        model.apply_scan_results([
            (0, ".jpg", FileStatus.GOOD, "image/jpeg", ""),
            (1, ".png", FileStatus.MISMATCH, "image/png", ""),
            (2, ".jpg", FileStatus.SKIPPED, "image/jpeg", ""),
        ])

        proxy = NaturalSortProxyModel()
        proxy.setSourceModel(model)
        proxy.sort(2, QtCore.Qt.SortOrder.AscendingOrder)

        ordered_names = [
            proxy.data(proxy.index(r, 2), QtCore.Qt.ItemDataRole.DisplayRole)
            for r in range(proxy.rowCount())
        ]
        self.assertEqual(ordered_names, ["file1.jpg", "file2.jpg", "file10.jpg"])

        proxy.set_filter_mismatch_only(True)
        filtered_names = [
            proxy.data(proxy.index(r, 2), QtCore.Qt.ItemDataRole.DisplayRole)
            for r in range(proxy.rowCount())
        ]
        self.assertEqual(filtered_names, ["file1.jpg", "file2.jpg"])


if __name__ == "__main__":
    unittest.main()
