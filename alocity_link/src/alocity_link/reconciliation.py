"""The three-way diff.

A pure function: vendor records plus Alocity users in, three lists out. No network, no
disk — which is why it is the most heavily tested part of the codebase.

The comparison key is the email address, lower-cased on both sides. Everything else about
a resident can change; the email is what decides whether they already exist.
"""

from __future__ import annotations

from typing import Any, Iterable, Sequence

from .logging_setup import get_logger
from .models import AlocityUser, ReconciliationResult, VendorRecord
from .schema import get_value

logger = get_logger("reconciliation")


def reconcile(
    vendor_records: Sequence[VendorRecord],
    alocity_users: Sequence[AlocityUser],
    *,
    managed_emails: Iterable[str] | None = None,
    only_delete_managed_users: bool = True,
    protected_emails: Iterable[str] | None = None,
) -> ReconciliationResult:
    """Compare the two directories and produce the three outcomes.

    ``net_new`` — in the export, not in Alocity. Create them.
    ``already_provisioned`` — present in both. Do nothing at all; this is what makes
    re-running the same file completely harmless.
    ``removal_candidates`` — in Alocity, no longer in the export. Phase 4 decides, and by
    default decides to do nothing.

    With ``only_delete_managed_users`` on — the shipped default — a user this integration
    did not create can never become a removal candidate, which is what protects staff and
    administrator accounts.
    """
    vendor_by_email: dict[str, VendorRecord] = {}
    for record in vendor_records:
        email = record.email.strip().lower()
        if email:
            vendor_by_email.setdefault(email, record)

    alocity_by_email: dict[str, AlocityUser] = {}
    for user in alocity_users:
        email = user.email.strip().lower()
        if email:
            alocity_by_email.setdefault(email, user)

    managed = {str(email).strip().lower() for email in (managed_emails or []) if email}
    protected = {str(email).strip().lower() for email in (protected_emails or []) if email}

    net_new: list[VendorRecord] = []
    already: list[VendorRecord] = []
    for email, record in vendor_by_email.items():
        if email in alocity_by_email:
            already.append(record)
        else:
            net_new.append(record)

    removal: list[AlocityUser] = []
    for email, user in alocity_by_email.items():
        if email in vendor_by_email or email in protected:
            continue
        if only_delete_managed_users and email not in managed:
            continue
        removal.append(user)

    result = ReconciliationResult(
        net_new=sorted(net_new, key=lambda record: record.email),
        already_provisioned=sorted(already, key=lambda record: record.email),
        removal_candidates=sorted(removal, key=lambda user: user.email),
        vendor_total=len(vendor_by_email),
        alocity_total=len(alocity_by_email),
    )
    logger.debug("Reconciliation: %s", result.summary_line())
    return result


def deletion_anomalies(
    result: ReconciliationResult,
    config: dict[str, Any],
    *,
    vendor_row_count: int,
) -> list[str]:
    """Reasons this cycle should not delete anybody, even with both gates open.

    The realistic risk is not a resident who genuinely moved out — it is a truncated or
    partial export, where everyone missing from it looks like a departure. Each check here
    turns that into a logged non-event rather than a mass deletion.
    """
    anomalies: list[str] = []

    minimum_rows = int(get_value(config, "user_lifecycle.minimum_vendor_rows", 1) or 1)
    if vendor_row_count < minimum_rows:
        anomalies.append(
            f"The export carried {vendor_row_count} usable row(s), below the configured "
            f"minimum of {minimum_rows}. Treating it as truncated: no deletions considered."
        )

    threshold = int(get_value(config, "user_lifecycle.abort_deletion_above_percent", 10) or 100)
    if result.alocity_total > 0 and result.removal_candidates:
        share = 100.0 * len(result.removal_candidates) / result.alocity_total
        if share > threshold:
            anomalies.append(
                f"{len(result.removal_candidates)} of {result.alocity_total} Alocity users "
                f"({share:.1f}%) are missing from this export, above the {threshold}% abort "
                f"threshold. No deletions performed — check whether the export is complete."
            )

    return anomalies


def summarize(result: ReconciliationResult, skipped_rows: int = 0) -> str:
    """The one-line cycle summary that goes into the log."""
    return (
        f"Reconciliation: {len(result.net_new)} new, "
        f"{len(result.already_provisioned)} already provisioned, "
        f"{len(result.removal_candidates)} removal candidates, "
        f"{skipped_rows} skipped rows"
    )
