# Robocopy Orchestrator

Robocopy Orchestrator is a Windows-first PyQt6 desktop application for reliable folder copy operations. It now supports both fast whole-folder robocopy jobs and a duplicate-aware review workflow for selectively copying only approved non-duplicate files.
It also includes a Project Structure Generator for creating folder and file scaffolds from safe YAML templates.

## Highlights

- Direct Copy mode keeps the existing robocopy-based whole-folder workflow.
- Duplicate-Aware Copy mode scans source versus destination before copying.
- Exact duplicates are defined by matching file content, not filename or modified time.
- Duplicate detection uses staged verification: candidate filtering, partial fingerprinting, then full hashing only when needed.
- Selective copy uses a buffered Python copy service with cancellation, logging, and overwrite policy support.
- PDF Page Image Exporter converts every page of multiple local PDFs to verified PNG or lossless WebP files with a page-level report.
- PDF Intelligence Extractor classifies every PDF page and creates lightweight,
  provenance-rich Markdown and optional RAG packages.
- The UI stays responsive with dedicated worker objects and `QThread` orchestration.
- The codebase remains separated into Presentation, Application, Domain, and Infrastructure layers.

## Operation Modes

### Jupyter Notebook Content Extractor

The **Jupyter Notebook Content Extractor** tab reads one or more local `.ipynb`
files and produces study- and RAG-ready Markdown without starting a kernel or
executing any notebook code. Files are never uploaded.

Add individual notebooks, recursively discover a folder, or drag files and
folders into the tab. **Analyze** validates notebook JSON/schema and reports
cell/output/image counts without creating an extraction package. **Extract**
can create:

```text
notebook_extraction_output/
  00_README.md
  ALL_NOTEBOOKS_COMBINED.md
  metadata.json
  chunks.jsonl                 # optional
  notebooks_markdown/
    01_first_notebook.md
  assets/
    01_first_notebook/
  reports/
    extraction_report.json
```

Markdown cells, code, text/stream/display/execute results, error outputs, and
verified PNG/JPEG outputs are supported. JavaScript, widget state, opaque
binary data, empty cells, and hidden cells are excluded by default. Raw
notebook metadata and execution counters are opt-in.

Install the project normally; `nbformat` provides full notebook schema
validation and does not require Jupyter Notebook or JupyterLab:

```powershell
python -m pip install -e .
```

Use `ALL_NOTEBOOKS_COMBINED.md` with NotebookLM, Claude, or ChatGPT. Enable
**JSONL chunks** for deterministic cell-aware RAG records with source hashes,
cell provenance, content types, and asset references.

Limitations: interactive widgets, JavaScript visualizations, arbitrary binary
MIME data, and complex HTML-only visualizations are not rendered. Missing
relative images remain linked and are reported as warnings.

### PDF Intelligence Extractor

The **PDF Intelligence Extractor** tab analyzes one or more local PDFs without
uploading them. Add individual files, add a folder recursively, or drag PDF
files into the drop area.

Every opened page is classified as:

- `text_based`
- `scanned`
- `mixed`
- `image_heavy`
- `blank`
- `failed`

Encrypted and corrupted PDFs are reported as document-open outcomes because
their pages cannot be inspected safely. Document classification is derived from
the complete page-level ledger.

**Analyze Only** calculates page dimensions, rotation, direct-text metrics,
image counts and coverage, classification, and document totals without creating
an extraction package. The report can still be exported explicitly from the UI.

**Extract** creates a source-owned, collision-safe package:

```text
SelectedDestination/
  PdfFileName/
    PdfFileName.md
    PdfFileName.metadata.json
    PdfFileName.chunks.jsonl       # when enabled
    original/
      PdfFileName.pdf              # when enabled
    assets/
      images/
      pages/
      tables/
    logs/
      extraction.log
    extraction_report.json
  batch_report.json
```

The default output is Markdown with page provenance, metadata JSON, extracted
images, actual detected tables as CSV, and screenshots for scanned pages.
JSONL chunks and retention of the unchanged original PDF are opt-in. Chunking is
deterministic, page-aware, heading-aware, size bounded, and records source page,
classification, extraction method, assets, tables, and SHA-256 provenance.

PyMuPDF performs local text, metadata, image, geometry, and table analysis.
Existing PDFium and Pillow components render and verify page screenshots at 150,
200, or 300 DPI. OCR uses local Tesseract only when enabled and applicable. If
the Python wrapper or Tesseract executable/language data is missing, direct
extraction continues and the limitation is reported per job/page.

Install the analysis feature with:

```powershell
python -m pip install -e ".[pdf-intelligence]"
```

For optional Tesseract integration:

```powershell
python -m pip install -e ".[pdf-intelligence-ocr]"
```

The Tesseract executable must also be installed locally and available on
`PATH`. Configuration does not accept executable or shell-command paths.

RAG consumers can ingest the Markdown for readable context, the optional JSONL
for deterministic chunks, and metadata JSON for document/page provenance.
Equations and list markers present in the direct text layer are preserved, but
semantic equation reconstruction and complex layout recovery remain dependent
on the source PDF.

### PDF Page Image Exporter

The **PDF Page Image Exporter** tab converts every page of one or more PDFs
into a separate PNG or lossless WebP image. PNG remains the default. Documents
are processed locally and are never uploaded.

1. Add PDF files with **Add PDFs** or drag them into the drop area.
2. Choose an existing writable destination folder. The native directory picker
   can create a new folder.
3. Select 150, 200, or 300 DPI. The default is 200 DPI.
4. Select an overwrite policy and click **Convert**.
5. Review per-file/page status and export the final UTF-8 JSON report.

Enable **Create stitched image per PDF** to add a vertical, white-background
image in the selected format after all page images complete successfully. Narrower pages are
scaled to the widest page without changing aspect ratio, and the configurable
spacing defaults to 20 pixels. The output is:

```text
PdfFileName/PdfFileName_stitched.png    # or .webp
```

Stitching uses only successful page images recorded by the current run, in
page-number order. If any page failed, was skipped, or was cancelled, stitching
is skipped rather than mixing current output with older files. Stitch status is
reported separately, so a stitching failure never changes a successful page
ledger into failed page exports.

Enable **Use maximum lossless PNG compression** to reduce page and stitched
image file sizes without changing their dimensions or visual quality. The
setting uses more CPU time while encoding and is disabled by default.
Alternatively, select **WebP Lossless** for lossless WebP page images. The
separate **Stitched format** selector can keep the stitched image in the same
format as its pages or independently save it as PNG or lossless WebP. WebP
encoding is always lossless; the PNG compression checkbox does not apply to
WebP output. Because WebP is limited to 16,383 pixels per side, oversized
stitched layouts are automatically downscaled proportionally before allocation;
the report records the resulting dimensions and a warning with the scale used.

The exporter estimates stitched dimensions and uncompressed memory before
allocating the combined canvas. It warns above 200 million pixels and refuses
outputs above the 400-million-pixel safety limit. Existing stitched files obey
the same Ask, Overwrite, Skip, or unique-folder policy as page images.

The default output layout is:

```text
SelectedDestination/
  PdfFileName/
    PdfFileName_page_001.png
    PdfFileName_page_002.png
```

When **WebP Lossless** is selected, the same names use the `.webp` extension.

Same-named source PDFs receive deterministic `_2`, `_3`, and later folders.
Each output folder also records source ownership so a later run cannot mix
pages from a different same-named PDF.

Overwrite policies:

- **Ask before overwriting** asks once for all collisions detected before the run.
- **Overwrite existing files** replaces only expected page outputs for the same source folder.
- **Skip existing files** records existing outputs as skipped, never successful.
- **Create a new uniquely named output folder** never reuses an existing output folder.

Every expected page receives exactly one success, skipped, failed, or cancelled
record. A PDF is successful only when the page ledger is continuous, every page
was generated successfully, and every new image exists, is non-empty, has the
requested format, and decodes successfully.

PDF rendering uses `pypdfium2`/PDFium and image writing/verification uses Pillow.
The standard PDFium build does not require Adobe Acrobat, Office, browser
automation, network access, or document uploads. PDFium is not thread-safe, so
the exporter intentionally processes one document and page at a time on one
background worker thread.

Troubleshooting:

- Password-protected, unsupported-encryption, corrupt, and non-PDF files are
  rejected during validation with a user-facing message.
- A page whose calculated bitmap exceeds the safety limit is recorded as failed
  before the allocation is attempted.
- Disk-full, permission, rendering, encoding, and output-verification failures
  are recorded against the affected page and do not silently become successes.
- Cancellation keeps completed images and records every unprocessed page as cancelled.

### Project Structure Generator

The Project Structure Generator creates a new project root at:

```text
selected_target_directory / project.name
```

Use the **Project Structure Generator** tab to choose a target directory, select a `.yaml` or `.yml` template, validate it, preview the resulting tree, and create the structure. Bundled samples are available from the template selector, including `recursive-state-estimation-robot.yaml` and `python-research-project.yaml`.

Templates use this shape:

```yaml
project:
  name: example-project
  description: Example scaffold
  version: 1

options:
  overwrite_existing_files: false

structure:
  - type: folder
    path: src
  - type: file
    path: README.md
    content: |
      # Example Project
```

The generator validates paths before preview and before creation. Paths must be relative, cannot contain `..`, cannot be absolute, and cannot contain Windows-invalid characters. Existing files are skipped unless `overwrite_existing_files` is `true`.

### Direct Copy

Direct Copy preserves the existing MVP behavior:

- validate source and destination folders
- prompt to create a missing destination folder
- execute robocopy in the background
- stream live output into the UI and a job log
- support cancellation through the active-operation registry

Default robocopy profile:

```powershell
robocopy "<source>" "<destination>" /E /Z /MT:16 /R:2 /W:3 /TEE /LOG:<logfile>
```

### Duplicate-Aware Copy

Duplicate-Aware Copy adds a review-first flow:

1. Validate source and destination paths.
2. Scan the destination tree using staged duplicate detection.
3. Classify each source file as Non-Duplicate, Exact Duplicate, Conflict, Unreadable, or Skipped.
4. Show the scan result in a review table.
5. Preselect only non-duplicate files.
6. Build a copy plan and copy only the reviewed non-duplicate files.

The review table includes selection, source paths, size, classification, destination match, match reason, and copy action/status.

## Duplicate Definition and Detection Strategy

An exact duplicate means the source and destination file contents are the same.

The duplicate-aware scan uses a staged pipeline:

1. Cheap candidate filtering using file size and optional same-relative-path lookup.
2. Partial fingerprinting using BLAKE2b over the first and last chunks.
3. Full-file hashing only for candidates that survive the partial fingerprint stage.

Matching modes:

- `Path-aware`: compare the source file against the destination file at the same relative path. This is the default.
- `Global content`: try the same-relative-path comparison first, then search the destination tree for same-size files with matching content anywhere.

Conflict handling:

- If the same relative path exists but the contents differ, the file is classified as `Conflict` even if the same content also exists somewhere else in the destination tree.

## Architecture Summary

- Presentation: PyQt6 widgets, table models, worker objects, view state mapping, and signal wiring.
- Application: path validation, duplicate scan orchestration, copy-plan generation, selective-copy orchestration, and shared cancellation registration.
- Domain: operation modes, classifications, scan results, copy plans, selection models, progress events, and result models.
- Infrastructure: local filesystem access, staged hashing, destination indexing, duplicate scanning, buffered selective copy, robocopy execution, and log persistence.

See [docs/architecture.md](docs/architecture.md) for the runtime flow and layer responsibilities.

## Project Structure

```text
src/
  app/
    main.py
    bootstrap/
      app_factory.py
      logging_config.py
    presentation/
      widgets/
        project_structure_generator_widget.py
      models/
        duplicate_results_filter_model.py
        duplicate_results_table_model.py
      styles/
        theme.py
      viewmodels/
        main_window_view_model.py
      windows/
        main_window.py
      workers/
        copy_worker.py
        duplicate_scan_worker.py
        project_structure_worker.py
        selective_copy_worker.py
    application/
      services/
        active_operation_registry.py
        project_structure_parser.py
        project_structure_validator.py
      use_cases/
        build_copy_plan.py
        cancel_active_operation.py
        execute_selective_copy.py
        scan_for_duplicates.py
        start_copy_job.py
        validate_paths.py
    domain/
      enums.py
      errors.py
      models.py
      ports.py
    infrastructure/
      project_structure/
        service.py
      duplicates/
        candidate_index.py
        scanner.py
      filesystem/
        local_filesystem.py
        selective_copy_service.py
      hashing/
        content_hasher.py
      logging/
        log_paths.py
        operation_log_writer.py
      robocopy/
        command_builder.py
        executor.py
        output_parser.py
    templates/
      recursive-state-estimation-robot.yaml
      python-research-project.yaml
tests/
  test_build_copy_plan.py
  test_command_builder.py
  test_content_hasher.py
  test_duplicate_candidate_index.py
  test_duplicate_scan.py
  test_output_parser.py
  test_selective_copy_service.py
  test_start_copy_job.py
  test_validation.py
  test_project_structure_generator.py
```

## Setup and Run

Create a Python 3.10+ virtual environment before installing and running the application.

1. Create the virtual environment:

```powershell
python -m venv venv
```

2. Activate it in PowerShell:

```powershell
.\venv\Scripts\Activate.ps1
```

3. Upgrade `pip`:

```powershell
python -m pip install --upgrade pip
```

4. Install the project in editable mode:

```powershell
python -m pip install -e .
```

5. Run the application from the repository root:

```powershell
python run.py
```

You can also run it after installation with either of these commands:

```powershell
python -m app.main
```

```powershell
robocopy-orchestrator
```

## Test

Run the test suite from the activated virtual environment:

```powershell
python -m unittest discover -s tests -v
```

## Logging Strategy

- Structured application logs: `logs/app/app-YYYY-MM-DD.log`
- Direct copy job logs: `logs/jobs/copy-YYYYMMDD-HHMMSS-<id>.log`
- Duplicate scan job logs: `logs/jobs/scan-YYYYMMDD-HHMMSS-<id>.log`
- Selective copy job logs: `logs/jobs/selective-copy-YYYYMMDD-HHMMSS-<id>.log`
- PDF page export logs: `logs/jobs/pdf-export-YYYYMMDD-HHMMSS-<id>.log`
- PDF Intelligence logs: `logs/jobs/pdf-intelligence-YYYYMMDD-HHMMSS-<id>.log`
- Notebook extraction logs: `logs/jobs/jupyter-extractor-YYYYMMDD-HHMMSS-<id>.log`

The UI surfaces the active operation log path while work is in progress so support and troubleshooting stay simple.

## Cancellation Notes

- Direct copy cancellation stops the running robocopy process.
- Duplicate scan cancellation stops the staged scan loop.
- Selective copy cancellation stops the buffered Python copy loop.
- PDF page export cancellation stops before the next page, after safely completing the current render/write.
- PDF Intelligence cancellation stops before the next page, preserves completed
  outputs, and marks document and batch reports as cancelled.
- Notebook extraction cancellation stops before the next cell or notebook,
  finishes the active atomic write, and preserves completed outputs.
- Cancellation does not roll back files already copied before the stop request was processed.

## Known Limitations

- v1 does not include persistent hash caching.
- Exclusion patterns are not surfaced in the UI yet.
- Symbolic links and junctions are skipped during duplicate-aware scanning.
- Duplicate-aware copying is intentionally selective and reviewed; it does not try to mirror full trees.
- A runtime environment must have `PyQt6` installed to launch the desktop UI.
- PDFium rendering is deliberately sequential because PDFium calls are not thread-safe.
- Pages above the exporter bitmap safety limit are reported as failed rather than risking uncontrolled memory allocation.
- Very tall stitched images can exceed PNG viewer limits or available memory;
  reduce source DPI, split the PDF, or leave stitching disabled.
- PDF Intelligence table export is conservative and writes CSV only when
  PyMuPDF returns at least two meaningful rows and columns.
- OCR quality and supported languages depend on the local Tesseract installation.
- PyMuPDF is offered under AGPL or commercial licensing; distributors must
  select terms appropriate for their packaging model.

## Future Extension Points

- queued operations and a desktop job orchestrator
- scheduled execution
- multiple job types beyond direct and duplicate-aware copy
- hash caching and incremental rescans
- sync, backup, and conflict-resolution workflows
- plugin-driven operation modules

## Optional PDF-to-Markdown Dependencies

The page image exporter is installed with the core project dependencies.
Optional PDF-to-Markdown engines can be installed separately:

```powershell
python -m pip install ".[pdf2md]"
python -m pip install ".[pdf2md-marker]"
python -m pip install ".[pdf2md-ocr]"
```

`pypdfium2` itself is BSD-3-Clause/Apache-2.0 licensed. Binary distributions
must also include the PDFium and bundled third-party dependency notices shipped
with the selected wheel. PyMuPDF, used only by the optional PDF-to-Markdown
feature, is offered under AGPL or commercial terms; distributors should review
the applicable license for their packaging model.

## PPTX to PDF/Image Exporter

The **PPTX to PDF/Image Exporter** tab converts `.pptx` files to PDF with
LibreOffice, then reuses the PDF Page Image Exporter to render every page as
PNG or lossless WebP. Processing is local-only; presentation, PDF, and image
content is never uploaded.

Install LibreOffice on Windows and either put `soffice.exe` on `PATH` or browse
to it in the tab (typically
`C:\Program Files\LibreOffice\program\soffice.exe`). Use **Test Backend** before
converting. Select PPTX files, a writable destination, DPI, overwrite behavior,
whether to keep the PDF, PNG or lossless WebP output, optional maximum PNG
compression, and optional stitched-image generation. Both formats preserve
dimensions and visual quality.

Outputs are isolated per presentation, with deterministic suffixes for
same-named inputs:

```text
destination/presentation/
  pdf/presentation.pdf
  images/presentation/*.{png,webp}
  reports/presentation_report.json
```

A batch report named `pptx-export-report-<job>.json` is also written. Full
success requires a non-empty PDF with at least one page and a reconciled,
non-empty image in the requested format for every expected page. Skipped, missing, and failed pages remain
visible as warnings or failures. Cancellation preserves completed outputs and
cleans safe temporary conversion files.

If LibreOffice is not found, browse directly to `soffice.exe`. For a timeout or
missing PDF, inspect the report and job log for the captured exit code, stdout,
and stderr. Run focused tests with:

```powershell
.\venv\Scripts\python.exe -m unittest tests.test_presentation_validation_backend tests.test_presentation_output_planner tests.test_presentation_export_service tests.test_presentation_export_use_case -v
```
