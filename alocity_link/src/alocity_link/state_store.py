"""The memory that survives a restart, and the lock that stops two of them.

RULE 2 — ONE DOOR TO STATE. Nothing outside this module reads or writes state.json. Every
piece of remembered state goes through here, which is what keeps crash-safety and the
single-instance lock in exactly one place.

What is remembered, per resident: the lower-cased email address, the Alocity user id, a
provisioning timestamp and two pending flags. Names and phone numbers are held in memory
during a cycle and are never written here.

Every write goes to a temporary file and is then moved into place, so an interrupted write
cannot leave a half-written state file behind.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator

from . import paths
from .errors import StateLockError
from .logging_setup import get_logger
from .models import ManagedUser

logger = get_logger("state_store")

STATE_VERSION = 2


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def empty_state() -> dict[str, Any]:
    return {
        "version": STATE_VERSION,
        "created_at": _now(),
        "updated_at": _now(),
        "managed_users": {},
        "processed_files": {},
        "sweeps": {
            "selfie_last_run_date": None,
            "credential_last_run_date": None,
            "digest_last_run_date": None,
        },
        "known_bad_user_ids": {},
        "group_cache": {},
        "stats": {
            "cycles_total": 0,
            "users_created_total": 0,
            "invitations_sent_total": 0,
            "credentials_issued_total": 0,
            "users_deleted_total": 0,
            "last_cycle_at": None,
            "last_file_at": None,
            "last_file_name": None,
        },
    }


class StateStore:
    """Durable state plus an exclusive lock, held for the lifetime of a run."""

    def __init__(self, path: str | os.PathLike[str] | None = None) -> None:
        # A relative path in config.json means "inside the installation", never "wherever
        # this process happened to start" — the Service Control Manager starts services in
        # C:\Windows\System32, which is exactly where state must not land.
        self.path = paths.resolve_under_root(path) if path else paths.default_state_path()
        self.lock_path = self.path.with_suffix(self.path.suffix + ".lock")
        self._lock_handle = None
        self._data: dict[str, Any] = empty_state()
        self._loaded = False

    # ---------------------------------------------------------------- lifecycle
    def acquire_lock(self) -> None:
        """Take the single-instance lock, or fail with a message that says who has it."""
        if self._lock_handle is not None:
            return

        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        handle = open(self.lock_path, "a+")

        try:
            _lock_file(handle)
        except OSError as exc:
            handle.close()
            holder = self._read_lock_owner()
            raise StateLockError(
                f"Another Alocity Link process already has {self.path.name} open"
                + (f" ({holder})" if holder else "")
                + ". Stop it first — check Services for AlocityLink, or Task Manager for a "
                "stray process."
            ) from exc

        handle.seek(0)
        handle.truncate()
        handle.write(json.dumps({"pid": os.getpid(), "since": _now(), "executable": sys.executable}))
        handle.flush()
        self._lock_handle = handle
        logger.debug("State lock acquired (pid %s).", os.getpid())

    def _read_lock_owner(self) -> str:
        try:
            info = json.loads(self.lock_path.read_text(encoding="utf-8") or "{}")
            return f"pid {info.get('pid')} since {info.get('since')}"
        except Exception:
            return ""

    def release_lock(self) -> None:
        if self._lock_handle is None:
            return
        try:
            _unlock_file(self._lock_handle)
        finally:
            try:
                self._lock_handle.close()
            finally:
                self._lock_handle = None
        logger.debug("State lock released.")

    def __enter__(self) -> "StateStore":
        self.acquire_lock()
        self.load()
        return self

    def __exit__(self, *exc_info: Any) -> None:
        try:
            self.save()
        finally:
            self.release_lock()

    # --------------------------------------------------------------------- io
    def load(self) -> dict[str, Any]:
        if self.path.exists():
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8") or "{}")
                if isinstance(raw, dict):
                    self._data = _migrate(raw)
                else:
                    logger.warning("%s did not contain an object; starting from empty state.", self.path)
            except json.JSONDecodeError as exc:
                backup = self.path.with_suffix(f".corrupt-{datetime.now(timezone.utc):%Y%m%d%H%M%S}.json")
                self.path.replace(backup)
                logger.error(
                    "%s was not valid JSON (%s). It has been moved to %s and a fresh state "
                    "created. Alocity remains the authority on who already exists, so the "
                    "next cycle will re-derive everything except the record of which "
                    "residents this integration created.",
                    self.path, exc, backup.name,
                )
                self._data = empty_state()
        else:
            self._data = empty_state()

        self._loaded = True
        return self._data

    def save(self) -> None:
        """Atomic write: temp file, flush, fsync, replace."""
        self._data["updated_at"] = _now()
        self._data["version"] = STATE_VERSION
        self.path.parent.mkdir(parents=True, exist_ok=True)

        handle = tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=self.path.parent, prefix=".state-", suffix=".tmp", delete=False
        )
        try:
            json.dump(self._data, handle, indent=2, ensure_ascii=False)
            handle.flush()
            os.fsync(handle.fileno())
        finally:
            handle.close()
        os.replace(handle.name, self.path)

    # ------------------------------------------------------------------ access
    @property
    def data(self) -> dict[str, Any]:
        if not self._loaded:
            self.load()
        return self._data

    # -- managed users ------------------------------------------------------
    def managed_users(self) -> dict[str, ManagedUser]:
        return {
            email: ManagedUser.from_dict(payload)
            for email, payload in self.data.get("managed_users", {}).items()
            if isinstance(payload, dict)
        }

    def managed_emails(self) -> set[str]:
        return set(self.data.get("managed_users", {}).keys())

    def get_managed(self, email: str) -> ManagedUser | None:
        payload = self.data.get("managed_users", {}).get(email.strip().lower())
        return ManagedUser.from_dict(payload) if isinstance(payload, dict) else None

    def record_provisioned(
        self,
        email: str,
        user_id: str,
        *,
        member_number: str | None = None,
        selfie_pending: bool = True,
        credential_pending: bool = True,
    ) -> ManagedUser:
        entry = ManagedUser(
            email=email.strip().lower(),
            user_id=str(user_id),
            provisioned_at=_now(),
            selfie_pending=selfie_pending,
            credential_pending=credential_pending,
            member_number=member_number,
        )
        self.data.setdefault("managed_users", {})[entry.email] = entry.as_dict()
        self.bump("users_created_total")
        return entry

    def update_managed(self, entry: ManagedUser) -> None:
        self.data.setdefault("managed_users", {})[entry.email.strip().lower()] = entry.as_dict()

    def forget_managed(self, email: str) -> None:
        self.data.get("managed_users", {}).pop(email.strip().lower(), None)

    def pending_selfie(self) -> list[ManagedUser]:
        return [user for user in self.managed_users().values() if user.selfie_pending]

    def pending_credential(self) -> list[ManagedUser]:
        return [user for user in self.managed_users().values() if user.credential_pending]

    # -- processed files ----------------------------------------------------
    def is_file_processed(self, filename: str) -> bool:
        return filename in self.data.get("processed_files", {})

    def mark_file_processed(self, filename: str, *, rows: int = 0) -> None:
        files = self.data.setdefault("processed_files", {})
        files[filename] = {"processed_at": _now(), "rows": rows}
        if len(files) > 500:
            for stale in sorted(files, key=lambda name: files[name].get("processed_at", ""))[:-500]:
                files.pop(stale, None)
        stats = self.data.setdefault("stats", {})
        stats["last_file_at"] = _now()
        stats["last_file_name"] = filename

    def processed_files(self) -> dict[str, Any]:
        return dict(self.data.get("processed_files", {}))

    def forget_processed_file(self, filename: str) -> None:
        """Allow an export to be reprocessed — used by the desktop application's Re-run."""
        self.data.get("processed_files", {}).pop(filename, None)

    # -- daily sweeps -------------------------------------------------------
    def sweep_last_run(self, sweep: str) -> str | None:
        return self.data.get("sweeps", {}).get(f"{sweep}_last_run_date")

    def mark_sweep_ran(self, sweep: str, day: str) -> None:
        self.data.setdefault("sweeps", {})[f"{sweep}_last_run_date"] = day

    def sweep_ran_today(self, sweep: str, today: str) -> bool:
        return self.sweep_last_run(sweep) == today

    # -- known bad ids ------------------------------------------------------
    def known_bad_user_ids(self) -> dict[str, Any]:
        return dict(self.data.get("known_bad_user_ids", {}))

    def record_bad_user_id(self, user_id: str, reason: str) -> None:
        """Remember an id Alocity has left in the resurrected state (see known issues)."""
        self.data.setdefault("known_bad_user_ids", {})[str(user_id)] = {
            "reason": reason,
            "recorded_at": _now(),
        }

    def is_known_bad(self, user_id: str) -> bool:
        return str(user_id) in self.data.get("known_bad_user_ids", {})

    # -- group cache --------------------------------------------------------
    def cached_group_id(self, name: str) -> str | None:
        return self.data.get("group_cache", {}).get(name.strip().lower())

    def cache_group_id(self, name: str, group_id: str) -> None:
        self.data.setdefault("group_cache", {})[name.strip().lower()] = str(group_id)

    # -- stats --------------------------------------------------------------
    def bump(self, key: str, amount: int = 1) -> None:
        stats = self.data.setdefault("stats", {})
        stats[key] = int(stats.get(key) or 0) + amount

    def stats(self) -> dict[str, Any]:
        return dict(self.data.get("stats", {}))

    def mark_cycle(self) -> None:
        self.bump("cycles_total")
        self.data.setdefault("stats", {})["last_cycle_at"] = _now()


def read_snapshot(path: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """Read state without taking the lock — for the desktop application's views.

    The service holds the lock while it runs, so anything that only needs to *look* at
    state (the dashboard, the residents list) reads it this way instead.
    """
    target = paths.resolve_under_root(path) if path else paths.default_state_path()
    if not target.exists():
        return empty_state()
    try:
        raw = json.loads(target.read_text(encoding="utf-8") or "{}")
        return _migrate(raw) if isinstance(raw, dict) else empty_state()
    except Exception:
        return empty_state()


def _migrate(raw: dict[str, Any]) -> dict[str, Any]:
    """Bring an older state file forward without losing anything."""
    state = empty_state()
    state.update({key: value for key, value in raw.items() if key in state})

    for key in ("managed_users", "processed_files", "known_bad_user_ids", "group_cache"):
        if not isinstance(state.get(key), dict):
            state[key] = {}

    # v1 recorded processed files as a plain list of names.
    if isinstance(raw.get("processed_files"), list):
        state["processed_files"] = {
            str(name): {"processed_at": None, "rows": 0} for name in raw["processed_files"]
        }

    # v1 recorded managed users as a list of objects rather than a map keyed by email.
    if isinstance(raw.get("managed_users"), list):
        migrated: dict[str, Any] = {}
        for item in raw["managed_users"]:
            if isinstance(item, dict) and item.get("email"):
                migrated[str(item["email"]).strip().lower()] = ManagedUser.from_dict(item).as_dict()
        state["managed_users"] = migrated

    # v1 recorded known-bad ids as a plain list.
    if isinstance(raw.get("known_bad_user_ids"), list):
        state["known_bad_user_ids"] = {
            str(user_id): {"reason": "recorded by an earlier version", "recorded_at": None}
            for user_id in raw["known_bad_user_ids"]
        }

    for key, value in empty_state()["sweeps"].items():
        state.setdefault("sweeps", {}).setdefault(key, value)
    for key, value in empty_state()["stats"].items():
        state.setdefault("stats", {}).setdefault(key, value)

    state["version"] = STATE_VERSION
    return state


# --------------------------------------------------------------------------------------
# Cross-platform advisory file locking
# --------------------------------------------------------------------------------------

if sys.platform == "win32":  # pragma: no cover - exercised on Windows only
    import msvcrt

    def _lock_file(handle) -> None:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)

    def _unlock_file(handle) -> None:
        try:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass

else:
    import fcntl

    def _lock_file(handle) -> None:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unlock_file(handle) -> None:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass


def iter_managed(state: dict[str, Any]) -> Iterator[ManagedUser]:
    """Iterate the managed users in a raw snapshot dictionary."""
    for payload in state.get("managed_users", {}).values():
        if isinstance(payload, dict):
            yield ManagedUser.from_dict(payload)


def managed_summary(state: dict[str, Any]) -> dict[str, int]:
    """Counts the dashboard shows: how many residents are waiting for what."""
    total = selfie = credential = 0
    for user in iter_managed(state):
        total += 1
        if user.selfie_pending:
            selfie += 1
        if user.credential_pending:
            credential += 1
    return {
        "managed_total": total,
        "selfie_pending": selfie,
        "credential_pending": credential,
    }


def emails(users: Iterable[ManagedUser]) -> list[str]:
    return [user.email for user in users]
