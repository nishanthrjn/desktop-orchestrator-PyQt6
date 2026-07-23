# Repository Guidelines

## Project Structure & Module Organization

Application code lives in `src/app/` and follows four layers:

- `presentation/`: PyQt6 widgets, table models, workers, and window wiring.
- `application/`: use cases and orchestration services.
- `domain/`: enums, immutable models, errors, and infrastructure ports.
- `infrastructure/`: filesystem, Robocopy, PDF, Markdown, notebook, logging, and hashing adapters.

Runtime composition belongs in `src/app/bootstrap/app_factory.py`. Bundled YAML templates live in `src/app/templates/`, architecture notes in `docs/`, and tests in `tests/`. Keep new features within these existing layers rather than creating parallel application structures.

## Build, Test, and Development Commands

Use the repository virtual environment on Windows:

```powershell
.\venv\Scripts\python.exe -m pip install -e .
.\venv\Scripts\python.exe run.py
.\venv\Scripts\python.exe -m unittest discover -s tests -v
.\venv\Scripts\python.exe -m compileall -q src tests
```

Install optional engines with extras such as `.[pdf-intelligence]` or `.[pdf2md-ocr]`. `run.py` launches the desktop UI; the `unittest` command runs the complete suite.

## Coding Style & Naming Conventions

Use Python 3.10+ syntax, four-space indentation, type annotations, `pathlib.Path`, and descriptive snake_case names. Classes use PascalCase; constants use UPPER_SNAKE_CASE. Prefer frozen, slotted dataclasses for domain records. Keep Qt imports and signal handling in presentation code, orchestration in application code, and external-library details in infrastructure. No formatter is currently enforced, so follow PEP 8 and nearby file conventions.

## Testing Guidelines

Tests use standard-library `unittest`; files are named `test_<feature>.py` and test methods `test_<behavior>`. Use temporary directories and generated fixtures instead of machine-specific paths. PyQt6 tests must set `QT_QPA_PLATFORM=offscreen`. Add focused unit tests for failure, cancellation, overwrite, reconciliation, and path-safety behavior, then run the full suite.

## Commit & Pull Request Guidelines

Recent commits use concise imperative summaries, sometimes with Conventional Commit prefixes, for example `feat: add PDF-to-Markdown converter`. Keep the first line focused on one change. Pull requests should explain user-visible behavior, architecture impact, tests run, and known limitations; link relevant issues and include screenshots for UI changes.

## Security & Reliability

Preserve `ActiveOperationRegistry` ownership of cancellation. Keep long-running work off the UI thread, write outputs atomically, prevent path traversal and silent overwrites, and never execute notebook content or upload local documents.
