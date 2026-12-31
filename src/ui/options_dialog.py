"""Scanner configuration dialog."""

from __future__ import annotations

import os

from PySide6 import QtWidgets


def get_default_thread_count() -> int:
    return max(1, os.cpu_count() or 4)


class OptionsDialog(QtWidgets.QDialog):
    """Modal dialog allowing the user to configure discovery and magic-scan behavior."""

    def __init__(
        self,
        current_options: dict[str, bool | int],
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Scanner Options")
        self.setModal(True)

        max_threads = get_default_thread_count()

        self.recursive_cb = QtWidgets.QCheckBox("Recursive directory search")
        self.recursive_cb.setChecked(bool(current_options.get("recursive", True)))

        self.hidden_cb = QtWidgets.QCheckBox("Process hidden files and folders")
        self.hidden_cb.setChecked(bool(current_options.get("process_hidden", False)))

        self.symlinks_cb = QtWidgets.QCheckBox("Process symlinks (renames link, not target)")
        self.symlinks_cb.setChecked(bool(current_options.get("process_symlinks", False)))

        self.threads_spinbox = QtWidgets.QSpinBox()
        self.threads_spinbox.setMinimum(1)
        self.threads_spinbox.setMaximum(max_threads)
        requested_threads = int(current_options.get("threads", max_threads))
        self.threads_spinbox.setValue(max(1, min(requested_threads, max_threads)))

        form_layout = QtWidgets.QFormLayout()
        form_layout.addRow("Worker threads:", self.threads_spinbox)

        button_box = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        button_box.accepted.connect(self.accept)
        button_box.rejected.connect(self.reject)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(10)
        layout.addWidget(self.recursive_cb)
        layout.addWidget(self.hidden_cb)
        layout.addWidget(self.symlinks_cb)
        layout.addLayout(form_layout)
        layout.addWidget(button_box)
        layout.setSizeConstraint(QtWidgets.QLayout.SizeConstraint.SetFixedSize)

    def get_options(self) -> dict[str, bool | int]:
        return {
            "recursive": self.recursive_cb.isChecked(),
            "process_hidden": self.hidden_cb.isChecked(),
            "process_symlinks": self.symlinks_cb.isChecked(),
            "threads": self.threads_spinbox.value(),
        }
