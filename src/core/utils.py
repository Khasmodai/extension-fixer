"""MIME type resolution, extension equivalence, and path extension utilities."""

from __future__ import annotations

import mimetypes
from pathlib import Path

# Initialize standard library mimetypes database once at import time.
mimetypes.init()

# Empty / zero-byte file MIME types reported by libmagic.
EMPTY_MIMES: frozenset[str] = frozenset({
    "inode/x-empty",
    "application/x-empty",
})

# Generic binary / native executable MIME types whose extensions are context-dependent
# or conventionally omitted on Unix/Linux.
GENERIC_BINARY_MIMES: frozenset[str] = frozenset({
    "application/octet-stream",
    "application/x-executable",
    "application/x-pie-executable",
    "application/x-sharedlib",
    "application/x-object",
    "application/x-coredump",
    "application/x-mach-binary",
})

# Generic plain-text MIME types whose extensions vary arbitrarily (.txt, .log, .conf, etc.).
PLAIN_TEXT_MIMES: frozenset[str] = frozenset({
    "text/plain",
})

# Weak token-based source-code text heuristics in libmagic that frequently misfire on
# ordinary plain-text files (e.g. logs or notes containing "class", "/*", or "#include").
# If a file already has one of the matching extensions, it is considered GOOD; otherwise
# it is safely classified as protected TEXT rather than MISMATCH.
HEURISTIC_TEXT_MIMES: dict[str, frozenset[str]] = {
    "text/x-c": frozenset({".c", ".h", ".idc"}),
    "text/x-c++": frozenset({".cpp", ".cxx", ".cc", ".cp", ".c++", ".hpp", ".hxx", ".hh", ".h++", ".h", ".ino", ".ipp", ".tpp"}),
    "text/x-java": frozenset({".java", ".jav"}),
    "text/x-objective-c": frozenset({".m", ".mm", ".h"}),
    "text/x-objcsrc": frozenset({".m", ".mm", ".h"}),
    "text/x-asm": frozenset({".s", ".S", ".asm", ".nasm"}),
    "text/x-makefile": frozenset({".mk", ".mak", ".make"}),
    "text/troff": frozenset({".1", ".2", ".3", ".4", ".5", ".6", ".7", ".8", ".9", ".man", ".roff", ".tr", ".t"}),
    "text/x-fortran": frozenset({".f", ".for", ".f90", ".f95", ".f03", ".f08"}),
    "text/x-pascal": frozenset({".pas", ".pp", ".inc"}),
    "text/x-lisp": frozenset({".lisp", ".lsp", ".el", ".cl", ".scm"}),
    "text/x-m4": frozenset({".m4", ".ac"}),
    "text/x-algol68": frozenset({".a68"}),
    "text/x-bcpl": frozenset({".bcpl"}),
}

# Curated primary extension map for MIME types where standard mimetypes may be missing
# or return less-common aliases across platforms.
CUSTOM_MIME_MAP: dict[str, str] = {
    # Archives & compressed streams
    "application/epub+zip": ".epub",
    "application/gzip": ".gz",
    "application/x-gzip": ".gz",
    "application/java-archive": ".jar",
    "application/vnd.android.package-archive": ".apk",
    "application/vnd.comicbook+zip": ".cbz",
    "application/vnd.comicbook-rar": ".cbr",
    "application/vnd.debian.binary-package": ".deb",
    "application/vnd.rar": ".rar",
    "application/x-7z-compressed": ".7z",
    "application/x-apple-diskimage": ".dmg",
    "application/x-bittorrent": ".torrent",
    "application/x-brotli": ".br",
    "application/x-bzip2": ".bz2",
    "application/x-compress": ".z",
    "application/x-cpio": ".cpio",
    "application/x-iso9660-image": ".iso",
    "application/x-lz4": ".lz4",
    "application/x-lzip": ".lz",
    "application/x-lzma": ".lzma",
    "application/x-rar": ".rar",
    "application/x-rar-compressed": ".rar",
    "application/x-rpm": ".rpm",
    "application/x-tar": ".tar",
    "application/x-xz": ".xz",
    "application/x-zstd": ".zst",
    "application/zip": ".zip",
    "application/zstd": ".zst",
    # Documents & office suites
    "application/msword": ".doc",
    "application/pdf": ".pdf",
    "application/rtf": ".rtf",
    "text/rtf": ".rtf",
    "application/vnd.ms-excel": ".xls",
    "application/vnd.ms-powerpoint": ".ppt",
    "application/vnd.oasis.opendocument.graphics": ".odg",
    "application/vnd.oasis.opendocument.presentation": ".odp",
    "application/vnd.oasis.opendocument.spreadsheet": ".ods",
    "application/vnd.oasis.opendocument.text": ".odt",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "application/x-mobipocket-ebook": ".mobi",
    "image/vnd.djvu": ".djvu",
    # Windows/PE & WebAssembly binaries
    "application/vnd.microsoft.portable-executable": ".exe",
    "application/wasm": ".wasm",
    "application/x-bytecode.python": ".pyc",
    "application/x-dosexec": ".exe",
    "application/x-msi": ".msi",
    "text/x-bytecode.python": ".pyc",
    # Databases
    "application/vnd.sqlite3": ".sqlite",
    "application/x-sqlite3": ".sqlite",
    # Structured data, web & scripts
    "application/javascript": ".js",
    "application/json": ".json",
    "text/json": ".json",
    "application/x-shellscript": ".sh",
    "application/xml": ".xml",
    "application/yaml": ".yaml",
    "text/css": ".css",
    "text/csv": ".csv",
    "text/html": ".html",
    "text/javascript": ".js",
    "text/markdown": ".md",
    "text/plain": ".txt",
    "text/x-lua": ".lua",
    "text/x-perl": ".pl",
    "text/x-php": ".php",
    "text/x-python": ".py",
    "text/x-python3": ".py",
    "text/x-ruby": ".rb",
    "text/x-script.python": ".py",
    "text/x-shellscript": ".sh",
    "text/xml": ".xml",
    "text/yaml": ".yaml",
    # Audio
    "application/ogg": ".ogg",
    "audio/aac": ".aac",
    "audio/aiff": ".aiff",
    "audio/alac": ".alac",
    "audio/amr": ".amr",
    "audio/basic": ".au",
    "audio/flac": ".flac",
    "audio/midi": ".midi",
    "audio/mp4": ".m4a",
    "audio/mpeg": ".mp3",
    "audio/ogg": ".ogg",
    "audio/opus": ".opus",
    "audio/vnd.rn-realaudio": ".ra",
    "audio/vnd.wave": ".wav",
    "audio/wav": ".wav",
    "audio/wave": ".wav",
    "audio/x-aiff": ".aiff",
    "audio/x-ape": ".ape",
    "audio/x-flac": ".flac",
    "audio/x-hx-aac-adts": ".aac",
    "audio/x-m4a": ".m4a",
    "audio/x-midi": ".midi",
    "audio/x-ms-wma": ".wma",
    "audio/x-musepack": ".mpc",
    "audio/x-pn-realaudio": ".ra",
    "audio/x-wav": ".wav",
    "audio/x-wavpack": ".wv",
    # Images & Camera RAW
    "image/apng": ".apng",
    "image/avif": ".avif",
    "image/bmp": ".bmp",
    "image/gif": ".gif",
    "image/heic": ".heic",
    "image/heif": ".heif",
    "image/jp2": ".jp2",
    "image/jpeg": ".jpg",
    "image/jpx": ".jpx",
    "image/jxl": ".jxl",
    "image/png": ".png",
    "image/svg+xml": ".svg",
    "image/tiff": ".tiff",
    "image/vnd.adobe.photoshop": ".psd",
    "image/vnd.microsoft.icon": ".ico",
    "image/vnd.radiance": ".hdr",
    "image/webp": ".webp",
    "image/x-adobe-dng": ".dng",
    "image/x-canon-cr2": ".cr2",
    "image/x-canon-cr3": ".cr3",
    "image/x-exr": ".exr",
    "image/x-fujifilm-raf": ".raf",
    "image/x-icon": ".ico",
    "image/x-ms-bmp": ".bmp",
    "image/x-nikon-nef": ".nef",
    "image/x-olympus-orf": ".orf",
    "image/x-panasonic-rw2": ".rw2",
    "image/x-pcx": ".pcx",
    "image/x-pentax-pef": ".pef",
    "image/x-portable-bitmap": ".pbm",
    "image/x-portable-graymap": ".pgm",
    "image/x-portable-pixmap": ".ppm",
    "image/x-sony-arw": ".arw",
    "image/x-tga": ".tga",
    "image/x-xcf": ".xcf",
    # Video
    "video/3gpp": ".3gp",
    "video/3gpp2": ".3g2",
    "video/av1": ".av1",
    "video/divx": ".divx",
    "video/h265": ".h265",
    "video/hevc": ".hevc",
    "video/mp2t": ".ts",
    "video/mp4": ".mp4",
    "video/mpeg": ".mpg",
    "video/ogg": ".ogv",
    "video/quicktime": ".mov",
    "video/webm": ".webm",
    "video/x-flv": ".flv",
    "video/x-m4v": ".m4v",
    "video/x-matroska": ".mkv",
    "video/x-ms-asf": ".asf",
    "video/x-ms-wmv": ".wmv",
    "video/x-msvideo": ".avi",
    # Fonts, 3D & Medical
    "application/dicom": ".dcm",
    "application/font-sfnt": ".ttf",
    "application/vnd.ms-opentype": ".otf",
    "application/x-font-ttf": ".ttf",
    "font/otf": ".otf",
    "font/ttf": ".ttf",
    "font/woff": ".woff",
    "font/woff2": ".woff2",
    "model/gltf-binary": ".glb",
}

# Symmetric equivalence groups: every extension in a group is mutually interchangeable
# with every other extension in that group (guaranteed transitive).
_SYMMETRIC_GROUPS: tuple[frozenset[str], ...] = (
    frozenset({".3g2", ".3gpp2"}),
    frozenset({".3gp", ".3gpp"}),
    frozenset({".aif", ".aiff", ".aifc"}),
    frozenset({".au", ".snd"}),
    frozenset({".avif", ".avifs"}),
    frozenset({".c", ".cpp", ".cxx", ".cc", ".h", ".hpp", ".hxx", ".hh"}),
    frozenset({".css", ".min.css"}),
    frozenset({".djvu", ".djv"}),
    frozenset({".h265", ".hevc", ".265"}),
    frozenset({".heic", ".heif"}),
    frozenset({".htm", ".html", ".xhtml", ".shtml", ".xht"}),
    frozenset({".ico", ".cur"}),
    frozenset({".jp2", ".j2k", ".jpf", ".jpx", ".jpm"}),
    frozenset({".jpg", ".jpeg", ".jpe", ".jfif"}),
    frozenset({".js", ".mjs", ".cjs", ".min.js", ".user.js"}),
    frozenset({".md", ".markdown"}),
    frozenset({".mid", ".midi"}),
    frozenset({".mov", ".qt"}),
    frozenset({".mpg", ".mpeg", ".mpe"}),
    frozenset({".pl", ".pm"}),
    frozenset({".py", ".pyw", ".pyi"}),
    frozenset({".pyc", ".pyo"}),
    frozenset({".ra", ".ram", ".rm"}),
    frozenset({".sh", ".bash", ".zsh", ".ksh", ".csh", ".command"}),
    frozenset({".sqlite", ".sqlite3", ".db", ".db3"}),
    frozenset({".tga", ".icb", ".vda", ".vst"}),
    frozenset({".tif", ".tiff"}),
    frozenset({".ts", ".m2t", ".m2ts", ".mts"}),
    frozenset({".txt", ".log", ".ini", ".cfg", ".conf"}),
    frozenset({".wv", ".wvc"}),
    frozenset({".yaml", ".yml"}),
)


def _build_equivalence_index(
    groups: tuple[frozenset[str], ...],
) -> dict[str, frozenset[str]]:
    index: dict[str, set[str]] = {}
    for group in groups:
        for ext in group:
            bucket = index.setdefault(ext, set())
            bucket.update(group)
    return {ext: frozenset(members) for ext, members in index.items()}


_EQUIVALENCE_INDEX: dict[str, frozenset[str]] = _build_equivalence_index(_SYMMETRIC_GROUPS)

# Directional container/superset compatibility:
# Key = generic detected target extension (e.g. ".zip" from application/zip).
# Value = specialized extensions that are valid instances of that container and MUST NOT
# be downgraded to the generic extension (while still allowing a generic ".zip" file whose
# content is detected specifically as application/epub+zip -> ".epub" to be flagged as Mismatch).
CONTAINER_COMPATIBLE_EXTENSIONS: dict[str, frozenset[str]] = {
    ".zip": frozenset({
        ".jar", ".war", ".ear", ".apk", ".aab", ".ipa", ".xpi", ".crx",
        ".whl", ".egg", ".nupkg", ".cbz", ".kmz", ".3mf", ".love",
        ".pk3", ".mcpack", ".mcworld", ".mcaddon", ".vsdx", ".sketch", ".fig",
        ".epub",
        ".odt", ".ods", ".odp", ".odg", ".ott", ".ots", ".otp", ".otg",
        ".docx", ".docm", ".dotx", ".dotm",
        ".xlsx", ".xlsm", ".xltx", ".xltm", ".xlsb",
        ".pptx", ".pptm", ".ppsx", ".ppsm", ".potx", ".potm",
    }),
    ".rar": frozenset({".cbr", ".rev"}),
    ".7z": frozenset({".cb7"}),
    ".tar": frozenset({".cbt", ".ova"}),
    ".gz": frozenset({".tar.gz", ".tgz", ".pkg.tar.gz", ".svgz", ".wmz", ".emz"}),
    ".bz2": frozenset({".tar.bz2", ".tbz2", ".tbz", ".pkg.tar.bz2"}),
    ".xz": frozenset({".tar.xz", ".txz", ".pkg.tar.xz"}),
    ".zst": frozenset({".tar.zst", ".tzst", ".pkg.tar.zst"}),
    ".lz": frozenset({".tar.lz", ".tlz"}),
    ".lzma": frozenset({".tar.lzma", ".tlz"}),
    ".br": frozenset({".tar.br", ".tbr"}),
    ".z": frozenset({".tar.z", ".taz"}),
    ".json": frozenset({
        ".ipynb", ".geojson", ".topojson", ".jsonl", ".ndjson",
        ".webmanifest", ".gltf", ".har", ".sarif", ".lock",
        ".eslintrc", ".prettierrc", ".babelrc", ".code-workspace",
    }),
    ".xml": frozenset({
        ".svg", ".xsml", ".exml", ".xsd", ".xsl", ".xslt", ".kml",
        ".gpx", ".tcx", ".rdf", ".rss", ".atom", ".opml", ".plist",
        ".ui", ".qrc", ".csproj", ".vbproj", ".fsproj", ".vcxproj",
        ".props", ".targets", ".pom", ".iml", ".xmp", ".dae",
        ".fodt", ".fods", ".fodp", ".glade", ".appdata.xml", ".metainfo.xml",
    }),
    ".html": frozenset({".svg", ".hta", ".mht", ".mhtml", ".vue", ".svelte"}),
    ".svg": frozenset({".svgz"}),
    ".sqlite": frozenset({".gpkg", ".anki2", ".anki21", ".mbtiles", ".fossil", ".kexi"}),
    ".mp4": frozenset({".m4v", ".mp4v", ".m4a", ".m4b", ".m4p", ".m4r", ".f4v", ".f4a", ".3gp", ".3g2"}),
    ".m4a": frozenset({".mp4", ".m4b", ".m4p", ".m4r", ".aac"}),
    ".mkv": frozenset({".mka", ".mks", ".mk3d", ".webm"}),
    ".ogg": frozenset({".oga", ".ogv", ".ogx", ".opus", ".spx"}),
    ".ogv": frozenset({".ogg"}),
    ".opus": frozenset({".ogg", ".oga"}),
    ".flv": frozenset({".f4v", ".f4p", ".f4a", ".f4b"}),
    ".asf": frozenset({".wmv", ".wma"}),
    ".exe": frozenset({".dll", ".sys", ".ocx", ".scr", ".cpl", ".efi", ".com", ".asi", ".pyd"}),
    ".doc": frozenset({".dot", ".wiz"}),
    ".xls": frozenset({".xlt", ".xla"}),
    ".ppt": frozenset({".pps", ".pot", ".ppa"}),
    ".docx": frozenset({".docm", ".dotx", ".dotm"}),
    ".xlsx": frozenset({".xlsm", ".xltx", ".xltm", ".xlsb"}),
    ".pptx": frozenset({".pptm", ".ppsx", ".ppsm", ".potx", ".potm"}),
    ".odt": frozenset({".ott"}),
    ".ods": frozenset({".ots"}),
    ".odp": frozenset({".otp"}),
    ".odg": frozenset({".otg"}),
    ".ttf": frozenset({".otf", ".ttc", ".dfont"}),
    ".otf": frozenset({".ttf", ".ttc"}),
    ".tiff": frozenset({".dng", ".cr2", ".nef", ".arw", ".orf", ".pef", ".rw2", ".sr2"}),
    ".tif": frozenset({".dng", ".cr2", ".nef", ".arw", ".orf", ".pef", ".rw2", ".sr2"}),
    ".js": frozenset({".ts", ".d.ts", ".jsx", ".tsx"}),
}

# Known multi-part compound extensions sorted longest-first for deterministic matching.
COMPOUND_EXTENSIONS: tuple[str, ...] = tuple(
    sorted(
        {
            ".appdata.xml",
            ".metainfo.xml",
            ".pkg.tar.bz2",
            ".pkg.tar.gz",
            ".pkg.tar.xz",
            ".pkg.tar.zst",
            ".tar.br",
            ".tar.bz2",
            ".tar.gz",
            ".tar.lz",
            ".tar.lzma",
            ".tar.xz",
            ".tar.z",
            ".tar.zst",
            ".d.ts",
            ".min.css",
            ".min.js",
            ".user.js",
        },
        key=len,
        reverse=True,
    )
)


def normalize_mime(mime_type: str) -> str:
    """Strips parameters (such as '; charset=utf-8') and normalizes a MIME string."""
    if not mime_type:
        return ""
    return mime_type.split(";", 1)[0].strip().lower()


def get_extension_for_mime(mime_type: str) -> str:
    """Returns the primary canonical extension (e.g. '.jpg') for a MIME type, or ''."""
    mime_base = normalize_mime(mime_type)
    if not mime_base:
        return ""

    if mime_base in CUSTOM_MIME_MAP:
        return CUSTOM_MIME_MAP[mime_base]

    ext = mimetypes.guess_extension(mime_base)
    return ext.lower() if ext else ""


def is_synonym(current_ext: str, target_ext: str) -> bool:
    """Checks whether `current_ext` is an acceptable match for `target_ext`.

    Evaluates:
      1. Direct case-insensitive equality.
      2. Transitive symmetric equivalence groups (e.g. .jfif <-> .jpeg <-> .jpg).
      3. Directional container/superset specializations (e.g. current '.whl' or '.epub'
         when target is generic '.zip').
    """
    if not current_ext or not target_ext:
        return False

    c_ext = current_ext.lower()
    t_ext = target_ext.lower()

    if c_ext == t_ext:
        return True

    # Symmetric transitive equivalence
    equiv = _EQUIVALENCE_INDEX.get(t_ext)
    if equiv and c_ext in equiv:
        return True

    # Directional container specialization (check t_ext and any symmetric peers of t_ext)
    target_candidates = equiv if equiv else (t_ext,)
    current_candidates = _EQUIVALENCE_INDEX.get(c_ext, (c_ext,))
    for t_cand in target_candidates:
        allowed = CONTAINER_COMPATIBLE_EXTENSIONS.get(t_cand)
        if allowed and any(c_cand in allowed for c_cand in current_candidates):
            return True

    return False


def get_file_extension(filename: str | Path) -> str:
    """Extracts the lowercase file extension, respecting compound extensions and dotfiles."""
    name = Path(filename).name
    lower_name = name.lower()

    for comp in COMPOUND_EXTENSIONS:
        if lower_name.endswith(comp):
            stem = name[: -len(comp)]
            # Require a real stem so a dotfile literally named '.tar.gz' is not left empty.
            if stem and stem != ".":
                return comp

    suffix = Path(name).suffix.lower()
    if suffix == ".":
        return ""
    return suffix


def replace_file_extension(filename: str | Path, new_ext: str) -> str:
    """Replaces a file's extension (including compound extensions) with `new_ext`."""
    path = Path(filename)
    normalized_ext = new_ext if not new_ext or new_ext.startswith(".") else f".{new_ext}"
    current_ext = get_file_extension(path)

    if current_ext:
        stem = path.name[: -len(current_ext)]
        return str(path.with_name(f"{stem}{normalized_ext}"))

    # Extensionless file: trim trailing dots (e.g. 'photo.' -> 'photo') unless the whole name is dots.
    stripped = path.name.rstrip(".")
    stem = stripped if stripped else path.name
    return str(path.with_name(f"{stem}{normalized_ext}"))
