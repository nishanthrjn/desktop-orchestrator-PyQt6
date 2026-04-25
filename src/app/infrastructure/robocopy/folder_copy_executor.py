"""Sequential robocopy executor for selected-folder copy sessions."""

from __future__ import annotations

import locale
import logging
import os
from pathlib import Path
import subprocess
import threading
import time

from app.domain.enums import FolderCopyStatus, JobStatus, MessageLevel
from app.domain.errors import CopyExecutionError
from app.domain.models import CopyProgressEvent, CopyResult, FolderCopyJob, SelectedFolderCopyPlan
from app.domain.ports import CancellationCheck, EventCallback, FileSystemGateway
from app.infrastructure.logging.operation_log_writer import OperationLogWriter

from .command_builder import RobocopyCommandBuilder
from .exit_codes import classify_robocopy_exit_code
from .output_parser import RobocopyOutputParser


class RobocopyFolderCopyExecutor:
    """Run one robocopy process per selected source folder while sharing a session log."""

    _UI_EVENT_INTERVAL_SECONDS = 0.25

    def __init__(
        self,
        command_builder: RobocopyCommandBuilder,
        output_parser: RobocopyOutputParser,
        filesystem: FileSystemGateway,
        log_writer: OperationLogWriter,
        logger: logging.Logger,
    ) -> None:
        self._command_builder = command_builder
        self._output_parser = output_parser
        self._filesystem = filesystem
        self._log_writer = log_writer
        self._logger = logger
        self._lock = threading.Lock()
        self._process: subprocess.Popen[str] | None = None
        self._cancel_requested = False
        self._last_ui_event_at = 0.0
        self._last_emitted_percent: int | None = None

    def execute(
        self,
        job_id: str,
        plan: SelectedFolderCopyPlan,
        log_file: Path,
        on_event: EventCallback,
        is_cancelled: CancellationCheck,
    ) -> CopyResult:
        self._filesystem.mkdir(log_file.parent)
        self._log_plan(log_file, plan)

        with self._lock:
            if self._process is not None and self._process.poll() is None:
                raise CopyExecutionError("Another robocopy job is already running.")
            self._cancel_requested = False

        jobs = list(plan.folder_jobs)
        completed_folders = 0
        failed_folders = 0
        skipped_folders = 0
        warning_folders = 0
        processed_jobs = 0

        for index, folder_job in enumerate(jobs):
            if self._is_cancelled(is_cancelled):
                cancelled_folders = len(jobs) - index
                return self._build_result(
                    job_id=job_id,
                    log_file=log_file,
                    total_folders=len(jobs),
                    completed_folders=completed_folders,
                    failed_folders=failed_folders,
                    skipped_folders=skipped_folders,
                    warning_folders=warning_folders,
                    cancelled_folders=cancelled_folders,
                )

            if folder_job.status == FolderCopyStatus.SKIPPED:
                skipped_folders += 1
                processed_jobs += 1
                reason = folder_job.error or "Skipped by copy plan."
                self._log_writer.write_line(log_file, f"Skipped {folder_job.source_folder.name}: {reason}")
                on_event(
                    self._build_progress_event(
                        job_id=job_id,
                        log_file=log_file,
                        message=f"Skipped folder {folder_job.source_folder.name}: {reason}",
                        level=MessageLevel.WARNING,
                        current_folder=folder_job.source_folder.name,
                        processed_items=processed_jobs,
                        total_items=len(jobs),
                        processed_folders=completed_folders,
                        total_folders=len(jobs),
                    )
                )
                continue

            command = self._command_builder.build_selected_folder_command(folder_job, log_file)
            self._logger.info("Executing selected-folder job %s with command: %s", job_id, " ".join(command))
            self._log_writer.write_line(log_file, f"Starting {folder_job.source_folder.name} -> {folder_job.destination_folder}")
            on_event(
                self._build_progress_event(
                    job_id=job_id,
                    log_file=log_file,
                    message=f"Starting folder {index + 1}/{len(jobs)}: {folder_job.source_folder.name}",
                    level=MessageLevel.INFO,
                    current_folder=folder_job.source_folder.name,
                    processed_items=processed_jobs,
                    total_items=len(jobs),
                    processed_folders=completed_folders,
                    total_folders=len(jobs),
                    folder_percent=0,
                )
            )

            exit_code = self._run_folder_job(
                job_id=job_id,
                folder_job=folder_job,
                log_file=log_file,
                on_event=on_event,
                processed_items=processed_jobs,
                total_items=len(jobs),
                completed_folders=completed_folders,
                total_folders=len(jobs),
                is_cancelled=is_cancelled,
            )

            if self._is_cancelled(is_cancelled):
                cancelled_folders = len(jobs) - index
                return self._build_result(
                    job_id=job_id,
                    log_file=log_file,
                    total_folders=len(jobs),
                    completed_folders=completed_folders,
                    failed_folders=failed_folders,
                    skipped_folders=skipped_folders,
                    warning_folders=warning_folders,
                    cancelled_folders=cancelled_folders,
                )

            processed_jobs += 1
            classification = classify_robocopy_exit_code(exit_code)
            if classification.is_failure:
                failed_folders += 1
                message = (
                    f"Folder {folder_job.source_folder.name} failed with robocopy exit code {exit_code}. "
                    "Review the log for details."
                )
            else:
                completed_folders += 1
                if classification.is_warning:
                    warning_folders += 1
                message = (
                    f"Folder {folder_job.source_folder.name} completed with robocopy exit code {exit_code}."
                    if classification.is_warning
                    else f"Folder {folder_job.source_folder.name} completed successfully."
                )

            self._log_writer.write_line(log_file, message)
            on_event(
                self._build_progress_event(
                    job_id=job_id,
                    log_file=log_file,
                    message=message,
                    level=classification.level,
                    current_folder=folder_job.source_folder.name,
                    processed_items=processed_jobs,
                    total_items=len(jobs),
                    processed_folders=completed_folders,
                    total_folders=len(jobs),
                    folder_percent=100,
                    percent=self._overall_percent(processed_jobs, len(jobs)),
                )
            )

        return self._build_result(
            job_id=job_id,
            log_file=log_file,
            total_folders=len(jobs),
            completed_folders=completed_folders,
            failed_folders=failed_folders,
            skipped_folders=skipped_folders,
            warning_folders=warning_folders,
            cancelled_folders=0,
        )

    def cancel(self) -> bool:
        with self._lock:
            process = self._process
            if process is None or process.poll() is not None:
                return False
            self._cancel_requested = True

        self._logger.info("Cancellation requested for selected-folder robocopy process %s", process.pid)
        if os.name == "nt":
            self._cancel_windows_process(process)
        else:
            self._terminate_process(process)
        return True

    def is_running(self) -> bool:
        with self._lock:
            return self._process is not None and self._process.poll() is None

    def _run_folder_job(
        self,
        *,
        job_id: str,
        folder_job: FolderCopyJob,
        log_file: Path,
        on_event: EventCallback,
        processed_items: int,
        total_items: int,
        completed_folders: int,
        total_folders: int,
        is_cancelled: CancellationCheck,
    ) -> int | None:
        self._filesystem.mkdir(folder_job.destination_folder.parent)
        self._last_ui_event_at = 0.0
        self._last_emitted_percent = None
        command = self._command_builder.build_selected_folder_command(folder_job, log_file)

        try:
            process = self._spawn_process(command)
        except FileNotFoundError as exc:
            raise CopyExecutionError("Robocopy is not available on this system.") from exc
        except OSError as exc:
            raise CopyExecutionError(f"Unable to launch robocopy: {exc}") from exc

        with self._lock:
            self._process = process

        return_code: int | None = None
        try:
            assert process.stdout is not None
            for raw_line in iter(process.stdout.readline, ""):
                if self._is_cancelled(is_cancelled):
                    if os.name == "nt":
                        self._cancel_windows_process(process)
                    else:
                        self._terminate_process(process)
                if not raw_line and process.poll() is not None:
                    break
                line = raw_line.rstrip("\r\n")
                if not line:
                    continue
                self._emit_output(
                    job_id=job_id,
                    folder_job=folder_job,
                    line=line,
                    log_file=log_file,
                    on_event=on_event,
                    processed_items=processed_items,
                    total_items=total_items,
                    completed_folders=completed_folders,
                    total_folders=total_folders,
                )
            return_code = process.wait()
        finally:
            if process.stdout is not None:
                process.stdout.close()
            with self._lock:
                self._process = None

        return return_code

    def _emit_output(
        self,
        *,
        job_id: str,
        folder_job: FolderCopyJob,
        line: str,
        log_file: Path,
        on_event: EventCallback,
        processed_items: int,
        total_items: int,
        completed_folders: int,
        total_folders: int,
    ) -> None:
        parsed = self._output_parser.parse(line)
        level = self._line_level(line)
        if not self._should_emit_ui_event(level, parsed):
            return

        folder_percent = parsed.percent if parsed is not None else None
        overall_percent = self._overall_percent(processed_items, total_items, folder_percent)
        current_item = parsed.current_item if parsed is not None else folder_job.source_folder.name
        on_event(
            self._build_progress_event(
                job_id=job_id,
                log_file=log_file,
                message=parsed.message if parsed is not None else line,
                level=level,
                current_folder=folder_job.source_folder.name,
                current_item=current_item,
                processed_items=processed_items,
                total_items=total_items,
                processed_folders=completed_folders,
                total_folders=total_folders,
                percent=overall_percent,
                folder_percent=folder_percent,
                file_percent=folder_percent,
            )
        )
        self._last_ui_event_at = time.monotonic()
        self._last_emitted_percent = folder_percent

    def _log_plan(self, log_file: Path, plan: SelectedFolderCopyPlan) -> None:
        self._log_writer.write_line(log_file, "Selected-folder copy plan")
        self._log_writer.write_line(log_file, f"Source root: {plan.source_root}")
        self._log_writer.write_line(log_file, f"Destination root: {plan.destination_root}")
        self._log_writer.write_line(log_file, f"Selected folders: {plan.total_folder_count}")
        for item in plan.selected_folders:
            self._log_writer.write_line(
                log_file,
                f" - {item.relative_path} -> {plan.destination_root / item.relative_path}",
            )

    def _build_result(
        self,
        *,
        job_id: str,
        log_file: Path,
        total_folders: int,
        completed_folders: int,
        failed_folders: int,
        skipped_folders: int,
        warning_folders: int,
        cancelled_folders: int,
    ) -> CopyResult:
        if cancelled_folders:
            summary = (
                f"Selected folder copy cancelled after {completed_folders} completed, "
                f"{failed_folders} failed, {skipped_folders} skipped, and {cancelled_folders} cancelled."
            )
            self._log_writer.write_line(log_file, summary)
            return CopyResult(
                job_id=job_id,
                status=JobStatus.CANCELLED,
                level=MessageLevel.WARNING,
                summary=summary,
                log_file=log_file,
                completed_folders=completed_folders,
                failed_folders=failed_folders,
                cancelled_folders=cancelled_folders,
                skipped_folders=skipped_folders,
                total_folders=total_folders,
            )

        if failed_folders:
            summary = (
                f"Selected folder copy finished with {completed_folders} completed, "
                f"{failed_folders} failed, and {skipped_folders} skipped."
            )
            self._log_writer.write_line(log_file, summary)
            return CopyResult(
                job_id=job_id,
                status=JobStatus.FAILED,
                level=MessageLevel.ERROR,
                summary=summary,
                log_file=log_file,
                completed_folders=completed_folders,
                failed_folders=failed_folders,
                cancelled_folders=0,
                skipped_folders=skipped_folders,
                total_folders=total_folders,
            )

        level = MessageLevel.WARNING if warning_folders or skipped_folders else MessageLevel.SUCCESS
        summary = (
            f"Selected folder copy finished with {completed_folders} completed"
            f"{', ' + str(skipped_folders) + ' skipped' if skipped_folders else ''}."
        )
        if warning_folders:
            summary += " Some folders reported robocopy warnings."
        self._log_writer.write_line(log_file, summary)
        return CopyResult(
            job_id=job_id,
            status=JobStatus.COMPLETED,
            level=level,
            summary=summary,
            log_file=log_file,
            completed_folders=completed_folders,
            failed_folders=0,
            cancelled_folders=0,
            skipped_folders=skipped_folders,
            total_folders=total_folders,
        )

    def _build_progress_event(
        self,
        *,
        job_id: str,
        log_file: Path,
        message: str,
        level: MessageLevel,
        current_folder: str,
        processed_items: int,
        total_items: int,
        processed_folders: int,
        total_folders: int,
        current_item: str | None = None,
        percent: int | None = None,
        folder_percent: int | None = None,
        file_percent: int | None = None,
    ) -> CopyProgressEvent:
        return CopyProgressEvent(
            status=JobStatus.COPYING_SELECTED_FOLDERS,
            level=level,
            message=message,
            raw_line=message,
            percent=percent,
            current_item=current_item or current_folder,
            current_folder=current_folder,
            log_file=log_file,
            job_id=job_id,
            processed_items=processed_items,
            total_items=total_items,
            processed_folders=processed_folders,
            total_folders=total_folders,
            folder_percent=folder_percent,
            file_percent=file_percent,
        )

    def _spawn_process(self, command: list[str]) -> subprocess.Popen[str]:
        creation_flags = 0
        if os.name == "nt":
            creation_flags |= getattr(subprocess, "CREATE_NO_WINDOW", 0)
            creation_flags |= getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)

        return subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            text=True,
            encoding=locale.getpreferredencoding(False),
            errors="replace",
            bufsize=1,
            creationflags=creation_flags,
        )

    def _should_emit_ui_event(self, level: MessageLevel, parsed: object) -> bool:
        if level != MessageLevel.INFO:
            return True
        summary_key = getattr(parsed, "summary_key", None)
        if summary_key is not None:
            return True
        percent = getattr(parsed, "percent", None)
        if percent is not None and percent != self._last_emitted_percent:
            return True
        now = time.monotonic()
        if now - self._last_ui_event_at >= self._UI_EVENT_INTERVAL_SECONDS:
            return True
        return False

    def _is_cancelled(self, is_cancelled: CancellationCheck) -> bool:
        return self._cancel_requested or is_cancelled()

    @staticmethod
    def _line_level(line: str) -> MessageLevel:
        normalized = line.upper()
        if " ERROR " in normalized or normalized.startswith("ERROR"):
            return MessageLevel.ERROR
        if " WARNING " in normalized or normalized.startswith("WARNING"):
            return MessageLevel.WARNING
        return MessageLevel.INFO

    @staticmethod
    def _overall_percent(processed_items: int, total_items: int, current_percent: int | None = None) -> int:
        if total_items <= 0:
            return 100
        progress = float(processed_items)
        if current_percent is not None:
            progress += current_percent / 100.0
        return max(0, min(100, int((progress / total_items) * 100)))

    def _cancel_windows_process(self, process: subprocess.Popen[str]) -> None:
        try:
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T"],
                capture_output=True,
                text=True,
                check=False,
                timeout=10,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError as exc:
            self._logger.warning("taskkill failed for pid %s: %s", process.pid, exc)
        finally:
            if process.poll() is None:
                self._terminate_process(process)

    @staticmethod
    def _terminate_process(process: subprocess.Popen[str]) -> None:
        if process.poll() is not None:
            return
        process.terminate()
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
