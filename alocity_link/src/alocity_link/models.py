"""The data the pipeline moves around.

Deliberately small: four fields per resident plus an optional member number. Everything
else in the vendor export is discarded at parse time and never leaves the property.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass(frozen=True)
class VendorRecord:
    """One usable resident row, after column mapping and normalization."""

    first_name: str
    last_name: str
    email: str
    phone: str
    member_number: str | None = None
    source_row: int = 0

    @property
    def display_name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip()

    def to_create_user_body(self, locale_iso2: str = "en", member_field: str = "") -> dict[str, Any]:
        """The entire Create User payload — five values, and nothing else."""
        body: dict[str, Any] = {
            "email": self.email,
            "firstName": self.first_name,
            "lastName": self.last_name,
            "phoneNumber": self.phone,
            "localeISO2": locale_iso2,
        }
        if member_field and self.member_number:
            body[member_field] = self.member_number
        return body


@dataclass(frozen=True)
class SkippedRow:
    """A row that could not be used, kept with its line number and the reason."""

    row_number: int
    reason: str
    raw: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class ParseResult:
    """Everything one vendor file produced."""

    filename: str
    records: list[VendorRecord]
    skipped: list[SkippedRow]
    headers: list[str] = field(default_factory=list)

    @property
    def row_count(self) -> int:
        return len(self.records) + len(self.skipped)

    def skipped_summary(self, limit: int = 6) -> str:
        """``row 10 (no email address), row 11 (no last name)`` — for the cycle's one line."""
        if not self.skipped:
            return ""
        shown = ", ".join(f"row {row.row_number} ({row.reason})" for row in self.skipped[:limit])
        if len(self.skipped) > limit:
            shown += f", and {len(self.skipped) - limit} more"
        return shown


@dataclass(frozen=True)
class AlocityUser:
    """A user as Alocity reports it."""

    user_id: str
    email: str
    first_name: str = ""
    last_name: str = ""
    phone: str = ""
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def display_name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip() or self.email

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> "AlocityUser":
        """Build from an Alocity user object, tolerating the field-name variants seen live."""

        def pick(*names: str) -> str:
            for name in names:
                value = payload.get(name)
                if value:
                    return str(value)
            return ""

        return cls(
            user_id=pick("id", "userId", "user_id", "uuid"),
            email=pick("email", "emailAddress", "userEmail").strip().lower(),
            first_name=pick("firstName", "first_name", "givenName"),
            last_name=pick("lastName", "last_name", "surname"),
            phone=pick("phoneNumber", "phone", "mobileNumber"),
            raw=payload,
        )


@dataclass(frozen=True)
class ReconciliationResult:
    """One comparison, three outcomes. Email is the only key used."""

    net_new: list[VendorRecord]
    already_provisioned: list[VendorRecord]
    removal_candidates: list[AlocityUser]
    vendor_total: int = 0
    alocity_total: int = 0

    def summary_line(self) -> str:
        return (
            f"{len(self.net_new)} new, "
            f"{len(self.already_provisioned)} already provisioned, "
            f"{len(self.removal_candidates)} removal candidates"
        )


@dataclass
class CycleSummary:
    """What one ingest -> reconcile -> remove -> provision pass did."""

    started_at: datetime
    finished_at: datetime | None = None
    filename: str = ""
    mode: str = "dry_run"
    vendor_rows: int = 0
    skipped_rows: int = 0
    new_users_created: int = 0
    already_provisioned: int = 0
    removal_candidates: int = 0
    users_deleted: int = 0
    invitations_sent: int = 0
    credentials_issued: int = 0
    errors: list[str] = field(default_factory=list)
    anomalies: list[str] = field(default_factory=list)
    trigger: str = "poll"

    @property
    def duration_seconds(self) -> float:
        if self.finished_at is None:
            return 0.0
        return (self.finished_at - self.started_at).total_seconds()

    @property
    def ok(self) -> bool:
        return not self.errors

    def as_dict(self) -> dict[str, Any]:
        return {
            "started_at": self.started_at.isoformat(),
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
            "duration_seconds": round(self.duration_seconds, 3),
            "filename": self.filename,
            "mode": self.mode,
            "trigger": self.trigger,
            "vendor_rows": self.vendor_rows,
            "skipped_rows": self.skipped_rows,
            "new_users_created": self.new_users_created,
            "already_provisioned": self.already_provisioned,
            "removal_candidates": self.removal_candidates,
            "users_deleted": self.users_deleted,
            "invitations_sent": self.invitations_sent,
            "credentials_issued": self.credentials_issued,
            "errors": list(self.errors),
            "anomalies": list(self.anomalies),
        }

    def log_line(self) -> str:
        """The one line that closes a cycle in the log.

        Prose rather than a dictionary dump, and honest about the mode: a dry run reports
        what it *would* have created, because nothing was.
        """
        verb = "would create" if self.mode == "dry_run" else "created"
        parts = [
            f"Cycle complete for {self.filename or '(no file)'}",
            f"{verb} {self.new_users_created}",
            f"{self.already_provisioned} already provisioned",
        ]
        if self.removal_candidates:
            parts.append(f"{self.removal_candidates} removal candidate(s)")
        if self.users_deleted:
            parts.append(f"{self.users_deleted} deleted")
        if self.skipped_rows:
            parts.append(f"{self.skipped_rows} row(s) set aside")
        if self.errors:
            parts.append(f"{len(self.errors)} error(s)")
        return " — ".join([parts[0], ", ".join(parts[1:])]) + f" ({self.duration_seconds:.1f}s)"


@dataclass
class ManagedUser:
    """What the state file remembers about one resident.

    Names and phone numbers are held in memory during a cycle and are never written here.
    """

    email: str
    user_id: str
    provisioned_at: str
    selfie_pending: bool = True
    credential_pending: bool = True
    selfie_sent_at: str | None = None
    credential_issued_at: str | None = None
    member_number: str | None = None
    last_error: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "email": self.email,
            "user_id": self.user_id,
            "provisioned_at": self.provisioned_at,
            "selfie_pending": self.selfie_pending,
            "credential_pending": self.credential_pending,
            "selfie_sent_at": self.selfie_sent_at,
            "credential_issued_at": self.credential_issued_at,
            "member_number": self.member_number,
            "last_error": self.last_error,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ManagedUser":
        return cls(
            email=str(data.get("email", "")).strip().lower(),
            user_id=str(data.get("user_id", "")),
            provisioned_at=str(data.get("provisioned_at", "")),
            selfie_pending=bool(data.get("selfie_pending", False)),
            credential_pending=bool(data.get("credential_pending", False)),
            selfie_sent_at=data.get("selfie_sent_at"),
            credential_issued_at=data.get("credential_issued_at"),
            member_number=data.get("member_number"),
            last_error=data.get("last_error"),
        )
