# Robocopy Orchestrator

Robocopy Orchestrator is a Windows-first PyQt6 desktop application for reliable folder copy operations. It now supports both fast whole-folder robocopy jobs and a duplicate-aware review workflow for selectively copying only approved non-duplicate files.
It also includes a Project Structure Generator for creating folder and file scaffolds from safe YAML templates.

## Highlights

- Direct Copy mode keeps the existing robocopy-based whole-folder workflow.
- Duplicate-Aware Copy mode scans source versus destination before copying.
- Exact duplicates are defined by matching file content, not filename or modified time.
- Duplicate detection uses staged verification: candidate filtering, partial fingerprinting, then full hashing only when needed.
- Selective copy uses a buffered Python copy service with cancellation, logging, and overwrite policy support.
- The UI stays responsive with dedicated worker objects and `QThread` orchestration.
- The codebase remains separated into Presentation, Application, Domain, and Infrastructure layers.

## Operation Modes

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

The UI surfaces the active operation log path while work is in progress so support and troubleshooting stay simple.

## Cancellation Notes

- Direct copy cancellation stops the running robocopy process.
- Duplicate scan cancellation stops the staged scan loop.
- Selective copy cancellation stops the buffered Python copy loop.
- Cancellation does not roll back files already copied before the stop request was processed.

## Known Limitations

- v1 does not include persistent hash caching.
- Exclusion patterns are not surfaced in the UI yet.
- Symbolic links and junctions are skipped during duplicate-aware scanning.
- Duplicate-aware copying is intentionally selective and reviewed; it does not try to mirror full trees.
- A runtime environment must have `PyQt6` installed to launch the desktop UI.

## Future Extension Points

- queued operations and a desktop job orchestrator
- scheduled execution
- multiple job types beyond direct and duplicate-aware copy
- hash caching and incremental rescans
- sync, backup, and conflict-resolution workflows
- plugin-driven operation modules

# Install PyMuPDF
pip install ".[pdf2md-marker]"   # installs marker-pdf

# Install OCR support (now fixed with Pillow>=11):
pip install ".[pdf2md-ocr]"