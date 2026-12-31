"""Main application window with native KDE Plasma toolbar, state machine, and batch workflows."""

from __future__ import annotations

from enum import Enum, auto
import os
from pathlib import Path

from PySide6 import QtCore, QtGui, QtWidgets

from core.models import FileItem, FileStatus, FileTableModel, NaturalSortProxyModel
from core.renamer import ConflictRequest, RenameTask, RenamerThread
from core.scanner import FileDiscoveryThread, ScannerManager
from ui.conflict_dialog import ConflictDialog
from ui.options_dialog import OptionsDialog, get_default_thread_count
from ui.theme import resolve_toolbar_button_style, themed_icon


class AppState(Enum):
    IDLE = auto()
    DISCOVERING = auto()
    DISCOVERED = auto()
    COMPARING = auto()
    ANALYZED = auto()
    RENAMING = auto()


class ElidedPathLabel(QtWidgets.QLabel):
    """Middle-eliding directory label that never forces the parent window wider than the screen."""

    def __init__(self, placeholder: str = "No directory selected", parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._placeholder = placeholder
        self._full_path = ""
        self.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Expanding,
            QtWidgets.QSizePolicy.Policy.Preferred,
        )
        self.setContentsMargins(8, 0, 8, 0)
        self._refresh_elided_text()

    def set_path(self, path: str) -> None:
        self._full_path = path
        self.setToolTip(path if path else "")
        self._refresh_elided_text()

    def minimumSizeHint(self) -> QtCore.QSize:
        base = super().minimumSizeHint()
        return QtCore.QSize(120, base.height())

    def sizeHint(self) -> QtCore.QSize:
        base = super().sizeHint()
        return QtCore.QSize(260, base.height())

    def resizeEvent(self, event: QtGui.QResizeEvent) -> None:
        super().resizeEvent(event)
        self._refresh_elided_text()

    def changeEvent(self, event: QtCore.QEvent) -> None:
        super().changeEvent(event)
        if event.type() in (QtCore.QEvent.Type.PaletteChange, QtCore.QEvent.Type.FontChange):
            self._refresh_elided_text()

    def _refresh_elided_text(self) -> None:
        palette = self.palette()
        app_palette = QtWidgets.QApplication.palette()
        if not self._full_path:
            placeholder_color = app_palette.color(QtGui.QPalette.ColorRole.PlaceholderText)
            palette.setColor(QtGui.QPalette.ColorRole.WindowText, placeholder_color)
            self.setPalette(palette)
            super().setText(self._placeholder)
            return

        normal_color = app_palette.color(QtGui.QPalette.ColorRole.WindowText)
        palette.setColor(QtGui.QPalette.ColorRole.WindowText, normal_color)
        self.setPalette(palette)

        margins = self.contentsMargins()
        available_width = max(60, self.width() - margins.left() - margins.right() - 4)
        elided = self.fontMetrics().elidedText(
            self._full_path,
            QtCore.Qt.TextElideMode.ElideMiddle,
            available_width,
        )
        super().setText(elided)


class MainWindow(QtWidgets.QMainWindow):
    """Primary GUI window orchestrating file discovery, magic comparison, and safe batch renaming."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("File Extension Fixer")
        self.resize(1060, 640)

        self._settings = QtCore.QSettings()
        self.options: dict[str, bool | int] = self._load_options()

        self.current_directory: str = ""
        self.discovery_thread: FileDiscoveryThread | None = None
        self.scanner_manager: ScannerManager | None = None
        self.renamer_thread: RenamerThread | None = None
        self._state: AppState = AppState.IDLE
        self._saved_sort: tuple[int, QtCore.Qt.SortOrder] = (
            2,
            QtCore.Qt.SortOrder.AscendingOrder,
        )
        self._discovery_errors: list[str] = []

        self._setup_models()
        self._setup_ui()
        self._restore_window_geometry()
        self._apply_ui_state(AppState.IDLE)

    def _load_options(self) -> dict[str, bool | int]:
        default_threads = get_default_thread_count()
        raw_threads = self._settings.value("scanner/threads", default_threads, type=int)
        threads = max(1, min(int(raw_threads), default_threads))
        return {
            "recursive": self._settings.value("scanner/recursive", True, type=bool),
            "process_hidden": self._settings.value("scanner/process_hidden", False, type=bool),
            "process_symlinks": self._settings.value("scanner/process_symlinks", False, type=bool),
            "threads": threads,
        }

    def _save_options(self) -> None:
        self._settings.setValue("scanner/recursive", bool(self.options["recursive"]))
        self._settings.setValue("scanner/process_hidden", bool(self.options["process_hidden"]))
        self._settings.setValue("scanner/process_symlinks", bool(self.options["process_symlinks"]))
        self._settings.setValue("scanner/threads", int(self.options["threads"]))

    def _restore_window_geometry(self) -> None:
        geometry = self._settings.value("window/geometry")
        if isinstance(geometry, QtCore.QByteArray) and not geometry.isEmpty():
            self.restoreGeometry(geometry)

    def _setup_models(self) -> None:
        self.table_model = FileTableModel(self)
        self.proxy_model = NaturalSortProxyModel(self)
        self.proxy_model.setSourceModel(self.table_model)
        self.table_model.checked_count_changed.connect(self._on_checked_count_changed)

    def _setup_ui(self) -> None:
        # Native KDE Plasma style QToolBar ("ribbon-like" icon + text underneath by default,
        # honoring the user's Plasma DE toolbar setting when detected).
        self.toolbar = QtWidgets.QToolBar("Main Toolbar", self)
        self.toolbar.setObjectName("MainToolBar")
        self.toolbar.setMovable(False)
        self.toolbar.setFloatable(False)
        self.toolbar.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.PreventContextMenu)
        self.toolbar.setIconSize(QtCore.QSize(22, 22))

        button_style = resolve_toolbar_button_style(QtWidgets.QApplication.instance())
        self.toolbar.setToolButtonStyle(button_style)
        self.addToolBar(QtCore.Qt.ToolBarArea.TopToolBarArea, self.toolbar)

        # Left group: directory & options
        self.act_select_dir = QtGui.QAction(
            themed_icon("document-open-folder", "folder-open"),
            "Select Directory",
            self,
        )
        self.act_select_dir.setToolTip("Select a target directory to scan")

        self.act_refresh = QtGui.QAction(
            themed_icon("view-refresh"),
            "Refresh",
            self,
        )
        self.act_refresh.setToolTip("Re-scan the current directory for files")

        self.act_options = QtGui.QAction(
            themed_icon("configure", "settings-configure", "preferences-system"),
            "Options",
            self,
        )
        self.act_options.setToolTip("Configure recursion, hidden files, symlinks, and threads")

        self.toolbar.addAction(self.act_select_dir)
        self.toolbar.addAction(self.act_refresh)
        self.toolbar.addAction(self.act_options)
        self.toolbar.addSeparator()

        # Center: middle-eliding current directory display
        self.lbl_current_dir = ElidedPathLabel("No directory selected", self)
        self.toolbar.addWidget(self.lbl_current_dir)
        self.toolbar.addSeparator()

        # Right group: filter, selection menu, compare, fix, cancel
        self.act_filter = QtGui.QAction(
            themed_icon("view-filter"),
            "Mismatched Only",
            self,
        )
        self.act_filter.setCheckable(True)
        self.act_filter.setToolTip("Show only mismatched, renamed, skipped, or failed files")
        self.toolbar.addAction(self.act_filter)

        self.btn_selection = QtWidgets.QToolButton(self.toolbar)
        self.btn_selection.setIcon(themed_icon("edit-select-all", "edit-select"))
        self.btn_selection.setText("Selection")
        self.btn_selection.setToolTip("Modify checkbox selection for mismatched files")
        self.btn_selection.setIconSize(self.toolbar.iconSize())
        self.btn_selection.setToolButtonStyle(button_style)
        self.btn_selection.setPopupMode(
            QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup
        )

        selection_menu = QtWidgets.QMenu(self.btn_selection)
        self.action_select_all = selection_menu.addAction(
            themed_icon("edit-select-all"), "Select all"
        )
        self.action_unselect_all = selection_menu.addAction(
            themed_icon("edit-select-none"), "Unselect all"
        )
        self.action_invert = selection_menu.addAction(
            themed_icon("edit-select-invert"), "Invert selection"
        )
        self.btn_selection.setMenu(selection_menu)
        self.toolbar.addWidget(self.btn_selection)

        self.toolbar.addSeparator()

        self.act_compare = QtGui.QAction(
            themed_icon("edit-find", "system-search"),
            "Compare",
            self,
        )
        self.act_compare.setToolTip("Verify true file types using magic numbers")

        self.act_rename = QtGui.QAction(
            themed_icon("edit-rename", "document-edit"),
            "Fix Extensions",
            self,
        )
        self.act_rename.setToolTip("Rename checked mismatched files to their true extensions")

        self.act_cancel = QtGui.QAction(
            themed_icon("process-stop", "dialog-cancel"),
            "Cancel",
            self,
        )
        self.act_cancel.setToolTip("Stop the active operation")

        self.toolbar.addAction(self.act_compare)
        self.toolbar.addAction(self.act_rename)
        self.toolbar.addAction(self.act_cancel)

        # Central widget: TableView + ProgressBar
        central_widget = QtWidgets.QWidget(self)
        self.setCentralWidget(central_widget)
        main_layout = QtWidgets.QVBoxLayout(central_widget)
        main_layout.setContentsMargins(8, 6, 8, 8)
        main_layout.setSpacing(6)

        self.table_view = QtWidgets.QTableView(central_widget)
        self.table_view.setModel(self.proxy_model)
        self.table_view.setSelectionBehavior(
            QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.table_view.setSelectionMode(
            QtWidgets.QAbstractItemView.SelectionMode.SingleSelection
        )
        self.table_view.setAlternatingRowColors(True)
        self.table_view.setSortingEnabled(True)
        self.table_view.verticalHeader().setVisible(False)
        self.table_view.setContextMenuPolicy(
            QtCore.Qt.ContextMenuPolicy.CustomContextMenu
        )

        header = self.table_view.horizontalHeader()
        header.setResizeContentsPrecision(100)
        header.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(3, QtWidgets.QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(4, QtWidgets.QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(5, QtWidgets.QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(6, QtWidgets.QHeaderView.ResizeMode.Fixed)

        self.table_view.setColumnWidth(2, 300)
        self.table_view.sortByColumn(2, QtCore.Qt.SortOrder.AscendingOrder)
        self._resize_fixed_columns()

        self.progress_bar = QtWidgets.QProgressBar(central_widget)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setFormat("")

        main_layout.addWidget(self.table_view, stretch=1)
        main_layout.addWidget(self.progress_bar)

        # Signal connections
        self.act_select_dir.triggered.connect(self._select_directory)
        self.act_refresh.triggered.connect(self._refresh_directory)
        self.act_options.triggered.connect(self._show_options)
        self.act_filter.toggled.connect(self._on_filter_toggled)
        self.action_select_all.triggered.connect(lambda: self.table_model.modify_selection(True))
        self.action_unselect_all.triggered.connect(lambda: self.table_model.modify_selection(False))
        self.action_invert.triggered.connect(lambda: self.table_model.modify_selection(None))
        self.act_compare.triggered.connect(self._start_comparison)
        self.act_rename.triggered.connect(self._start_renaming)
        self.act_cancel.triggered.connect(self._cancel_active_operation)
        self.table_view.customContextMenuRequested.connect(self._show_table_context_menu)

    def _apply_ui_state(self, state: AppState) -> None:
        self._state = state
        busy = state in (AppState.DISCOVERING, AppState.COMPARING, AppState.RENAMING)
        has_rows = self.table_model.rowCount() > 0
        has_any_mismatch = (
            state == AppState.ANALYZED
            and any(f.status == FileStatus.MISMATCH for f in self.table_model.files)
        )

        self.act_select_dir.setEnabled(not busy)
        self.act_options.setEnabled(not busy)
        self.act_refresh.setEnabled(not busy and bool(self.current_directory))
        self.act_compare.setEnabled(
            state in (AppState.DISCOVERED, AppState.ANALYZED) and has_rows
        )
        self.act_filter.setEnabled(state == AppState.ANALYZED and has_rows)
        self.btn_selection.setEnabled(state == AppState.ANALYZED and has_any_mismatch)
        self.act_rename.setEnabled(
            state == AppState.ANALYZED and self.table_model.checked_mismatch_count > 0
        )
        self.act_cancel.setEnabled(busy)

        self.table_model.set_interactive_enabled(state == AppState.ANALYZED)

    def _on_checked_count_changed(self, checked_count: int) -> None:
        if self._state == AppState.ANALYZED:
            self.act_rename.setEnabled(checked_count > 0)
            self._update_analyzed_summary_text()

    def _capture_current_sort(self) -> None:
        header = self.table_view.horizontalHeader()
        section = header.sortIndicatorSection()
        order = header.sortIndicatorOrder()
        if section > 0:
            self._saved_sort = (section, order)

    def _suspend_live_sorting(self, disable_view_sort: bool = False) -> None:
        self._capture_current_sort()
        self.proxy_model.setDynamicSortFilter(False)
        if disable_view_sort:
            self.table_view.setSortingEnabled(False)

    def _restore_live_sorting(self) -> None:
        col, order = self._saved_sort
        self.proxy_model.setDynamicSortFilter(True)
        if not self.table_view.isSortingEnabled():
            self.table_view.setSortingEnabled(True)
        self.table_view.sortByColumn(col, order)

    def _resize_fixed_columns(self) -> None:
        for col in (0, 1, 4, 5, 6):
            self.table_view.resizeColumnToContents(col)
        # Ensure checkbox column always has comfortable padding
        if self.table_view.columnWidth(0) < 32:
            self.table_view.setColumnWidth(0, 32)

    def _select_directory(self) -> None:
        start_dir = self.current_directory if self.current_directory else str(Path.home())
        directory = QtWidgets.QFileDialog.getExistingDirectory(
            self, "Select Directory", start_dir
        )
        if directory:
            self.current_directory = directory
            self.lbl_current_dir.set_path(directory)
            self._start_discovery()

    def _is_directory_accessible(self) -> bool:
        if not self.current_directory or not os.path.isdir(self.current_directory):
            self._reset_to_initial_state(
                "The selected directory is no longer accessible."
            )
            return False
        return True

    def _reset_to_initial_state(self, error_msg: str | None = None) -> None:
        if error_msg:
            self._show_error(error_msg)

        self.current_directory = ""
        self.lbl_current_dir.set_path("")
        self.table_model.clear()

        self.act_filter.blockSignals(True)
        self.act_filter.setChecked(False)
        self.act_filter.blockSignals(False)
        self.proxy_model.set_filter_mismatch_only(False)

        self.progress_bar.setMaximum(100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat("")

        self._apply_ui_state(AppState.IDLE)

    def _refresh_directory(self) -> None:
        if self._is_directory_accessible():
            self._start_discovery()

    def _show_options(self) -> None:
        previous = dict(self.options)
        dialog = OptionsDialog(self.options, self)
        if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return

        self.options = dialog.get_options()
        self._save_options()

        if not self.current_directory:
            return

        discovery_changed = (
            previous["recursive"] != self.options["recursive"]
            or previous["process_hidden"] != self.options["process_hidden"]
        )
        symlinks_changed = previous["process_symlinks"] != self.options["process_symlinks"]

        if discovery_changed:
            answer = QtWidgets.QMessageBox.question(
                self,
                "Refresh File List",
                "Directory discovery options changed. Refresh the file list now?",
                QtWidgets.QMessageBox.StandardButton.Yes
                | QtWidgets.QMessageBox.StandardButton.No,
            )
            if answer == QtWidgets.QMessageBox.StandardButton.Yes:
                self._refresh_directory()
        elif symlinks_changed and self._state == AppState.ANALYZED:
            answer = QtWidgets.QMessageBox.question(
                self,
                "Re-run Comparison",
                "Symlink handling changed. Re-run file type comparison now?",
                QtWidgets.QMessageBox.StandardButton.Yes
                | QtWidgets.QMessageBox.StandardButton.No,
            )
            if answer == QtWidgets.QMessageBox.StandardButton.Yes:
                self._start_comparison()

    def _on_filter_toggled(self, checked: bool) -> None:
        self.proxy_model.set_filter_mismatch_only(checked)

    def _cancel_active_operation(self) -> None:
        self.act_cancel.setEnabled(False)
        if self._state == AppState.DISCOVERING and self.discovery_thread:
            self.progress_bar.setFormat("Cancelling discovery...")
            self.discovery_thread.stop()
        elif self._state == AppState.COMPARING and self.scanner_manager:
            self.progress_bar.setFormat("Cancelling analysis...")
            self.scanner_manager.stop(wait=False)
        elif self._state == AppState.RENAMING and self.renamer_thread:
            self.progress_bar.setFormat("Cancelling rename...")
            self.renamer_thread.stop()

    def _start_discovery(self) -> None:
        self.table_model.clear()
        self._discovery_errors.clear()

        self.act_filter.blockSignals(True)
        self.act_filter.setChecked(False)
        self.act_filter.blockSignals(False)
        self.proxy_model.set_filter_mismatch_only(False)

        self._suspend_live_sorting(disable_view_sort=True)
        self._apply_ui_state(AppState.DISCOVERING)

        self.progress_bar.setFormat("Discovering files...")
        self.progress_bar.setMaximum(0)  # Indeterminate pulse

        self.discovery_thread = FileDiscoveryThread(
            self.current_directory,
            bool(self.options["recursive"]),
            bool(self.options["process_hidden"]),
            parent=self,
        )
        self.discovery_thread.files_found.connect(self._on_files_discovered)
        self.discovery_thread.discovery_finished.connect(self._on_discovery_finished)
        self.discovery_thread.error_occurred.connect(self._on_discovery_error)
        self.discovery_thread.start()

    def _on_files_discovered(self, items: list[FileItem]) -> None:
        self.table_model.add_files(items)
        self.progress_bar.setFormat(
            f"Discovering files... ({self.table_model.rowCount():,} found)"
        )

    def _on_discovery_error(self, msg: str) -> None:
        self._discovery_errors.append(msg)

    def _on_discovery_finished(self, cancelled: bool) -> None:
        self._restore_live_sorting()
        self._resize_fixed_columns()

        count = self.table_model.rowCount()
        self.progress_bar.setMaximum(100)
        self.progress_bar.setValue(0 if cancelled else 100)
        if cancelled:
            self.progress_bar.setFormat(
                f"Discovery cancelled ({count:,} files listed)."
            )
        else:
            self.progress_bar.setFormat(f"Found {count:,} files.")

        self._apply_ui_state(AppState.DISCOVERED)

        if self._discovery_errors:
            preview = "\n".join(self._discovery_errors[:8])
            extra = (
                f"\n...and {len(self._discovery_errors) - 8} more."
                if len(self._discovery_errors) > 8
                else ""
            )
            self._show_error(f"Some directories encountered errors:\n\n{preview}{extra}")
            self._discovery_errors.clear()

    def _start_comparison(self) -> None:
        if not self._is_directory_accessible():
            return
        if self.table_model.rowCount() == 0:
            return

        self._suspend_live_sorting(disable_view_sort=False)
        self._apply_ui_state(AppState.COMPARING)

        self.progress_bar.setMaximum(self.table_model.rowCount())
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat("Analyzing files... %p% (%v / %m)")

        self.scanner_manager = ScannerManager(
            self.table_model,
            int(self.options["threads"]),
            parent=self,
        )
        self.scanner_manager.progress_updated.connect(self._update_progress)
        self.scanner_manager.scan_completed.connect(self._on_comparison_finished)
        self.scanner_manager.start_comparison(bool(self.options["process_symlinks"]))

    def _on_comparison_finished(self, cancelled: bool) -> None:
        self._restore_live_sorting()
        self._resize_fixed_columns()
        self._apply_ui_state(AppState.ANALYZED)

        if cancelled:
            self.progress_bar.setFormat(
                f"Analysis cancelled — {self._build_summary_string()}"
            )
        else:
            self.progress_bar.setMaximum(100)
            self.progress_bar.setValue(100)
            self._update_analyzed_summary_text()

    def _build_summary_string(self) -> str:
        counts = self.table_model.status_counts()
        total = self.table_model.rowCount()
        mismatches = counts[FileStatus.MISMATCH]
        selected = self.table_model.checked_mismatch_count
        good = counts[FileStatus.GOOD]
        renamed = counts[FileStatus.RENAMED]
        protected = (
            counts[FileStatus.TEXT]
            + counts[FileStatus.BINARY]
            + counts[FileStatus.EMPTY]
        )
        skipped_unknown = counts[FileStatus.SKIPPED] + counts[FileStatus.UNKNOWN]
        errors = counts[FileStatus.ERROR]

        parts = [f"{total:,} files"]
        if mismatches > 0:
            parts.append(f"{mismatches:,} Mismatch ({selected:,} selected)")
        else:
            parts.append("0 Mismatch")
        if renamed > 0:
            parts.append(f"{renamed:,} Renamed")
        if good > 0:
            parts.append(f"{good:,} Good")
        if protected > 0:
            parts.append(f"{protected:,} Protected")
        if skipped_unknown > 0:
            parts.append(f"{skipped_unknown:,} Skipped/Unknown")
        if errors > 0:
            parts.append(f"{errors:,} Error")
        return " | ".join(parts)

    def _update_analyzed_summary_text(self) -> None:
        self.progress_bar.setFormat(self._build_summary_string())

    def _start_renaming(self) -> None:
        if not self._is_directory_accessible():
            return

        tasks = [
            RenameTask(row=row, filepath=item.filepath, true_ext=item.true_ext)
            for row, item in enumerate(self.table_model.files)
            if item.status == FileStatus.MISMATCH and item.checked and item.true_ext
        ]
        if not tasks:
            return

        file_word = "file" if len(tasks) == 1 else "files"
        reply = QtWidgets.QMessageBox.question(
            self,
            "Confirm Renaming",
            f"Are you sure you want to fix extensions for {len(tasks):,} {file_word}?",
            QtWidgets.QMessageBox.StandardButton.Yes
            | QtWidgets.QMessageBox.StandardButton.No,
        )
        if reply != QtWidgets.QMessageBox.StandardButton.Yes:
            return

        self._suspend_live_sorting(disable_view_sort=False)
        self._apply_ui_state(AppState.RENAMING)

        self.progress_bar.setMaximum(len(tasks))
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat("Renaming files... %p% (%v / %m)")

        self.renamer_thread = RenamerThread(tasks, parent=self)
        self.renamer_thread.file_renamed.connect(self.table_model.rename_file)
        self.renamer_thread.file_skipped.connect(self.table_model.skip_file)
        self.renamer_thread.file_failed.connect(self.table_model.fail_file)
        self.renamer_thread.progress_updated.connect(self._update_progress)
        self.renamer_thread.conflict_detected.connect(self._handle_conflict)
        self.renamer_thread.rename_finished.connect(self._on_renaming_finished)
        self.renamer_thread.start()

    def _handle_conflict(self, request: ConflictRequest) -> None:
        if self._state != AppState.RENAMING:
            request.resolve(request.response)
            return

        dialog = ConflictDialog(
            original_path=request.original_path,
            new_path=request.target_path,
            suggested_append_path=request.suggested_append_path,
            target_is_dir=request.target_is_dir,
            parent=self,
        )
        dialog.exec()
        request.resolve(dialog.response)

    def _on_renaming_finished(self, cancelled: bool, errors: list[str]) -> None:
        self._restore_live_sorting()
        self._resize_fixed_columns()
        self._apply_ui_state(AppState.ANALYZED)

        if cancelled:
            self.progress_bar.setFormat(
                f"Rename cancelled — {self._build_summary_string()}"
            )
        else:
            self.progress_bar.setMaximum(100)
            self.progress_bar.setValue(100)
            self.progress_bar.setFormat(
                f"Rename complete — {self._build_summary_string()}"
            )

        if errors:
            preview = "\n".join(errors[:10])
            more = (
                f"\n...and {len(errors) - 10} more errors."
                if len(errors) > 10
                else ""
            )
            self._show_error(
                f"Failed to rename {len(errors)} file(s):\n\n{preview}{more}"
            )

    def _show_table_context_menu(self, pos: QtCore.QPoint) -> None:
        proxy_index = self.table_view.indexAt(pos)
        if not proxy_index.isValid():
            return
        source_index = self.proxy_model.mapToSource(proxy_index)
        row = source_index.row()
        if not (0 <= row < len(self.table_model.files)):
            return

        item = self.table_model.files[row]
        menu = QtWidgets.QMenu(self)

        act_open_file = menu.addAction(themed_icon("document-open"), "Open File")
        act_open_dir = menu.addAction(
            themed_icon("folder-open"), "Open Containing Folder"
        )
        menu.addSeparator()
        act_copy_path = menu.addAction(themed_icon("edit-copy"), "Copy Full Path")

        chosen = menu.exec(self.table_view.viewport().mapToGlobal(pos))
        if chosen == act_open_file:
            QtGui.QDesktopServices.openUrl(
                QtCore.QUrl.fromLocalFile(str(item.filepath))
            )
        elif chosen == act_open_dir:
            QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(item.path))
        elif chosen == act_copy_path:
            clipboard = QtWidgets.QApplication.clipboard()
            if clipboard is not None:
                clipboard.setText(str(item.filepath))

    def _update_progress(self, current: int, total: int) -> None:
        self.progress_bar.setMaximum(max(1, total))
        self.progress_bar.setValue(current)

    def _show_error(self, message: str) -> None:
        QtWidgets.QMessageBox.warning(self, "Warning", message)

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        self._settings.setValue("window/geometry", self.saveGeometry())
        self._save_options()

        if self.discovery_thread and self.discovery_thread.isRunning():
            self.discovery_thread.stop()
            self.discovery_thread.wait()
        if self.scanner_manager and self.scanner_manager.is_running:
            self.scanner_manager.stop(wait=True)
        if self.renamer_thread and self.renamer_thread.isRunning():
            self.renamer_thread.stop()
            self.renamer_thread.wait()
        event.accept()
