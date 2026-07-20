"""Deterministic `.ipynb` discovery."""

from pathlib import Path


def discover_notebooks(path: Path, *, recursive: bool = True) -> list[Path]:
    if path.is_file():
        return [path] if path.suffix.lower() == ".ipynb" else []
    if not path.is_dir():
        return []
    pattern = "**/*.ipynb" if recursive else "*.ipynb"
    return sorted((item for item in path.glob(pattern) if item.is_file()),
                  key=lambda item: str(item).lower())

