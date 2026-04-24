"""Parallel folder-wise direct copy engine with structured progress events."""

from __future__ import annotations

import os
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable
from uuid import uuid4

from app.domain.enums import JobStatus, MessageLevel
from app.domain.errors import CopyExecutionError
from app.domain.models import CopyJob, CopyProgressEvent, CopyResult
from app.domain.ports import CopyExecutionEngine, EventCallback
from app.infrastructure.logging.operation_log_writer import OperationLogWriter

from .local_filesystem import LocalFileSystem


@dataclass(frozen=True, slots=True)
class _CopyTask:
    source_path: Path
    destination_path: Path
    relative_path: Path
    size: int
    folder_key: str


@dataclass(frozen=True, slots=True)
class _CopyInventory:
    tasks_by_group: dict[str, tuple[_CopyTask, ...]]
    destination_directories: tuple[Path, ...]
    total_files: int
    total_bytes: int
    total_groups: int
    skipped_files: int
    group_total_bytes: dict[str, int]


class _ProgressTracker:
    def __init__(
        self,
        *,
        job_id: str,
        log_file: Path,
        total_files: int,
        total_bytes: int,
        total_groups: int,
        group_total_bytes: dict[str, int],
        signal: threading.Event,
    ) -> None:
        self.job_id = job_id
        self.log_file = log_file
        self.total_files = total_files
        self.total_bytes = total_bytes
        self.total_groups = total_groups
        self.group_total_bytes = group_total_bytes
        self._signal = signal
        self._lock = threading.Lock()
        self.copied_bytes = 0
        self.copied_files = 0
        self.failed_files = 0
        self.completed_groups = 0
        self.group_bytes = {key: 0 for key in group_total_bytes}
        self.latest_item: str | None = None
        self.latest_folder: str | None = None
        self.latest_item_bytes = 0
        self.latest_item_total: int | None = None
        self.latest_folder_bytes = 0
        self.latest_folder_total: int | None = None
        self.latest_destination_path: Path | None = None

    def update_chunk(
        self,
        *,
        folder_key: str,
        relative_path: Path,
        destination_path: Path,
        chunk_size: int,
        bytes_written_for_file: int,
        file_size: int,
    ) -> None:
        with self._lock:
            self.copied_bytes += chunk_size
            self.group_bytes[folder_key] = self.group_bytes.get(folder_key, 0) + chunk_size
            self.latest_item = str(relative_path)
            self.latest_folder = folder_key
            self.latest_item_bytes = bytes_written_for_file
            self.latest_item_total = file_size
            self.latest_folder_bytes = self.group_bytes.get(folder_key, 0)
            self.latest_folder_total = self.group_total_bytes.get(folder_key)
            self.latest_destination_path = destination_path
        self._signal.set()

    def mark_file_completed(self, *, folder_key: str, relative_path: Path, destination_path: Path, file_size: int) -> None:
        with self._lock:
            self.copied_files += 1
            self.latest_item = str(relative_path)
            self.latest_folder = folder_key
            self.latest_item_bytes = file_size
            self.latest_item_total = file_size
            self.latest_folder_bytes = self.group_bytes.get(folder_key, 0)
            self.latest_folder_total = self.group_total_bytes.get(folder_key)
            self.latest_destination_path = destination_path
        self._signal.set()

    def mark_file_failed(self, *, folder_key: str, relative_path: Path, destination_path: Path) -> None:
        with self._lock:
            self.failed_files += 1
            self.latest_item = str(relative_path)
            self.latest_folder = folder_key
            self.latest_item_bytes = 0
            self.latest_item_total = None
            self.latest_folder_bytes = self.group_bytes.get(folder_key, 0)
            self.latest_folder_total = self.group_total_bytes.get(folder_key)
            self.latest_destination_path = destination_path
        self._signal.set()

    def mark_group_completed(self, folder_key: str) -> None:
        with self._lock:
            self.completed_groups += 1
            self.latest_folder = folder_key
            self.latest_folder_bytes = self.group_bytes.get(folder_key, 0)
            self.latest_folder_total = self.group_total_bytes.get(folder_key)
        self._signal.set()

    def snapshot(self, *, status: JobStatus) -> CopyProgressEvent:
        with self._lock:
            overall_percent = self._percent(self.copied_bytes, self.total_bytes)
            folder_percent = self._percent(self.latest_folder_bytes, self.latest_folder_total)
            file_percent = self._percent(self.latest_item_bytes, self.latest_item_total)
            message = "Copying files."
            if self.latest_item:
                message = f"Copying {self.latest_item}"
            return CopyProgressEvent(
                status=status,
                level=MessageLevel.INFO,
                message=message,
                raw_line=message,
                percent=overall_percent,
                current_item=self.latest_item,
                log_file=self.log_file,
                job_id=self.job_id,
                processed_items=self.copied_files + self.failed_files,
                total_items=self.total_files,
                bytes_processed=self.copied_bytes,
                bytes_total=self.total_bytes,
                destination_path=self.latest_destination_path,
                current_folder=self.latest_folder,
                folder_percent=folder_percent,
                file_percent=file_percent,
                processed_folders=self.completed_groups,
                total_folders=self.total_groups,
                item_bytes_processed=self.latest_item_bytes,
                item_bytes_total=self.latest_item_total,
                folder_bytes_processed=self.latest_folder_bytes,
                folder_bytes_total=self.latest_folder_total,
            )

    @staticmethod
    def _percent(processed: int, total: int | None) -> int | None:
        if total is None:
            return None
        if total <= 0:
            return 100
        return max(0, min(100, int((processed / total) * 100)))


class ParallelFolderCopyEngine(CopyExecutionEngine):
    """Copy top-level folders in parallel while emitting structured progress events."""

    DEFAULT_BUFFER_SIZE = 1024 * 1024
    PROGRESS_INTERVAL_SECONDS = 0.1

    def __init__(
        self,
        filesystem: LocalFileSystem,
        log_writer: OperationLogWriter,
        logger,
        buffer_size: int = DEFAULT_BUFFER_SIZE,
    ) -> None:
        self._filesystem = filesystem
        self._log_writer = log_writer
        self._logger = logger
        self._buffer_size = buffer_size
        self._lock = threading.Lock()
        self._active = False
        self._cancel_requested = False

    def execute(self, job: CopyJob, on_event: EventCallback) -> CopyResult:
        with self._lock:
            if self._active:
                raise CopyExecutionError("Another direct copy job is already running.")
            self._active = True
            self._cancel_requested = False

        try:
            inventory = self._build_inventory(job)
            self._filesystem.mkdir(job.request.destination)
            for directory in inventory.destination_directories:
                self._filesystem.mkdir(directory)

            self._log_writer.write_line(
                job.request.log_file,
                (
                    f"Parallel folder copy prepared with {job.request.profile.parallel_copy_workers} workers, "
                    f"{inventory.total_files} files, {inventory.total_groups} folder groups, "
                    f"and {inventory.total_bytes} bytes."
                ),
            )

            tracker_signal = threading.Event()
            tracker = _ProgressTracker(
                job_id=job.job_id,
                log_file=job.request.log_file,
                total_files=inventory.total_files,
                total_bytes=inventory.total_bytes,
                total_groups=inventory.total_groups,
                group_total_bytes=inventory.group_total_bytes,
                signal=tracker_signal,
            )

            on_event(
                CopyProgressEvent(
                    status=JobStatus.RUNNING,
                    level=MessageLevel.INFO,
                    message="Starting parallel folder copy.",
                    raw_line="Starting parallel folder copy.",
                    log_file=job.request.log_file,
                    job_id=job.job_id,
                    total_items=inventory.total_files,
                    bytes_total=inventory.total_bytes,
                    total_folders=inventory.total_groups,
                )
            )

            futures: list[Future[None]] = []
            max_workers = max(1, min(job.request.profile.parallel_copy_workers, max(1, inventory.total_groups)))
            with ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="parallel-folder-copy") as executor:
                for folder_key, tasks in inventory.tasks_by_group.items():
                    futures.append(
                        executor.submit(
                            self._copy_group,
                            folder_key=folder_key,
                            tasks=tasks,
                            job=job,
                            tracker=tracker,
                        )
                    )
                self._emit_progress_until_finished(futures, tracker_signal, tracker, on_event)

            for future in futures:
                future.result()

            result = self._build_result(
                job=job,
                tracker=tracker,
                skipped_files=inventory.skipped_files,
                cancelled=self._cancel_requested,
            )
            on_event(
                CopyProgressEvent(
                    status=result.status,
                    level=result.level,
                    message=result.summary,
                    raw_line=result.summary,
                    percent=100 if result.status == JobStatus.COMPLETED else tracker.snapshot(status=result.status).percent,
                    current_item=tracker.snapshot(status=result.status).current_item,
                    log_file=result.log_file,
                    job_id=result.job_id,
                    processed_items=result.copied_files + result.failed_files + result.skipped_files,
                    total_items=inventory.total_files,
                    bytes_processed=result.bytes_copied,
                    bytes_total=inventory.total_bytes,
                    current_folder=tracker.snapshot(status=result.status).current_folder,
                    folder_percent=tracker.snapshot(status=result.status).folder_percent,
                    file_percent=tracker.snapshot(status=result.status).file_percent,
                    processed_folders=tracker.snapshot(status=result.status).processed_folders,
                    total_folders=inventory.total_groups,
                    item_bytes_processed=tracker.snapshot(status=result.status).item_bytes_processed,
                    item_bytes_total=tracker.snapshot(status=result.status).item_bytes_total,
                    folder_bytes_processed=tracker.snapshot(status=result.status).folder_bytes_processed,
                    folder_bytes_total=tracker.snapshot(status=result.status).folder_bytes_total,
                )
            )
            return result
        except OSError as exc:
            raise CopyExecutionError(f"Parallel copy failed: {exc}") from exc
        finally:
            with self._lock:
                self._active = False
                self._cancel_requested = False

    def cancel(self) -> bool:
        with self._lock:
            if not self._active or self._cancel_requested:
                return False
            self._cancel_requested = True
        self._logger.info("Cancellation requested for parallel folder copy.")
        return True

    def is_running(self) -> bool:
        with self._lock:
            return self._active

    def _emit_progress_until_finished(
        self,
        futures: Iterable[Future[None]],
        tracker_signal: threading.Event,
        tracker: _ProgressTracker,
        on_event: EventCallback,
    ) -> None:
        while True:
            completed = all(future.done() for future in futures)
            tracker_signal.wait(self.PROGRESS_INTERVAL_SECONDS)
            tracker_signal.clear()
            on_event(tracker.snapshot(status=JobStatus.CANCELLING if self._cancel_requested else JobStatus.RUNNING))
            if completed:
                break

    def _copy_group(
        self,
        *,
        folder_key: str,
        tasks: tuple[_CopyTask, ...],
        job: CopyJob,
        tracker: _ProgressTracker,
    ) -> None:
        for task in tasks:
            if self._cancel_requested:
                break
            self._copy_file(task=task, job=job, tracker=tracker)
        tracker.mark_group_completed(folder_key)

    def _copy_file(self, *, task: _CopyTask, job: CopyJob, tracker: _ProgressTracker) -> None:
        temporary_path = task.destination_path.with_name(
            f".{task.destination_path.name}.part-{job.job_id}-{uuid4().hex[:6]}"
        )
        bytes_written = 0
        try:
            with self._filesystem.open_binary(task.source_path, "rb") as source_handle:
                with self._filesystem.open_binary(temporary_path, "wb") as destination_handle:
                    while True:
                        if self._cancel_requested:
                            raise InterruptedError()
                        chunk = source_handle.read(self._buffer_size)
                        if not chunk:
                            break
                        destination_handle.write(chunk)
                        bytes_written += len(chunk)
                        tracker.update_chunk(
                            folder_key=task.folder_key,
                            relative_path=task.relative_path,
                            destination_path=task.destination_path,
                            chunk_size=len(chunk),
                            bytes_written_for_file=bytes_written,
                            file_size=task.size,
                        )
            self._filesystem.copy_stat(task.source_path, temporary_path)
            self._filesystem.replace_file(temporary_path, task.destination_path)
            self._log_writer.write_line(
                job.request.log_file,
                f"Copied {task.relative_path} to {task.destination_path}",
            )
            tracker.mark_file_completed(
                folder_key=task.folder_key,
                relative_path=task.relative_path,
                destination_path=task.destination_path,
                file_size=task.size,
            )
        except InterruptedError:
            self._filesystem.remove_file(temporary_path, missing_ok=True)
        except OSError as exc:
            self._filesystem.remove_file(temporary_path, missing_ok=True)
            self._log_writer.write_line(job.request.log_file, f"Failed to copy {task.relative_path}: {exc}")
            tracker.mark_file_failed(
                folder_key=task.folder_key,
                relative_path=task.relative_path,
                destination_path=task.destination_path,
            )

    def _build_inventory(self, job: CopyJob) -> _CopyInventory:
        tasks_by_group: dict[str, list[_CopyTask]] = {}
        destination_directories: list[Path] = []
        total_files = 0
        total_bytes = 0
        skipped_files = 0
        group_total_bytes: dict[str, int] = {}
        stack = [job.request.source]

        while stack:
            current = stack.pop()
            try:
                with os.scandir(self._filesystem.windows_api_path(current)) as entries:
                    for entry in entries:
                        source_path = current / entry.name
                        relative_path = source_path.relative_to(job.request.source)
                        try:
                            if self._filesystem._is_reparse_point(entry):
                                skipped_files += 1
                                self._log_writer.write_line(
                                    job.request.log_file,
                                    f"Skipped {relative_path}: symbolic link or junction.",
                                )
                                continue
                            if entry.is_dir(follow_symlinks=False):
                                destination_directories.append(job.request.destination / relative_path)
                                stack.append(source_path)
                                continue
                            if entry.is_file(follow_symlinks=False):
                                size = entry.stat(follow_symlinks=False).st_size
                                folder_key = relative_path.parts[0] if len(relative_path.parts) > 1 else "[root files]"
                                task = _CopyTask(
                                    source_path=source_path,
                                    destination_path=job.request.destination / relative_path,
                                    relative_path=relative_path,
                                    size=size,
                                    folder_key=folder_key,
                                )
                                tasks_by_group.setdefault(folder_key, []).append(task)
                                total_files += 1
                                total_bytes += size
                                group_total_bytes[folder_key] = group_total_bytes.get(folder_key, 0) + size
                        except OSError as exc:
                            skipped_files += 1
                            self._log_writer.write_line(job.request.log_file, f"Skipped {relative_path}: {exc}")
            except OSError as exc:
                relative_dir = current.relative_to(job.request.source) if current != job.request.source else Path(".")
                self._log_writer.write_line(job.request.log_file, f"Skipped folder {relative_dir}: {exc}")

        ordered_groups = {
            folder_key: tuple(sorted(tasks, key=lambda task: (str(task.relative_path.parent), str(task.relative_path))))
            for folder_key, tasks in sorted(tasks_by_group.items())
        }
        destination_directories = sorted(set(destination_directories))
        return _CopyInventory(
            tasks_by_group=ordered_groups,
            destination_directories=tuple(destination_directories),
            total_files=total_files,
            total_bytes=total_bytes,
            total_groups=max(1, len(ordered_groups)),
            skipped_files=skipped_files,
            group_total_bytes=group_total_bytes or {"[root files]": 0},
        )

    @staticmethod
    def _build_result(
        *,
        job: CopyJob,
        tracker: _ProgressTracker,
        skipped_files: int,
        cancelled: bool,
    ) -> CopyResult:
        copied_files = tracker.copied_files
        failed_files = tracker.failed_files
        bytes_copied = tracker.copied_bytes
        if cancelled:
            return CopyResult(
                job_id=job.job_id,
                status=JobStatus.CANCELLED,
                level=MessageLevel.WARNING,
                summary="Parallel copy cancelled by user. Partial files may already exist.",
                log_file=job.request.log_file,
                copied_files=copied_files,
                skipped_files=skipped_files,
                failed_files=failed_files,
                bytes_copied=bytes_copied,
            )
        if failed_files:
            return CopyResult(
                job_id=job.job_id,
                status=JobStatus.FAILED,
                level=MessageLevel.ERROR,
                summary=(
                    f"Parallel copy finished with {copied_files} copied, "
                    f"{skipped_files} skipped, and {failed_files} failed."
                ),
                log_file=job.request.log_file,
                copied_files=copied_files,
                skipped_files=skipped_files,
                failed_files=failed_files,
                bytes_copied=bytes_copied,
            )
        level = MessageLevel.WARNING if skipped_files else MessageLevel.SUCCESS
        summary = f"Parallel copy finished with {copied_files} copied and {skipped_files} skipped."
        return CopyResult(
            job_id=job.job_id,
            status=JobStatus.COMPLETED,
            level=level,
            summary=summary,
            log_file=job.request.log_file,
            copied_files=copied_files,
            skipped_files=skipped_files,
            failed_files=failed_files,
            bytes_copied=bytes_copied,
        )
