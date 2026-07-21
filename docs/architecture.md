# Architecture Notes

## Layer Responsibilities

### Presentation

- `main_window.py` owns layout, widget visibility, button enablement, and signal wiring.
- `duplicate_results_table_model.py` and `duplicate_results_filter_model.py` keep review-table state out of the widget code.
- Worker objects move long-running operations off the main thread and bridge use-case events back to Qt signals.
- `main_window_view_model.py` keeps status and progress rendering consistent across direct copy, scan, and selective copy.
- `pdf_page_image_exporter_widget.py` owns exporter interaction and delegates file-table state to `pdf_export_table_model.py`.
- `pdf_export_worker.py` moves PDF validation and conversion off the Qt main thread.
- `pdf_intelligence_widget.py`, its table model, and `pdf_intelligence_worker.py`
  provide responsive analyze-only and extraction workflows with page previews.
- `jupyter_notebook_extractor_widget.py`, its table model, and worker provide
  responsive local notebook analysis, extraction, progress, and cancellation.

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
- `pdf_intelligence_classifier.py` owns configurable pure classification rules.
- `pdf_intelligence_service.py` orchestrates analysis, extraction, reconciliation,
  progress, cancellation, and batch reporting.
- `pdf_intelligence_output_planner.py` allocates source-owned package folders.
- `page_ledger.py` supplies exact-one-record-per-page reconciliation shared by
  the page image exporter and PDF Intelligence analyzer.
- `jupyter_extraction_service.py` coordinates notebook parsing, cell-level
  inclusion outcomes, package generation, continuation after invalid inputs,
  and shared cancellation ownership.

### Domain

- `enums.py` defines operation modes, duplicate detection modes, classifications, overwrite policy, and user-facing statuses.
- `models.py` defines typed scan results, duplicate matches, file entries, copy selections, copy plans, and progress/result models.
- `ports.py` defines the seams between application orchestration and infrastructure services.
- `pdf_export_models.py` defines PDF metadata, requests, progress, page results, per-PDF results, and batch reports.
- `pdf_intelligence_models.py` defines page/document classifications, analysis
  records, extraction requests, chunk provenance, progress phases, and results.

### Infrastructure

- `duplicates/candidate_index.py` indexes destination files by size and relative path.
- `hashing/content_hasher.py` performs staged BLAKE2b hashing with chunked reads.
- `duplicates/scanner.py` performs destination-first indexing plus staged duplicate verification.
- `filesystem/selective_copy_service.py` performs buffered selective copy with cancellation and logging.
- `robocopy/executor.py` preserves the direct-copy engine.
- `logging/operation_log_writer.py` persists scan and selective-copy job logs.
- `pdf_export/pdfium_renderer.py` isolates pypdfium2/PDFium and native resource lifetimes.
- `pdf_export/page_image_writer.py` atomically writes and decodes each PNG before success is recorded.
- `pdf_export/page_image_stitcher.py` performs optional, atomic vertical
  stitching from the reconciled current-run page list. Its status is independent
  from page-export status and observes the shared cancellation token.
- `pdf_export/report_exporter.py` atomically writes UTF-8 JSON reports.
- `pdf_intelligence/pymupdf_analyzer.py` performs page-scoped text, geometry,
  image-coverage, rotation, and metadata analysis through lazy-loaded PyMuPDF.
- `pdf_intelligence/package_writer.py` incrementally writes Markdown, images,
  real CSV tables, JSONL chunks, metadata, visual archives, original copies,
  logs, and reports.
- `pdf_intelligence/ocr.py` detects and invokes optional local Tesseract OCR.
- `filesystem/atomic_file_writer.py` provides common atomic UTF-8, JSON, JSONL,
  bytes, and verified-copy persistence.
- `jupyter_extractor/` validates notebook JSON/schema without execution and
  exports Markdown, verified image assets, combined content, and reports.

### Jupyter Notebook Content Extraction

1. The extractor widget deduplicates selected `.ipynb` paths and constructs a
   typed request.
2. A dedicated `QThread` worker invokes `RunJupyterExtractionUseCase`.
3. `ActiveOperationRegistry` owns cooperative cancellation and exclusivity.
4. The service parses with `nbformat` validation, analyzes every cell, and
   continues safely after a corrupt notebook.
5. Infrastructure exporters write separate Markdown, images, combined
   Markdown, metadata, optional JSONL, and reports atomically.
6. No kernel, execution client, shell command, network upload, or code
   evaluation is part of this runtime path.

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

### PDF Intelligence Extraction

1. `PdfIntelligenceWidget` discovers or accepts dropped PDFs and reuses PDFium
   content validation to obtain selection-time page counts.
2. `PdfIntelligenceWorker` calls `RunPdfIntelligenceUseCase` on a dedicated
   `QThread`.
3. The use case validates the request and registers a cooperative cancellation
   token with `ActiveOperationRegistry`.
4. `PyMuPdfAnalyzer` opens one document and analyzes every page independently,
   including text/word/block counts, image coverage, dimensions, and rotation.
5. Configurable pure rules classify each page. Document classification is
   derived exclusively from the reconciled page ledger.
6. Analyze-only returns the in-memory ledger without creating package output.
   Up to 64 unchanged analyses are cached by canonical path, size, timestamp,
   SHA-256, and classification settings for a safe follow-up extraction.
7. Extract mode allocates a source-owned package folder and processes one page
   at a time. Images, actual detected tables, OCR text, and PDFium screenshots
   are released or persisted before moving to the next page.
8. Atomic exporters create Markdown with page provenance, metadata JSON,
   optional JSONL chunks, reports, and an optional SHA-256-verified original.
9. Cancellation stops before the next page, preserves completed files, writes a
   cancelled document report, and completes the batch report.

## Design Tradeoffs

- Direct Copy remains on robocopy because whole-tree transfer is the mature path for that mode.
- Duplicate-Aware Copy uses a Python selective-copy service because reviewed per-file execution maps more cleanly to explicit plans than forcing robocopy through a staging flow.
- Global content search is optional because it can be significantly more expensive than same-relative-path matching.
- Path conflicts take precedence over global matches because the reviewed selective-copy destination is the destination root plus the source relative path.
- The current MVP is ready for queued operations later, but it still enforces a single active operation to keep cancellation predictable.
- PDFium is kept behind a renderer/session port. Its calls remain sequential in one worker thread because PDFium is not thread-safe.
- The exporter does not reuse the PDF-to-Markdown pipeline because page-image reconciliation and incremental bitmap ownership have stricter correctness requirements.
- Existing embedded feature tabs participate in shared busy-state navigation so a new operation cannot be started while another module is active.
- PDF Intelligence keeps PyMuPDF and pytesseract lazy so missing optional
  dependencies never prevent application startup. PDFium remains the visual
  renderer, preserving its sequential single-thread ownership rule.
- Encrypted and corrupted files are document-open outcomes because inaccessible
  documents cannot truthfully provide page geometry. Opened-page failures are
  represented as `failed` page records.
