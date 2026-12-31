"""KDE Plasma & XDG desktop integration for toolbar styles and high-contrast themed icons."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6 import QtCore, QtGui, QtWidgets

# High-contrast foreground colors for light vs. dark UI backgrounds.
_LIGHT_BG_ICON_HEX = "#181a1d"  # Deep charcoal for light themes
_DARK_BG_ICON_HEX = "#f4f6f9"   # Crisp near-white for dark themes
_DISABLED_ALPHA = 95            # ~37% opacity for disabled controls

# Minimal monochrome 22x22 Breeze-style fallback SVG paths used only if no XDG/Breeze
# icon theme is installed on the host system.
_FALLBACK_PATHS: dict[str, str] = {
    "document-open-folder": "M3 4v14h16V7h-8L9 5H3zm1 1h4.586l2 2H18v1H9.586l-2 2H4V5zm0 6h4l2-2h8v8H4v-6z",
    "view-refresh": "M11 4a7 7 0 0 0-6.93 6h1.02A6 6 0 0 1 16.2 8H13v1h5V4h-1v3.2A7 7 0 0 0 11 4zm5.91 8a6 6 0 0 1-11.11 2H9v-1H4v5h1v-3.2A7 7 0 0 0 17.93 12h-1.02z",
    "configure": "M9.5 3l-.4 2.1a6.2 6.2 0 0 0-1.6.9L5.5 5.3 4 7.9l1.7 1.4a6.5 6.5 0 0 0 0 1.8L4 12.5l1.5 2.6 2-.7c.5.4 1 .7 1.6.9l.4 2.1h3l.4-2.1c.6-.2 1.1-.5 1.6-.9l2 .7 1.5-2.6-1.7-1.4a6.5 6.5 0 0 0 0-1.8L18 7.9l-1.5-2.6-2 .7a6.2 6.2 0 0 0-1.6-.9L12.5 3h-3zM11 8a3 3 0 1 1 0 6 3 3 0 0 1 0-6z",
    "view-filter": "M4 4l5.5 7v6l3 2v-8L18 4H4zm1.9 1h10.2L11.5 10.8V17l-1-.7v-5.5L5.9 5z",
    "edit-select-all": "M4 4h4v1H5v3H4V4zm10 0h4v4h-1V5h-3V4zM7 7h8v8H7V7zm-3 7h1v3h3v1H4v-4zm13 0h1v4h-4v-1h3v-3z",
    "edit-select-none": "M4 4h14v14H4V4zm1 1v12h12V5H5zm2.7 2l3.3 3.3L14.3 7l.7.7-3.3 3.3 3.3 3.3-.7.7-3.3-3.3-3.3 3.3-.7-.7 3.3-3.3L7 7.7l.7-.7z",
    "edit-select-invert": "M4 4h14v14H4V4zm1 1v12h6V5H5z",
    "edit-find": "M9.5 3a6.5 6.5 0 1 0 4.17 11.48l4.42 4.42.71-.71-4.42-4.42A6.5 6.5 0 0 0 9.5 3zm0 1a5.5 5.5 0 1 1 0 11 5.5 5.5 0 0 1 0-11z",
    "edit-rename": "M14.3 3L4 13.3V18h4.7L19 7.7 14.3 3zm0 1.4l3.3 3.3-1.6 1.6-3.3-3.3 1.6-1.6zM11.9 6.8l3.3 3.3-7 7H4.9v-3.3l7-7z",
    "process-stop": "M11 3a8 8 0 1 0 0 16 8 8 0 0 0 0-16zm0 1a7 7 0 1 1 0 14 7 7 0 0 1 0-14zM7.7 7l-.7.7 3.3 3.3L7 14.3l.7.7 3.3-3.3 3.3 3.3.7-.7-3.3-3.3L15 7.7l-.7-.7-3.3 3.3L7.7 7z",
    "document-open": "M5 3v16h12V7l-4-4H5zm1 1h6v4h4v10H6V4zm7 .7L15.3 7H13V4.7z",
    "folder-open": "M3 4v14h16V7h-8L9 5H3zm1 1h4.6l2 2H18v10H4V5z",
    "edit-copy": "M5 3v13h3v3h9V7l-4-4H5zm1 1h6v3h1V6h.3L16 8.7V18H9v-2h4V7l-3-3H6v11H6V4z",
}


class HighContrastIconEngine(QtGui.QIconEngine):
    """Dynamic vector-preserving `QIconEngine` that recolors glyphs for maximum theme contrast.

    Standalone Qt/PySide6 (`QSvgIconEngine`) does not run KDE's `KIconLoader` stylesheet
    injection, causing dark-theme SVGs (`#fcfcfc`) to appear nearly invisible if the window
    uses a light palette (and vice versa). This engine rasterizes the underlying SVG/theme
    icon at the exact requested HiDPI `scale` and tints its alpha silhouette dynamically
    based on the live `QApplication` palette.
    """

    def __init__(self, base_icon: QtGui.QIcon) -> None:
        super().__init__()
        self._base = base_icon
        self._cache: dict[tuple[int, int, int, int, int, int], QtGui.QPixmap] = {}

    def clone(self) -> QtGui.QIconEngine:
        return HighContrastIconEngine(self._base)

    def actualSize(
        self,
        size: QtCore.QSize,
        mode: QtGui.QIcon.Mode,
        state: QtGui.QIcon.State,
    ) -> QtCore.QSize:
        return self._base.actualSize(size, mode, state)

    @staticmethod
    def _target_color(mode: QtGui.QIcon.Mode) -> QtGui.QColor:
        qapp = QtWidgets.QApplication.instance()
        if isinstance(qapp, QtWidgets.QApplication):
            palette = qapp.palette()
            if mode == QtGui.QIcon.Mode.Selected:
                hl_lightness = palette.color(
                    QtGui.QPalette.ColorGroup.Active,
                    QtGui.QPalette.ColorRole.Highlight,
                ).lightness()
                is_dark_bg = hl_lightness < 140
            else:
                win_lightness = palette.color(
                    QtGui.QPalette.ColorGroup.Active,
                    QtGui.QPalette.ColorRole.Window,
                ).lightness()
                is_dark_bg = win_lightness < 128
        else:
            is_dark_bg = False

        color = QtGui.QColor(_DARK_BG_ICON_HEX if is_dark_bg else _LIGHT_BG_ICON_HEX)
        if mode == QtGui.QIcon.Mode.Disabled:
            color.setAlpha(_DISABLED_ALPHA)
        return color

    def pixmap(
        self,
        size: QtCore.QSize,
        mode: QtGui.QIcon.Mode,
        state: QtGui.QIcon.State,
    ) -> QtGui.QPixmap:
        return self.scaledPixmap(size, mode, state, 1.0)

    def scaledPixmap(
        self,
        size: QtCore.QSize,
        mode: QtGui.QIcon.Mode,
        state: QtGui.QIcon.State,
        scale: float,
    ) -> QtGui.QPixmap:
        if size.isEmpty():
            return QtGui.QPixmap()

        effective_scale = max(1.0, float(scale))
        color = self._target_color(mode)
        cache_key = (
            size.width(),
            size.height(),
            int(round(effective_scale * 100)),
            mode.value,
            state.value,
            color.rgba(),
        )
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached

        # Query the base icon in Normal mode so Qt does not apply a washed-out gray wash
        # before we apply our crisp palette-matched color and alpha.
        src = self._base.pixmap(size, effective_scale, QtGui.QIcon.Mode.Normal, state)
        if src.isNull():
            return src

        tinted = QtGui.QPixmap(src.size())
        tinted.setDevicePixelRatio(src.devicePixelRatio())
        tinted.fill(QtCore.Qt.GlobalColor.transparent)

        painter = QtGui.QPainter(tinted)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.drawPixmap(0, 0, src)
        painter.setCompositionMode(
            QtGui.QPainter.CompositionMode.CompositionMode_SourceIn
        )
        painter.fillRect(QtCore.QRect(0, 0, src.width(), src.height()), color)
        painter.end()

        # Bound per-icon cache size while keeping all active states/scales hot.
        if len(self._cache) >= 24:
            self._cache.clear()
        self._cache[cache_key] = tinted
        return tinted

    def paint(
        self,
        painter: QtGui.QPainter,
        rect: QtCore.QRect,
        mode: QtGui.QIcon.Mode,
        state: QtGui.QIcon.State,
    ) -> None:
        device = painter.device()
        dpr = device.devicePixelRatioF() if device is not None else 1.0
        px = self.scaledPixmap(rect.size(), mode, state, dpr)
        if not px.isNull():
            painter.drawPixmap(rect, px)


# Keep Python references to custom QIconEngine instances alive alongside cached QIcons.
_ICON_CACHE: dict[tuple[str, ...], tuple[QtGui.QIcon, HighContrastIconEngine]] = {}


def _kdeglobals_candidates() -> list[Path]:
    """Returns candidate `kdeglobals` config file paths ordered from user to system."""
    candidates: list[Path] = []
    xdg_config_home = os.environ.get("XDG_CONFIG_HOME")
    if xdg_config_home:
        candidates.append(Path(xdg_config_home) / "kdeglobals")
    else:
        candidates.append(Path.home() / ".config" / "kdeglobals")

    xdg_config_dirs = os.environ.get("XDG_CONFIG_DIRS", "/etc/xdg")
    for directory in xdg_config_dirs.split(":"):
        if directory.strip():
            candidates.append(Path(directory.strip()) / "kdeglobals")
    return candidates


def read_kdeglobals_value(
    section: str,
    key: str,
    config_paths: list[Path] | None = None,
) -> str | None:
    """Reads a single value from KDE's `kdeglobals` safely without failing on KDE INI extensions."""
    paths = config_paths if config_paths is not None else _kdeglobals_candidates()
    target_header = f"[{section}]".lower()
    target_key = key.lower()

    for path in paths:
        try:
            if not path.is_file():
                continue
            in_section = False
            with path.open("r", encoding="utf-8", errors="replace") as handle:
                for raw_line in handle:
                    line = raw_line.strip()
                    if not line or line.startswith("#") or line.startswith(";"):
                        continue
                    if line.startswith("[") and line.endswith("]"):
                        in_section = line.lower() == target_header
                        continue
                    if in_section and "=" in line:
                        k_part, v_part = line.split("=", 1)
                        clean_key = k_part.split("[", 1)[0].strip().lower()
                        if clean_key == target_key:
                            return v_part.strip()
        except OSError:
            continue
    return None


def parse_kde_toolbutton_style(raw_value: str | None) -> QtCore.Qt.ToolButtonStyle | None:
    """Maps KDE `ToolButtonStyle` config strings to `Qt.ToolButtonStyle`."""
    if not raw_value:
        return None
    normalized = raw_value.strip().lower().replace("-", "").replace("_", "")
    mapping = {
        "textundericon": QtCore.Qt.ToolButtonStyle.ToolButtonTextUnderIcon,
        "textbesideicon": QtCore.Qt.ToolButtonStyle.ToolButtonTextBesideIcon,
        "textonly": QtCore.Qt.ToolButtonStyle.ToolButtonTextOnly,
        "icononly": QtCore.Qt.ToolButtonStyle.ToolButtonIconOnly,
        "notext": QtCore.Qt.ToolButtonStyle.ToolButtonIconOnly,
    }
    return mapping.get(normalized)


def resolve_toolbar_button_style(
    app: QtWidgets.QApplication | None = None,
    config_paths: list[Path] | None = None,
) -> QtCore.Qt.ToolButtonStyle:
    """Determines the toolbar button style:

    1. Explicit user/system setting in KDE Plasma's `kdeglobals` (`[Toolbar style]` -> `ToolButtonStyle`).
    2. Native KDE widget style hint (`SH_ToolButtonStyle`) when Breeze/Oxygen style is active.
    3. Fallback default: `ToolButtonTextUnderIcon` (icons with text underneath).
    """
    for section in ("Toolbar style", "MainToolbarIcons"):
        kde_val = read_kdeglobals_value(section, "ToolButtonStyle", config_paths=config_paths)
        parsed = parse_kde_toolbutton_style(kde_val)
        if parsed is not None:
            return parsed

    qapp = app or QtWidgets.QApplication.instance()
    if isinstance(qapp, QtWidgets.QApplication):
        style = qapp.style()
        style_name = style.objectName().lower() if style else ""
        if any(kde_style in style_name for kde_style in ("breeze", "oxygen", "lightly", "klassy")):
            hint = style.styleHint(QtWidgets.QStyle.StyleHint.SH_ToolButtonStyle)
            return QtCore.Qt.ToolButtonStyle(hint)

    return QtCore.Qt.ToolButtonStyle.ToolButtonTextUnderIcon


def _match_theme_polarity(
    theme_name: str,
    is_dark_window: bool,
    theme_exists_fn,
) -> str:
    """Aligns a `-dark` / `-light` icon theme variant with the actual Qt window lightness."""
    lower = theme_name.lower()
    if not is_dark_window and (lower.endswith("-dark") or lower.endswith("_dark")):
        stem = theme_name[:-5]
        for candidate in (f"{stem}-light", f"{stem}_light", f"{stem}-Light", stem):
            if theme_exists_fn(candidate):
                return candidate
    elif is_dark_window and not (lower.endswith("-dark") or lower.endswith("_dark")):
        base = theme_name[:-6] if (lower.endswith("-light") or lower.endswith("_light")) else theme_name
        for candidate in (f"{base}-dark", f"{base}_dark", f"{base}-Dark"):
            if theme_exists_fn(candidate):
                return candidate
    return theme_name


def configure_icon_theme(app: QtWidgets.QApplication | None = None) -> None:
    """Ensures XDG icon search paths and polarity-matched Plasma/Breeze icon themes are active."""
    search_paths = list(QtGui.QIcon.themeSearchPaths())

    candidate_dirs: list[Path] = []
    xdg_data_home = os.environ.get("XDG_DATA_HOME")
    if xdg_data_home:
        candidate_dirs.append(Path(xdg_data_home) / "icons")
    else:
        candidate_dirs.append(Path.home() / ".local" / "share" / "icons")
    candidate_dirs.append(Path.home() / ".icons")

    xdg_data_dirs = os.environ.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share")
    for data_dir in xdg_data_dirs.split(":"):
        if data_dir.strip():
            candidate_dirs.append(Path(data_dir.strip()) / "icons")

    candidate_dirs.extend([
        Path("/app/share/icons"),
        Path("/usr/local/share/icons"),
        Path("/usr/share/icons"),
    ])

    existing_theme_roots: list[Path] = []
    for icon_dir in candidate_dirs:
        try:
            if icon_dir.is_dir():
                existing_theme_roots.append(icon_dir)
                dir_str = str(icon_dir)
                if dir_str not in search_paths:
                    search_paths.append(dir_str)
        except OSError:
            continue

    QtGui.QIcon.setThemeSearchPaths(search_paths)

    qapp = app or QtWidgets.QApplication.instance()
    is_dark = False
    if isinstance(qapp, QtWidgets.QApplication):
        is_dark = qapp.palette().color(QtGui.QPalette.ColorRole.Window).lightness() < 128

    def theme_exists(theme_name: str) -> bool:
        return any((root / theme_name).is_dir() for root in existing_theme_roots)

    breeze_variant = "breeze-dark" if (is_dark and theme_exists("breeze-dark")) else "breeze"
    if theme_exists(breeze_variant):
        QtGui.QIcon.setFallbackThemeName(breeze_variant)
    elif theme_exists("breeze"):
        QtGui.QIcon.setFallbackThemeName("breeze")

    current_theme = QtGui.QIcon.themeName()
    if not current_theme or current_theme == "hicolor":
        kde_icon_theme = read_kdeglobals_value("Icons", "Theme")
        if kde_icon_theme and theme_exists(kde_icon_theme):
            QtGui.QIcon.setThemeName(
                _match_theme_polarity(kde_icon_theme, is_dark, theme_exists)
            )
        elif theme_exists(breeze_variant):
            QtGui.QIcon.setThemeName(breeze_variant)
        elif theme_exists("breeze"):
            QtGui.QIcon.setThemeName("breeze")
    else:
        aligned = _match_theme_polarity(current_theme, is_dark, theme_exists)
        if aligned != current_theme:
            QtGui.QIcon.setThemeName(aligned)


def _build_raw_fallback_icon(primary_name: str) -> QtGui.QIcon:
    path_data = _FALLBACK_PATHS.get(primary_name)
    if not path_data:
        return QtGui.QIcon()

    icon = QtGui.QIcon()
    for px_size in (16, 22, 32, 44, 64):
        svg_bytes = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 22 22" '
            f'width="{px_size}" height="{px_size}">'
            f'<path fill="#000000" d="{path_data}"/></svg>'
        ).encode("utf-8")
        pixmap = QtGui.QPixmap()
        if pixmap.loadFromData(svg_bytes, "SVG"):
            icon.addPixmap(pixmap, QtGui.QIcon.Mode.Normal)
    return icon


def wrap_high_contrast_icon(base_icon: QtGui.QIcon) -> tuple[QtGui.QIcon, HighContrastIconEngine]:
    """Wraps any monochrome/symbolic `QIcon` in `HighContrastIconEngine`."""
    engine = HighContrastIconEngine(base_icon)
    return QtGui.QIcon(engine), engine


def themed_icon(*icon_names: str) -> QtGui.QIcon:
    """Loads the first available theme/Breeze icon and guarantees high dark/light contrast."""
    if not icon_names:
        return QtGui.QIcon()

    cached = _ICON_CACHE.get(icon_names)
    if cached is not None:
        return cached[0]

    raw_icon = QtGui.QIcon()
    for name in icon_names:
        candidate = QtGui.QIcon.fromTheme(name)
        if not candidate.isNull():
            raw_icon = candidate
            break

    if raw_icon.isNull():
        raw_icon = _build_raw_fallback_icon(icon_names[0])
    if raw_icon.isNull():
        return raw_icon

    wrapped_icon, engine = wrap_high_contrast_icon(raw_icon)
    _ICON_CACHE[icon_names] = (wrapped_icon, engine)
    return wrapped_icon
