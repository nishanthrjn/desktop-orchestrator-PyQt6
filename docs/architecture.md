# Architecture Notes

## Layer Responsibilities

### Presentation

- `main_window.py` owns layout, widget visibility, button enablement, and signal wiring.
- `duplicate_results_table_model.py` and `duplicate_results_filter_model.py` keep review-table state out of the widget code.
- Worker objects move long-running operations off the main thread and bridge use-case events back to Qt signals.
- `main_window_view_model.py` keeps status and progress rendering consistent across direct copy, scan, and selective copy.
- `pdf_page_image_exporter_widget.py` owns exporter interaction and delegates file-table state to `pdf_export_table_model.py`.
- `pdf_export_worker.py` moves PDF validation and conversion off the Qt main thread.

### Application

- `validate_paths.py` validates source and destination inputs with Windows-specific rules.
- `start_copy_job.py` orchestrates direct robocopy execution.
- `scan_for_duplicates.py` orchestrates the staged duplicate scan.
- `build_copy_plan.py` turns reviewed scan items into a deterministic selective-copy plan.
- `execute_selective_copy.py` runs the buffered selective-copy service.
- `active_operation_registry.py` ensures only one active operation owns cancellation at a time.
- `validate_pdf_export_files.py` validates actual PDF content and obtains exact page counts.
- `export_pdf_pages.py` validates batch settings and owns exporter cancellation registration.
- `pdf_export_service.py` performs sequential page orchestration and strict reconciliation.
- `pdf_export_file_naming.py` owns Windows-safe names, folder ownership, and collision planning.

### Domain

- `enums.py` defines operation modes, duplicate detection modes, classifications, overwrite policy, and user-facing statuses.
- `models.py` defines typed scan results, duplicate matches, file entries, copy selections, copy plans, and progress/result models.
- `ports.py` defines the seams between application orchestration and infrastructure services.
- `pdf_export_models.py` defines PDF metadata, requests, progress, page results, per-PDF results, and batch reports.

### Infrastructure

- `duplicates/candidate_index.py` indexes destination files by size and relative path.
- `hashing/content_hasher.py` performs staged BLAKE2b hashing with chunked reads.
- `duplicates/scanner.py` performs destination-first indexing plus staged duplicate verification.
- `filesystem/selective_copy_service.py` performs buffered selective copy with cancellation and logging.
- `robocopy/executor.py` preserves the direct-copy engine.
- `logging/operation_log_writer.py` persists scan and selective-copy job logs.
- `pdf_export/pdfium_renderer.py` isolates pypdfium2/PDFium and native resource lifetimes.
- `pdf_export/page_image_writer.py` atomically writes and decodes each PNG before success is recorded.
- `pdf_export/report_exporter.py` atomically writes UTF-8 JSON reports.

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

### PDF Page Image Export

1. `PdfPageImageExporterWidget` sends selected files to `PdfValidationWorker`.
2. `ValidatePdfExportFilesUseCase` asks the renderer to validate PDF content and obtain exact page counts.
3. The widget preflights expected output collisions and resolves the Ask policy once for the batch.
4. `PdfExportWorker` calls `ExportPdfPagesUseCase` on a dedicated `QThread`.
5. The use case validates the destination, registers a cooperative cancellation token with `ActiveOperationRegistry`, and creates a durable job log.
6. `PdfExportService` processes one PDF at a time, reopening it to obtain the authoritative conversion-time page count.
7. Each page is rendered, atomically saved, decoded, and immediately released before the next page starts.
8. Reconciliation requires exactly one terminal page record for every page number from 1 through the declared count. Missing, duplicate, failed, skipped, or cancelled pages prevent full success.
9. `JsonPdfConversionReportExporter` serializes the complete batch, PDF, and page ledger when requested.

## Design Tradeoffs

- Direct Copy remains on robocopy because whole-tree transfer is the mature path for that mode.
- Duplicate-Aware Copy uses a Python selective-copy service because reviewed per-file execution maps more cleanly to explicit plans than forcing robocopy through a staging flow.
- Global content search is optional because it can be significantly more expensive than same-relative-path matching.
- Path conflicts take precedence over global matches because the reviewed selective-copy destination is the destination root plus the source relative path.
- The current MVP is ready for queued operations later, but it still enforces a single active operation to keep cancellation predictable.
- PDFium is kept behind a renderer/session port. Its calls remain sequential in one worker thread because PDFium is not thread-safe.
- The exporter does not reuse the PDF-to-Markdown pipeline because page-image reconciliation and incremental bitmap ownership have stricter correctness requirements.
- Existing embedded feature tabs participate in shared busy-state navigation so a new operation cannot be started while another module is active.
