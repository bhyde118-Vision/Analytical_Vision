"""Rotating file logging plus console output, configured from the logging block.

One log file records every cycle: the file processed, reconciliation counts, each
resident created, each invitation sent, each credential issued, and every failure with
Alocity's own error code. It rotates at 5 MB and keeps five generations, so it manages
its own disk usage.
"""

from __future__ import annotations

import logging
import logging.handlers
import re
import sys
from pathlib import Path
from typing import Any

from . import paths
from .schema import get_value

LOGGER_NAME = "alocity_link"
LOG_FILENAME = "alocity_link.log"

_LOG_FORMAT = "%(asctime)s %(levelname)-7s %(component)-14s %(message)s"
_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

_EMAIL_RE = re.compile(r"([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*(@[A-Za-z0-9.-]+)")

_configured = False


class _ShortComponent(logging.Filter):
    """Adds ``component``: the module name without the package prefix.

    ``alocity_link.provisioning`` is 24 characters of the same thing on every line. The
    part that varies is ``provisioning``, and a log someone actually reads should show
    that and nothing else.
    """

    def filter(self, record: logging.LogRecord) -> bool:  # noqa: D102
        name = record.name
        record.component = name[len(LOGGER_NAME) + 1:] if name.startswith(LOGGER_NAME + ".") else name
        return True


class _RedactEmails(logging.Filter):
    """Optional log-retention policy support: keeps the domain, drops the mailbox."""

    def filter(self, record: logging.LogRecord) -> bool:  # noqa: D102
        try:
            message = record.getMessage()
        except Exception:  # pragma: no cover - defensive
            return True
        redacted = _EMAIL_RE.sub(r"\1***\2", message)
        if redacted != message:
            record.msg = redacted
            record.args = ()
        return True


def get_logger(name: str | None = None) -> logging.Logger:
    """The application logger, or a child of it."""
    if name:
        return logging.getLogger(f"{LOGGER_NAME}.{name}")
    return logging.getLogger(LOGGER_NAME)


def log_path(config: dict[str, Any] | None = None) -> Path:
    folder = "./logs"
    if config:
        folder = str(get_value(config, "logging.log_folder", folder) or folder)
    return paths.resolve_under_root(folder) / LOG_FILENAME


def setup_logging(
    config: dict[str, Any] | None = None,
    *,
    console: bool = True,
    force: bool = False,
) -> logging.Logger:
    """Configure the application logger. Safe to call more than once."""
    global _configured

    logger = logging.getLogger(LOGGER_NAME)
    if _configured and not force:
        return logger

    level_name = "INFO"
    max_bytes = 5 * 1024 * 1024
    backup_count = 5
    redact = False
    if config:
        level_name = str(get_value(config, "logging.level", level_name) or level_name).upper()
        max_bytes = int(get_value(config, "logging.max_bytes", max_bytes) or max_bytes)
        backup_count = int(get_value(config, "logging.backup_count", backup_count) or backup_count)
        redact = bool(get_value(config, "logging.redact_emails", False))

    level = getattr(logging, level_name, logging.INFO)

    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()
    for existing in list(logger.filters):
        logger.removeFilter(existing)

    logger.setLevel(level)
    logger.propagate = False

    # Filters go on the handlers, never on the logger. A filter attached to a Logger only
    # sees records logged directly through it — records from child loggers such as
    # alocity_link.provisioning propagate to this logger's *handlers* and skip its filters
    # entirely. Attaching here is what makes both the short component name and the optional
    # email redaction apply to every line rather than a handful.
    filters: list[logging.Filter] = [_ShortComponent()]
    if redact:
        filters.append(_RedactEmails())

    formatter = logging.Formatter(_LOG_FORMAT, datefmt=_DATE_FORMAT)

    target = log_path(config)
    target.parent.mkdir(parents=True, exist_ok=True)
    file_handler = logging.handlers.RotatingFileHandler(
        target,
        maxBytes=max_bytes,
        backupCount=backup_count,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    file_handler.setLevel(level)
    for log_filter in filters:
        file_handler.addFilter(log_filter)
    logger.addHandler(file_handler)

    if console and sys.stderr is not None:
        console_handler = logging.StreamHandler(stream=sys.stderr)
        console_handler.setFormatter(formatter)
        console_handler.setLevel(level)
        for log_filter in filters:
            console_handler.addFilter(log_filter)
        logger.addHandler(console_handler)

    _configured = True
    return logger


def reset() -> None:
    """Drop every handler and forget that logging was configured.

    Used by the self-test, which logs into a temporary folder that is then deleted: without
    this, the application would keep a handler open on a directory that no longer exists.
    """
    global _configured

    logger = logging.getLogger(LOGGER_NAME)
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        try:
            handler.close()
        except Exception:  # pragma: no cover - best effort
            pass
    _configured = False


def rotated_log_files(config: dict[str, Any] | None = None) -> list[Path]:
    """The current log plus its rotated generations, newest first."""
    current = log_path(config)
    if not current.parent.exists():
        return []
    files = sorted(current.parent.glob(f"{LOG_FILENAME}*"))
    return sorted(files, key=lambda path: path.name)
