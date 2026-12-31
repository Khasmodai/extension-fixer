"""Thread-safe, cycle-aware batch file extension renamer."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import os
from pathlib import Path
import threading
import uuid

from PySide6 import QtCore

from core.utils import get_file_extension, replace_file_extension

try:
    from enum import StrEnum
except ImportError:  # pragma: no cover - Python < 3.11 compatibility
    class StrEnum(str, Enum):
        pass


class ConflictResponse(StrEnum):
    SKIP = "Skip"
    SKIP_ALL = "Skip All"
    OVERWRITE = "Overwrite"
    OVERWRITE_ALL = "Overwrite All"
    APPEND = "Append"
    APPEND_ALL = "Append All"
    CANCEL = "Cancel"


@dataclass(frozen=True, slots=True)
class RenameTask:
    """Immutable rename specification passed from the UI thread to `RenamerThread`."""

    row: int
    filepath: Path
    true_ext: str


@dataclass(slots=True)
class ConflictRequest:
    """Synchronization envelope for resolving a file conflict on the main UI thread."""

    row: int
    original_path: Path
    target_path: Path
    suggested_append_path: Path
    target_is_dir: bool
    response: ConflictResponse = ConflictResponse.SKIP
    _event: threading.Event = field(default_factory=threading.Event, repr=False)

    def resolve(self, response: ConflictResponse) -> None:
        self.response = response
        self._event.set()

    def wait(self) -> ConflictResponse:
        self._event.wait()
        return self.response


def get_appended_path(path: Path) -> Path:
    """Generates the next non-existent auto-numbered sibling path (e.g. `photo_1.jpg`)."""
    counter = 1
    ext = get_file_extension(path)
    base_name = path.name[: -len(ext)] if ext else path.name
    while True:
        candidate = path.with_name(f"{base_name}_{counter}{ext}")
        if not os.path.lexists(candidate):
            return candidate
        counter += 1


class RenamerThread(QtCore.QThread):
    """Executes batch extension renames off the UI thread without touching Qt models directly."""

    file_renamed = QtCore.Signal(int, object, str, str, bool)  # row, Path, name, ext, overwrote
    file_skipped = QtCore.Signal(int, str)  # row, reason
    file_failed = QtCore.Signal(int, str)  # row, error_msg
    progress_updated = QtCore.Signal(int, int)  # current, total
    conflict_detected = QtCore.Signal(object)  # ConflictRequest
    rename_finished = QtCore.Signal(bool, list)  # cancelled, error_summaries

    def __init__(
        self,
        tasks: list[RenameTask],
        parent: QtCore.QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._tasks = list(tasks)
        self._stop_event = threading.Event()
        self._conflict_lock = threading.Lock()
        self._active_conflict: ConflictRequest | None = None

        self.skip_all = False
        self.overwrite_all = False
        self.append_all = False

    def stop(self) -> None:
        """Signals the thread to abort and immediately unblocks any pending conflict prompt."""
        self._stop_event.set()
        with self._conflict_lock:
            if self._active_conflict is not None:
                self._active_conflict.resolve(ConflictResponse.CANCEL)

    @staticmethod
    def _is_real_conflict(source_on_disk: Path, target_path: Path) -> bool:
        if not os.path.lexists(target_path):
            return False
        if source_on_disk == target_path:
            return False
        # On case-insensitive filesystems (FAT32/exFAT/NTFS), renaming casing on the same
        # inode is not a conflict against a different file.
        try:
            if not source_on_disk.is_symlink() and not target_path.is_symlink():
                if os.path.samefile(source_on_disk, target_path):
                    return False
        except OSError:
            pass
        return True

    @staticmethod
    def _is_real_directory(target_path: Path) -> bool:
        return target_path.is_dir() and not target_path.is_symlink()

    def _ask_conflict(
        self,
        row: int,
        original_path: Path,
        target_path: Path,
        target_is_dir: bool,
    ) -> ConflictResponse:
        request = ConflictRequest(
            row=row,
            original_path=original_path,
            target_path=target_path,
            suggested_append_path=get_appended_path(target_path),
            target_is_dir=target_is_dir,
        )
        with self._conflict_lock:
            if self._stop_event.is_set():
                return ConflictResponse.CANCEL
            self._active_conflict = request

        try:
            self.conflict_detected.emit(request)
            return request.wait()
        finally:
            with self._conflict_lock:
                self._active_conflict = None

    def run(self) -> None:
        total = len(self._tasks)
        errors: list[str] = []

        if total == 0:
            self.rename_finished.emit(False, errors)
            return

        # Compute desired target paths upfront to detect intra-batch swaps/chains
        # (e.g. photo.png <-> photo.jpg).
        desired_targets: dict[int, Path] = {}
        all_desired_set: set[Path] = set()
        for task in self._tasks:
            target = Path(replace_file_extension(task.filepath, task.true_ext))
            desired_targets[task.row] = target
            if target != task.filepath:
                all_desired_set.add(target)

        # Phase 1: Pre-stage any source file whose current path is another task's target
        # so swaps and chains never overwrite or false-conflict against each other.
        staged_sources: dict[int, tuple[Path, Path]] = {}  # row -> (temp_path, original_path)
        for task in self._tasks:
            if self._stop_event.is_set():
                break
            if task.filepath in all_desired_set and os.path.lexists(task.filepath):
                temp_name = f".{task.filepath.name}.extfix-{uuid.uuid4().hex[:8]}.tmp"
                temp_path = task.filepath.with_name(temp_name)
                try:
                    os.replace(task.filepath, temp_path)
                    staged_sources[task.row] = (temp_path, task.filepath)
                except OSError:
                    # If staging fails (e.g. permission error), Phase 2 will handle & report it.
                    pass

        current = 0
        try:
            for task in self._tasks:
                if self._stop_event.is_set():
                    break

                original_path = task.filepath
                staged_entry = staged_sources.get(task.row)
                source_on_disk = staged_entry[0] if staged_entry else original_path
                new_path = desired_targets[task.row]

                if self._is_real_conflict(source_on_disk, new_path):
                    target_is_dir = self._is_real_directory(new_path)

                    if self.skip_all:
                        self._restore_staged_or_skip(
                            task.row, staged_sources, errors
                        )
                        current += 1
                        self.progress_updated.emit(current, total)
                        continue
                    elif self.overwrite_all and not target_is_dir:
                        self._execute_move(
                            task.row,
                            original_path,
                            source_on_disk,
                            new_path,
                            overwrote=True,
                            staged_sources=staged_sources,
                            errors=errors,
                        )
                    elif self.append_all:
                        appended = get_appended_path(new_path)
                        self._execute_move(
                            task.row,
                            original_path,
                            source_on_disk,
                            appended,
                            overwrote=False,
                            staged_sources=staged_sources,
                            errors=errors,
                        )
                    else:
                        response = self._ask_conflict(
                            task.row, original_path, new_path, target_is_dir
                        )
                        if response == ConflictResponse.CANCEL or self._stop_event.is_set():
                            self._stop_event.set()
                            break
                        elif response == ConflictResponse.SKIP:
                            self._restore_staged_or_skip(
                                task.row, staged_sources, errors
                            )
                        elif response == ConflictResponse.SKIP_ALL:
                            self.skip_all = True
                            self._restore_staged_or_skip(
                                task.row, staged_sources, errors
                            )
                        elif response == ConflictResponse.OVERWRITE and not target_is_dir:
                            self._execute_move(
                                task.row,
                                original_path,
                                source_on_disk,
                                new_path,
                                overwrote=True,
                                staged_sources=staged_sources,
                                errors=errors,
                            )
                        elif response == ConflictResponse.OVERWRITE_ALL and not target_is_dir:
                            self.overwrite_all = True
                            self._execute_move(
                                task.row,
                                original_path,
                                source_on_disk,
                                new_path,
                                overwrote=True,
                                staged_sources=staged_sources,
                                errors=errors,
                            )
                        elif response == ConflictResponse.APPEND:
                            appended = get_appended_path(new_path)
                            self._execute_move(
                                task.row,
                                original_path,
                                source_on_disk,
                                appended,
                                overwrote=False,
                                staged_sources=staged_sources,
                                errors=errors,
                            )
                        elif response == ConflictResponse.APPEND_ALL:
                            self.append_all = True
                            appended = get_appended_path(new_path)
                            self._execute_move(
                                task.row,
                                original_path,
                                source_on_disk,
                                appended,
                                overwrote=False,
                                staged_sources=staged_sources,
                                errors=errors,
                            )
                        else:
                            # Fallback if OVERWRITE was somehow returned for a directory
                            self._restore_staged_or_skip(
                                task.row, staged_sources, errors
                            )
                else:
                    self._execute_move(
                        task.row,
                        original_path,
                        source_on_disk,
                        new_path,
                        overwrote=False,
                        staged_sources=staged_sources,
                        errors=errors,
                    )

                current += 1
                self.progress_updated.emit(current, total)
        finally:
            # Roll back any remaining staged temp files (e.g. if user cancelled mid-batch)
            # so temporary files are never left stranded on disk.
            for row, (temp_path, orig_path) in list(staged_sources.items()):
                if os.path.lexists(temp_path):
                    restore_dest = (
                        orig_path
                        if not os.path.lexists(orig_path)
                        else get_appended_path(orig_path)
                    )
                    try:
                        os.replace(temp_path, restore_dest)
                        if restore_dest != orig_path:
                            self.file_renamed.emit(
                                row,
                                restore_dest,
                                restore_dest.name,
                                get_file_extension(restore_dest),
                                False,
                            )
                    except OSError as exc:
                        msg = f"Failed to restore temporary file for {orig_path.name}: {exc}"
                        errors.append(msg)
                        self.file_failed.emit(row, msg)
                staged_sources.pop(row, None)

        self.rename_finished.emit(self._stop_event.is_set(), errors)

    def _restore_staged_or_skip(
        self,
        row: int,
        staged_sources: dict[int, tuple[Path, Path]],
        errors: list[str],
    ) -> None:
        staged = staged_sources.pop(row, None)
        if staged is not None:
            temp_path, orig_path = staged
            restore_dest = (
                orig_path
                if not os.path.lexists(orig_path)
                else get_appended_path(orig_path)
            )
            try:
                os.replace(temp_path, restore_dest)
                if restore_dest != orig_path:
                    self.file_renamed.emit(
                        row,
                        restore_dest,
                        restore_dest.name,
                        get_file_extension(restore_dest),
                        False,
                    )
                    return
            except OSError as exc:
                msg = f"Failed to restore skipped file {orig_path.name}: {exc}"
                errors.append(msg)
                self.file_failed.emit(row, msg)
                return
        self.file_skipped.emit(row, "Skipped due to conflict")

    def _execute_move(
        self,
        row: int,
        original_path: Path,
        source_on_disk: Path,
        new_path: Path,
        *,
        overwrote: bool,
        staged_sources: dict[int, tuple[Path, Path]],
        errors: list[str],
    ) -> None:
        try:
            os.replace(source_on_disk, new_path)
            staged_sources.pop(row, None)
            self.file_renamed.emit(
                row,
                new_path,
                new_path.name,
                get_file_extension(new_path),
                overwrote,
            )
        except OSError as exc:
            # If this file was staged, restore it back to original_path if possible
            staged = staged_sources.pop(row, None)
            if staged is not None and os.path.lexists(staged[0]):
                temp_path, orig_path = staged
                if not os.path.lexists(orig_path):
                    try:
                        os.replace(temp_path, orig_path)
                    except OSError:
                        pass
            err_text = exc.strerror or str(exc)
            errors.append(f"{original_path.name}: {err_text}")
            self.file_failed.emit(row, err_text)
