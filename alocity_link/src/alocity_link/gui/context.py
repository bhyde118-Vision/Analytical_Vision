"""Shared application state, passed to every page.

One object holds the configuration, the engine controller, the status monitor and the run
history, and emits a signal whenever the configuration changes so every page can refresh
itself without knowing about any other page.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Signal

from .. import paths
from ..config import customer_name, is_live, load_config, save_config, validate
from ..history import History
from ..logging_setup import get_logger
from ..schema import get_value
from .engine_bridge import ConnectivityMonitor, EngineController, StatusMonitor

logger = get_logger("gui.context")


class AppContext(QObject):
    """Everything the pages share."""

    config_changed = Signal(dict)
    theme_changed = Signal(str)
    notify = Signal(str, str)  # message, level

    def __init__(self, config: dict[str, Any], config_path: Path | None = None) -> None:
        super().__init__()
        self.config = config
        self.config_path = Path(config_path) if config_path else paths.config_path()
        self.history = History()
        self.controller = EngineController(config, self)
        self.monitor = StatusMonitor(
            int(get_value(config, "ui.refresh_interval_ms", 1000) or 1000), self
        )
        self.connections = ConnectivityMonitor(
            config, int(get_value(config, "ui.connection_check_seconds", 300) or 0), self
        )

    # ------------------------------------------------------------------ config
    @property
    def theme(self) -> str:
        return str(get_value(self.config, "ui.theme", "dark") or "dark")

    @property
    def customer(self) -> str:
        return customer_name(self.config)

    @property
    def live(self) -> bool:
        return is_live(self.config)

    @property
    def mode_label(self) -> str:
        return "LIVE" if self.live else "DRY RUN"

    def issues(self) -> list:
        return validate(self.config)

    def reload(self) -> None:
        """Re-read config.json from disk and tell every page about it."""
        self.config = load_config(self.config_path, validate_now=False)
        self.controller.set_config(self.config)
        self.monitor.set_interval(int(get_value(self.config, "ui.refresh_interval_ms", 1000) or 1000))
        self.connections.set_config(self.config)
        self.config_changed.emit(self.config)

    def apply(self, config: dict[str, Any], *, persist: bool = True) -> None:
        """Adopt a new configuration, optionally writing it to disk first."""
        previous_theme = self.theme
        self.config = config
        if persist:
            save_config(config, self.config_path)
            logger.info("Configuration saved to %s.", self.config_path)
        self.controller.set_config(config)
        self.monitor.set_interval(int(get_value(config, "ui.refresh_interval_ms", 1000) or 1000))
        self.connections.set_config(config)
        self.config_changed.emit(config)
        if self.theme != previous_theme:
            self.theme_changed.emit(self.theme)

    def toast(self, message: str, level: str = "info") -> None:
        self.notify.emit(message, level)
