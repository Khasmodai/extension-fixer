"""Asynchronous file discovery and multi-threaded libmagic MIME verification."""

from __future__ import annotations

from collections import deque
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import queue
import stat
import threading
import time

import magic
from PySide6 import QtCore

from core.models import FileItem, FileStatus, FileTableModel
from core.utils import (
    EMPTY_MIMES,
    GENERIC_BINARY_MIMES,
    HEURISTIC_TEXT_MIMES,
    PLAIN_TEXT_MIMES,
    get_extension_for_mime,
    get_file_extension,
    is_synonym,
    normalize_mime,
)

_DISCOVERY_BATCH_SIZE = 250
_SCAN_BATCH_SIZE = 200
_WORKER_SLICE_SIZE = 32
_FLUSH_INTERVAL_SEC = 0.04


class FileDiscoveryThread(QtCore.QThread):
    """Iteratively walks a directory tree and emits discovered `FileItem`s in batches."""

    files_found = QtCore.Signal(list)
    file_found = QtCore.Signal(FileItem)  # Kept for backwards compatibility if connected
    discovery_finished = QtCore.Signal(bool)  # True if cancelled, False if completed
    error_occurred = QtCore.Signal(str)

    def __init__(
        self,
        directory: str | Path,
        recursive: bool,
        process_hidden: bool,
        parent: QtCore.QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.directory = Path(directory)
        self.recursive = recursive
        self.process_hidden = process_hidden
        self._stop_event = threading.Event()

    def stop(self) -> None:
        self._stop_event.set()

    def run(self) -> None:
        batch: list[FileItem] = []
        last_flush = time.monotonic()

        def flush_batch() -> None:
            nonlocal batch, last_flush
            if batch:
                self.files_found.emit(batch)
                batch = []
                last_flush = time.monotonic()

        try:
            pending_dirs: deque[Path] = deque([self.directory])

            while pending_dirs and not self._stop_event.is_set():
                current_dir = pending_dirs.popleft()
                try:
                    with os.scandir(current_dir) as entries:
                        for entry in entries:
                            if self._stop_event.is_set():
                                break

                            if not self.process_hidden and entry.name.startswith("."):
                                continue

                            try:
                                if entry.is_dir(follow_symlinks=False):
                                    if self.recursive:
                                        pending_dirs.append(Path(entry.path))
                                    continue

                                if entry.is_symlink():
                                    # Exclude symlinks that point to directories or special non-regular
                                    # files (FIFOs, sockets, device nodes), while still retaining
                                    # broken/looping symlinks so they can be reported accurately.
                                    try:
                                        target_st = os.stat(entry.path, follow_symlinks=True)
                                        if stat.S_ISDIR(target_st.st_mode):
                                            continue
                                        if not stat.S_ISREG(target_st.st_mode):
                                            continue
                                    except OSError:
                                        # Broken symlink, symlink loop, or inaccessible target:
                                        # include so comparison marks Skipped or Broken Symlink.
                                        pass
                                elif not entry.is_file(follow_symlinks=False):
                                    # Ignore raw FIFOs, sockets, and block/char devices.
                                    continue

                                filepath = Path(entry.path)
                                current_ext = get_file_extension(filepath)
                                batch.append(FileItem(filepath, current_ext))

                                if (
                                    len(batch) >= _DISCOVERY_BATCH_SIZE
                                    or (time.monotonic() - last_flush) >= _FLUSH_INTERVAL_SEC
                                ):
                                    flush_batch()
                            except OSError:
                                continue
                except PermissionError:
                    continue
                except OSError as exc:
                    self.error_occurred.emit(f"Error scanning {current_dir}: {exc}")

            if not self._stop_event.is_set():
                flush_batch()
        except Exception as exc:  # pragma: no cover - defensive top-level guard
            self.error_occurred.emit(str(exc))
        finally:
            self.discovery_finished.emit(self._stop_event.is_set())


def analyze_single_file(
    filepath: Path,
    current_ext: str,
    process_symlinks: bool,
    magic_cookie: magic.Magic,
) -> tuple[str, FileStatus, str, str]:
    """Determines `(true_ext, status, mime_type, error_msg)` for a single file safely."""
    try:
        target_path = filepath
        if filepath.is_symlink():
            if not process_symlinks:
                return ("", FileStatus.SKIPPED, "symlink", "")
            try:
                target_path = filepath.resolve(strict=True)
            except (FileNotFoundError, RuntimeError):
                return ("", FileStatus.UNKNOWN, "broken symlink", "")
            except OSError as exc:
                return ("", FileStatus.UNKNOWN, "broken symlink", str(exc))

        try:
            st = os.stat(target_path)
        except FileNotFoundError:
            return ("", FileStatus.ERROR, "missing", "File no longer exists")
        except PermissionError as exc:
            return ("", FileStatus.ERROR, "permission denied", str(exc))
        except OSError as exc:
            return ("", FileStatus.ERROR, "", str(exc))

        if not stat.S_ISREG(st.st_mode):
            return ("", FileStatus.SKIPPED, "special file", "Not a regular file")

        # Fast-path empty files without opening or invoking libmagic.
        if st.st_size == 0:
            return ("", FileStatus.EMPTY, "inode/x-empty", "")

        mime_type = magic_cookie.from_file(str(target_path))
        mime_base = normalize_mime(mime_type)

        if mime_base in EMPTY_MIMES:
            return ("", FileStatus.EMPTY, mime_type, "")
        if mime_base in PLAIN_TEXT_MIMES:
            return ("", FileStatus.TEXT, mime_type, "")
        if mime_base in GENERIC_BINARY_MIMES:
            return ("", FileStatus.BINARY, mime_type, "")

        if mime_base in HEURISTIC_TEXT_MIMES:
            allowed_code_exts = HEURISTIC_TEXT_MIMES[mime_base]
            if current_ext and current_ext.lower() in allowed_code_exts:
                return (current_ext.lower(), FileStatus.GOOD, mime_type, "")
            return ("", FileStatus.TEXT, mime_type, "")

        true_ext = get_extension_for_mime(mime_base)
        if not true_ext:
            return ("", FileStatus.UNKNOWN, mime_type, "")

        if is_synonym(current_ext, true_ext):
            return (true_ext, FileStatus.GOOD, mime_type, "")

        return (true_ext, FileStatus.MISMATCH, mime_type, "")

    except Exception as exc:
        return ("", FileStatus.ERROR, "", str(exc))


class _ComparisonCoordinatorThread(QtCore.QThread):
    """Coordinates a pool of worker threads, each holding its own `magic.Magic` cookie."""

    batch_ready = QtCore.Signal(list, int, int)  # results, processed, total
    finished_comparison = QtCore.Signal(bool)  # cancelled

    def __init__(
        self,
        tasks: list[tuple[int, Path, str]],
        thread_count: int,
        process_symlinks: bool,
        parent: QtCore.QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._tasks = tasks
        self._thread_count = max(1, thread_count)
        self._process_symlinks = process_symlinks
        self._stop_event = threading.Event()

    def stop(self) -> None:
        self._stop_event.set()

    def run(self) -> None:
        total = len(self._tasks)
        if total == 0:
            self.finished_comparison.emit(False)
            return

        worker_count = min(self._thread_count, total)
        cursor = 0
        cursor_lock = threading.Lock()
        result_queue: queue.SimpleQueue[
            tuple[int, str, FileStatus, str, str] | None
        ] = queue.SimpleQueue()

        def worker_loop() -> None:
            nonlocal cursor
            try:
                local_magic = magic.Magic(mime=True)
            except Exception as exc:  # pragma: no cover - broken host libmagic fallback
                local_magic = None
                init_err = str(exc)
            else:
                init_err = ""

            try:
                while not self._stop_event.is_set():
                    with cursor_lock:
                        if cursor >= total:
                            break
                        start_idx = cursor
                        end_idx = min(cursor + _WORKER_SLICE_SIZE, total)
                        cursor = end_idx

                    for idx in range(start_idx, end_idx):
                        if self._stop_event.is_set():
                            break
                        row, filepath, current_ext = self._tasks[idx]
                        if local_magic is None:
                            result_queue.put((row, "", FileStatus.ERROR, "", init_err))
                        else:
                            true_ext, status, mime_type, err = analyze_single_file(
                                filepath,
                                current_ext,
                                self._process_symlinks,
                                local_magic,
                            )
                            result_queue.put((row, true_ext, status, mime_type, err))
            finally:
                result_queue.put(None)

        processed = 0
        finished_workers = 0
        pending_batch: list[tuple[int, str, FileStatus, str, str]] = []
        last_flush = time.monotonic()

        with ThreadPoolExecutor(
            max_workers=worker_count, thread_name_prefix="magic-worker"
        ) as executor:
            for _ in range(worker_count):
                executor.submit(worker_loop)

            while finished_workers < worker_count:
                try:
                    item = result_queue.get(timeout=_FLUSH_INTERVAL_SEC)
                except queue.Empty:
                    if pending_batch and not self._stop_event.is_set():
                        self.batch_ready.emit(pending_batch, processed, total)
                        pending_batch = []
                        last_flush = time.monotonic()
                    continue

                if item is None:
                    finished_workers += 1
                    continue

                processed += 1
                if not self._stop_event.is_set():
                    pending_batch.append(item)
                    if (
                        len(pending_batch) >= _SCAN_BATCH_SIZE
                        or (time.monotonic() - last_flush) >= _FLUSH_INTERVAL_SEC
                    ):
                        self.batch_ready.emit(pending_batch, processed, total)
                        pending_batch = []
                        last_flush = time.monotonic()

        if pending_batch and not self._stop_event.is_set():
            self.batch_ready.emit(pending_batch, processed, total)

        self.finished_comparison.emit(self._stop_event.is_set())


class ScannerManager(QtCore.QObject):
    """High-level controller bridging batched magic verification workers with `FileTableModel`."""

    scan_completed = QtCore.Signal(bool)  # True if cancelled, False if finished normally
    progress_updated = QtCore.Signal(int, int)

    def __init__(
        self,
        model: FileTableModel,
        thread_count: int,
        parent: QtCore.QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.model = model
        self.thread_count = max(1, thread_count)
        self._coordinator: _ComparisonCoordinatorThread | None = None

    @property
    def is_running(self) -> bool:
        return self._coordinator is not None and self._coordinator.isRunning()

    def start_comparison(self, process_symlinks: bool) -> None:
        tasks = [
            (row, item.filepath, item.current_ext)
            for row, item in enumerate(self.model.files)
        ]
        if not tasks:
            self.scan_completed.emit(False)
            return

        self._coordinator = _ComparisonCoordinatorThread(
            tasks=tasks,
            thread_count=self.thread_count,
            process_symlinks=process_symlinks,
            parent=self,
        )
        self._coordinator.batch_ready.connect(self._on_batch_ready)
        self._coordinator.finished_comparison.connect(self._on_finished)
        self._coordinator.start()

    def _on_batch_ready(
        self,
        results: list[tuple[int, str, FileStatus, str, str]],
        processed: int,
        total: int,
    ) -> None:
        self.model.apply_scan_results(results)
        self.progress_updated.emit(processed, total)

    def _on_finished(self, cancelled: bool) -> None:
        self.scan_completed.emit(cancelled)

    def stop(self, wait: bool = False) -> None:
        if self._coordinator is not None and self._coordinator.isRunning():
            self._coordinator.stop()
            if wait:
                self._coordinator.wait()
