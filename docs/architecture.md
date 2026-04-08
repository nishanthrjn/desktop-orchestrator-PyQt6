# Architecture Notes

## Layer Responsibilities

### Presentation

- `main_window.py` owns layout, widget visibility, button enablement, and signal wiring.
- `duplicate_results_table_model.py` and `duplicate_results_filter_model.py` keep review-table state out of the widget code.
- Worker objects move long-running operations off the main thread and bridge use-case events back to Qt signals.
- `main_window_view_model.py` keeps status and progress rendering consistent across direct copy, scan, and selective copy.

### Application

- `validate_paths.py` validates source and destination inputs with Windows-specific rules.
- `start_copy_job.py` orchestrates direct robocopy execution.
- `scan_for_duplicates.py` orchestrates the staged duplicate scan.
- `build_copy_plan.py` turns reviewed scan items into a deterministic selective-copy plan.
- `execute_selective_copy.py` runs the buffered selective-copy service.
- `active_operation_registry.py` ensures only one active operation owns cancellation at a time.

### Domain

- `enums.py` defines operation modes, duplicate detection modes, classifications, overwrite policy, and user-facing statuses.
- `models.py` defines typed scan results, duplicate matches, file entries, copy selections, copy plans, and progress/result models.
- `ports.py` defines the seams between application orchestration and infrastructure services.

### Infrastructure

- `duplicates/candidate_index.py` indexes destination files by size and relative path.
- `hashing/content_hasher.py` performs staged BLAKE2b hashing with chunked reads.
- `duplicates/scanner.py` performs destination-first indexing plus staged duplicate verification.
- `filesystem/selective_copy_service.py` performs buffered selective copy with cancellation and logging.
- `robocopy/executor.py` preserves the direct-copy engine.
- `logging/operation_log_writer.py` persists scan and selective-copy job logs.

## Runtime Flows

### Direct Copy

1. `MainWindow` gathers source and destination input.
2. `CopyWorker` calls `StartCopyJobUseCase` on a background thread.
3. The use case validates paths, creates a job log path, and delegates to the robocopy executor.
4. The executor streams robocopy output back as progress events.
5. The window updates status, progress, and logs without blocking the UI.

### Duplicate-Aware Scan

1. `MainWindow` captures the selected duplicate-detection mode.
2. `DuplicateScanWorker` calls `ScanForDuplicatesUseCase`.
3. The use case validates paths, creates a scan log path, and registers a cancellation token.
4. `DuplicateScanner` indexes destination files, then classifies each source file.
5. The final `ScanResult` populates the review table and summary panel.

### Selective Copy

1. The review table keeps only approved non-duplicate files selected.
2. `MainWindow` creates a `CopySelection` with the current overwrite policy.
3. `SelectiveCopyWorker` calls `ExecuteSelectiveCopyUseCase`.
4. The use case builds a `CopyPlan`, registers cancellation, and delegates to `BufferedSelectiveCopyService`.
5. The service creates folders, copies files with buffered I/O, logs every action, and reports progress back to the UI.

## Design Tradeoffs

- Direct Copy remains on robocopy because whole-tree transfer is the mature path for that mode.
- Duplicate-Aware Copy uses a Python selective-copy service because reviewed per-file execution maps more cleanly to explicit plans than forcing robocopy through a staging flow.
- Global content search is optional because it can be significantly more expensive than same-relative-path matching.
- Path conflicts take precedence over global matches because the reviewed selective-copy destination is the destination root plus the source relative path.
- The current MVP is ready for queued operations later, but it still enforces a single active operation to keep cancellation predictable.
