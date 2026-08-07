"""The Alocity Link desktop application (PySide6)."""

from __future__ import annotations


def launch(argv: list[str] | None = None) -> int:
    """Open the desktop application. Imported lazily so the CLI never needs Qt."""
    from .main import launch as _launch

    return _launch(argv)


__all__ = ["launch"]
