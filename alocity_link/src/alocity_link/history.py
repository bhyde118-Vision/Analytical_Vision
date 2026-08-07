"""The local run history: every cycle, every resident action, kept for reporting.

Separate from the state file on purpose. State is the small thing the service needs to
resume correctly and is safe to delete; history is the audit trail behind the dashboard
charts, the activity timeline and the exported reports.

SQLite, one file, no server, opened per operation so any thread — or the desktop
application reading while the service writes — can use it safely.
"""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

from . import paths
from .logging_setup import get_logger
from .models import CycleSummary

logger = get_logger("history")

SCHEMA = """
CREATE TABLE IF NOT EXISTS cycles (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at          TEXT NOT NULL,
    finished_at         TEXT,
    duration_seconds    REAL DEFAULT 0,
    mode                TEXT,
    trigger             TEXT,
    filename            TEXT,
    vendor_rows         INTEGER DEFAULT 0,
    skipped_rows        INTEGER DEFAULT 0,
    new_users_created   INTEGER DEFAULT 0,
    already_provisioned INTEGER DEFAULT 0,
    removal_candidates  INTEGER DEFAULT 0,
    users_deleted       INTEGER DEFAULT 0,
    invitations_sent    INTEGER DEFAULT 0,
    credentials_issued  INTEGER DEFAULT 0,
    error_count         INTEGER DEFAULT 0,
    errors              TEXT,
    anomalies           TEXT
);

CREATE TABLE IF NOT EXISTS actions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    at          TEXT NOT NULL,
    kind        TEXT NOT NULL,
    email       TEXT,
    user_id     TEXT,
    message     TEXT,
    detail      TEXT,
    mode        TEXT
);

CREATE INDEX IF NOT EXISTS idx_cycles_started ON cycles(started_at);
CREATE INDEX IF NOT EXISTS idx_actions_at ON actions(at);
CREATE INDEX IF NOT EXISTS idx_actions_email ON actions(email);
CREATE INDEX IF NOT EXISTS idx_actions_kind ON actions(kind);
"""


class History:
    """Append-only run history with the few queries the dashboard needs."""

    def __init__(self, path: str | os.PathLike[str] | None = None) -> None:
        self.path = Path(path) if path else paths.history_db_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialised = False

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=10.0)
        connection.row_factory = sqlite3.Row
        try:
            if not self._initialised:
                connection.executescript(SCHEMA)
                connection.commit()
                self._initialised = True
            yield connection
            connection.commit()
        finally:
            connection.close()

    # -------------------------------------------------------------------- write
    def record_cycle(self, summary: CycleSummary) -> int:
        data = summary.as_dict()
        try:
            with self._connect() as connection:
                cursor = connection.execute(
                    """
                    INSERT INTO cycles (
                        started_at, finished_at, duration_seconds, mode, trigger, filename,
                        vendor_rows, skipped_rows, new_users_created, already_provisioned,
                        removal_candidates, users_deleted, invitations_sent, credentials_issued,
                        error_count, errors, anomalies
                    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        data["started_at"], data["finished_at"], data["duration_seconds"],
                        data["mode"], data["trigger"], data["filename"], data["vendor_rows"],
                        data["skipped_rows"], data["new_users_created"], data["already_provisioned"],
                        data["removal_candidates"], data["users_deleted"], data["invitations_sent"],
                        data["credentials_issued"], len(data["errors"]),
                        "\n".join(data["errors"]) or None,
                        "\n".join(data["anomalies"]) or None,
                    ),
                )
                return int(cursor.lastrowid or 0)
        except sqlite3.Error as exc:  # pragma: no cover - history must never break a cycle
            logger.debug("Could not record the cycle in history: %s", exc)
            return 0

    def record_action(
        self,
        kind: str,
        message: str,
        *,
        email: str | None = None,
        user_id: str | None = None,
        detail: str | None = None,
        mode: str | None = None,
    ) -> None:
        try:
            with self._connect() as connection:
                connection.execute(
                    "INSERT INTO actions (at, kind, email, user_id, message, detail, mode) "
                    "VALUES (?,?,?,?,?,?,?)",
                    (
                        datetime.now(timezone.utc).isoformat(timespec="seconds"),
                        kind, email, user_id, message, detail, mode,
                    ),
                )
        except sqlite3.Error as exc:  # pragma: no cover
            logger.debug("Could not record the action in history: %s", exc)

    # --------------------------------------------------------------------- read
    def recent_cycles(self, limit: int = 50) -> list[dict[str, Any]]:
        try:
            with self._connect() as connection:
                rows = connection.execute(
                    "SELECT * FROM cycles ORDER BY id DESC LIMIT ?", (limit,)
                ).fetchall()
            return [dict(row) for row in rows]
        except sqlite3.Error:  # pragma: no cover
            return []

    def recent_actions(
        self, limit: int = 200, *, kind: str | None = None, search: str | None = None
    ) -> list[dict[str, Any]]:
        query = "SELECT * FROM actions"
        clauses: list[str] = []
        params: list[Any] = []
        if kind:
            clauses.append("kind = ?")
            params.append(kind)
        if search:
            clauses.append("(email LIKE ? OR message LIKE ?)")
            params += [f"%{search}%", f"%{search}%"]
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY id DESC LIMIT ?"
        params.append(limit)

        try:
            with self._connect() as connection:
                return [dict(row) for row in connection.execute(query, params).fetchall()]
        except sqlite3.Error:  # pragma: no cover
            return []

    def actions_for(self, email: str, limit: int = 50) -> list[dict[str, Any]]:
        try:
            with self._connect() as connection:
                rows = connection.execute(
                    "SELECT * FROM actions WHERE email = ? ORDER BY id DESC LIMIT ?",
                    (email.strip().lower(), limit),
                ).fetchall()
            return [dict(row) for row in rows]
        except sqlite3.Error:  # pragma: no cover
            return []

    def daily_totals(self, days: int = 30) -> list[dict[str, Any]]:
        """Per-day counts for the dashboard chart, oldest first, with empty days filled."""
        since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        try:
            with self._connect() as connection:
                rows = connection.execute(
                    """
                    SELECT substr(started_at, 1, 10) AS day,
                           COUNT(*)                   AS cycles,
                           SUM(new_users_created)     AS created,
                           SUM(invitations_sent)      AS invited,
                           SUM(credentials_issued)    AS credentialed,
                           SUM(error_count)           AS errors
                      FROM cycles
                     WHERE started_at >= ?
                     GROUP BY day
                     ORDER BY day
                    """,
                    (since,),
                ).fetchall()
        except sqlite3.Error:  # pragma: no cover
            return []

        by_day = {row["day"]: dict(row) for row in rows}
        today = datetime.now(timezone.utc).date()
        result: list[dict[str, Any]] = []
        for offset in range(days - 1, -1, -1):
            day = (today - timedelta(days=offset)).isoformat()
            entry = by_day.get(day) or {
                "day": day, "cycles": 0, "created": 0, "invited": 0, "credentialed": 0, "errors": 0
            }
            result.append({key: (value or 0) if key != "day" else value for key, value in entry.items()})
        return result

    def totals(self) -> dict[str, int]:
        try:
            with self._connect() as connection:
                row = connection.execute(
                    """
                    SELECT COUNT(*)                  AS cycles,
                           COALESCE(SUM(new_users_created), 0)   AS created,
                           COALESCE(SUM(invitations_sent), 0)    AS invited,
                           COALESCE(SUM(credentials_issued), 0)  AS credentialed,
                           COALESCE(SUM(users_deleted), 0)       AS deleted,
                           COALESCE(SUM(error_count), 0)         AS errors
                      FROM cycles
                    """
                ).fetchone()
            return {key: int(row[key] or 0) for key in row.keys()}
        except sqlite3.Error:  # pragma: no cover
            return {"cycles": 0, "created": 0, "invited": 0, "credentialed": 0, "deleted": 0, "errors": 0}

    def digest(self, hours: int = 24) -> dict[str, Any]:
        """What the daily summary message reports."""
        since = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
        try:
            with self._connect() as connection:
                row = connection.execute(
                    """
                    SELECT COUNT(*)                                AS cycles,
                           COALESCE(SUM(new_users_created), 0)     AS created,
                           COALESCE(SUM(invitations_sent), 0)      AS invited,
                           COALESCE(SUM(credentials_issued), 0)    AS credentialed,
                           COALESCE(SUM(users_deleted), 0)         AS deleted,
                           COALESCE(SUM(skipped_rows), 0)          AS skipped,
                           COALESCE(SUM(error_count), 0)           AS errors,
                           MAX(finished_at)                        AS last_cycle
                      FROM cycles WHERE started_at >= ?
                    """,
                    (since,),
                ).fetchone()
            return {key: row[key] for key in row.keys()}
        except sqlite3.Error:  # pragma: no cover
            return {}

    # ------------------------------------------------------------------ upkeep
    def prune(self, retention_days: int = 365) -> int:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=max(1, retention_days))).isoformat()
        try:
            with self._connect() as connection:
                removed = connection.execute("DELETE FROM cycles WHERE started_at < ?", (cutoff,)).rowcount
                removed += connection.execute("DELETE FROM actions WHERE at < ?", (cutoff,)).rowcount
            return int(removed or 0)
        except sqlite3.Error:  # pragma: no cover
            return 0
