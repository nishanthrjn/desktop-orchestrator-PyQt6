# Architecture Checklist

- Read `README.md`, `docs/architecture.md`, `src/app/bootstrap/app_factory.py`, and the relevant domain contracts first.
- Define the problem in terms of direct copy, duplicate-aware scan, selective copy, or shared orchestration.
- Name the affected layers and preserve the current separation between presentation, application, domain, and infrastructure.
- Check cross-cutting concerns: cancellation, exclusivity, progress signaling, logging, Windows path handling, and UI responsiveness.
- Compare one primary design against lightweight alternatives.
- Prefer rollout plans that can ship in small slices with observable checkpoints.
- Describe how the design will be verified with tests, instrumentation, or manual validation.
