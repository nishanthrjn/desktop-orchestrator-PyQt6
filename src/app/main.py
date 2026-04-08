"""Application entry point."""

from __future__ import annotations

from app.bootstrap.app_factory import build_application


def main() -> int:
    """Create the Qt application, show the main window, and enter the event loop."""
    qt_app, window = build_application()
    window.show()
    return qt_app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
