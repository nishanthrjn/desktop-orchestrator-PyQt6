# Implementation Checklist

- Read `README.md`, `docs/architecture.md`, and the relevant use case, worker, and infrastructure files.
- Reproduce the issue in terms of direct copy, duplicate-aware scan, or selective copy.
- Confirm the fix lives in the narrowest correct layer.
- Keep long-running work off the Qt main thread.
- Check whether progress, logging, and final result state stay consistent from infrastructure through the view model.
- Check whether `ActiveOperationRegistry` still owns exclusivity and cancellation.
- Add or update the smallest useful test.
- Prefer targeted tests first; fall back to `py_compile` or manual verification when the environment blocks full test execution.
