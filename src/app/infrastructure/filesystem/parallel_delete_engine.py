"""Parallel delete engine with verification-aware progress events."""

from __future__ import annotations

import os
import stat as stat_module
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from app.domain.enums import JobStatus, MessageLevel
from app.domain.errors import CopyExecutionError
from app.domain.models import DeleteJob, DeleteProgressEvent, DeleteResult
from app.domain.ports import DeleteEventCallback, DeleteExecutionEngine
from app.infrastructure.logging.operation_log_writer import OperationLogWriter

from .local_filesystem import LocalFileSystem


@dataclass(frozen=True, slots=True)
class _DeleteFileTask:
    path: Path
    relative_path: Path
    size: int
    folder_key: str


@dataclass(frozen=True, slots=True)
class _DeleteDirectoryTask:
    path: Path
    relative_path: Path
    folder_key: str
    depth: int


@dataclass(frozen=True, slots=True)
class _DeleteInventory:
    file_tasks: tuple[_DeleteFileTask, ...]
    directory_tasks: tuple[_DeleteDirectoryTask, ...]
    total_items: int
    total_bytes: int
    total_directories: int
    unreadable_items: int
    group_total_bytes: dict[str, int]
    target_is_directory: bool


class _DeleteProgressTracker:
    def __init__(
        self,
        *,
        job_id: str,
        log_file: Path,
        total_items: int,
        total_bytes: int,
        total_directories: int,
        group_total_bytes: dict[str, int],
        unreadable_items: int,
        signal: threading.Event,
    ) -> None:
        self.job_id = job_id
        self.log_file = log_file
        self.total_items = total_items
        self.total_bytes = total_bytes
        self.total_directories = total_directories
        self.group_total_bytes = group_total_bytes
        self._signal = signal
        self._lock = threading.Lock()
        self.deleted_files = 0
        self.deleted_directories = 0
        self.failed_items = unreadable_items
        self.processed_steps = unreadable_items
        self.deleted_bytes = 0
        self.group_bytes = {key: 0 for key in group_total_bytes}
        self.latest_item: str | None = None
        self.latest_folder: str | None = None
        self.latest_item_bytes = 0
        self.latest_item_total: int | None = None
        self.latest_folder_bytes = 0
        self.latest_folder_total: int | None = None
        self.latest_item_succeeded = True
        self.latest_message_override: str | None = None

    def mark_file_deleted(self, task: _DeleteFileTask) -> None:
        with self._lock:
            self.deleted_files += 1
            self.processed_steps += 1
            self.deleted_bytes += task.size
            self.group_bytes[task.folder_key] = self.group_bytes.get(task.folder_key, 0) + task.size
            self.latest_item = str(task.relative_path)
            self.latest_folder = task.folder_key
            self.latest_item_bytes = task.size
            self.latest_item_total = task.size
            self.latest_folder_bytes = self.group_bytes.get(task.folder_key, 0)
            self.latest_folder_total = self.group_total_bytes.get(task.folder_key)
            self.latest_item_succeeded = True
            self.latest_message_override = None
        self._signal.set()

    def mark_directory_deleted(self, task: _DeleteDirectoryTask) -> None:
        with self._lock:
            self.deleted_directories += 1
            self.processed_steps += 1
            self.latest_item = str(task.relative_path) if str(task.relative_path) != "." else task.path.name
            self.latest_folder = task.folder_key
            self.latest_item_bytes = 0
            self.latest_item_total = None
            self.latest_folder_bytes = self.group_bytes.get(task.folder_key, 0)
            self.latest_folder_total = self.group_total_bytes.get(task.folder_key)
            self.latest_item_succeeded = True
            self.latest_message_override = None
        self._signal.set()

    def mark_item_failed(self, *, relative_path: Path, folder_key: str, item_size: int | None) -> None:
        with self._lock:
            self.failed_items += 1
            self.processed_steps += 1
            self.latest_item = str(relative_path)
            self.latest_folder = folder_key
            self.latest_item_bytes = 0
            self.latest_item_total = item_size
            self.latest_folder_bytes = self.group_bytes.get(folder_key, 0)
            self.latest_folder_total = self.group_total_bytes.get(folder_key)
            self.latest_item_succeeded = False
            self.latest_message_override = None
        self._signal.set()

    def mark_item_already_removed(self, *, relative_path: Path, folder_key: str, item_size: int | None) -> None:
        with self._lock:
            self.processed_steps += 1
            self.latest_item = str(relative_path)
            self.latest_folder = folder_key
            self.latest_item_bytes = 0
            self.latest_item_total = item_size
            self.latest_folder_bytes = self.group_bytes.get(folder_key, 0)
            self.latest_folder_total = self.group_total_bytes.get(folder_key)
            self.latest_item_succeeded = True
            self.latest_message_override = f"Skipped missing {relative_path}; it was already removed."
        self._signal.set()

    def mark_external_completion_detected(self) -> None:
        with self._lock:
            self.latest_item = "Target changed outside this job."
            self.latest_folder = "Verifying final state."
            self.latest_item_bytes = 0
            self.latest_item_total = None
            self.latest_folder_bytes = 0
            self.latest_folder_total = None
            self.latest_item_succeeded = True
            self.latest_message_override = "Delete target changed externally; verifying final state."
        self._signal.set()

    def snapshot(self, *, status: JobStatus, message_override: str | None = None) -> DeleteProgressEvent:
        with self._lock:
            overall_percent = self._percent(self.processed_steps, self.total_items)
            folder_percent = self._percent(self.latest_folder_bytes, self.latest_folder_total)
            file_percent = None
            if self.latest_item is not None:
                file_percent = 100 if self.latest_item_succeeded else 0
            message = message_override or self.latest_message_override or "Deleting selected items."
            if message_override is None and self.latest_item:
                message = self.latest_message_override or f"Deleting {self.latest_item}"
            return DeleteProgressEvent(
                status=status,
                level=MessageLevel.INFO,
                message=message,
                raw_line=message,
                percent=overall_percent,
                current_item=self.latest_item,
                log_file=self.log_file,
                job_id=self.job_id,
                processed_items=self.processed_steps,
                total_items=self.total_items,
                bytes_processed=self.deleted_bytes,
                bytes_total=self.total_bytes,
                current_folder=self.latest_folder,
                folder_percent=folder_percent,
                file_percent=file_percent,
                processed_folders=self.deleted_directories,
                total_folders=self.total_directories,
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


class ParallelDeleteEngine(DeleteExecutionEngine):
    """Delete files first, then remove directories, and verify the final outcome."""

    PROGRESS_INTERVAL_SECONDS = 0.15
    EXTERNAL_COMPLETION_CHECK_SECONDS = 1.0
    DELETE_RETRY_COUNT = 5
    DELETE_RETRY_DELAY_SECONDS = 0.2

    def __init__(
        self,
        filesystem: LocalFileSystem,
        log_writer: OperationLogWriter,
        logger,
    ) -> None:
        self._filesystem = filesystem
        self._log_writer = log_writer
        self._logger = logger
        self._lock = threading.Lock()
        self._active = False
        self._cancel_requested = False

    def execute(self, job: DeleteJob, on_event: DeleteEventCallback) -> DeleteResult:
        with self._lock:
            if self._active:
                raise CopyExecutionError("Another delete job is already running.")
            self._active = True
            self._cancel_requested = False

        try:
            inventory = self._build_inventory(job)
            tracker_signal = threading.Event()
            tracker = _DeleteProgressTracker(
                job_id=job.job_id,
                log_file=job.request.log_file,
                total_items=inventory.total_items,
                total_bytes=inventory.total_bytes,
                total_directories=inventory.total_directories,
                group_total_bytes=inventory.group_total_bytes,
                unreadable_items=inventory.unreadable_items,
                signal=tracker_signal,
            )

            self._log_writer.write_line(
                job.request.log_file,
                (
                    f"Delete prepared for {job.request.target} with "
                    f"{'parallel' if job.request.profile.parallel_enabled else 'single-thread'} execution, "
                    f"{inventory.total_items} total items, {inventory.total_directories} folders, "
                    f"and {inventory.total_bytes} bytes."
                ),
            )

            on_event(
                DeleteProgressEvent(
                    status=JobStatus.DELETING,
                    level=MessageLevel.INFO,
                    message="Starting delete operation.",
                    raw_line="Starting delete operation.",
                    log_file=job.request.log_file,
                    job_id=job.job_id,
                    total_items=inventory.total_items,
                    bytes_total=inventory.total_bytes,
                    total_folders=inventory.total_directories,
                )
            )

            external_completion_detected = self._delete_files(
                job=job,
                inventory=inventory,
                tracker=tracker,
                tracker_signal=tracker_signal,
                on_event=on_event,
            )
            if not self._cancel_requested and not external_completion_detected:
                external_completion_detected = self._delete_directories(
                    job=job,
                    inventory=inventory,
                    tracker=tracker,
                    tracker_signal=tracker_signal,
                    on_event=on_event,
                )
            if external_completion_detected and not self._cancel_requested:
                self._finish_externally_emptied_target(job=job, tracker=tracker)

            on_event(tracker.snapshot(status=JobStatus.VERIFYING, message_override="Verifying delete status."))
            result = self._build_result(
                job=job,
                inventory=inventory,
                tracker=tracker,
                external_completion_detected=external_completion_detected,
            )
            final_snapshot = tracker.snapshot(status=result.status, message_override=result.summary)
            on_event(
                DeleteProgressEvent(
                    status=result.status,
                    level=result.level,
                    message=result.summary,
                    raw_line=result.summary,
                    percent=100 if result.status == JobStatus.COMPLETED else final_snapshot.percent,
                    current_item=final_snapshot.current_item,
                    log_file=result.log_file,
                    job_id=result.job_id,
                    processed_items=final_snapshot.processed_items,
                    total_items=final_snapshot.total_items,
                    bytes_processed=result.bytes_deleted,
                    bytes_total=final_snapshot.bytes_total,
                    current_folder=final_snapshot.current_folder,
                    folder_percent=final_snapshot.folder_percent,
                    file_percent=final_snapshot.file_percent,
                    processed_folders=result.deleted_folders,
                    total_folders=final_snapshot.total_folders,
                    item_bytes_processed=final_snapshot.item_bytes_processed,
                    item_bytes_total=final_snapshot.item_bytes_total,
                    folder_bytes_processed=final_snapshot.folder_bytes_processed,
                    folder_bytes_total=final_snapshot.folder_bytes_total,
                )
            )
            return result
        except OSError as exc:
            raise CopyExecutionError(f"Delete failed: {exc}") from exc
        finally:
            with self._lock:
                self._active = False
                self._cancel_requested = False

    def cancel(self) -> bool:
        with self._lock:
            if not self._active or self._cancel_requested:
                return False
            self._cancel_requested = True
        self._logger.info("Cancellation requested for delete job.")
        return True

    def is_running(self) -> bool:
        with self._lock:
            return self._active

    def _delete_files(
        self,
        *,
        job: DeleteJob,
        inventory: _DeleteInventory,
        tracker: _DeleteProgressTracker,
        tracker_signal: threading.Event,
        on_event: DeleteEventCallback,
    ) -> bool:
        if not inventory.file_tasks:
            return False

        max_workers = job.request.profile.parallel_workers if job.request.profile.parallel_enabled else 1
        executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="parallel-delete-files")
        external_completion_signal = threading.Event()
        external_completion_detected = False
        executor_shutdown = False
        try:
            futures = [
                executor.submit(
                    self._delete_file_task,
                    task=task,
                    job=job,
                    tracker=tracker,
                    external_completion_signal=external_completion_signal,
                )
                for task in inventory.file_tasks
            ]
            external_completion_detected = self._emit_progress_until_finished(
                futures,
                tracker_signal,
                tracker,
                on_event,
                JobStatus.DELETING,
                job=job,
                external_completion_signal=external_completion_signal,
            )
            if external_completion_detected:
                self._log_writer.write_line(
                    job.request.log_file,
                    "Delete target is already empty or gone; cancelling pending stale file tasks.",
                )
                executor.shutdown(wait=True, cancel_futures=True)
            else:
                executor.shutdown(wait=True)
            executor_shutdown = True
            for future in futures:
                if not future.cancelled():
                    future.result()
            return external_completion_detected
        finally:
            if not executor_shutdown:
                executor.shutdown(wait=True)

    def _delete_directories(
        self,
        *,
        job: DeleteJob,
        inventory: _DeleteInventory,
        tracker: _DeleteProgressTracker,
        tracker_signal: threading.Event,
        on_event: DeleteEventCallback,
    ) -> bool:
        if not inventory.directory_tasks:
            return False

        max_workers = job.request.profile.parallel_workers if job.request.profile.parallel_enabled else 1
        directories_by_depth: dict[int, list[_DeleteDirectoryTask]] = {}
        for task in inventory.directory_tasks:
            directories_by_depth.setdefault(task.depth, []).append(task)

        for depth in sorted(directories_by_depth.keys(), reverse=True):
            if self._cancel_requested:
                break
            batch = directories_by_depth[depth]
            executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="parallel-delete-dirs")
            external_completion_signal = threading.Event()
            external_completion_detected = False
            executor_shutdown = False
            try:
                futures = [
                    executor.submit(
                        self._delete_directory_task,
                        task=task,
                        job=job,
                        tracker=tracker,
                        external_completion_signal=external_completion_signal,
                    )
                    for task in batch
                ]
                external_completion_detected = self._emit_progress_until_finished(
                    futures,
                    tracker_signal,
                    tracker,
                    on_event,
                    JobStatus.DELETING,
                    job=job,
                    external_completion_signal=external_completion_signal,
                )
                if external_completion_detected:
                    self._log_writer.write_line(
                        job.request.log_file,
                        "Delete target is already empty or gone; cancelling pending stale folder tasks.",
                    )
                    executor.shutdown(wait=True, cancel_futures=True)
                else:
                    executor.shutdown(wait=True)
                executor_shutdown = True
                for future in futures:
                    if not future.cancelled():
                        future.result()
                if external_completion_detected:
                    return True
            finally:
                if not executor_shutdown:
                    executor.shutdown(wait=True)
        return False

    def _emit_progress_until_finished(
        self,
        futures: Iterable[Future[None]],
        tracker_signal: threading.Event,
        tracker: _DeleteProgressTracker,
        on_event: DeleteEventCallback,
        status: JobStatus,
        job: DeleteJob,
        external_completion_signal: threading.Event | None = None,
    ) -> bool:
        future_list = list(futures)
        if not future_list:
            return False
        next_external_check = time.monotonic() + self.EXTERNAL_COMPLETION_CHECK_SECONDS
        while True:
            completed = all(future.done() for future in future_list)
            tracker_signal.wait(self.PROGRESS_INTERVAL_SECONDS)
            tracker_signal.clear()
            on_event(tracker.snapshot(status=JobStatus.CANCELLING if self._cancel_requested else status))
            if external_completion_signal is not None and external_completion_signal.is_set():
                on_event(
                    tracker.snapshot(
                        status=JobStatus.VERIFYING,
                        message_override="Delete target changed externally; verifying final state.",
                    )
                )
                return True
            if not completed and not self._cancel_requested and time.monotonic() >= next_external_check:
                next_external_check = time.monotonic() + self.EXTERNAL_COMPLETION_CHECK_SECONDS
                if self._target_is_effectively_empty(job.request.target):
                    if external_completion_signal is not None:
                        external_completion_signal.set()
                    tracker.mark_external_completion_detected()
                    on_event(
                        tracker.snapshot(
                            status=JobStatus.VERIFYING,
                            message_override="Delete target is already empty; verifying final state.",
                        )
                    )
                    return True
            if completed:
                break
        return False

    def _delete_file_task(
        self,
        *,
        task: _DeleteFileTask,
        job: DeleteJob,
        tracker: _DeleteProgressTracker,
        external_completion_signal: threading.Event,
    ) -> None:
        if self._cancel_requested or external_completion_signal.is_set():
            return
        try:
            removed = self._remove_file(task.path)
            if self._cancel_requested or external_completion_signal.is_set():
                return
            if removed:
                tracker.mark_file_deleted(task)
                return
            self._handle_already_removed_file(
                task=task,
                job=job,
                tracker=tracker,
                external_completion_signal=external_completion_signal,
            )
        except OSError as exc:
            self._log_writer.write_line(job.request.log_file, f"Failed to delete {task.relative_path}: {exc}")
            tracker.mark_item_failed(relative_path=task.relative_path, folder_key=task.folder_key, item_size=task.size)

    def _delete_directory_task(
        self,
        *,
        task: _DeleteDirectoryTask,
        job: DeleteJob,
        tracker: _DeleteProgressTracker,
        external_completion_signal: threading.Event,
    ) -> None:
        if self._cancel_requested or external_completion_signal.is_set():
            return
        try:
            removed = self._remove_directory(task.path)
            if self._cancel_requested or external_completion_signal.is_set():
                return
            if removed:
                tracker.mark_directory_deleted(task)
                return
            self._handle_already_removed_directory(
                task=task,
                job=job,
                tracker=tracker,
                external_completion_signal=external_completion_signal,
            )
        except OSError as exc:
            self._log_writer.write_line(job.request.log_file, f"Failed to delete folder {task.relative_path}: {exc}")
            tracker.mark_item_failed(relative_path=task.relative_path, folder_key=task.folder_key, item_size=None)

    def _handle_already_removed_file(
        self,
        *,
        task: _DeleteFileTask,
        job: DeleteJob,
        tracker: _DeleteProgressTracker,
        external_completion_signal: threading.Event,
    ) -> None:
        if self._target_is_effectively_empty(job.request.target):
            self._signal_external_completion(
                job=job,
                tracker=tracker,
                external_completion_signal=external_completion_signal,
            )
            return
        tracker.mark_item_already_removed(relative_path=task.relative_path, folder_key=task.folder_key, item_size=task.size)

    def _handle_already_removed_directory(
        self,
        *,
        task: _DeleteDirectoryTask,
        job: DeleteJob,
        tracker: _DeleteProgressTracker,
        external_completion_signal: threading.Event,
    ) -> None:
        if self._target_is_effectively_empty(job.request.target):
            self._signal_external_completion(
                job=job,
                tracker=tracker,
                external_completion_signal=external_completion_signal,
            )
            return
        tracker.mark_item_already_removed(relative_path=task.relative_path, folder_key=task.folder_key, item_size=None)

    def _signal_external_completion(
        self,
        *,
        job: DeleteJob,
        tracker: _DeleteProgressTracker,
        external_completion_signal: threading.Event,
    ) -> None:
        if external_completion_signal.is_set():
            return
        external_completion_signal.set()
        tracker.mark_external_completion_detected()
        self._log_writer.write_line(
            job.request.log_file,
            "Delete target changed externally; cancelling pending stale delete tasks.",
        )

    def _build_inventory(self, job: DeleteJob) -> _DeleteInventory:
        target = job.request.target
        if self._filesystem.is_file(target):
            size = self._safe_stat_size(target)
            folder_key = target.parent.name or "[selected file]"
            return _DeleteInventory(
                file_tasks=(
                    _DeleteFileTask(
                        path=target,
                        relative_path=Path(target.name),
                        size=size,
                        folder_key=folder_key,
                    ),
                ),
                directory_tasks=(),
                total_items=1,
                total_bytes=size,
                total_directories=0,
                unreadable_items=0,
                group_total_bytes={folder_key: size},
                target_is_directory=False,
            )

        file_tasks: list[_DeleteFileTask] = []
        directory_tasks: list[_DeleteDirectoryTask] = []
        unreadable_items = 0
        total_bytes = 0
        group_total_bytes: dict[str, int] = {}
        stack = [target]

        while stack:
            current = stack.pop()
            try:
                with os.scandir(self._filesystem.windows_api_path(current)) as entries:
                    for entry in entries:
                        path = current / entry.name
                        relative_path = path.relative_to(target)
                        folder_key = relative_path.parts[0] if relative_path.parts else (target.name or "[selected folder]")
                        try:
                            is_reparse_point = self._filesystem._is_reparse_point(entry)
                            is_directory = entry.is_dir(follow_symlinks=False)
                            if is_directory and not is_reparse_point:
                                directory_tasks.append(
                                    _DeleteDirectoryTask(
                                        path=path,
                                        relative_path=relative_path,
                                        folder_key=folder_key,
                                        depth=len(relative_path.parts),
                                    )
                                )
                                stack.append(path)
                                continue

                            if is_directory:
                                directory_tasks.append(
                                    _DeleteDirectoryTask(
                                        path=path,
                                        relative_path=relative_path,
                                        folder_key=folder_key,
                                        depth=len(relative_path.parts),
                                    )
                                )
                                continue

                            size = entry.stat(follow_symlinks=False).st_size
                            file_tasks.append(
                                _DeleteFileTask(
                                    path=path,
                                    relative_path=relative_path,
                                    size=size,
                                    folder_key=folder_key,
                                )
                            )
                            total_bytes += size
                            group_total_bytes[folder_key] = group_total_bytes.get(folder_key, 0) + size
                        except OSError as exc:
                            unreadable_items += 1
                            self._log_writer.write_line(job.request.log_file, f"Failed to inspect {relative_path}: {exc}")
            except OSError as exc:
                unreadable_items += 1
                relative_dir = current.relative_to(target) if current != target else Path(".")
                self._log_writer.write_line(job.request.log_file, f"Failed to inspect folder {relative_dir}: {exc}")

        if job.request.profile.delete_root:
            directory_tasks.append(
                _DeleteDirectoryTask(
                    path=target,
                    relative_path=Path("."),
                    folder_key=target.name or "[selected folder]",
                    depth=0,
                )
            )

        total_items = len(file_tasks) + len(directory_tasks) + unreadable_items
        if not group_total_bytes:
            group_total_bytes = {target.name or "[selected folder]": 0}
        return _DeleteInventory(
            file_tasks=tuple(file_tasks),
            directory_tasks=tuple(directory_tasks),
            total_items=max(1, total_items),
            total_bytes=total_bytes,
            total_directories=len(directory_tasks),
            unreadable_items=unreadable_items,
            group_total_bytes=group_total_bytes,
            target_is_directory=True,
        )

    def _finish_externally_emptied_target(self, *, job: DeleteJob, tracker: _DeleteProgressTracker) -> None:
        target = job.request.target
        if not job.request.profile.delete_root or not self._filesystem.is_dir(target):
            return
        try:
            self._remove_directory(target)
            self._log_writer.write_line(job.request.log_file, "Deleted folder . after external empty-target verification.")
            tracker.mark_directory_deleted(
                _DeleteDirectoryTask(
                    path=target,
                    relative_path=Path("."),
                    folder_key=target.name or "[selected folder]",
                    depth=0,
                )
            )
        except OSError as exc:
            self._log_writer.write_line(job.request.log_file, f"Failed to delete emptied target folder: {exc}")

    def _build_result(
        self,
        *,
        job: DeleteJob,
        inventory: _DeleteInventory,
        tracker: _DeleteProgressTracker,
        external_completion_detected: bool = False,
    ) -> DeleteResult:
        remaining_items = self._count_remaining_items(job.request.target, delete_root=job.request.profile.delete_root)
        target_deleted = not self._filesystem.exists(job.request.target) if job.request.profile.delete_root else False
        self._log_writer.write_line(
            job.request.log_file,
            f"Verification complete. Remaining items: {remaining_items}. Target deleted: {target_deleted}.",
        )
        verified_complete = remaining_items == 0 and (not job.request.profile.delete_root or target_deleted)
        failed_items = 0 if external_completion_detected and verified_complete else tracker.failed_items

        if self._cancel_requested:
            return DeleteResult(
                job_id=job.job_id,
                status=JobStatus.CANCELLED,
                level=MessageLevel.WARNING,
                summary=(
                    f"Delete cancelled by user after removing {tracker.deleted_files} files and "
                    f"{tracker.deleted_directories} folders."
                ),
                log_file=job.request.log_file,
                deleted_files=tracker.deleted_files,
                deleted_folders=tracker.deleted_directories,
                failed_items=tracker.failed_items,
                bytes_deleted=tracker.deleted_bytes,
                remaining_items=remaining_items,
                target_deleted=target_deleted,
            )

        if failed_items or remaining_items or (job.request.profile.delete_root and not target_deleted):
            return DeleteResult(
                job_id=job.job_id,
                status=JobStatus.FAILED,
                level=MessageLevel.ERROR,
                summary=(
                    f"Delete finished with {tracker.deleted_files} files removed, "
                    f"{tracker.deleted_directories} folders removed, {failed_items} failures, "
                    f"and {remaining_items} items still present."
                ),
                log_file=job.request.log_file,
                deleted_files=tracker.deleted_files,
                deleted_folders=tracker.deleted_directories,
                failed_items=failed_items,
                bytes_deleted=tracker.deleted_bytes,
                remaining_items=remaining_items,
                target_deleted=target_deleted,
            )

        if external_completion_detected:
            summary = "Delete completed. The target was already empty or removed externally."
        else:
            summary = (
                f"Delete completed. Removed {tracker.deleted_files} files and {tracker.deleted_directories} folders."
                if job.request.profile.delete_root or inventory.target_is_directory
                else f"Delete completed. Removed {tracker.deleted_files} files."
            )
        return DeleteResult(
            job_id=job.job_id,
            status=JobStatus.COMPLETED,
            level=MessageLevel.SUCCESS,
            summary=summary,
            log_file=job.request.log_file,
            deleted_files=tracker.deleted_files,
            deleted_folders=tracker.deleted_directories,
            failed_items=failed_items,
            bytes_deleted=tracker.deleted_bytes,
            remaining_items=remaining_items,
            target_deleted=target_deleted,
        )

    def _remove_file(self, path: Path) -> bool:
        last_error: OSError | None = None
        for attempt in range(self.DELETE_RETRY_COUNT):
            if self._cancel_requested:
                return False
            try:
                self._clear_readonly(path)
                os.remove(self._filesystem.windows_api_path(path))
                return True
            except FileNotFoundError:
                return False
            except OSError as exc:
                last_error = exc
                if attempt == self.DELETE_RETRY_COUNT - 1:
                    break
                time.sleep(self.DELETE_RETRY_DELAY_SECONDS)
        if last_error is not None:
            raise last_error
        return False

    def _remove_directory(self, path: Path) -> bool:
        last_error: OSError | None = None
        for attempt in range(self.DELETE_RETRY_COUNT):
            if self._cancel_requested:
                return False
            try:
                self._clear_readonly(path)
                os.rmdir(self._filesystem.windows_api_path(path))
                return True
            except FileNotFoundError:
                return False
            except OSError as exc:
                last_error = exc
                if attempt == self.DELETE_RETRY_COUNT - 1:
                    break
                time.sleep(self.DELETE_RETRY_DELAY_SECONDS)
        if last_error is not None:
            raise last_error
        return False

    def _count_remaining_items(self, target: Path, *, delete_root: bool) -> int:
        if not self._filesystem.exists(target):
            return 0
        if self._filesystem.is_file(target):
            return 1
        if not self._filesystem.is_dir(target):
            return 1

        remaining = 0
        stack = [target]
        while stack:
            current = stack.pop()
            try:
                with os.scandir(self._filesystem.windows_api_path(current)) as entries:
                    for entry in entries:
                        remaining += 1
                        if entry.is_dir(follow_symlinks=False) and not self._filesystem._is_reparse_point(entry):
                            stack.append(current / entry.name)
            except OSError:
                remaining += 1

        return remaining if not delete_root else remaining + 1

    def _target_is_effectively_empty(self, target: Path) -> bool:
        if not self._filesystem.exists(target):
            return True
        if not self._filesystem.is_dir(target):
            return False
        try:
            with os.scandir(self._filesystem.windows_api_path(target)) as entries:
                return next(entries, None) is None
        except FileNotFoundError:
            return True
        except OSError:
            return False

    def _safe_stat_size(self, path: Path) -> int:
        try:
            return self._filesystem.stat(path, follow_symlinks=False).st_size
        except OSError:
            return 0

    def _clear_readonly(self, path: Path) -> None:
        mode = stat_module.S_IWRITE | stat_module.S_IREAD
        if self._filesystem.is_dir(path):
            mode |= stat_module.S_IEXEC
        try:
            os.chmod(self._filesystem.windows_api_path(path), mode)
        except OSError:
            return
