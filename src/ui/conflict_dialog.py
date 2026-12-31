"""Interactive file rename conflict resolution dialog."""

from __future__ import annotations

from pathlib import Path

from PySide6 import QtCore, QtWidgets

from core.renamer import ConflictResponse, get_appended_path
from ui.theme import themed_icon


class ConflictDialog(QtWidgets.QDialog):
    """Prompts the user when renaming a file would collide with an existing path."""

    def __init__(
        self,
        original_path: str | Path,
        new_path: str | Path,
        suggested_append_path: str | Path | None = None,
        target_is_dir: bool = False,
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("File Conflict")
        self.setModal(True)

        self.response: ConflictResponse = ConflictResponse.SKIP

        orig = Path(original_path)
        target = Path(new_path)
        append_preview = (
            Path(suggested_append_path)
            if suggested_append_path is not None
            else get_appended_path(target)
        )

        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(12)

        target_kind = "an existing directory" if target_is_dir else "an existing file"
        info_text = (
            f"Renaming would collide with {target_kind}:\n\n"
            f"Source: {orig}\n"
            f"Target: {target}\n"
            f"Keep both preview: {append_preview.name}\n\n"
            f"How would you like to resolve this conflict?"
        )
        label = QtWidgets.QLabel(info_text)
        label.setWordWrap(True)
        label.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(label)

        grid = QtWidgets.QGridLayout()
        grid.setSpacing(8)

        btn_skip = QtWidgets.QPushButton("Skip")
        btn_append = QtWidgets.QPushButton("Keep both (auto-number)")
        btn_overwrite = QtWidgets.QPushButton("Overwrite")

        btn_skip_all = QtWidgets.QPushButton("Skip all")
        btn_append_all = QtWidgets.QPushButton("Keep both for all")
        btn_overwrite_all = QtWidgets.QPushButton("Overwrite all")

        if target_is_dir:
            tooltip = "Cannot overwrite a directory with a file."
            btn_overwrite.setEnabled(False)
            btn_overwrite.setToolTip(tooltip)
            btn_overwrite_all.setEnabled(False)
            btn_overwrite_all.setToolTip(tooltip)

        btn_skip.setDefault(True)
        btn_skip.setFocus()

        btn_skip.clicked.connect(lambda: self._finish(ConflictResponse.SKIP))
        btn_append.clicked.connect(lambda: self._finish(ConflictResponse.APPEND))
        btn_overwrite.clicked.connect(lambda: self._finish(ConflictResponse.OVERWRITE))

        btn_skip_all.clicked.connect(lambda: self._finish(ConflictResponse.SKIP_ALL))
        btn_append_all.clicked.connect(lambda: self._finish(ConflictResponse.APPEND_ALL))
        btn_overwrite_all.clicked.connect(lambda: self._finish(ConflictResponse.OVERWRITE_ALL))

        grid.addWidget(btn_skip, 0, 0)
        grid.addWidget(btn_append, 0, 1)
        grid.addWidget(btn_overwrite, 0, 2)

        grid.addWidget(btn_skip_all, 1, 0)
        grid.addWidget(btn_append_all, 1, 1)
        grid.addWidget(btn_overwrite_all, 1, 2)

        layout.addLayout(grid)

        separator = QtWidgets.QFrame()
        separator.setFrameShape(QtWidgets.QFrame.Shape.HLine)
        separator.setFrameShadow(QtWidgets.QFrame.Shadow.Sunken)
        layout.addWidget(separator)

        bottom_row = QtWidgets.QHBoxLayout()
        bottom_row.addStretch(1)
        btn_cancel_batch = QtWidgets.QPushButton(
            themed_icon("process-stop", "dialog-cancel"),
            "Cancel rename",
        )
        btn_cancel_batch.setToolTip("Abort the remaining batch rename operation.")
        btn_cancel_batch.clicked.connect(lambda: self._finish(ConflictResponse.CANCEL))
        bottom_row.addWidget(btn_cancel_batch)
        layout.addLayout(bottom_row)

        layout.setSizeConstraint(QtWidgets.QLayout.SizeConstraint.SetFixedSize)

    def _finish(self, response: ConflictResponse) -> None:
        self.response = response
        self.accept()
