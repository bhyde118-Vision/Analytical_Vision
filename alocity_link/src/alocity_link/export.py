"""Resident exports, with the column headings under the operator's control.

Every property wants this list in a slightly different shape — one wants ``Member #``,
another wants ``MemberNumber``, a third needs the columns in the order their own system
imports. Rather than guess, the set of available columns is fixed and the headings and the
order are configuration.

The columns themselves are deliberately not configurable: they are what the integration
actually knows about a resident, and a heading that promises data the product does not hold
would be worse than no export.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Sequence



@dataclass(frozen=True)
class Column:
    """One available column: what it is called internally, and what it means."""

    key: str
    default_heading: str
    description: str


#: Everything the integration can say about a resident. Order here is the default order.
COLUMNS: tuple[Column, ...] = (
    Column("member_number", "Member number",
           "The member number read from the export. Blank if the export had none."),
    Column("email", "Email address", "The address Alocity keys the resident on."),
    Column("first_name", "First name", "From the export. Blank once the run has finished."),
    Column("last_name", "Last name", "From the export. Blank once the run has finished."),
    Column("status", "Status",
           "Enrolled, Awaiting enrollment, Needs attention, or Not transferred."),
    Column("user_id", "Alocity user ID", "The identifier Alocity assigned on creation."),
    Column("provisioned_at", "Created at", "When this integration created them in Alocity."),
    Column("selfie_sent_at", "Selfie invitation sent", "When the invitation went out."),
    Column("credential_issued_at", "Mobile credential issued", "When the credential was issued."),
    Column("selfie_pending", "Selfie pending", "Yes or No."),
    Column("credential_pending", "Credential pending", "Yes or No."),
    Column("last_error", "Last error", "The most recent failure recorded for this resident."),
)

COLUMN_KEYS: tuple[str, ...] = tuple(column.key for column in COLUMNS)
_BY_KEY = {column.key: column for column in COLUMNS}

#: What the export contains when nothing has been configured.
DEFAULT_COLUMNS: tuple[str, ...] = (
    "member_number", "email", "first_name", "last_name", "status",
    "user_id", "provisioned_at", "selfie_sent_at", "credential_issued_at",
)


def default_layout() -> list[dict[str, str]]:
    """The shipped layout, in the shape the configuration stores."""
    return [
        {"key": key, "heading": _BY_KEY[key].default_heading} for key in DEFAULT_COLUMNS
    ]


def resolve_layout(configured: Any) -> list[tuple[str, str]]:
    """Turn whatever is in the configuration into ``[(key, heading), …]``.

    Accepts the stored form — a list of ``{"key": …, "heading": …}`` — and also a plain
    list of keys, because that is what an earlier version wrote and what somebody editing
    the raw JSON by hand is most likely to type.

    Unknown keys are dropped rather than raising: a column removed in a later version must
    not stop a saved export from working. A blank heading falls back to the default, so
    clearing the box in the interface restores the standard name rather than producing a
    nameless column.
    """
    layout: list[tuple[str, str]] = []
    for entry in configured or ():
        if isinstance(entry, str):
            key, heading = entry, ""
        elif isinstance(entry, dict):
            key = str(entry.get("key", "") or "")
            heading = str(entry.get("heading", "") or "")
        else:
            continue

        if key not in _BY_KEY:
            continue
        layout.append((key, heading.strip() or _BY_KEY[key].default_heading))

    if not layout:
        layout = [(key, _BY_KEY[key].default_heading) for key in DEFAULT_COLUMNS]
    return layout


def _yes_no(value: Any) -> str:
    return "Yes" if value else "No"


def row_for(record: dict[str, Any], layout: Sequence[tuple[str, str]]) -> list[str]:
    """One resident, as the configured columns.

    ``record`` is the flat dictionary the Residents screen already builds, so this module
    needs no knowledge of the state store or the Alocity directory.
    """
    out: list[str] = []
    for key, _heading in layout:
        if key in ("selfie_pending", "credential_pending"):
            out.append(_yes_no(record.get(key)))
        else:
            out.append("" if record.get(key) is None else str(record.get(key, "")))
    return out


def write_csv(
    records: Iterable[dict[str, Any]],
    target: str | Path,
    *,
    configured: Any = None,
) -> Path:
    """Write the export. Returns the path written.

    ``newline=""`` is required by :mod:`csv` on Windows; without it every row is separated
    by a blank line in Excel. ``utf-8-sig`` is what makes Excel read accented names
    correctly instead of mojibake.
    """
    layout = resolve_layout(configured)
    path = Path(target)
    path.parent.mkdir(parents=True, exist_ok=True)

    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow([heading for _key, heading in layout])
        for record in records:
            writer.writerow(row_for(record, layout))
    return path


def suggested_filename(prefix: str = "residents") -> str:
    stamp = datetime.now(timezone.utc).astimezone().strftime("%Y%m%d-%H%M")
    return f"{prefix}-{stamp}.csv"
