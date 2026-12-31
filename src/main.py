"""Application entrypoint configuring Qt/KDE integration, resources, and MainWindow."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import sys

# Ensure `src` is importable whether invoked as `python src/main.py` or `python -m src.main`.
_SRC_DIR = Path(__file__).resolve().parent
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))


def _configure_linux_platform_theme() -> None:
    """Enables XDG Desktop Portal integration on Linux only when Qt lacks a native KDE plugin.

    Standalone PyPI PySide6 wheels and frozen PyInstaller AppImages bundle their own Qt
    plugins (`libqgtk3.so`, `libqxdgdesktopportal.so`) without the distro's
    `KDEPlasmaPlatformTheme6.so`. In those builds, setting `QT_QPA_PLATFORMTHEME=xdgdesktopportal`
    provides native KDE portal file dialogs and dark/light color schemes. Conversely, in
    Flatpak (`org.kde.Platform`) or system-packaged PySide6 where a native KDE platform theme
    plugin exists, leaving `QT_QPA_PLATFORMTHEME` unset lets Qt load full native Breeze styling.
    """
    if not sys.platform.startswith("linux") or "QT_QPA_PLATFORMTHEME" in os.environ:
        return
    if os.environ.get("QT_QPA_PLATFORM") == "offscreen" or not os.environ.get(
        "DBUS_SESSION_BUS_ADDRESS"
    ):
        return

    if getattr(sys, "frozen", False):
        os.environ["QT_QPA_PLATFORMTHEME"] = "xdgdesktopportal"
        return

    spec = importlib.util.find_spec("PySide6")
    if spec and spec.submodule_search_locations:
        bundled_themes_dir = (
            Path(spec.submodule_search_locations[0]) / "Qt" / "plugins" / "platformthemes"
        )
        if bundled_themes_dir.is_dir():
            has_kde_plugin = any(
                "kde" in p.name.lower() for p in bundled_themes_dir.iterdir()
            )
            if not has_kde_plugin:
                os.environ["QT_QPA_PLATFORMTHEME"] = "xdgdesktopportal"


_configure_linux_platform_theme()

from PySide6.QtGui import QIcon  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from ui.main_window import MainWindow  # noqa: E402
from ui.theme import configure_icon_theme  # noqa: E402

APP_ID = "io.github.khasmodai.FileExtensionFixer"


def get_resource_path(relative_path: str | Path) -> Path:
    """Resolves bundled resource paths in both source checkouts and PyInstaller builds."""
    base_path = Path(getattr(sys, "_MEIPASS", _SRC_DIR))
    return base_path / relative_path


def main() -> int:
    app = QApplication(sys.argv)
    app.setOrganizationName("khasmodai")
    app.setApplicationName("FileExtensionFixer")
    app.setApplicationDisplayName("File Extension Fixer")
    app.setDesktopFileName(APP_ID)

    configure_icon_theme(app)

    icon_path = get_resource_path(Path("assets") / "icon.svg")
    if icon_path.is_file():
        app.setWindowIcon(QIcon(str(icon_path)))

    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
