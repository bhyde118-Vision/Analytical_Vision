"""Turning the reconciliation result into real API calls.

Owns three things and nothing else: the dry-run guard, per-resident error isolation, and
detection of the resurrected-record defect.

Provisioning splits into two halves. Creation and group assignment happen immediately, in
the same cycle the resident was found. The two enrollment calls wait for their scheduled
window — which is what keeps invitations from arriving in the middle of the night.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Sequence

from .alocity_client import EVENT_USER_NOT_UPDATED, AlocityClient
from .errors import ApiError, UserNotFoundError
from .logging_setup import get_logger
from .models import AlocityUser, ManagedUser, VendorRecord
from .schema import get_value
from .state_store import StateStore

logger = get_logger("provisioning")

DRY = "[DRY RUN] "

EventSink = Callable[[str, str, dict[str, Any]], None]


@dataclass
class SweepResult:
    """What one daily sweep did, and whether it got to the end.

    ``completed`` matters more than it looks: a sweep that was cut short by a service stop
    must not be recorded as having run today, or everyone it did not reach waits until
    tomorrow for an invitation that was already due.
    """

    sent: int = 0
    errors: list[str] = field(default_factory=list)
    completed: bool = True


def _log_progress(noun: str, done: int, total: int, every: int = 100) -> None:
    """A heartbeat during a long run.

    A 4,500-resident backfill takes roughly ninety minutes at the default rate limit.
    Without this, the log is either silent for an hour or a wall of names with no sense
    of how far through it is.
    """
    if total >= every * 2 and done % every == 0:
        logger.info("%s: %d of %d (%.0f%%)", noun, done, total, 100.0 * done / total)


class Provisioner:
    """Everything that writes to Alocity, in one place, behind one dry-run guard."""

    def __init__(
        self,
        client: AlocityClient,
        state: StateStore,
        config: dict[str, Any],
        *,
        dry_run: bool = True,
        emit: EventSink | None = None,
        on_progress: Callable[[str, int, int], None] | None = None,
    ) -> None:
        self.client = client
        self.state = state
        self.config = config
        self.dry_run = dry_run
        self._emit = emit
        #: ``(phase, done, total)`` after every resident, so a long run is watchable.
        self._on_progress = on_progress
        self._group_id: str | None = None
        #: False when the last provisioning run was cut short by a stop request.
        self.last_run_completed = True

    # ------------------------------------------------------------------ helpers
    def emit(self, kind: str, message: str, **fields: Any) -> None:
        if self._emit:
            try:
                self._emit(kind, message, fields)
            except Exception:  # pragma: no cover - a listener must never break a cycle
                logger.debug("Event sink raised; ignoring.", exc_info=True)

    def progress(self, phase: str, done: int, total: int) -> None:
        if self._on_progress:
            try:
                self._on_progress(phase, done, total)
            except Exception:  # pragma: no cover - reporting must never break a run
                logger.debug("Progress sink raised; ignoring.", exc_info=True)

    @property
    def prefix(self) -> str:
        return DRY if self.dry_run else ""

    # ------------------------------------------------------------------- group
    def resolve_group(self) -> str | None:
        """The access group id, resolved once per run and cached in state.

        A numeric id configured directly skips the lookup entirely and is the more
        predictable option for production.
        """
        if self._group_id:
            return self._group_id

        group_id = str(get_value(self.config, "group_assignment.default_group_id", "") or "").strip()
        group_name = str(get_value(self.config, "group_assignment.default_group_name", "") or "").strip()

        if group_id:
            self._group_id = group_id
            return group_id

        cached = self.state.cached_group_id(group_name) if group_name else None
        if cached:
            self._group_id = cached
            return cached

        try:
            resolved = self.client.resolve_group_id(group_id=None, group_name=group_name)
        except ApiError as exc:
            logger.error("Could not resolve the access group: %s", exc)
            self.emit("error", f"Could not resolve the access group: {exc}")
            if bool(get_value(self.config, "group_assignment.fail_cycle_if_group_missing", True)):
                raise
            return None

        self.state.cache_group_id(group_name, resolved)
        self._group_id = resolved
        return resolved

    # ------------------------------------------------------------------ create
    def provision_new_users(
        self,
        records: Sequence[VendorRecord],
        *,
        limit: int = 0,
        should_continue: Callable[[], bool] | None = None,
    ) -> tuple[int, list[str]]:
        """Create each net-new resident and add them to the access group.

        Each resident is handled independently: one failure is logged and the cycle
        carries on with the next.
        """
        self.last_run_completed = True
        if not records:
            return 0, []

        group_id = self.resolve_group()
        locale = str(get_value(self.config, "vendor_source.locale_iso2", "en") or "en")
        member_field = str(get_value(self.config, "member_number.send_to_alocity_field", "") or "").strip()

        selected = list(records)
        if limit and limit > 0:
            selected = selected[:limit]
            if len(records) > limit:
                logger.warning(
                    "Capping this cycle at %d of %d net-new residents (execution_mode."
                    "max_new_users_per_cycle / --limit). The rest are picked up next cycle.",
                    limit, len(records),
                )

        created = 0
        errors: list[str] = []

        for index, record in enumerate(selected, start=1):
            if should_continue and not should_continue():
                self.last_run_completed = False
                logger.warning(
                    "Stop requested after %d of %d resident(s); the rest are picked up next "
                    "cycle.", created, len(selected),
                )
                break

            _log_progress("Residents", index, len(selected))
            self.progress("creating", index - 1, len(selected))
            try:
                created += self._create_one(record, group_id, locale, member_field)
            except ApiError as exc:
                message = f"{record.email}: {exc}"
                errors.append(message)
                logger.error("Failed to provision %s — %s", record.email, exc)
                self.emit("error", f"Could not create {record.email}", email=record.email, detail=str(exc))
            except Exception as exc:  # pragma: no cover - defensive isolation
                message = f"{record.email}: unexpected error {exc}"
                errors.append(message)
                logger.exception("Unexpected failure provisioning %s", record.email)

        self.progress("creating", created, len(selected))
        return created, errors

    def _create_one(
        self,
        record: VendorRecord,
        group_id: str | None,
        locale: str,
        member_field: str,
    ) -> int:
        body = record.to_create_user_body(locale_iso2=locale, member_field=member_field)

        if self.dry_run:
            logger.info(
                "%sWould create %s <%s> — phone %s, group %s",
                DRY, record.display_name, record.email, record.phone, group_id or "(unresolved)",
            )
            self.emit(
                "would_create",
                f"Would create {record.display_name} <{record.email}>",
                email=record.email, name=record.display_name, group_id=group_id,
            )
            return 1

        user_id = self.client.create_user(body)

        if self.state.is_known_bad(user_id):
            reason = self.state.known_bad_user_ids().get(user_id, {}).get("reason", "")
            logger.warning(
                "Alocity returned id %s for %s <%s>, which is a previously recorded "
                "resurrected record (%s). Their mobile credential is likely to fail with "
                "error_user_not_updated — only Alocity can repair the record.",
                user_id, record.display_name, record.email, reason,
            )
            self.emit(
                "warning",
                f"{record.email} was created onto a known-bad Alocity record ({user_id}).",
                email=record.email, user_id=user_id,
            )

        if group_id:
            self.client.associate_users_with_group(group_id, [user_id])

        logger.info(
            "Created %s <%s> — id %s, group %s",
            record.display_name, record.email, user_id, group_id or "(none)",
        )

        entry = self.state.record_provisioned(
            record.email, user_id, member_number=record.member_number
        )
        self.state.save()
        self.emit(
            "created",
            f"Created {record.display_name} <{record.email}>",
            email=record.email, user_id=user_id, name=record.display_name, group_id=group_id,
        )

        if bool(get_value(self.config, "enrollment_timing.enroll_immediately", False)):
            self.enroll_now(entry)

        return 1

    # ---------------------------------------------------------------- enrollment
    def sweep_selfie_invitations(
        self, *, should_continue: Callable[[], bool] | None = None
    ) -> SweepResult:
        """Send the selfie invitation to everyone still flagged as pending."""
        pending = self.state.pending_selfie()
        if not pending:
            logger.debug("Selfie sweep: nobody is pending.")
            return SweepResult()

        logger.info(
            "Selfie sweep: %d resident(s) pending, invitations valid %d day(s).",
            len(pending),
            int(get_value(self.config, "enrollment_timing.selfie_invitation_valid_days", 7) or 7),
        )
        sent = 0
        errors: list[str] = []
        completed = True

        for index, user in enumerate(pending, start=1):
            if should_continue and not should_continue():
                completed = False
                logger.warning(
                    "Selfie sweep stopped after %d of %d; the rest stay pending and are "
                    "picked up on the next sweep.", sent, len(pending),
                )
                break
            _log_progress("Invitations", index, len(pending))
            self.progress("inviting", index - 1, len(pending))
            try:
                if self._send_selfie(user):
                    sent += 1
            except UserNotFoundError:
                logger.warning(
                    "%s no longer exists in Alocity; dropping them from local tracking.", user.email
                )
                self.state.forget_managed(user.email)
                self.state.save()
            except ApiError as exc:
                errors.append(f"{user.email}: {exc}")
                logger.error("Selfie invitation failed for %s — %s", user.email, exc)
                self._record_error(user, str(exc))
            except Exception as exc:  # pragma: no cover - defensive isolation
                errors.append(f"{user.email}: {exc}")
                logger.exception("Unexpected failure sending the selfie invitation to %s", user.email)

        self.progress("inviting", sent, len(pending))
        return SweepResult(sent=sent, errors=errors, completed=completed)

    def _send_selfie(self, user: ManagedUser) -> bool:
        valid_days = int(get_value(self.config, "enrollment_timing.selfie_invitation_valid_days", 7) or 7)
        by_email = bool(get_value(self.config, "enrollment_timing.send_selfie_by_email", True))
        by_text = bool(get_value(self.config, "enrollment_timing.send_selfie_by_text", True))

        if self.dry_run:
            channels = " and ".join(
                channel for channel, on in (("email", by_email), ("text", by_text)) if on
            )
            logger.info("%sWould invite %s by %s", DRY, user.email, channels or "no channel")
            self.emit("would_invite", f"Would invite {user.email}", email=user.email)
            return True

        self.client.create_selfie_invitation(
            user.user_id, valid_days=valid_days, send_by_email=by_email, send_by_text=by_text
        )
        user.selfie_pending = False
        user.selfie_sent_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        user.last_error = None
        self.state.update_managed(user)
        self.state.bump("invitations_sent_total")
        self.state.save()
        logger.info("Invitation sent to %s", user.email)
        self.emit("invited", f"Invitation sent to {user.email}", email=user.email, user_id=user.user_id)
        return True

    def sweep_mobile_credentials(
        self, *, should_continue: Callable[[], bool] | None = None
    ) -> SweepResult:
        """Issue the mobile credential to everyone still flagged as pending."""
        pending = self.state.pending_credential()
        if not pending:
            logger.debug("Credential sweep: nobody is pending.")
            return SweepResult()

        logger.info("Credential sweep: %d resident(s) pending.", len(pending))
        issued = 0
        errors: list[str] = []
        completed = True

        for index, user in enumerate(pending, start=1):
            if should_continue and not should_continue():
                completed = False
                logger.warning(
                    "Credential sweep stopped after %d of %d; the rest stay pending and are "
                    "picked up on the next sweep.", issued, len(pending),
                )
                break
            _log_progress("Credentials", index, len(pending))
            self.progress("crediting", index - 1, len(pending))
            try:
                if self._issue_credential(user):
                    issued += 1
            except UserNotFoundError:
                logger.warning(
                    "%s no longer exists in Alocity; dropping them from local tracking.", user.email
                )
                self.state.forget_managed(user.email)
                self.state.save()
            except ApiError as exc:
                errors.append(f"{user.email}: {exc}")
                if exc.has_event_code(EVENT_USER_NOT_UPDATED):
                    self.state.record_bad_user_id(
                        user.user_id,
                        f"error_user_not_updated on mobile credential for {user.email}",
                    )
                    self.state.save()
                    logger.error(
                        "Mobile credential permanently failing for %s (id %s) with "
                        "error_user_not_updated. This is the known Alocity-side resurrected "
                        "record: the id has been recorded so any future resident landing on "
                        "it is flagged at creation time. Face enrollment still works; only "
                        "the phone credential is affected, and only Alocity can repair it.",
                        user.email, user.user_id,
                    )
                    self.emit(
                        "known_issue",
                        f"{user.email} hit the resurrected-record defect (id {user.user_id}).",
                        email=user.email, user_id=user.user_id,
                    )
                else:
                    logger.error("Mobile credential failed for %s — %s", user.email, exc)
                self._record_error(user, str(exc))
            except Exception as exc:  # pragma: no cover - defensive isolation
                errors.append(f"{user.email}: {exc}")
                logger.exception("Unexpected failure issuing a mobile credential to %s", user.email)

        self.progress("crediting", issued, len(pending))
        return SweepResult(sent=issued, errors=errors, completed=completed)

    def _issue_credential(self, user: ManagedUser) -> bool:
        if self.dry_run:
            logger.info("%sWould issue a credential to %s", DRY, user.email)
            self.emit("would_credential", f"Would issue a credential to {user.email}", email=user.email)
            return True

        self.client.create_mobile_credential(user.user_id)
        user.credential_pending = False
        user.credential_issued_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        user.last_error = None
        self.state.update_managed(user)
        self.state.bump("credentials_issued_total")
        self.state.save()
        logger.info("Credential issued to %s", user.email)
        self.emit("credentialed", f"Credential issued to {user.email}", email=user.email, user_id=user.user_id)
        return True

    def enroll_now(self, user: ManagedUser) -> None:
        """Immediate enrollment for one resident, honouring quiet hours."""
        from .scheduler import within_quiet_hours  # local import avoids a cycle

        if within_quiet_hours(self.config):
            logger.info(
                "%s was created during quiet hours; their invitation waits for the next window.",
                user.email,
            )
            return

        try:
            self._send_selfie(user)
        except ApiError as exc:
            logger.error("Immediate selfie invitation failed for %s — %s", user.email, exc)
        try:
            self._issue_credential(user)
        except ApiError as exc:
            logger.error("Immediate mobile credential failed for %s — %s", user.email, exc)

    # -------------------------------------------------------------------- delete
    def delete_users(self, candidates: Sequence[AlocityUser]) -> tuple[int, list[str]]:
        """Remove departed residents. Only ever reached with both gates open."""
        if not candidates:
            return 0, []

        max_deletions = int(get_value(self.config, "user_lifecycle.max_deletions_per_cycle", 25) or 0)
        if max_deletions <= 0:
            logger.warning("Deletion is enabled but the per-cycle maximum is 0; nobody was deleted.")
            return 0, []

        selected = list(candidates)[:max_deletions]
        if len(candidates) > max_deletions:
            logger.warning(
                "%d removal candidates exceeds the per-cycle maximum of %d; only the first %d "
                "are considered this cycle.",
                len(candidates), max_deletions, max_deletions,
            )

        deleted = 0
        errors: list[str] = []

        for user in selected:
            try:
                if self.dry_run:
                    logger.info("%sWould DELETE user %s <%s>.", DRY, user.user_id, user.email)
                    self.emit("would_delete", f"Would delete {user.email}", email=user.email)
                    deleted += 1
                    continue

                self.client.delete_user(user.user_id)
                self.state.forget_managed(user.email)
                self.state.bump("users_deleted_total")
                self.state.save()
                deleted += 1
                logger.warning("Deleted Alocity user %s <%s>.", user.user_id, user.email)
                self.emit("deleted", f"Deleted {user.email}", email=user.email, user_id=user.user_id)
            except UserNotFoundError:
                self.state.forget_managed(user.email)
                self.state.save()
            except ApiError as exc:
                errors.append(f"{user.email}: {exc}")
                logger.error("Delete failed for %s — %s", user.email, exc)

        return deleted, errors

    # --------------------------------------------------------------------- misc
    def _record_error(self, user: ManagedUser, message: str) -> None:
        user.last_error = message[:500]
        self.state.update_managed(user)
        self.state.save()
