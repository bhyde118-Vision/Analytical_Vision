"""The heartbeat file: what the engine is doing, right now, readable by anyone.

The desktop application usually is not the process running the sync — the Windows Service
is. Rather than open a socket or invent an IPC protocol, the engine writes a small JSON
document after every loop iteration, and anything that wants to display live state reads
it. That is what drives the dashboard clocks, the tray tooltip and the status endpoint.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import paths

#: A status file older than this means the writer is gone (crash, kill, power cut).
STALE_AFTER_SECONDS = 180

STATE_STOPPED = "stopped"
STATE_STARTING = "starting"
STATE_IDLE = "idle"
STATE_WORKING = "working"
STATE_ERROR = "error"


def write_status(status: dict[str, Any], path: str | os.PathLike[str] | None = None) -> None:
    """Atomically publish the current status. Never raises — this is telemetry."""
    target = Path(path) if path else paths.runtime_status_path()
    payload = dict(status)
    payload["written_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    payload.setdefault("pid", os.getpid())

    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
        os.replace(tmp, target)
    except OSError:  # pragma: no cover - telemetry is best effort
        pass


def read_status(path: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """The last published status, annotated with whether the writer still looks alive."""
    target = Path(path) if path else paths.runtime_status_path()
    if not target.exists():
        return {"state": STATE_STOPPED, "stale": True, "age_seconds": None}

    try:
        payload = json.loads(target.read_text(encoding="utf-8") or "{}")
    except Exception:
        return {"state": STATE_STOPPED, "stale": True, "age_seconds": None}

    if not isinstance(payload, dict):
        return {"state": STATE_STOPPED, "stale": True, "age_seconds": None}

    age = age_seconds(payload)
    payload["age_seconds"] = age
    payload["stale"] = age is None or age > STALE_AFTER_SECONDS
    if payload["stale"] and payload.get("state") not in (STATE_STOPPED,):
        payload["state_reported"] = payload.get("state")
        payload["state"] = STATE_STOPPED
    return payload


def age_seconds(payload: dict[str, Any]) -> float | None:
    written = payload.get("written_at")
    if not written:
        return None
    try:
        stamp = datetime.fromisoformat(str(written))
    except ValueError:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - stamp).total_seconds()


def clear_status(path: str | os.PathLike[str] | None = None) -> None:
    """Mark the engine stopped — written on a clean shutdown."""
    current = read_status(path)
    write_status(
        {
            "state": STATE_STOPPED,
            "mode": current.get("mode"),
            "runner": current.get("runner"),
            "stopped_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "last_cycle": current.get("last_cycle"),
            "counters": current.get("counters", {}),
        },
        path,
    )


def is_running(payload: dict[str, Any] | None = None) -> bool:
    payload = payload if payload is not None else read_status()
    return payload.get("state") in (STATE_STARTING, STATE_IDLE, STATE_WORKING) and not payload.get("stale")


def humanize_seconds(seconds: float | int | None) -> str:
    """``3661`` -> ``1h 01m 01s``. Used everywhere a countdown is shown."""
    if seconds is None:
        return "—"
    seconds = int(max(0, seconds))
    days, seconds = divmod(seconds, 86400)
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)
    if days:
        return f"{days}d {hours:02d}h {minutes:02d}m"
    if hours:
        return f"{hours}h {minutes:02d}m {seconds:02d}s"
    if minutes:
        return f"{minutes}m {seconds:02d}s"
    return f"{seconds}s"


def seconds_until(iso_timestamp: str | None) -> float | None:
    """Seconds from now until an ISO timestamp, or None if it is not parseable."""
    if not iso_timestamp:
        return None
    try:
        stamp = datetime.fromisoformat(str(iso_timestamp))
    except ValueError:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return (stamp - datetime.now(timezone.utc)).total_seconds()
