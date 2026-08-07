"""A small event bus, plus a journal any process can tail.

The desktop application and the service are usually two different processes: the GUI
cannot subscribe to objects living inside a Windows Service. So every notable moment is
both published in-process (for a GUI that is running the engine itself) and appended to a
JSONL journal on disk (for a GUI watching a service).

That is what makes the activity feed work identically in both cases.
"""

from __future__ import annotations

import json
import os
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

from . import paths

MAX_JOURNAL_BYTES = 2 * 1024 * 1024
KEEP_LINES_ON_TRIM = 2000

# Event kinds the user interface knows how to colour.
KIND_INFO = "info"
KIND_WARNING = "warning"
KIND_ERROR = "error"
KIND_CREATED = "created"
KIND_INVITED = "invited"
KIND_CREDENTIALED = "credentialed"
KIND_DELETED = "deleted"
KIND_CYCLE = "cycle"
KIND_SWEEP = "sweep"
KIND_SERVICE = "service"


@dataclass(frozen=True)
class Event:
    kind: str
    message: str
    at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    fields: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "at": self.at.isoformat(timespec="seconds"),
            "kind": self.kind,
            "message": self.message,
            **({"fields": self.fields} if self.fields else {}),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Event":
        raw_at = data.get("at")
        try:
            at = datetime.fromisoformat(raw_at) if raw_at else datetime.now(timezone.utc)
        except ValueError:
            at = datetime.now(timezone.utc)
        if at.tzinfo is None:
            at = at.replace(tzinfo=timezone.utc)
        return cls(
            kind=str(data.get("kind", KIND_INFO)),
            message=str(data.get("message", "")),
            at=at,
            fields=data.get("fields") or {},
        )


class EventBus:
    """Publish/subscribe with an on-disk journal behind it."""

    def __init__(self, journal_path: str | os.PathLike[str] | None = None, *, journal: bool = True) -> None:
        self._subscribers: list[Callable[[Event], None]] = []
        self._lock = threading.Lock()
        self._journal_enabled = journal
        self._journal_path = Path(journal_path) if journal_path else None

    @property
    def journal_path(self) -> Path:
        return self._journal_path or paths.event_journal_path()

    def subscribe(self, callback: Callable[[Event], None]) -> Callable[[Event], None]:
        with self._lock:
            self._subscribers.append(callback)
        return callback

    def unsubscribe(self, callback: Callable[[Event], None]) -> None:
        with self._lock:
            if callback in self._subscribers:
                self._subscribers.remove(callback)

    def publish(self, kind: str, message: str, **fields: Any) -> Event:
        event = Event(kind=kind, message=message, fields=fields)
        self._write_journal(event)
        with self._lock:
            subscribers = list(self._subscribers)
        for callback in subscribers:
            try:
                callback(event)
            except Exception:  # pragma: no cover - a listener must never break a cycle
                pass
        return event

    def _write_journal(self, event: Event) -> None:
        if not self._journal_enabled:
            return
        target = self.journal_path
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with open(target, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(event.as_dict(), ensure_ascii=False) + "\n")
            if target.stat().st_size > MAX_JOURNAL_BYTES:
                _trim_journal(target)
        except OSError:  # pragma: no cover - journal is best effort
            pass


def _trim_journal(target: Path) -> None:
    try:
        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()[-KEEP_LINES_ON_TRIM:]
        tmp = target.with_suffix(".tmp")
        tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
        os.replace(tmp, target)
    except OSError:  # pragma: no cover
        pass


def read_journal(
    limit: int = 200,
    *,
    journal_path: str | os.PathLike[str] | None = None,
    kinds: Iterable[str] | None = None,
) -> list[Event]:
    """The most recent events, oldest first — how a GUI watches a running service."""
    target = Path(journal_path) if journal_path else paths.event_journal_path()
    if not target.exists():
        return []

    wanted = {kind.lower() for kind in kinds} if kinds else None
    events: list[Event] = []
    try:
        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:  # pragma: no cover
        return []

    for line in lines[-max(limit * 4, limit):]:
        line = line.strip()
        if not line:
            continue
        try:
            event = Event.from_dict(json.loads(line))
        except Exception:
            continue
        if wanted and event.kind.lower() not in wanted:
            continue
        events.append(event)

    return events[-limit:]


#: The bus the engine publishes to by default.
default_bus = EventBus()


def publish(kind: str, message: str, **fields: Any) -> Event:
    return default_bus.publish(kind, message, **fields)
