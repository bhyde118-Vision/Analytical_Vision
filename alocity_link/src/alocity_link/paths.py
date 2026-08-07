"""Where everything lives on disk.

The product ships as a folder you copy — the application, its configuration, its state
and its logs all sit together. That is true whether it runs from source, from the
PyInstaller one-folder build, or as a Windows Service started by the Service Control
Manager with an unrelated working directory.

Everything resolves against :func:`app_root`, so nothing anywhere else in the codebase
needs to care which of those it is.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

#: Set this environment variable to relocate the whole installation (used by tests and
#: by the service installer when the payload is not next to the executable).
ROOT_ENV_VAR = "ALOCITY_LINK_HOME"

_FORCED_ROOT: Path | None = None


def set_app_root(root: str | os.PathLike[str] | None) -> None:
    """Override the installation root for this process (tests, embedded use)."""
    global _FORCED_ROOT
    _FORCED_ROOT = Path(root).resolve() if root is not None else None


class temporary_app_root:  # noqa: N801 - used as a context manager, not a type
    """Point the installation root somewhere else for the duration of a block.

    Restores exactly what was there before — including "nothing was forced", which a plain
    ``set_app_root(previous)`` cannot express and which would otherwise pin every later
    lookup to whatever happened to be current.
    """

    def __init__(self, root: str | os.PathLike[str]) -> None:
        self._root = root
        self._previous: Path | None = None

    def __enter__(self) -> Path:
        self._previous = _FORCED_ROOT
        set_app_root(self._root)
        return app_root()

    def __exit__(self, *exc_info: object) -> None:
        global _FORCED_ROOT
        _FORCED_ROOT = self._previous


def is_frozen() -> bool:
    """True when running from a PyInstaller build rather than from source."""
    return bool(getattr(sys, "frozen", False))


def app_root() -> Path:
    """The installation folder: config, state, logs and sample data all sit under it."""
    if _FORCED_ROOT is not None:
        return _FORCED_ROOT

    env_root = os.environ.get(ROOT_ENV_VAR)
    if env_root:
        return Path(env_root).resolve()

    if is_frozen():
        # One-folder build: <root>/AlocityLink.exe  ->  <root>
        return Path(sys.executable).resolve().parent

    # Source layout: <root>/src/alocity_link/paths.py -> <root>
    return Path(__file__).resolve().parents[2]


def bundle_root() -> Path:
    """Where read-only bundled resources live (icons, PowerShell scripts, samples)."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass)
    return Path(__file__).resolve().parent


def config_path() -> Path:
    return app_root() / "config.json"


def config_example_path() -> Path:
    return app_root() / "config.example.json"


def config_backup_dir() -> Path:
    return app_root() / "config_backups"


def default_state_path() -> Path:
    return app_root() / "state" / "state.json"


def default_log_dir() -> Path:
    return app_root() / "logs"


def runtime_status_path() -> Path:
    """Heartbeat file the engine writes and the GUI reads.

    This is what lets the desktop application show live clocks for a service running in
    a completely different process, with no IPC and nothing listening on a socket.
    """
    return app_root() / "state" / "runtime_status.json"


def history_db_path() -> Path:
    return app_root() / "state" / "history.db"


def event_journal_path() -> Path:
    return app_root() / "state" / "events.jsonl"


def sample_data_dir() -> Path:
    return app_root() / "sample_data"


def exports_dir() -> Path:
    return app_root() / "exports"


def ensure_runtime_dirs() -> None:
    """Create the writable folders the application expects. Safe to call repeatedly."""
    for path in (
        app_root() / "state",
        default_log_dir(),
        config_backup_dir(),
        exports_dir(),
    ):
        path.mkdir(parents=True, exist_ok=True)


def resolve_under_root(value: str | os.PathLike[str]) -> Path:
    """Resolve a possibly-relative configured path against the installation root.

    ``"./logs"`` in config.json must mean *the installation's* logs folder, not whatever
    directory the Service Control Manager happened to start the process in.
    """
    path = Path(value)
    if path.is_absolute():
        return path
    return (app_root() / path).resolve()
