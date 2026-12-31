"""Tests for KDE Plasma toolbar style/theme helpers, dialogs, and MainWindow state machine."""

from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PySide6 import QtCore, QtGui, QtWidgets  # noqa: E402

from ui.conflict_dialog import ConflictDialog  # noqa: E402
from ui.main_window import AppState, MainWindow  # noqa: E402
from ui.theme import (  # noqa: E402
    configure_icon_theme,
    read_kdeglobals_value,
    resolve_toolbar_button_style,
    themed_icon,
    wrap_high_contrast_icon,
)


class TestUiAndTheme(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        configure_icon_theme(cls.app)

    def test_kdeglobals_parsing_and_toolbar_style_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "kdeglobals"
            cfg.write_text(
                "[$Version]\n"
                "update_info=file.upd:1\n\n"
                "[Icons]\n"
                "Theme=breeze-dark\n\n"
                "[Toolbar style]\n"
                "ToolButtonStyle[$i]=TextBesideIcon\n",
                encoding="utf-8",
            )
            self.assertEqual(
                read_kdeglobals_value("Icons", "Theme", config_paths=[cfg]),
                "breeze-dark",
            )
            self.assertEqual(
                resolve_toolbar_button_style(self.app, config_paths=[cfg]),
                QtCore.Qt.ToolButtonStyle.ToolButtonTextBesideIcon,
            )

            # Empty / missing config falls back to TextUnderIcon ("ribbon-like" layout)
            missing = Path(tmp) / "nonexistent"
            self.assertEqual(
                resolve_toolbar_button_style(self.app, config_paths=[missing]),
                QtCore.Qt.ToolButtonStyle.ToolButtonTextUnderIcon,
            )

    def test_themed_icon_always_returns_non_null_icon(self) -> None:
        for name in (
            "document-open-folder",
            "view-refresh",
            "configure",
            "view-filter",
            "edit-select-all",
            "edit-find",
            "edit-rename",
            "process-stop",
        ):
            icon = themed_icon(name)
            self.assertFalse(icon.isNull(), f"Icon {name} should not be null")

    def test_high_contrast_icon_engine_dark_on_light_and_light_on_dark(self) -> None:
        original_palette = self.app.palette()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                white_svg = Path(tmp) / "white_glyph.svg"
                white_svg.write_bytes(
                    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 22 22">'
                    b'<rect x="4" y="4" width="14" height="14" fill="#fcfcfc"/></svg>'
                )
                icon, _engine = wrap_high_contrast_icon(QtGui.QIcon(str(white_svg)))

                # On a light palette, even a pure-white source SVG must render dark
                self.app.setPalette(QtGui.QPalette(QtGui.QColor("#f5f5f5")))
                light_img = icon.pixmap(QtCore.QSize(22, 22)).toImage()
                self.assertLess(light_img.pixelColor(11, 11).lightness(), 45)

                # On a dark palette, the same QIcon must dynamically render bright
                self.app.setPalette(QtGui.QPalette(QtGui.QColor("#1e1e2e")))
                dark_img = icon.pixmap(QtCore.QSize(22, 22)).toImage()
                self.assertGreater(dark_img.pixelColor(11, 11).lightness(), 220)
        finally:
            self.app.setPalette(original_palette)

    def test_conflict_dialog_disables_overwrite_for_directory(self) -> None:
        dlg = ConflictDialog(
            original_path="/tmp/test.bin",
            new_path="/tmp/test.jpg",
            target_is_dir=True,
        )
        buttons = {btn.text(): btn for btn in dlg.findChildren(QtWidgets.QPushButton)}
        self.assertFalse(buttons["Overwrite"].isEnabled())
        self.assertFalse(buttons["Overwrite all"].isEnabled())
        self.assertTrue(buttons["Keep both (auto-number)"].isEnabled())
        self.assertTrue(buttons["Cancel rename"].isEnabled())

    def test_main_window_toolbar_and_state_machine(self) -> None:
        win = MainWindow()
        self.assertIsNotNone(win.toolbar)
        self.assertTrue(win.act_select_dir.isEnabled())
        self.assertTrue(win.act_options.isEnabled())
        self.assertFalse(win.act_refresh.isEnabled())
        self.assertFalse(win.act_compare.isEnabled())
        self.assertFalse(win.act_rename.isEnabled())
        self.assertFalse(win.act_cancel.isEnabled())

        # Transition to COMPARING: action controls lock and Cancel enables
        win._apply_ui_state(AppState.COMPARING)
        self.assertFalse(win.act_select_dir.isEnabled())
        self.assertFalse(win.act_options.isEnabled())
        self.assertFalse(win.act_rename.isEnabled())
        self.assertTrue(win.act_cancel.isEnabled())

        win.close()


if __name__ == "__main__":
    unittest.main()
