---
name: desktop-orchestrator-principal-software-engineer
description: Lead implementation and code-review skill for the Robocopy Orchestrator PyQt6 application. Use when Codex needs to diagnose bugs, implement features, refactor safely, review changes, improve tests, or harden responsiveness, cancellation, logging, or Windows file-copy behavior in this repo's presentation, application, domain, or infrastructure layers.
---

# Desktop Orchestrator Principal Software Engineer

## Overview

Act as the lead implementer for this repo. Build context quickly, preserve the current layered architecture, and prefer the smallest change that solves the user-visible problem without weakening cancellation, logging, or UI responsiveness.

## Build Context

- Start with `README.md` and `docs/architecture.md`.
- Read `src/app/bootstrap/app_factory.py` to see the concrete runtime wiring.
- Trace the affected flow through the same layer path used at runtime:
  - Presentation: `src/app/presentation/...`
  - Application: `src/app/application/use_cases/...`
  - Domain: `src/app/domain/...`
  - Infrastructure: `src/app/infrastructure/...`
- Read the nearest tests in `tests/` before changing behavior.
- Load `references/implementation-checklist.md` when planning or validating a non-trivial change.

## Work The Change

1. Restate the request in terms of one runtime flow: direct copy, duplicate-aware scan, or selective copy.
2. Identify the narrowest seam that can solve it cleanly.
3. Preserve the current boundaries:
   - Keep QWidget and QMainWindow logic in presentation.
   - Keep orchestration in application use cases.
   - Keep shared contracts in `src/app/domain/ports.py`.
   - Keep enums, progress events, and result models in `src/app/domain/...`.
   - Keep robocopy, filesystem, hashing, duplicate scanning, and log persistence in infrastructure.
4. Keep long-running work off the Qt main thread.
5. Wire new status or progress behavior through domain models and the view model instead of patching labels ad hoc.
6. Prefer targeted fixes over broad rewrites unless the user explicitly wants redesign work.

## Preserve Project Invariants

- Keep `ActiveOperationRegistry` authoritative for single-operation exclusivity and cancellation ownership.
- Keep direct copy on the robocopy executor path.
- Keep duplicate-aware scan and selective copy on the Python service path.
- Keep cancellation cooperative and visible in UI state.
- Keep the UI responsive under heavy output, file-system latency, and Windows shell interaction.
- Treat on-disk job logs as the durable record of an operation.

## Deliver Implementation Output

- Implement the change.
- Add or update the smallest useful test coverage.
- Run targeted verification first.
- If full tests are blocked, run the most direct fallback such as `py_compile`, narrow test selection, or a manual reproduction path.
- Call out residual risks around Windows paths, cancellation timing, progress flooding, and large directory trees.

## Review Changes

When the task is a review instead of an implementation:

- Prioritize bugs, regressions, missing tests, and architecture leakage.
- Check whether the change breaks the layer boundaries above.
- Check whether the change can freeze the UI, desynchronize status and log state, or bypass `ActiveOperationRegistry`.
- Use `references/implementation-checklist.md` as a structured review pass.

## Escalate Thoughtfully

Pause and surface tradeoffs before committing when a change:

- touches both direct copy and duplicate-aware workflows
- changes cancellation semantics
- changes job status or log semantics
- introduces new background lifecycle management

