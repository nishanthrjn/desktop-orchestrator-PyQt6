"""Buffered selective-copy executor for reviewed per-file copy plans."""

from __future__ import annotations

from pathlib import Path
from uuid import uuid4

from app.domain.enums import CopyPlanAction, JobStatus, MessageLevel
from app.domain.models import CopyPlan, CopyProgressEvent, CopyResult, PlannedCopyItem
from app.domain.ports import CancellationCheck, EventCallback
from app.infrastructure.logging.operation_log_writer import OperationLogWriter

from .local_filesystem import LocalFileSystem


class BufferedSelectiveCopyService:
    """Copy selected files with buffered I/O, cancellation, and per-job logging."""

    DEFAULT_BUFFER_SIZE = 1024 * 1024

    def __init__(
        self,
        filesystem: LocalFileSystem,
        log_writer: OperationLogWriter,
        buffer_size: int = DEFAULT_BUFFER_SIZE,
    ) -> None:
        self._filesystem = filesystem
        self._log_writer = log_writer
        self._buffer_size = buffer_size

    def execute(
        self,
        job_id: str,
        plan: CopyPlan,
        log_file: Path,
        on_event: EventCallback,
        is_cancelled: CancellationCheck,
    ) -> CopyResult:
        copied_files = 0
        skipped_files = 0
        failed_files = 0
        bytes_copied = 0
        processed_items = 0
        total_items = len(plan.planned_items)
        copyable_items = tuple(item for item in plan.planned_items if item.action == CopyPlanAction.COPY)
        folder_total_bytes = self._build_folder_total_bytes(copyable_items)
        folder_total_files = self._build_folder_total_files(copyable_items)
        folder_bytes_completed = {key: 0 for key in folder_total_bytes}
        folder_files_completed = {key: 0 for key in folder_total_files}
        completed_folders: set[str] = set()
        created_folders: set[Path] = set()

        for item in plan.planned_items:
            if is_cancelled():
                self._log_writer.write_line(log_file, f"Selective copy cancelled before {item.source_file.relative_path}")
                return self._build_result(job_id, log_file, copied_files, skipped_files, failed_files, bytes_copied, cancelled=True)

            if item.action == CopyPlanAction.SKIP:
                processed_items += 1
                skipped_files += 1
                reason = item.reason or "Skipped by copy plan."
                current_folder = self._folder_key(item)
                self._log_writer.write_line(log_file, f"Skipped {item.source_file.relative_path}: {reason}")
                on_event(
                    self._build_progress_event(
                        job_id,
                        log_file,
                        message=f"Skipped {item.source_file.relative_path}: {reason}",
                        level=MessageLevel.WARNING,
                        current_item=str(item.source_file.relative_path),
                        processed_items=processed_items,
                        total_items=total_items,
                        bytes_copied=bytes_copied,
                        bytes_total=plan.bytes_to_copy,
                        destination_path=item.destination_path,
                        current_folder=current_folder,
                        folder_bytes_processed=folder_bytes_completed.get(current_folder, 0),
                        folder_bytes_total=folder_total_bytes.get(current_folder),
                        processed_folders=len(completed_folders),
                        total_folders=len(folder_total_bytes),
                    )
                )
                continue

            try:
                if item.destination_path.parent not in created_folders:
                    self._filesystem.mkdir(item.destination_path.parent)
                    created_folders.add(item.destination_path.parent)
                    self._log_writer.write_line(log_file, f"Ensured destination folder {item.destination_path.parent}")

                bytes_copied = self._copy_file(
                    job_id,
                    item,
                    log_file,
                    on_event,
                    is_cancelled,
                    processed_items,
                    total_items,
                    bytes_copied,
                    plan.bytes_to_copy,
                    folder_total_bytes,
                    folder_bytes_completed,
                    folder_files_completed,
                    folder_total_files,
                    completed_folders,
                )
                copied_files += 1
                processed_items += 1
                current_folder = self._folder_key(item)
                self._log_writer.write_line(log_file, f"Copied {item.source_file.relative_path} to {item.destination_path}")
                on_event(
                    self._build_progress_event(
                        job_id,
                        log_file,
                        message=f"Copied {item.source_file.relative_path}",
                        level=MessageLevel.SUCCESS,
                        current_item=str(item.source_file.relative_path),
                        processed_items=processed_items,
                        total_items=total_items,
                        bytes_copied=bytes_copied,
                        bytes_total=plan.bytes_to_copy,
                        destination_path=item.destination_path,
                        current_folder=current_folder,
                        folder_bytes_processed=folder_bytes_completed.get(current_folder, 0),
                        folder_bytes_total=folder_total_bytes.get(current_folder),
                        processed_folders=len(completed_folders),
                        total_folders=len(folder_total_bytes),
                        file_percent=100,
                        item_bytes_processed=item.source_file.size,
                        item_bytes_total=item.source_file.size,
                    )
                )
            except InterruptedError:
                self._log_writer.write_line(log_file, f"Selective copy cancelled during {item.source_file.relative_path}")
                return self._build_result(job_id, log_file, copied_files, skipped_files, failed_files, bytes_copied, cancelled=True)
            except OSError as exc:
                failed_files += 1
                processed_items += 1
                current_folder = self._folder_key(item)
                self._log_writer.write_line(log_file, f"Failed to copy {item.source_file.relative_path}: {exc}")
                on_event(
                    self._build_progress_event(
                        job_id,
                        log_file,
                        message=f"Failed to copy {item.source_file.relative_path}: {exc}",
                        level=MessageLevel.ERROR,
                        current_item=str(item.source_file.relative_path),
                        processed_items=processed_items,
                        total_items=total_items,
                        bytes_copied=bytes_copied,
                        bytes_total=plan.bytes_to_copy,
                        destination_path=item.destination_path,
                        current_folder=current_folder,
                        folder_bytes_processed=folder_bytes_completed.get(current_folder, 0),
                        folder_bytes_total=folder_total_bytes.get(current_folder),
                        processed_folders=len(completed_folders),
                        total_folders=len(folder_total_bytes),
                    )
                )

        return self._build_result(job_id, log_file, copied_files, skipped_files, failed_files, bytes_copied, cancelled=False)

    def _copy_file(
        self,
        job_id: str,
        item: PlannedCopyItem,
        log_file: Path,
        on_event: EventCallback,
        is_cancelled: CancellationCheck,
        processed_items: int,
        total_items: int,
        bytes_copied: int,
        bytes_total: int,
        folder_total_bytes: dict[str, int],
        folder_bytes_completed: dict[str, int],
        folder_files_completed: dict[str, int],
        folder_total_files: dict[str, int],
        completed_folders: set[str],
    ) -> int:
        temporary_path = item.destination_path.with_name(f".{item.destination_path.name}.part-{job_id}-{uuid4().hex[:6]}")
        bytes_written = 0
        current_folder = self._folder_key(item)
        try:
            with self._filesystem.open_binary(item.source_file.absolute_path, "rb") as source_handle:
                with self._filesystem.open_binary(temporary_path, "wb") as destination_handle:
                    while True:
                        chunk = source_handle.read(self._buffer_size)
                        if not chunk:
                            break
                        if is_cancelled():
                            raise InterruptedError()
                        destination_handle.write(chunk)
                        bytes_written += len(chunk)
                        total_bytes_written = bytes_copied + bytes_written
                        on_event(
                            self._build_progress_event(
                                job_id,
                                log_file,
                                message=f"Copying {item.source_file.relative_path}",
                                level=MessageLevel.INFO,
                                current_item=str(item.source_file.relative_path),
                                processed_items=processed_items,
                                total_items=total_items,
                                bytes_copied=total_bytes_written,
                                bytes_total=bytes_total,
                                destination_path=item.destination_path,
                                current_folder=current_folder,
                                folder_bytes_processed=folder_bytes_completed.get(current_folder, 0) + bytes_written,
                                folder_bytes_total=folder_total_bytes.get(current_folder),
                                processed_folders=len(completed_folders),
                                total_folders=len(folder_total_bytes),
                                file_percent=self._percent(bytes_written, item.source_file.size),
                                item_bytes_processed=bytes_written,
                                item_bytes_total=item.source_file.size,
                            )
                        )
            self._filesystem.copy_stat(item.source_file.absolute_path, temporary_path)
            self._filesystem.replace_file(temporary_path, item.destination_path)
        except Exception:
            self._filesystem.remove_file(temporary_path, missing_ok=True)
            raise
        folder_bytes_completed[current_folder] = folder_bytes_completed.get(current_folder, 0) + bytes_written
        folder_files_completed[current_folder] = folder_files_completed.get(current_folder, 0) + 1
        if folder_files_completed[current_folder] >= folder_total_files.get(current_folder, 0):
            completed_folders.add(current_folder)
        return bytes_copied + bytes_written

    def _build_progress_event(
        self,
        job_id: str,
        log_file: Path,
        message: str,
        level: MessageLevel,
        current_item: str,
        processed_items: int,
        total_items: int,
        bytes_copied: int,
        bytes_total: int,
        destination_path: Path,
        current_folder: str,
        folder_bytes_processed: int,
        folder_bytes_total: int | None,
        processed_folders: int,
        total_folders: int,
        file_percent: int | None = None,
        item_bytes_processed: int = 0,
        item_bytes_total: int | None = None,
    ) -> CopyProgressEvent:
        percent = 100 if bytes_total == 0 else int((bytes_copied / max(1, bytes_total)) * 100)
        return CopyProgressEvent(
            status=JobStatus.COPYING_SELECTED,
            level=level,
            message=message,
            percent=max(0, min(100, percent)),
            current_item=current_item,
            log_file=log_file,
            job_id=job_id,
            processed_items=processed_items,
            total_items=total_items,
            bytes_processed=bytes_copied,
            bytes_total=bytes_total,
            destination_path=destination_path,
            current_folder=current_folder,
            folder_percent=self._percent(folder_bytes_processed, folder_bytes_total),
            file_percent=file_percent,
            processed_folders=processed_folders,
            total_folders=total_folders,
            item_bytes_processed=item_bytes_processed,
            item_bytes_total=item_bytes_total,
            folder_bytes_processed=folder_bytes_processed,
            folder_bytes_total=folder_bytes_total,
        )

    @staticmethod
    def _folder_key(item: PlannedCopyItem) -> str:
        parent = item.source_file.relative_path.parent
        if parent == Path("."):
            return "[root files]"
        return str(parent)

    @staticmethod
    def _build_folder_total_bytes(items: tuple[PlannedCopyItem, ...]) -> dict[str, int]:
        totals: dict[str, int] = {}
        for item in items:
            key = BufferedSelectiveCopyService._folder_key(item)
            totals[key] = totals.get(key, 0) + item.source_file.size
        return totals

    @staticmethod
    def _build_folder_total_files(items: tuple[PlannedCopyItem, ...]) -> dict[str, int]:
        totals: dict[str, int] = {}
        for item in items:
            key = BufferedSelectiveCopyService._folder_key(item)
            totals[key] = totals.get(key, 0) + 1
        return totals

    @staticmethod
    def _percent(processed: int, total: int | None) -> int | None:
        if total is None:
            return None
        if total <= 0:
            return 100
        return max(0, min(100, int((processed / total) * 100)))

    @staticmethod
    def _build_result(
        job_id: str,
        log_file: Path,
        copied_files: int,
        skipped_files: int,
        failed_files: int,
        bytes_copied: int,
        *,
        cancelled: bool,
    ) -> CopyResult:
        if cancelled:
            return CopyResult(
                job_id=job_id,
                status=JobStatus.CANCELLED,
                level=MessageLevel.WARNING,
                summary="Selective copy cancelled by user.",
                log_file=log_file,
                copied_files=copied_files,
                skipped_files=skipped_files,
                failed_files=failed_files,
                bytes_copied=bytes_copied,
            )
        if failed_files:
            return CopyResult(
                job_id=job_id,
                status=JobStatus.FAILED,
                level=MessageLevel.ERROR,
                summary=f"Selective copy finished with {copied_files} copied, {skipped_files} skipped, and {failed_files} failed.",
                log_file=log_file,
                copied_files=copied_files,
                skipped_files=skipped_files,
                failed_files=failed_files,
                bytes_copied=bytes_copied,
            )
        level = MessageLevel.WARNING if skipped_files else MessageLevel.SUCCESS
        return CopyResult(
            job_id=job_id,
            status=JobStatus.COMPLETED,
            level=level,
            summary=f"Selective copy finished with {copied_files} copied and {skipped_files} skipped.",
            log_file=log_file,
            copied_files=copied_files,
            skipped_files=skipped_files,
            failed_files=failed_files,
            bytes_copied=bytes_copied,
        )
