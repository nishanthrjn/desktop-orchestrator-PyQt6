"""Run robocopy and stream events back to the application."""

from __future__ import annotations

import locale
import logging
import os
import subprocess
import threading
import time

from app.domain.enums import JobStatus, MessageLevel
from app.domain.errors import CopyExecutionError
from app.domain.models import CopyJob, CopyProgressEvent, CopyResult
from app.domain.ports import CopyExecutionEngine, EventCallback, FileSystemGateway

from .command_builder import RobocopyCommandBuilder
from .exit_codes import classify_robocopy_exit_code
from .output_parser import RobocopyOutputParser


class RobocopyExecutor(CopyExecutionEngine):
    """Stateful executor for a single active robocopy process."""

    _UI_EVENT_INTERVAL_SECONDS = 0.25

    def __init__(
        self,
        command_builder: RobocopyCommandBuilder,
        output_parser: RobocopyOutputParser,
        filesystem: FileSystemGateway,
        logger: logging.Logger,
    ) -> None:
        self._command_builder = command_builder
        self._output_parser = output_parser
        self._filesystem = filesystem
        self._logger = logger
        self._lock = threading.Lock()
        self._process: subprocess.Popen[str] | None = None
        self._cancel_requested = False
        self._last_ui_event_at = 0.0
        self._last_emitted_percent: int | None = None

    def execute(self, job: CopyJob, on_event: EventCallback) -> CopyResult:
        command = self._command_builder.build(job)
        self._filesystem.mkdir(job.request.log_file.parent)

        with self._lock:
            if self._process is not None and self._process.poll() is None:
                raise CopyExecutionError("Another robocopy job is already running.")
            self._cancel_requested = False

        try:
            process = self._spawn_process(command)
        except FileNotFoundError as exc:
            raise CopyExecutionError("Robocopy is not available on this system.") from exc
        except OSError as exc:
            raise CopyExecutionError(f"Unable to launch robocopy: {exc}") from exc

        with self._lock:
            self._process = process

        self._logger.info("Executing job %s with command: %s", job.job_id, " ".join(command))
        return_code: int | None = None
        self._last_ui_event_at = 0.0
        self._last_emitted_percent = None
        try:
            assert process.stdout is not None
            for raw_line in iter(process.stdout.readline, ""):
                if not raw_line and process.poll() is not None:
                    break
                line = raw_line.rstrip("\r\n")
                if not line:
                    continue
                self._emit_output(job, line, on_event)
            return_code = process.wait()
        finally:
            if process.stdout is not None:
                process.stdout.close()
            with self._lock:
                self._process = None

        result = self._build_result(job, return_code)
        on_event(
            CopyProgressEvent(
                status=result.status,
                level=result.level,
                message=result.summary,
                raw_line=result.summary,
                log_file=result.log_file,
                job_id=result.job_id,
            )
        )
        with self._lock:
            self._cancel_requested = False
        return result

    def cancel(self) -> bool:
        with self._lock:
            process = self._process
            if process is None or process.poll() is not None:
                return False
            self._cancel_requested = True

        self._logger.info("Cancellation requested for robocopy process %s", process.pid)
        if os.name == "nt":
            self._cancel_windows_process(process)
        else:
            self._terminate_process(process)
        return True

    def is_running(self) -> bool:
        with self._lock:
            return self._process is not None and self._process.poll() is None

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

    def _emit_output(self, job: CopyJob, line: str, on_event: EventCallback) -> None:
        parsed = self._output_parser.parse(line)
        level = self._line_level(line)
        if not self._should_emit_ui_event(level, parsed):
            return
        status = JobStatus.CANCELLING if self._cancel_requested else JobStatus.RUNNING
        percent = parsed.percent if parsed is not None else None
        current_item = parsed.current_item if parsed is not None else None
        current_folder = None
        if current_item:
            try:
                current_folder = str(os.path.dirname(current_item)) or "[root files]"
            except OSError:
                current_folder = None
        on_event(
            CopyProgressEvent(
                status=status,
                level=level,
                message=parsed.message if parsed is not None else line,
                raw_line=line,
                percent=percent,
                current_item=current_item,
                log_file=job.request.log_file,
                job_id=job.job_id,
                current_folder=current_folder,
                file_percent=percent,
            )
        )
        self._last_ui_event_at = time.monotonic()
        self._last_emitted_percent = percent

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

    @staticmethod
    def _line_level(line: str) -> MessageLevel:
        normalized = line.upper()
        if " ERROR " in normalized or normalized.startswith("ERROR"):
            return MessageLevel.ERROR
        if " WARNING " in normalized or normalized.startswith("WARNING"):
            return MessageLevel.WARNING
        return MessageLevel.INFO

    def _build_result(self, job: CopyJob, exit_code: int | None) -> CopyResult:
        classification = classify_robocopy_exit_code(exit_code, cancelled=self._cancel_requested)

        if classification.status == JobStatus.CANCELLED:
            return CopyResult(
                job_id=job.job_id,
                status=classification.status,
                level=classification.level,
                summary="Copy cancelled by user. Partial files may already exist.",
                log_file=job.request.log_file,
                exit_code=exit_code,
            )

        if exit_code is None:
            return CopyResult(
                job_id=job.job_id,
                status=classification.status,
                level=classification.level,
                summary="Copy failed before robocopy returned an exit code.",
                log_file=job.request.log_file,
                exit_code=exit_code,
            )

        if classification.is_failure:
            return CopyResult(
                job_id=job.job_id,
                status=classification.status,
                level=classification.level,
                summary=f"Copy failed with robocopy exit code {exit_code}. Review the log for details.",
                log_file=job.request.log_file,
                exit_code=exit_code,
            )

        if exit_code in {0, 1}:
            summary = (
                "Copy completed successfully."
                if exit_code == 1
                else "Copy completed. No file changes were required."
            )
            return CopyResult(
                job_id=job.job_id,
                status=classification.status,
                level=classification.level,
                summary=summary,
                log_file=job.request.log_file,
                exit_code=exit_code,
            )

        return CopyResult(
            job_id=job.job_id,
            status=classification.status,
            level=classification.level,
            summary=f"Copy completed with robocopy exit code {exit_code}. Review the log for warnings.",
            log_file=job.request.log_file,
            exit_code=exit_code,
        )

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
