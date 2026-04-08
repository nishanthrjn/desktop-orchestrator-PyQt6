# Robocopy Orchestrator

Robocopy Orchestrator is a Windows-first PyQt6 desktop application for reliable large-folder copy operations. It is intentionally scoped as a clean MVP while keeping architecture boundaries ready for future desktop orchestration features such as queued jobs, multiple engines, scheduling, and plugins.

## Highlights

- Uses Windows `robocopy` as the copy engine
- Keeps the UI responsive with a `QThread` + `QObject` worker pattern
- Streams live robocopy output into the application
- Persists structured app logs and raw per-job robocopy logs
- Supports safe process cancellation with explicit user feedback
- Separates Presentation, Application, Domain, and Infrastructure layers

## Architecture Summary

- Presentation layer: PyQt6 window composition, widget state, signals/slots, worker lifecycle, theme
- Application layer: path validation, job start orchestration, cancellation use case
- Domain layer: copy job models, validation/result models, status enums, engine/filesystem ports
- Infrastructure layer: local filesystem access, robocopy command building/execution, output parsing, logging path strategy

The MVP intentionally keeps a single active execution engine instance for one running copy job at a time. That keeps cancellation straightforward today while leaving clean seams for future queue managers or engine registries.

## Project Structure

```text
src/
  app/
    main.py
    bootstrap/
      app_factory.py
      logging_config.py
    presentation/
      styles/
        theme.py
      viewmodels/
        main_window_view_model.py
      windows/
        main_window.py
      workers/
        copy_worker.py
    application/
      use_cases/
        cancel_copy_job.py
        start_copy_job.py
        validate_copy_paths.py
    domain/
      enums.py
      errors.py
      models.py
      ports.py
    infrastructure/
      filesystem/
        local_filesystem.py
      logging/
        log_paths.py
      robocopy/
        command_builder.py
        executor.py
        output_parser.py
tests/
  test_command_builder.py
  test_output_parser.py
  test_start_copy_job.py
  test_validation.py
```

## Setup

1. Create and activate a Python 3.10+ virtual environment.
2. Install the project in editable mode:

```powershell
python -m pip install -e .
```

## Run

Simplest local run:

```powershell
python run.py
```

Or, after installation:

```powershell
python -m app.main
```

Or the console script:

```powershell
robocopy-orchestrator
```

## Test

```powershell
python -m unittest discover -s tests -v
```

## Robocopy Profile

The application uses this default profile and adds `/TEE` so output can be written to the per-job log file and streamed live into the UI at the same time:

```powershell
robocopy "<source>" "<destination>" /E /Z /MT:16 /R:2 /W:3 /TEE /LOG:<logfile>
```

This is the maintainable tradeoff chosen for the MVP because live UI streaming and file persistence are both product requirements.

## Logging Strategy

- Structured application logs: `logs/app/app-YYYY-MM-DD.log`
- Raw robocopy job logs: `logs/jobs/copy-YYYYMMDD-HHMMSS-<id>.log`

The UI surfaces the active job log path while the job is running so support and troubleshooting stay simple.

## Cancellation Notes

Cancellation stops the running robocopy process and updates the job state to `Cancelled`. Because robocopy performs real file operations, cancellation does not roll back files that were already copied before the stop request was processed. The default `/Z` restartable mode helps make interrupted copies safer to resume manually.

## Packaging Notes

The project is ready to move toward a Windows executable build with tools such as PyInstaller:

```powershell
pyinstaller --name RobocopyOrchestrator --noconsole src\app\main.py
```

Recommended next packaging steps:

- include an application icon and version metadata
- add a Windows manifest and installer
- validate robocopy availability and long-path policy in packaged environments
- redirect the log base directory to `%LOCALAPPDATA%\RobocopyOrchestrator\logs`

## Future Extension Recommendations

- introduce a `JobRepository` for job history and queued execution
- replace the single active executor with an engine registry keyed by job type
- add configuration profiles for thread count, retries, and mirror/sync modes
- add scheduling and background service integration
- add plugin discovery for future task modules such as sync, compression, and backup
