"""Qt table and proxy models for representing scanned files and statuses."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import functools
from pathlib import Path
import re

from PySide6 import QtCore, QtGui, QtWidgets

try:
    from enum import StrEnum
except ImportError:  # pragma: no cover - Python < 3.11 compatibility
    class StrEnum(str, Enum):
        pass


class FileStatus(StrEnum):
    PENDING = "Pending"
    GOOD = "Good"
    MISMATCH = "Mismatch"
    RENAMED = "Renamed"
    SKIPPED = "Skipped"
    TEXT = "Text"
    BINARY = "Binary"
    EMPTY = "Empty"
    UNKNOWN = "Unknown"
    ERROR = "Error"


_POSITIVE_STATUSES: frozenset[str] = frozenset({
    FileStatus.GOOD,
    FileStatus.RENAMED,
})
_NEGATIVE_STATUSES: frozenset[str] = frozenset({
    FileStatus.MISMATCH,
    FileStatus.ERROR,
})
_NEUTRAL_STATUSES: frozenset[str] = frozenset({
    FileStatus.UNKNOWN,
    FileStatus.SKIPPED,
    FileStatus.TEXT,
    FileStatus.BINARY,
    FileStatus.EMPTY,
})
_FILTER_VISIBLE_STATUSES: frozenset[str] = frozenset({
    FileStatus.MISMATCH,
    FileStatus.RENAMED,
    FileStatus.SKIPPED,
    FileStatus.ERROR,
})

# Pre-compiled natural sort pattern and cached key builder.
_NSRE = re.compile(r"(\d+)")


@functools.lru_cache(maxsize=65536)
def natural_sort_key(value: str) -> tuple[int | str, ...]:
    """Splits a string into lowercase text and integer chunks for natural sorting."""
    return tuple(
        int(part) if part.isdigit() else part.lower()
        for part in _NSRE.split(str(value))
    )


@dataclass(slots=True)
class FileItem:
    """In-memory representation of a discovered file row."""

    filepath: Path
    current_ext: str
    filename: str = field(init=False)
    path: str = field(init=False)
    true_ext: str = ""
    status: FileStatus = FileStatus.PENDING
    mime_type: str = ""
    checked: bool = False
    error_msg: str = ""

    def __post_init__(self) -> None:
        self.filename = self.filepath.name
        self.path = str(self.filepath.parent)


class FileTableModel(QtCore.QAbstractTableModel):
    """Flat table model storing discovered files and tracking selection counts in O(1)."""

    checked_count_changed = QtCore.Signal(int)

    HEADERS: tuple[str, ...] = (
        "",
        "Status",
        "Filename",
        "Path",
        "Current Extension",
        "Detected Type",
        "True Extension",
    )

    # Palette-harmonized colors for dark vs. light themes (KDE Breeze friendly).
    _DARK_POSITIVE = QtGui.QColor(46, 204, 113)
    _DARK_NEGATIVE = QtGui.QColor(244, 96, 108)
    _DARK_NEUTRAL = QtGui.QColor(253, 188, 75)

    _LIGHT_POSITIVE = QtGui.QColor(27, 128, 62)
    _LIGHT_NEGATIVE = QtGui.QColor(198, 40, 40)
    _LIGHT_NEUTRAL = QtGui.QColor(178, 90, 0)

    def __init__(self, parent: QtCore.QObject | None = None) -> None:
        super().__init__(parent)
        self.files: list[FileItem] = []
        self._checked_mismatch_count: int = 0
        self._interactive_enabled: bool = True

    @property
    def checked_mismatch_count(self) -> int:
        return self._checked_mismatch_count

    def set_interactive_enabled(self, enabled: bool) -> None:
        if self._interactive_enabled != enabled:
            self._interactive_enabled = enabled
            if self.files:
                top_left = self.index(0, 0)
                bottom_right = self.index(len(self.files) - 1, 0)
                self.dataChanged.emit(top_left, bottom_right, [QtCore.Qt.ItemDataRole.CheckStateRole])

    def rowCount(self, parent: QtCore.QModelIndex = QtCore.QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(self.files)

    def columnCount(self, parent: QtCore.QModelIndex = QtCore.QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(self.HEADERS)

    def flags(self, index: QtCore.QModelIndex) -> QtCore.Qt.ItemFlag:
        if not index.isValid() or not (0 <= index.row() < len(self.files)):
            return QtCore.Qt.ItemFlag.NoItemFlags

        flags = QtCore.Qt.ItemFlag.ItemIsEnabled | QtCore.Qt.ItemFlag.ItemIsSelectable
        if index.column() == 0 and self._interactive_enabled:
            if self.files[index.row()].status == FileStatus.MISMATCH:
                flags |= QtCore.Qt.ItemFlag.ItemIsUserCheckable
        return flags

    @staticmethod
    def _is_dark_palette() -> bool:
        app = QtWidgets.QApplication.instance()
        if app is None:
            return False
        base_color = app.palette().color(QtGui.QPalette.ColorRole.Base)
        return base_color.lightness() < 128

    def data(self, index: QtCore.QModelIndex, role: int = QtCore.Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None

        row = index.row()
        if not (0 <= row < len(self.files)):
            return None

        col = index.column()
        item = self.files[row]

        if role == QtCore.Qt.ItemDataRole.DisplayRole:
            if col == 0:
                return ""
            if col == 1:
                return str(item.status)
            if col == 2:
                return item.filename
            if col == 3:
                return item.path
            if col == 4:
                return item.current_ext
            if col == 5:
                return item.mime_type
            if col == 6:
                return item.true_ext

        elif role == QtCore.Qt.ItemDataRole.CheckStateRole and col == 0:
            if item.status == FileStatus.MISMATCH:
                return (
                    QtCore.Qt.CheckState.Checked
                    if item.checked
                    else QtCore.Qt.CheckState.Unchecked
                )
            return None

        elif role == QtCore.Qt.ItemDataRole.ToolTipRole:
            if item.error_msg and col in (1, 2, 5):
                return f"{item.status}: {item.error_msg}"
            if col == 2:
                return item.filename
            if col == 3:
                return str(item.filepath)

        elif role == QtCore.Qt.ItemDataRole.ForegroundRole and col == 1:
            dark = self._is_dark_palette()
            if item.status in _POSITIVE_STATUSES:
                return self._DARK_POSITIVE if dark else self._LIGHT_POSITIVE
            if item.status in _NEGATIVE_STATUSES:
                return self._DARK_NEGATIVE if dark else self._LIGHT_NEGATIVE
            if item.status in _NEUTRAL_STATUSES:
                return self._DARK_NEUTRAL if dark else self._LIGHT_NEUTRAL

        return None

    def _update_item_state(
        self,
        item: FileItem,
        *,
        status: FileStatus | None = None,
        checked: bool | None = None,
    ) -> int:
        """Updates `item.status` / `item.checked` and returns the delta to `_checked_mismatch_count`."""
        was_active = item.status == FileStatus.MISMATCH and item.checked
        if status is not None:
            item.status = status
        if checked is not None:
            item.checked = checked
        is_active = item.status == FileStatus.MISMATCH and item.checked
        if was_active == is_active:
            return 0
        return 1 if is_active else -1

    def _apply_checked_delta(self, delta: int) -> None:
        if delta != 0:
            self._checked_mismatch_count = max(0, self._checked_mismatch_count + delta)
            self.checked_count_changed.emit(self._checked_mismatch_count)

    def setData(
        self,
        index: QtCore.QModelIndex,
        value,
        role: int = QtCore.Qt.ItemDataRole.EditRole,
    ) -> bool:
        if not index.isValid() or not self._interactive_enabled:
            return False

        if role == QtCore.Qt.ItemDataRole.CheckStateRole and index.column() == 0:
            row = index.row()
            if 0 <= row < len(self.files):
                item = self.files[row]
                if item.status == FileStatus.MISMATCH:
                    is_checked = (
                        value == QtCore.Qt.CheckState.Checked
                        or value == QtCore.Qt.CheckState.Checked.value
                    )
                    delta = self._update_item_state(item, checked=is_checked)
                    self.dataChanged.emit(index, index, [QtCore.Qt.ItemDataRole.CheckStateRole])
                    self._apply_checked_delta(delta)
                    return True
        return False

    def headerData(
        self,
        section: int,
        orientation: QtCore.Qt.Orientation,
        role: int = QtCore.Qt.ItemDataRole.DisplayRole,
    ):
        if (
            orientation == QtCore.Qt.Orientation.Horizontal
            and role == QtCore.Qt.ItemDataRole.DisplayRole
            and 0 <= section < len(self.HEADERS)
        ):
            return self.HEADERS[section]
        return None

    def add_files(self, items: list[FileItem]) -> None:
        """Appends a batch of `FileItem` objects with a single row-insertion notification."""
        if not items:
            return
        start = len(self.files)
        end = start + len(items) - 1
        self.beginInsertRows(QtCore.QModelIndex(), start, end)
        self.files.extend(items)
        delta = sum(
            1 for item in items if item.status == FileStatus.MISMATCH and item.checked
        )
        self.endInsertRows()
        self._apply_checked_delta(delta)

    def add_file(self, file_item: FileItem) -> None:
        self.add_files([file_item])

    def clear(self) -> None:
        had_checked = self._checked_mismatch_count > 0
        self.beginResetModel()
        self.files.clear()
        self._checked_mismatch_count = 0
        self.endResetModel()
        if had_checked:
            self.checked_count_changed.emit(0)

    def apply_scan_results(
        self,
        results: list[tuple[int, str, FileStatus, str, str]],
    ) -> None:
        """Applies a batch of `(row, true_ext, status, mime_type, error_msg)` updates."""
        if not results:
            return

        min_row = len(self.files)
        max_row = -1
        total_delta = 0

        for row, true_ext, status, mime_type, error_msg in results:
            if 0 <= row < len(self.files):
                item = self.files[row]
                item.true_ext = true_ext
                item.mime_type = mime_type
                item.error_msg = error_msg
                new_checked = True if status == FileStatus.MISMATCH else False
                total_delta += self._update_item_state(
                    item, status=status, checked=new_checked
                )
                if row < min_row:
                    min_row = row
                if row > max_row:
                    max_row = row

        if max_row >= min_row:
            start_index = self.index(min_row, 0)
            end_index = self.index(max_row, self.columnCount() - 1)
            self.dataChanged.emit(
                start_index,
                end_index,
                [
                    QtCore.Qt.ItemDataRole.DisplayRole,
                    QtCore.Qt.ItemDataRole.ForegroundRole,
                    QtCore.Qt.ItemDataRole.CheckStateRole,
                    QtCore.Qt.ItemDataRole.ToolTipRole,
                ],
            )
            self._apply_checked_delta(total_delta)

    def update_file(
        self,
        row: int,
        true_ext: str,
        status: FileStatus,
        mime_type: str = "",
        error_msg: str = "",
    ) -> None:
        self.apply_scan_results([(row, true_ext, status, mime_type, error_msg)])

    def rename_file(
        self,
        row: int,
        new_filepath: Path,
        new_filename: str,
        new_ext: str,
        overwrote_existing: bool = False,
    ) -> None:
        if not (0 <= row < len(self.files)):
            return

        total_delta = 0
        # If an existing file in the table was explicitly overwritten on disk, mark it skipped/replaced
        # so the table does not keep stale active references to a replaced file.
        if overwrote_existing:
            for other_row, other_item in enumerate(self.files):
                if other_row != row and other_item.filepath == new_filepath:
                    other_item.error_msg = f"Overwritten by {self.files[row].filename}"
                    total_delta += self._update_item_state(
                        other_item, status=FileStatus.SKIPPED, checked=False
                    )
                    other_start = self.index(other_row, 0)
                    other_end = self.index(other_row, self.columnCount() - 1)
                    self.dataChanged.emit(
                        other_start,
                        other_end,
                        [
                            QtCore.Qt.ItemDataRole.DisplayRole,
                            QtCore.Qt.ItemDataRole.ForegroundRole,
                            QtCore.Qt.ItemDataRole.CheckStateRole,
                            QtCore.Qt.ItemDataRole.ToolTipRole,
                        ],
                    )

        item = self.files[row]
        item.filepath = new_filepath
        item.filename = new_filename
        item.path = str(new_filepath.parent)
        item.current_ext = new_ext
        item.error_msg = ""
        total_delta += self._update_item_state(
            item, status=FileStatus.RENAMED, checked=False
        )

        start_index = self.index(row, 0)
        end_index = self.index(row, self.columnCount() - 1)
        self.dataChanged.emit(
            start_index,
            end_index,
            [
                QtCore.Qt.ItemDataRole.DisplayRole,
                QtCore.Qt.ItemDataRole.ForegroundRole,
                QtCore.Qt.ItemDataRole.CheckStateRole,
                QtCore.Qt.ItemDataRole.ToolTipRole,
            ],
        )
        self._apply_checked_delta(total_delta)

    def skip_file(self, row: int, reason: str = "") -> None:
        if 0 <= row < len(self.files):
            item = self.files[row]
            if reason:
                item.error_msg = reason
            delta = self._update_item_state(
                item, status=FileStatus.SKIPPED, checked=False
            )
            start_index = self.index(row, 0)
            end_index = self.index(row, self.columnCount() - 1)
            self.dataChanged.emit(
                start_index,
                end_index,
                [
                    QtCore.Qt.ItemDataRole.DisplayRole,
                    QtCore.Qt.ItemDataRole.ForegroundRole,
                    QtCore.Qt.ItemDataRole.CheckStateRole,
                    QtCore.Qt.ItemDataRole.ToolTipRole,
                ],
            )
            self._apply_checked_delta(delta)

    def fail_file(self, row: int, error_msg: str) -> None:
        """Marks a row as ERROR while preserving its detected `true_ext` and `mime_type`."""
        if 0 <= row < len(self.files):
            item = self.files[row]
            item.error_msg = error_msg
            delta = self._update_item_state(
                item, status=FileStatus.ERROR, checked=False
            )
            start_index = self.index(row, 0)
            end_index = self.index(row, self.columnCount() - 1)
            self.dataChanged.emit(
                start_index,
                end_index,
                [
                    QtCore.Qt.ItemDataRole.DisplayRole,
                    QtCore.Qt.ItemDataRole.ForegroundRole,
                    QtCore.Qt.ItemDataRole.CheckStateRole,
                    QtCore.Qt.ItemDataRole.ToolTipRole,
                ],
            )
            self._apply_checked_delta(delta)

    def modify_selection(self, select_mode: bool | None) -> None:
        """Updates checked state on all MISMATCH rows (`True`=all, `False`=none, `None`=invert)."""
        if not self.files:
            return

        total_delta = 0
        changed = False
        for item in self.files:
            if item.status == FileStatus.MISMATCH:
                target = not item.checked if select_mode is None else bool(select_mode)
                if item.checked != target:
                    total_delta += self._update_item_state(item, checked=target)
                    changed = True

        if changed:
            top_left = self.index(0, 0)
            bottom_right = self.index(len(self.files) - 1, 0)
            self.dataChanged.emit(
                top_left, bottom_right, [QtCore.Qt.ItemDataRole.CheckStateRole]
            )
            self._apply_checked_delta(total_delta)

    def status_counts(self) -> dict[FileStatus, int]:
        counts: dict[FileStatus, int] = {status: 0 for status in FileStatus}
        for item in self.files:
            counts[item.status] = counts.get(item.status, 0) + 1
        return counts


class NaturalSortProxyModel(QtCore.QSortFilterProxyModel):
    """Proxy model supporting fast cached natural sorting and mismatch/action filtering."""

    def __init__(self, parent: QtCore.QObject | None = None) -> None:
        super().__init__(parent)
        self.filter_mismatch: bool = False

    def set_filter_mismatch_only(self, enable: bool) -> None:
        if self.filter_mismatch != enable:
            if hasattr(self, "beginFilterChange") and hasattr(self, "endFilterChange"):
                self.beginFilterChange()
                self.filter_mismatch = enable
                self.endFilterChange()
            else:  # pragma: no cover - Qt < 6.9 compatibility
                self.filter_mismatch = enable
                self.invalidateFilter()

    def filterAcceptsRow(
        self, source_row: int, source_parent: QtCore.QModelIndex
    ) -> bool:
        if self.filter_mismatch:
            model = self.sourceModel()
            if isinstance(model, FileTableModel) and 0 <= source_row < len(model.files):
                if model.files[source_row].status not in _FILTER_VISIBLE_STATUSES:
                    return False
            elif model is not None:
                index = model.index(source_row, 1, source_parent)
                status = model.data(index, QtCore.Qt.ItemDataRole.DisplayRole)
                if status not in _FILTER_VISIBLE_STATUSES:
                    return False
        return super().filterAcceptsRow(source_row, source_parent)

    def sort(
        self,
        column: int,
        order: QtCore.Qt.SortOrder = QtCore.Qt.SortOrder.AscendingOrder,
    ) -> None:
        if column == 0:
            return  # Ignore sort requests on the checkbox column
        super().sort(column, order)

    def lessThan(
        self, left: QtCore.QModelIndex, right: QtCore.QModelIndex
    ) -> bool:
        source = self.sourceModel()
        if source is None:
            return False
        left_data = source.data(left, QtCore.Qt.ItemDataRole.DisplayRole)
        right_data = source.data(right, QtCore.Qt.ItemDataRole.DisplayRole)

        if left_data is not None and right_data is not None:
            return natural_sort_key(str(left_data)) < natural_sort_key(str(right_data))

        return super().lessThan(left, right)
