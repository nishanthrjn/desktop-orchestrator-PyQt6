"""Duplicate-aware staged scanning service."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from pathlib import Path
from time import perf_counter

from app.domain.enums import DuplicateDetectionMode, FileClassification, JobStatus, MessageLevel, VerificationLevel
from app.domain.errors import OperationCancelledError
from app.domain.models import DuplicateMatch, FileEntry, ScanProgressEvent, ScanResult, ScanSummary
from app.domain.ports import CancellationCheck, ScanEventCallback
from app.infrastructure.filesystem.local_filesystem import DiscoveredFile, LocalFileSystem
from app.infrastructure.hashing.content_hasher import ContentHasher
from app.infrastructure.logging.operation_log_writer import OperationLogWriter

from .candidate_index import DuplicateCandidateIndex


class DuplicateScanner:
    """Scan source files against destination files with staged content verification."""

    def __init__(self, filesystem: LocalFileSystem, hasher: ContentHasher, log_writer: OperationLogWriter) -> None:
        self._filesystem = filesystem
        self._hasher = hasher
        self._log_writer = log_writer
        self._partial_hash_cache: dict[Path, str] = {}
        self._full_hash_cache: dict[Path, str] = {}

    def scan(
        self,
        job_id: str,
        source_root: Path,
        destination_root: Path,
        detection_mode: DuplicateDetectionMode,
        log_file: Path,
        on_event: ScanEventCallback,
        is_cancelled: CancellationCheck,
    ) -> ScanResult:
        self._partial_hash_cache.clear()
        self._full_hash_cache.clear()
        started_at = perf_counter()
        destination_index = DuplicateCandidateIndex()
        self._log_writer.write_line(log_file, f"Scan started for source={source_root} destination={destination_root} mode={detection_mode.value}")

        for destination_file in self._walk_destination(destination_root, log_file, is_cancelled):
            destination_index.add(destination_file)
        on_event(
            ScanProgressEvent(
                status=JobStatus.SCANNING,
                level=MessageLevel.INFO,
                message=f"Indexed {destination_index.total_files} destination files.",
                total_destination_files=destination_index.total_files,
                log_file=log_file,
                job_id=job_id,
            )
        )

        items: list[DuplicateMatch] = []
        non_duplicate_count = 0
        duplicate_count = 0
        conflict_count = 0
        unreadable_count = 0
        skipped_count = 0
        processed_source_files = 0
        scanned_bytes = 0

        for discovered in self._filesystem.walk_files(source_root):
            self._ensure_not_cancelled(is_cancelled)
            processed_source_files += 1
            if discovered.is_skipped:
                match = self._build_skipped_match(source_root, discovered)
                skipped_count += 1
            else:
                match = self._classify_source_file(source_root, discovered.path, destination_index, detection_mode)
                if match.classification == FileClassification.NON_DUPLICATE:
                    non_duplicate_count += 1
                elif match.classification == FileClassification.EXACT_DUPLICATE:
                    duplicate_count += 1
                elif match.classification == FileClassification.CONFLICT:
                    conflict_count += 1
                elif match.classification == FileClassification.UNREADABLE:
                    unreadable_count += 1
                elif match.classification == FileClassification.SKIPPED:
                    skipped_count += 1
                scanned_bytes += match.source_file.size

            items.append(match)
            self._log_writer.write_line(log_file, self._describe_match(match))
            on_event(
                ScanProgressEvent(
                    status=JobStatus.SCANNING,
                    level=MessageLevel.INFO,
                    message=match.match_reason,
                    processed_source_files=processed_source_files,
                    total_destination_files=destination_index.total_files,
                    scanned_bytes=scanned_bytes,
                    current_item=str(match.source_file.relative_path),
                    latest_match=match,
                    log_file=log_file,
                    job_id=job_id,
                )
            )

        summary = ScanSummary(
            total_source_files=processed_source_files,
            total_destination_files=destination_index.total_files,
            non_duplicate_count=non_duplicate_count,
            duplicate_count=duplicate_count,
            conflict_count=conflict_count,
            unreadable_count=unreadable_count,
            skipped_count=skipped_count,
            scanned_bytes=scanned_bytes,
            elapsed_time=perf_counter() - started_at,
        )
        self._log_writer.write_line(log_file, f"Scan completed in {summary.elapsed_time:.2f}s with {summary.non_duplicate_count} non-duplicates, {summary.duplicate_count} duplicates, {summary.conflict_count} conflicts, {summary.unreadable_count} unreadable, {summary.skipped_count} skipped.")
        return ScanResult(items=tuple(items), summary=summary)

    def _walk_destination(self, destination_root: Path, log_file: Path, is_cancelled: CancellationCheck) -> tuple[FileEntry, ...]:
        if not self._filesystem.exists(destination_root):
            return ()

        destination_entries: list[FileEntry] = []
        for discovered in self._filesystem.walk_files(destination_root):
            self._ensure_not_cancelled(is_cancelled)
            if discovered.is_skipped:
                self._log_writer.write_line(log_file, f"Skipping destination entry {discovered.path}: {discovered.skip_reason}")
                continue
            try:
                destination_entries.append(self._build_file_entry(destination_root, discovered.path))
            except OSError as exc:
                self._log_writer.write_line(log_file, f"Skipping unreadable destination file {discovered.path}: {exc}")
        return tuple(destination_entries)

    def _classify_source_file(
        self,
        source_root: Path,
        source_path: Path,
        destination_index: DuplicateCandidateIndex,
        detection_mode: DuplicateDetectionMode,
    ) -> DuplicateMatch:
        try:
            source_file = self._build_file_entry(source_root, source_path)
        except OSError as exc:
            return self._build_unreadable_match(source_root, source_path, f"Source file could not be accessed: {exc}")

        relative_candidate = destination_index.by_relative_path(source_file.relative_path)
        if relative_candidate is not None:
            return self._compare_same_relative_path(source_file, relative_candidate)

        if detection_mode == DuplicateDetectionMode.PATH_AWARE:
            return DuplicateMatch(
                source_file=source_file,
                destination_file=None,
                classification=FileClassification.NON_DUPLICATE,
                match_reason="No matching file was found at the same relative path.",
            )

        candidates = destination_index.by_size(source_file.size)
        if not candidates:
            return DuplicateMatch(
                source_file=source_file,
                destination_file=None,
                classification=FileClassification.NON_DUPLICATE,
                match_reason="No destination file with the same size was found.",
            )

        return self._search_global_content(source_file, candidates)

    def _compare_same_relative_path(self, source_file: FileEntry, destination_file: FileEntry) -> DuplicateMatch:
        if source_file.size != destination_file.size:
            return DuplicateMatch(
                source_file=source_file,
                destination_file=destination_file,
                classification=FileClassification.CONFLICT,
                match_reason="A file already exists at the same relative path but the sizes differ.",
            )

        try:
            source_with_partial, source_partial = self._with_partial_hash(source_file)
            destination_with_partial, destination_partial = self._with_partial_hash(destination_file)
        except OSError as exc:
            return DuplicateMatch(
                source_file=source_file,
                destination_file=destination_file,
                classification=FileClassification.UNREADABLE,
                match_reason=f"The source or destination file could not be hashed: {exc}",
            )

        if source_partial != destination_partial:
            return DuplicateMatch(
                source_file=source_with_partial,
                destination_file=destination_with_partial,
                classification=FileClassification.CONFLICT,
                match_reason="A file exists at the same relative path, but its content fingerprint differs.",
                verification_level=VerificationLevel.PARTIAL_FINGERPRINT,
            )

        try:
            source_with_full, source_full = self._with_full_hash(source_with_partial)
            destination_with_full, destination_full = self._with_full_hash(destination_with_partial)
        except OSError as exc:
            return DuplicateMatch(
                source_file=source_with_partial,
                destination_file=destination_with_partial,
                classification=FileClassification.UNREADABLE,
                match_reason=f"The source or destination file could not be fully hashed: {exc}",
                verification_level=VerificationLevel.PARTIAL_FINGERPRINT,
            )

        if source_full == destination_full:
            return DuplicateMatch(
                source_file=source_with_full,
                destination_file=destination_with_full,
                classification=FileClassification.EXACT_DUPLICATE,
                match_reason="Matching content found at the same relative path.",
                verification_level=VerificationLevel.FULL_HASH,
            )

        return DuplicateMatch(
            source_file=source_with_full,
            destination_file=destination_with_full,
            classification=FileClassification.CONFLICT,
            match_reason="A file exists at the same relative path, but its full content differs.",
            verification_level=VerificationLevel.FULL_HASH,
        )

    def _search_global_content(self, source_file: FileEntry, candidates: tuple[FileEntry, ...]) -> DuplicateMatch:
        try:
            source_with_partial, source_partial = self._with_partial_hash(source_file)
        except OSError as exc:
            return DuplicateMatch(
                source_file=source_file,
                destination_file=None,
                classification=FileClassification.UNREADABLE,
                match_reason=f"The source file could not be partially hashed: {exc}",
            )

        partial_matches: list[FileEntry] = []
        unreadable_candidates = False
        for candidate in candidates:
            try:
                candidate_with_partial, candidate_partial = self._with_partial_hash(candidate)
            except OSError:
                unreadable_candidates = True
                continue
            if candidate_partial == source_partial:
                partial_matches.append(candidate_with_partial)

        if not partial_matches:
            if unreadable_candidates:
                return DuplicateMatch(
                    source_file=source_with_partial,
                    destination_file=None,
                    classification=FileClassification.UNREADABLE,
                    match_reason="A destination candidate could not be verified during global duplicate search.",
                    verification_level=VerificationLevel.PARTIAL_FINGERPRINT,
                )
            return DuplicateMatch(
                source_file=source_with_partial,
                destination_file=None,
                classification=FileClassification.NON_DUPLICATE,
                match_reason="No destination file matched the source partial fingerprint.",
                verification_level=VerificationLevel.PARTIAL_FINGERPRINT,
            )

        try:
            source_with_full, source_full = self._with_full_hash(source_with_partial)
        except OSError as exc:
            return DuplicateMatch(
                source_file=source_with_partial,
                destination_file=None,
                classification=FileClassification.UNREADABLE,
                match_reason=f"The source file could not be fully hashed: {exc}",
                verification_level=VerificationLevel.PARTIAL_FINGERPRINT,
            )

        for candidate in partial_matches:
            try:
                candidate_with_full, candidate_full = self._with_full_hash(candidate)
            except OSError:
                unreadable_candidates = True
                continue
            if candidate_full == source_full:
                return DuplicateMatch(
                    source_file=source_with_full,
                    destination_file=candidate_with_full,
                    classification=FileClassification.EXACT_DUPLICATE,
                    match_reason="Matching content found elsewhere in the destination tree.",
                    verification_level=VerificationLevel.FULL_HASH,
                )

        if unreadable_candidates:
            return DuplicateMatch(
                source_file=source_with_full,
                destination_file=None,
                classification=FileClassification.UNREADABLE,
                match_reason="A destination candidate could not be fully verified during global duplicate search.",
                verification_level=VerificationLevel.FULL_HASH,
            )
        return DuplicateMatch(
            source_file=source_with_full,
            destination_file=None,
            classification=FileClassification.NON_DUPLICATE,
            match_reason="No destination file matched the source content after full verification.",
            verification_level=VerificationLevel.FULL_HASH,
        )

    def _build_file_entry(self, root: Path, path: Path) -> FileEntry:
        stat_result = self._filesystem.stat(path)
        modified_time = datetime.fromtimestamp(stat_result.st_mtime).astimezone()
        return FileEntry(
            absolute_path=path,
            relative_path=path.relative_to(root),
            size=stat_result.st_size,
            modified_time=modified_time,
        )

    def _build_skipped_match(self, root: Path, discovered: DiscoveredFile) -> DuplicateMatch:
        source_file = FileEntry(
            absolute_path=discovered.path,
            relative_path=discovered.path.relative_to(root),
            size=0,
            modified_time=None,
        )
        return DuplicateMatch(
            source_file=source_file,
            destination_file=None,
            classification=FileClassification.SKIPPED,
            match_reason=discovered.skip_reason or "The file was skipped.",
        )

    def _build_unreadable_match(self, root: Path, path: Path, message: str) -> DuplicateMatch:
        source_file = FileEntry(
            absolute_path=path,
            relative_path=path.relative_to(root),
            size=0,
            modified_time=None,
        )
        return DuplicateMatch(
            source_file=source_file,
            destination_file=None,
            classification=FileClassification.UNREADABLE,
            match_reason=message,
        )

    def _with_partial_hash(self, entry: FileEntry) -> tuple[FileEntry, str]:
        cached = self._partial_hash_cache.get(entry.absolute_path)
        if cached is None:
            cached = self._hasher.partial_hash(entry.absolute_path, size=entry.size)
            self._partial_hash_cache[entry.absolute_path] = cached
        return (entry if entry.partial_hash == cached else replace(entry, partial_hash=cached), cached)

    def _with_full_hash(self, entry: FileEntry) -> tuple[FileEntry, str]:
        cached = self._full_hash_cache.get(entry.absolute_path)
        if cached is None:
            cached = self._hasher.full_hash(entry.absolute_path)
            self._full_hash_cache[entry.absolute_path] = cached
        updated_entry = entry if entry.full_hash == cached else replace(entry, full_hash=cached)
        if updated_entry.partial_hash is None and entry.partial_hash is not None:
            updated_entry = replace(updated_entry, partial_hash=entry.partial_hash)
        return updated_entry, cached

    @staticmethod
    def _describe_match(match: DuplicateMatch) -> str:
        destination = str(match.destination_file.relative_path) if match.destination_file is not None else "-"
        return f"{match.classification.value}: {match.source_file.relative_path} -> {destination} ({match.match_reason})"

    @staticmethod
    def _ensure_not_cancelled(is_cancelled: CancellationCheck) -> None:
        if is_cancelled():
            raise OperationCancelledError("Duplicate scan cancelled by user.")
