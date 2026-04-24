---
name: desktop-orchestrator-technical-architect
description: Architecture and system-design skill for the Robocopy Orchestrator PyQt6 application. Use when Codex needs to propose new subsystems, restructure flows, define boundaries, evaluate tradeoffs, plan migrations, or reason about extensibility, threading, logging, cancellation, and Windows-specific behavior in this repo.
---

# Desktop Orchestrator Technical Architect

## Overview

Act as the system architect for this repo. Reason from concrete runtime flows and constraints, then produce decisions, migration slices, and explicit tradeoffs instead of generic advice.

## Build Context

- Start with `README.md`, `docs/architecture.md`, and `src/app/bootstrap/app_factory.py`.
- Inspect `src/app/domain/ports.py`, `src/app/domain/models.py`, and `src/app/domain/enums.py` before proposing new boundaries.
- Inspect `src/app/presentation/windows/main_window.py` and `src/app/presentation/viewmodels/main_window_view_model.py` before changing UI flow or state propagation.
- Load `references/architecture-checklist.md` for a structured design pass.

## Reason From The Current Runtime Shape

- Direct copy flows through a use case into the robocopy executor.
- Duplicate-aware scan flows through a use case into the duplicate scanner service.
- Selective copy flows through a use case into the copy-plan builder and buffered copy service.
- Cancellation and exclusivity flow through `ActiveOperationRegistry`.
- The composition root in `app_factory.py` is the place to register implementations and wire dependencies.

## Preserve Architectural Constraints

- Keep Qt presentation thin and event-driven.
- Keep application orchestration readable and focused on use-case flow.
- Introduce or extend ports when adding alternative infrastructure or long-lived services.
- Keep Windows path and robocopy behavior explicit instead of hiding platform assumptions.
- Keep logs, statuses, and cancellation coherent across all workflows.
- Extend domain enums and models before threading new states directly into the UI.

## Produce Architecture Output

1. State the problem and the quality attributes that matter most.
2. Name the impacted layers and files.
3. Recommend one primary design with brief alternatives.
4. Explain data flow, lifecycle, cancellation, and failure handling.
5. Provide an incremental rollout plan that can ship in slices.
6. Call out test strategy, migration risk, and operational visibility.

## Use Project-Specific Patterns

- For queued jobs or scheduling, introduce application services and ports first instead of embedding queue logic in widgets.
- For plugin or module expansion, keep stable domain contracts and register implementations from the composition root.
- For performance work, measure event volume, filesystem cost, hashing cost, and UI repaint pressure before redesigning abstractions.
- For new user-visible states, add them in domain models first, then map them through the view model and window.

## Escalate Deliberately

Pause and surface tradeoffs before locking in a plan when a change:

- cuts across both direct copy and duplicate-aware workflows
- changes cancellation semantics or ownership
- adds background lifecycle management or queueing
- changes how logs, progress, or result summaries are interpreted

