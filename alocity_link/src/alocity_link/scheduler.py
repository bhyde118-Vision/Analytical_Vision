"""The conductor.

One function performs a single ingest → reconcile → remove → provision pass. Another is
the persistent loop that polls for files and fires the daily enrollment sweeps.

Two things run on their own independent schedules: the file poll, and the two daily
sweeps. Keeping them independent matters. If the vendor file is late, malformed or never
arrives, the enrollment sweeps still run for anyone already pending from a previous day.
If a sweep fails, resident creation keeps working. Neither can block the other.
"""

from __future__ import annotations

import threading
from datetime import datetime, time as dtime, timedelta, timezone
from typing import Any, Callable

from . import __version__, paths, runtime
from .alocity_client import AlocityClient, client_from_config
from .config import (
    config_mtime,
    describe_changes,
    diff,
    is_live,
    load_config,
    tz,
    validate,
)
from .errors import ApiError, AuthError, StateLockError, VendorSourceError
from .events import EventBus, default_bus
from .history import History
from .logging_setup import get_logger, setup_logging
from .models import CycleSummary, ParseResult
from .notifications import Notifier
from .provisioning import Provisioner
from .reconciliation import deletion_anomalies, reconcile, summarize
from .schema import get_value
from .state_store import StateStore, managed_summary
from .transfer import RateTracker, estimate_transfer
from .vendor_source import VendorFile, VendorSource, parse_export, source_from_config

logger = get_logger("scheduler")

SWEEP_SELFIE = "selfie"
SWEEP_CREDENTIAL = "credential"
SWEEP_DIGEST = "digest"


# --------------------------------------------------------------------------------------
# Time helpers — every schedule decision in the product goes through these
# --------------------------------------------------------------------------------------

def parse_hhmm(value: str | None, fallback: dtime = dtime(0, 0)) -> dtime:
    try:
        hour, minute = str(value or "").split(":", 1)
        return dtime(int(hour), int(minute))
    except (ValueError, TypeError):
        return fallback


def local_now(config: dict[str, Any]) -> datetime:
    return datetime.now(tz(config))


def next_occurrence(now: datetime, hhmm: str | None, *, already_ran_today: bool = False) -> datetime:
    """The next moment a daily time fires, in the same timezone as ``now``."""
    target = parse_hhmm(hhmm)
    today = now.replace(hour=target.hour, minute=target.minute, second=0, microsecond=0)
    if already_ran_today or today <= now:
        return today + timedelta(days=1)
    return today


def is_due(now: datetime, hhmm: str | None, last_run_date: str | None) -> bool:
    """True when a daily time has passed today and today's run has not happened yet.

    A service that starts after the window has already gone by still catches up — once —
    which is what makes a restart safe without ever double-sending.
    """
    if last_run_date == now.date().isoformat():
        return False
    target = parse_hhmm(hhmm)
    return (now.hour, now.minute) >= (target.hour, target.minute)


def within_quiet_hours(config: dict[str, Any]) -> bool:
    """Whether right now falls inside the configured quiet window."""
    if not bool(get_value(config, "enrollment_timing.enroll_immediately", False)):
        return False
    now = local_now(config).time()
    start = parse_hhmm(get_value(config, "enrollment_timing.quiet_hours_start", "21:00"), dtime(21, 0))
    end = parse_hhmm(get_value(config, "enrollment_timing.quiet_hours_end", "07:30"), dtime(7, 30))
    if start == end:
        return False
    if start < end:
        return start <= now < end
    return now >= start or now < end  # window crosses midnight


# --------------------------------------------------------------------------------------
# The engine
# --------------------------------------------------------------------------------------

class Engine:
    """Owns one run: the client, the state lock, the provisioner and the loop."""

    def __init__(
        self,
        config: dict[str, Any],
        *,
        dry_run: bool | None = None,
        limit: int = 0,
        runner: str = "console",
        bus: EventBus | None = None,
        history: History | None = None,
        state: StateStore | None = None,
        publish_status: bool = True,
    ) -> None:
        self.config = config
        self.dry_run = (not is_live(config)) if dry_run is None else bool(dry_run)
        #: A mode forced on the command line survives a configuration reload; a mode that
        #: came from the file follows the file.
        self._dry_run_forced = dry_run is not None
        self._limit_forced = bool(limit)
        self.limit = limit or int(get_value(config, "execution_mode.max_new_users_per_cycle", 0) or 0)
        self.runner = runner
        self.bus = bus or default_bus
        self.history = history or History()
        self.state = state or StateStore(get_value(config, "state_file", None))
        self.notifier = Notifier(config)
        self.publish_status = publish_status

        self.client: AlocityClient | None = None
        self.provisioner: Provisioner | None = None
        self.source: VendorSource | None = None

        self._stop = threading.Event()
        self._started_at: datetime | None = None
        self._activity = "idle"
        self._state_name = runtime.STATE_STOPPED
        self._last_poll_at: datetime | None = None
        self._last_summary: CycleSummary | None = None
        self._last_error: str | None = None
        self._consecutive_failures = 0
        self._last_prune_day: str | None = None

        self.config_path = paths.resolve_under_root(
            config.get("_config_path") or paths.config_path()
        )
        self._config_mtime = config_mtime(self.config_path)
        self._sweeps_today = {"invitations": 0, "credentials": 0, "day": ""}
        self._progress: dict[str, Any] = {"phase": "idle", "done": 0, "total": 0}
        self._rate = RateTracker()
        self._reload_count = 0
        self._last_reload_at: datetime | None = None
        self._last_reload_summary: str | None = None

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> None:
        """Phase 1 — take the lock, then authenticate. Nothing else runs if this fails."""
        setup_logging(self.config, console=(self.runner == "console"))
        self._started_at = datetime.now(timezone.utc)
        self._set_state(runtime.STATE_STARTING, "starting up")

        mode_word = "DRY-RUN" if self.dry_run else "LIVE"
        logger.info(
            "Alocity Link %s starting for %s — %s, %s, timezone %s.",
            __version__, get_value(self.config, "customer", "?"), self.runner,
            get_value(self.config, "vendor_source.mode", "?"), get_value(self.config, "timezone", "?"),
        )
        if self.dry_run:
            logger.warning(
                "DRY RUN — reads are real, every write is withheld. Nothing reaches a resident."
            )
        else:
            logger.warning("LIVE — real users, real invitations, real credentials.")
        self.bus.publish("service", f"Alocity Link started in {mode_word} mode.", mode=mode_word)

        try:
            self.state.acquire_lock()
        except StateLockError:
            self._set_state(runtime.STATE_ERROR, "another instance is running")
            raise
        self.state.load()

        self.client = client_from_config(self.config)
        try:
            self.client.authenticate()
        except AuthError as exc:
            self._last_error = str(exc)
            self._set_state(runtime.STATE_ERROR, "authentication failed")
            logger.error("Authentication failed at startup: %s", exc)
            self.bus.publish("error", f"Authentication failed: {exc}")
            self.notifier.alert_auth_failure(str(exc))
            self.state.release_lock()
            raise

        self.provisioner = Provisioner(
            self.client, self.state, self.config, dry_run=self.dry_run,
            emit=self._on_provisioner_event, on_progress=self._on_progress,
        )
        self.source = source_from_config(self.config)
        self._set_state(runtime.STATE_IDLE, "idle")

    def stop(self) -> None:
        """Ask the loop to finish the current step and come back."""
        self._stop.set()

    @property
    def stopping(self) -> bool:
        return self._stop.is_set()

    def close(self) -> None:
        try:
            self.state.save()
        except Exception:  # pragma: no cover - shutdown must not raise
            pass
        self.state.release_lock()
        self._set_state(runtime.STATE_STOPPED, "stopped")
        if self.publish_status:
            runtime.clear_status()
        logger.info("Alocity Link stopped.")
        self.bus.publish("service", "Alocity Link stopped.")

    def __enter__(self) -> "Engine":
        self.start()
        return self

    def __exit__(self, *exc_info: Any) -> None:
        self.close()

    # ---------------------------------------------------------------------- cycle
    def find_next_file(self, *, include_processed: bool = False) -> VendorFile | None:
        """The newest export at the source that has not already been processed."""
        if self.source is None:
            self.source = source_from_config(self.config)
        pattern = str(get_value(self.config, "vendor_source.file_pattern", "*.csv") or "*.csv")
        for candidate in self.source.list_files(pattern):
            if include_processed or not self.state.is_file_processed(candidate.name):
                return candidate
        return None

    def waiting_files(self) -> list[VendorFile]:
        """Unprocessed exports currently visible at the source (for the dashboard)."""
        try:
            if self.source is None:
                self.source = source_from_config(self.config)
            pattern = str(get_value(self.config, "vendor_source.file_pattern", "*.csv") or "*.csv")
            return [
                candidate
                for candidate in self.source.list_files(pattern)
                if not self.state.is_file_processed(candidate.name)
            ]
        except VendorSourceError:
            return []

    def run_cycle(
        self,
        *,
        trigger: str = "poll",
        file: VendorFile | None = None,
        force: bool = False,
    ) -> CycleSummary | None:
        """One ingest → reconcile → remove → provision pass.

        Returns None when there was simply nothing new to do, which is the common case.
        """
        if self.client is None or self.provisioner is None:
            raise RuntimeError("Engine.start() must be called before running a cycle.")

        summary = CycleSummary(
            started_at=datetime.now(timezone.utc),
            mode="live" if not self.dry_run else "dry_run",
            trigger=trigger,
        )

        target = file or self.find_next_file(include_processed=force)
        if target is None:
            self._last_poll_at = datetime.now(timezone.utc)
            return None

        if force:
            self.state.forget_processed_file(target.name)

        self._set_state(runtime.STATE_WORKING, f"processing {target.name}")
        logger.info("Processing vendor file: %s", target.name)
        self.bus.publish("cycle", f"Processing {target.name}", filename=target.name)
        summary.filename = target.name

        try:
            parsed = self._ingest(target)
            summary.vendor_rows = parsed.row_count
            summary.skipped_rows = len(parsed.skipped)

            self._set_state(runtime.STATE_WORKING, "reading the Alocity user directory")
            alocity_users = self.client.get_users()

            result = reconcile(
                parsed.records,
                alocity_users,
                managed_emails=self.state.managed_emails(),
                only_delete_managed_users=bool(
                    get_value(self.config, "user_lifecycle.only_delete_managed_users", True)
                ),
            )
            summary.already_provisioned = len(result.already_provisioned)
            summary.removal_candidates = len(result.removal_candidates)
            logger.info(summarize(result, summary.skipped_rows))

            # ---- Phase 4: removal, behind both gates and the anomaly guards ----------
            anomalies = deletion_anomalies(result, self.config, vendor_row_count=len(parsed.records))
            summary.anomalies = anomalies
            if anomalies:
                for anomaly in anomalies:
                    logger.warning("Deletion anomaly: %s", anomaly)
                    self.bus.publish("warning", anomaly)
                self.notifier.alert_anomaly(anomalies)

            if result.removal_candidates:
                if not bool(get_value(self.config, "user_lifecycle.enable_delete_user", False)):
                    logger.info(
                        "%d removal candidate(s) seen; deletion is disabled "
                        "(user_lifecycle.enable_delete_user = false), so no action was taken.",
                        len(result.removal_candidates),
                    )
                elif anomalies:
                    logger.warning("Deletion is enabled but was skipped this cycle because of the anomalies above.")
                else:
                    deleted, delete_errors = self.provisioner.delete_users(result.removal_candidates)
                    summary.users_deleted = deleted
                    summary.errors += delete_errors

            # ---- Phase 5: provisioning ----------------------------------------------
            self._set_state(runtime.STATE_WORKING, f"provisioning {len(result.net_new)} resident(s)")
            created, create_errors = self.provisioner.provision_new_users(
                result.net_new, limit=self.limit, should_continue=lambda: not self._stop.is_set()
            )
            summary.new_users_created = created
            summary.errors += create_errors

            interrupted = self.provisioner is not None and not self.provisioner.last_run_completed

            if self.dry_run:
                # A dry run is a preview, not a run. Deliberately not recording the file as
                # processed means the very same export is picked up for real the moment the
                # mode is switched to live — rather than being skipped as already seen.
                logger.info(
                    "%s is left unprocessed because this was a dry run; switching to live "
                    "mode will pick it up again.", target.name,
                )
            elif interrupted:
                # Half a file is not a processed file: marking it would strand every
                # resident who had not been reached when the stop arrived.
                logger.warning(
                    "%s is left unprocessed because the cycle was stopped part-way; the "
                    "remaining residents are created on the next cycle.", target.name,
                )
            else:
                self.state.mark_file_processed(target.name, rows=len(parsed.records))
            self.state.mark_cycle()
            self.state.save()
            if not self.dry_run and not interrupted and self.source is not None:
                try:
                    self.source.after_processed(target.name)
                except Exception as exc:  # pragma: no cover - archiving is best effort
                    logger.warning("Could not archive %s: %s", target.name, exc)

        except VendorSourceError as exc:
            summary.errors.append(str(exc))
            logger.error("Ingestion failed: %s", exc)
            self.bus.publish("error", f"Ingestion failed: {exc}")
        except ApiError as exc:
            summary.errors.append(str(exc))
            logger.error("Cycle failed against the Alocity API: %s", exc)
            self.bus.publish("error", f"Alocity API error: {exc}")
        except Exception as exc:  # pragma: no cover - the loop must survive anything
            summary.errors.append(str(exc))
            logger.exception("Unexpected failure during the cycle")
            self.bus.publish("error", f"Unexpected failure: {exc}")

        summary.finished_at = datetime.now(timezone.utc)
        self._last_summary = summary
        self._last_poll_at = summary.finished_at
        self.history.record_cycle(summary)

        logger.info(summary.log_line())
        self.bus.publish(
            "cycle",
            f"Cycle complete: {summary.new_users_created} new, "
            f"{summary.already_provisioned} already provisioned, "
            f"{summary.removal_candidates} removal candidates, {summary.skipped_rows} skipped",
            **summary.as_dict(),
        )

        if summary.errors:
            self._consecutive_failures += 1
            self._last_error = summary.errors[0]
            self.notifier.alert_cycle_failure(summary.errors, summary.filename)
        else:
            self._consecutive_failures = 0
            self._last_error = None

        self._set_state(runtime.STATE_IDLE, "idle")
        return summary

    def _ingest(self, target: VendorFile) -> ParseResult:
        assert self.source is not None
        data = self.source.read_file(target.name)
        parsed = parse_export(data, self.config, filename=target.name)

        # One line for the whole parse, including why any row was set aside. Two lines
        # saying nearly the same thing is how a log stops being read.
        if parsed.skipped:
            logger.warning(
                "Parsed %s: %d usable, %d set aside — %s",
                target.name, len(parsed.records), len(parsed.skipped), parsed.skipped_summary(),
            )
        else:
            logger.info("Parsed %s: %d usable row(s).", target.name, len(parsed.records))
        return parsed

    def preview_cycle(self) -> dict[str, Any]:
        """A read-only reconciliation preview — never writes, in any mode.

        This is what the desktop application's Preview button runs: exactly the numbers a
        real cycle would produce, with every write withheld regardless of the mode setting.
        """
        if self.client is None:
            raise RuntimeError("Engine.start() must be called before previewing.")

        target = self.find_next_file()
        if target is None:
            return {"file": None, "message": "No unprocessed export is waiting at the source."}

        data = self.source.read_file(target.name)  # type: ignore[union-attr]
        parsed = parse_export(data, self.config, filename=target.name)
        alocity_users = self.client.get_users()
        logger.debug(
            "Preview of %s: %d usable, %d set aside.",
            target.name, len(parsed.records), len(parsed.skipped),
        )
        result = reconcile(
            parsed.records,
            alocity_users,
            managed_emails=self.state.managed_emails(),
            only_delete_managed_users=bool(
                get_value(self.config, "user_lifecycle.only_delete_managed_users", True)
            ),
        )
        return {
            "file": target.name,
            "headers": parsed.headers,
            "records": parsed.records,
            "skipped": parsed.skipped,
            "result": result,
            "anomalies": deletion_anomalies(result, self.config, vendor_row_count=len(parsed.records)),
        }

    # --------------------------------------------------------------------- sweeps
    def run_selfie_sweep(self, *, force: bool = False) -> int:
        if self.provisioner is None:
            raise RuntimeError("Engine.start() must be called first.")
        now = local_now(self.config)
        self._set_state(runtime.STATE_WORKING, "sending selfie invitations")
        result = self.provisioner.sweep_selfie_invitations(
            should_continue=lambda: not self._stop.is_set()
        )

        # A sweep cut short by a service stop has not run today. Marking it would leave
        # everyone it did not reach waiting until tomorrow for an invitation already due.
        if result.completed:
            self.state.mark_sweep_ran(SWEEP_SELFIE, now.date().isoformat())
        self.state.save()

        self._roll_sweep_day(now)
        self._sweeps_today["invitations"] += result.sent
        if result.sent:
            self.bus.publish("sweep", f"Selfie sweep: {result.sent} invitation(s) sent.",
                             count=result.sent)
            self.history.record_action(
                "sweep_selfie", f"{result.sent} invitation(s) sent",
                mode="dry_run" if self.dry_run else "live",
            )
        if result.errors:
            self.notifier.alert_cycle_failure(result.errors, "selfie sweep")
        self._set_state(runtime.STATE_IDLE, "idle")
        return result.sent

    def run_credential_sweep(self, *, force: bool = False) -> int:
        if self.provisioner is None:
            raise RuntimeError("Engine.start() must be called first.")
        now = local_now(self.config)
        self._set_state(runtime.STATE_WORKING, "issuing mobile credentials")
        result = self.provisioner.sweep_mobile_credentials(
            should_continue=lambda: not self._stop.is_set()
        )

        if result.completed:
            self.state.mark_sweep_ran(SWEEP_CREDENTIAL, now.date().isoformat())
        self.state.save()

        self._roll_sweep_day(now)
        self._sweeps_today["credentials"] += result.sent
        if result.sent:
            self.bus.publish("sweep", f"Credential sweep: {result.sent} credential(s) issued.",
                             count=result.sent)
            self.history.record_action(
                "sweep_credential", f"{result.sent} credential(s) issued",
                mode="dry_run" if self.dry_run else "live",
            )
        if result.errors:
            self.notifier.alert_cycle_failure(result.errors, "mobile credential sweep")
        self._set_state(runtime.STATE_IDLE, "idle")
        return result.sent

    def _roll_sweep_day(self, now: datetime) -> None:
        """Today's counters are today's — a service running for weeks must not accumulate."""
        today = now.date().isoformat()
        if self._sweeps_today["day"] != today:
            self._sweeps_today = {"invitations": 0, "credentials": 0, "day": today}

    # ----------------------------------------------------------------- the loop
    def run_forever(self, stop_event: threading.Event | None = None) -> None:
        """Poll for files, fire the daily sweeps, and never exit on an error."""
        if stop_event is not None:
            self._stop = stop_event

        logger.info(
            "Entering the main loop: %s mode, polling every %ds, selfie sweep at %s, "
            "credential sweep at %s (%s). Settings changed while this runs are picked up "
            "automatically between cycles.",
            str(get_value(self.config, "run_mode", "automatic") or "automatic"),
            max(5, int(get_value(self.config, "vendor_source.poll_interval_seconds", 60) or 60)),
            get_value(self.config, "enrollment_timing.selfie_invitation_time", "08:10"),
            get_value(self.config, "enrollment_timing.mobile_credential_time", "08:15"),
            get_value(self.config, "timezone", "UTC"),
        )

        while not self._stop.is_set():
            cycle_started = datetime.now(timezone.utc)
            # Both are re-read every pass so a reload takes effect immediately.
            run_mode = str(get_value(self.config, "run_mode", "automatic") or "automatic")
            poll_interval = max(
                5, int(get_value(self.config, "vendor_source.poll_interval_seconds", 60) or 60)
            )
            try:
                self._loop_once(run_mode)
            except StateLockError:
                raise
            except Exception:  # pragma: no cover - the loop must survive anything
                logger.exception("Unhandled error in the main loop; continuing to the next poll.")
                self._consecutive_failures += 1

            self._write_status()
            elapsed = (datetime.now(timezone.utc) - cycle_started).total_seconds()
            self._sleep(max(1.0, poll_interval - elapsed))

        logger.info("Main loop exited on request.")

    # ----------------------------------------------------------- configuration
    def reload_config_if_changed(self) -> bool:
        """Adopt a configuration edited while the service was running.

        This is what lets someone change a setting in the desktop application, close it,
        and have the service act on the new value — including a new enrollment time — with
        no restart and no gap in coverage.

        A reload only ever happens between cycles, never during one. A file that does not
        validate is refused: the service keeps running on what it already had, says so
        loudly, and tries again when the file changes next.
        """
        current_mtime = config_mtime(self.config_path)
        if not current_mtime or current_mtime == self._config_mtime:
            return False

        # The editor may still be writing. Take the timestamp now and re-read on the next
        # poll if it moves again.
        self._config_mtime = current_mtime

        try:
            candidate = load_config(self.config_path, validate_now=False)
        except Exception as exc:
            logger.error("config.json changed but could not be read: %s. Still running on the "
                         "previous configuration.", exc)
            self.bus.publish("warning", f"Ignored an unreadable config.json: {exc}")
            return False

        errors = [issue for issue in validate(candidate) if issue.is_error]
        if errors:
            detail = "; ".join(f"{issue.path}: {issue.message}" for issue in errors[:4])
            logger.error(
                "config.json changed but is not usable (%s). Still running on the previous "
                "configuration — fix it and save again.", detail,
            )
            self.bus.publish("warning", f"Refused an invalid config.json: {detail}")
            self.notifier.send(
                f"Alocity Link — invalid configuration at {get_value(self.config, 'customer', '')}",
                f"config.json was changed but rejected:\n\n{detail}\n\n"
                f"The service is still running on the previous configuration.",
                level="warning",
            )
            return False

        changes = diff(self.config, candidate)
        if not changes:
            return False

        self._apply_config(candidate, changes)
        return True

    def _apply_config(self, candidate: dict[str, Any], changes: list[tuple[str, Any, Any]]) -> None:
        """Swap in a validated configuration, rebuilding only what actually needs it."""
        changed_paths = {path for path, _old, _new in changes}

        def touched(prefix: str) -> bool:
            return any(path.startswith(prefix) for path in changed_paths)

        previous = self.config
        self.config = candidate
        summary = describe_changes(changes)
        logger.warning("Configuration reloaded — %s", summary)

        if touched("logging."):
            setup_logging(candidate, console=(self.runner == "console"), force=True)

        if not self._dry_run_forced:
            was_dry_run = self.dry_run
            self.dry_run = not is_live(candidate)
            if was_dry_run != self.dry_run:
                logger.warning(
                    "Execution mode is now %s. %s",
                    "LIVE" if not self.dry_run else "DRY RUN",
                    "Real users, invitations and credentials from the next cycle."
                    if not self.dry_run else "No further writes will be sent.",
                )

        if not self._limit_forced:
            self.limit = int(get_value(candidate, "execution_mode.max_new_users_per_cycle", 0) or 0)

        self.notifier = Notifier(candidate)

        rate_only = changed_paths and changed_paths <= {"alocity_api.max_requests_per_minute"}
        if rate_only and self.client is not None:
            new_rate = int(get_value(candidate, "alocity_api.max_requests_per_minute", 100) or 100)
            self.client.limiter.max_per_minute = max(1, new_rate)
            logger.info("Throttle changed to %d request(s) per minute.", new_rate)
        elif touched("alocity_api."):
            logger.info("Alocity settings changed — reconnecting.")
            self.client = client_from_config(candidate)
            try:
                self.client.authenticate()
            except ApiError as exc:
                self._last_error = str(exc)
                logger.error("Could not authenticate after the reload: %s", exc)
                self.bus.publish("error", f"Reconnect failed after a settings change: {exc}")

        if touched("vendor_source."):
            self.source = source_from_config(candidate)
            logger.info("Vendor feed changed — now reading from %s.", self.source.description)

        if self.client is not None:
            self.provisioner = Provisioner(
                self.client, self.state, candidate,
                dry_run=self.dry_run, emit=self._on_provisioner_event,
                on_progress=self._on_progress,
            )

        self._reload_count += 1
        self._last_reload_at = datetime.now(timezone.utc)
        self._last_reload_summary = summary
        self.bus.publish(
            "service",
            f"Settings reloaded without a restart — {summary}",
            changes=len(changes),
        )
        self.history.record_action(
            "config_reload", f"{len(changes)} setting(s) changed", detail=summary,
            mode="dry_run" if self.dry_run else "live",
        )

        if previous.get("timezone") != candidate.get("timezone"):
            logger.warning(
                "Timezone changed to %s — every scheduled time is now evaluated against it.",
                candidate.get("timezone"),
            )

    def _loop_once(self, run_mode: str) -> None:
        self.reload_config_if_changed()
        now = local_now(self.config)

        # The two daily sweeps first: they must run even when ingestion is broken.
        if is_due(now, get_value(self.config, "enrollment_timing.selfie_invitation_time", "08:10"),
                  self.state.sweep_last_run(SWEEP_SELFIE)):
            logger.info("Selfie invitation window reached.")
            self._safely(self.run_selfie_sweep)

        if is_due(now, get_value(self.config, "enrollment_timing.mobile_credential_time", "08:15"),
                  self.state.sweep_last_run(SWEEP_CREDENTIAL)):
            logger.info("Mobile credential window reached.")
            self._safely(self.run_credential_sweep)

        # Then ingestion.
        if run_mode == "scheduled":
            if is_due(now, get_value(self.config, "scheduled_time", "02:00"), self._scheduled_last_run()):
                logger.info("Scheduled processing time reached.")
                self._safely(lambda: self.run_cycle(trigger="scheduled"))
                self.state.mark_sweep_ran("scheduled", now.date().isoformat())
                self.state.save()
            else:
                self._last_poll_at = datetime.now(timezone.utc)
        else:
            self._safely(lambda: self.run_cycle(trigger="poll"))

        self._check_daily_delivery(now)
        self._check_stale_feed()
        self._maybe_send_digest(now)
        self._maybe_prune(now)

    def _scheduled_last_run(self) -> str | None:
        return self.state.sweep_last_run("scheduled")

    def _safely(self, work: Callable[[], Any]) -> None:
        try:
            work()
        except StateLockError:
            raise
        except Exception:  # pragma: no cover - isolation between independent duties
            logger.exception("A scheduled duty failed; the rest of the loop continues.")

    def file_received_on(self, day: str) -> bool:
        """Whether an export was processed on a given local date."""
        for record in self.state.processed_files().values():
            processed_at = record.get("processed_at") if isinstance(record, dict) else None
            if not processed_at:
                continue
            try:
                stamp = datetime.fromisoformat(str(processed_at))
            except ValueError:
                continue
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            if stamp.astimezone(tz(self.config)).date().isoformat() == day:
                return True
        return False

    def _check_daily_delivery(self, now: datetime) -> None:
        """Say something when a once-a-day feed misses its delivery window.

        A daily drop that quietly stops is the most common real fault on this kind of
        integration, and the failure is silence: nothing errors, the service looks healthy,
        and residents simply stop being created. Knowing the time the file is *supposed* to
        arrive turns that into something noticeable the same morning.
        """
        expected = str(get_value(self.config, "vendor_source.expected_daily_by", "") or "").strip()
        if not expected:
            return

        today = now.date().isoformat()
        if self.state.sweep_last_run("daily_delivery_alert") == today:
            return
        if (now.hour, now.minute) < (parse_hhmm(expected).hour, parse_hhmm(expected).minute):
            return
        if self.file_received_on(today):
            return

        # Do not shout about a machine that has only just been switched on — but a negative
        # elapsed time means the clock moved backwards, which must not suppress the alert.
        if self._started_at is not None:
            since_start = (now - self._started_at.astimezone(tz(self.config))).total_seconds()
            if 0 <= since_start < 300:
                return

        message = (
            f"No export has been processed today, and one was expected by {expected}. "
            f"Nothing is broken on this side — the feed itself has not delivered."
        )
        logger.warning(message)
        self.bus.publish("warning", message)
        self.notifier.send(
            f"Alocity Link — today's export has not arrived at {get_value(self.config, 'customer', '')}",
            message + "\n\nResidents added since the last file will not be created until it does.",
            level="warning",
        )
        self.state.mark_sweep_ran("daily_delivery_alert", today)
        self.state.save()

    def _check_stale_feed(self) -> None:
        hours = int(get_value(self.config, "notifications.alert_on_no_file_hours", 0) or 0)
        if not hours or not self.notifier.enabled:
            return
        last_file_at = self.state.stats().get("last_file_at")
        if not last_file_at:
            return
        try:
            stamp = datetime.fromisoformat(str(last_file_at))
        except ValueError:
            return
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        elapsed = (datetime.now(timezone.utc) - stamp).total_seconds() / 3600.0
        if elapsed < hours:
            return
        today = local_now(self.config).date().isoformat()
        if self.state.sweep_last_run("stale_feed_alert") == today:
            return
        self.notifier.alert_stale_feed(elapsed, self.state.stats().get("last_file_name"))
        self.state.mark_sweep_ran("stale_feed_alert", today)
        self.state.save()

    def _maybe_send_digest(self, now: datetime) -> None:
        if not bool(get_value(self.config, "notifications.send_daily_digest", False)):
            return
        if not is_due(now, get_value(self.config, "notifications.daily_digest_time", "09:00"),
                      self.state.sweep_last_run(SWEEP_DIGEST)):
            return
        counts = managed_summary(self.state.data)
        extra = (
            f"Residents tracked         : {counts['managed_total']}\n"
            f"Awaiting selfie invite    : {counts['selfie_pending']}\n"
            f"Awaiting credential       : {counts['credential_pending']}"
        )
        self.notifier.send_digest(self.history.digest(24), extra=extra)
        self.state.mark_sweep_ran(SWEEP_DIGEST, now.date().isoformat())
        self.state.save()

    def _maybe_prune(self, now: datetime) -> None:
        today = now.date().isoformat()
        if self._last_prune_day == today:
            return
        self._last_prune_day = today
        removed = self.history.prune(int(get_value(self.config, "history.retention_days", 365) or 365))
        if removed:
            logger.info("Pruned %d history row(s) past the retention window.", removed)

    def _sleep(self, seconds: float) -> None:
        """Sleep in small steps so a stop request is honoured promptly."""
        deadline = datetime.now(timezone.utc) + timedelta(seconds=max(0.0, seconds))
        while not self._stop.is_set() and datetime.now(timezone.utc) < deadline:
            self._stop.wait(min(0.5, (deadline - datetime.now(timezone.utc)).total_seconds()))

    # ------------------------------------------------------------------- status
    def next_events(self) -> dict[str, str | None]:
        """When each scheduled thing fires next — the source of the dashboard clocks."""
        now = local_now(self.config)
        today = now.date().isoformat()

        def when(hhmm_key: str, sweep: str) -> str:
            return next_occurrence(
                now,
                get_value(self.config, hhmm_key, "00:00"),
                already_ran_today=(self.state.sweep_last_run(sweep) == today),
            ).isoformat()

        poll_interval = int(get_value(self.config, "vendor_source.poll_interval_seconds", 60) or 60)
        last_poll = self._last_poll_at or datetime.now(timezone.utc)
        events: dict[str, str | None] = {
            "poll_at": (last_poll + timedelta(seconds=poll_interval)).astimezone(tz(self.config)).isoformat(),
            "selfie_at": when("enrollment_timing.selfie_invitation_time", SWEEP_SELFIE),
            "credential_at": when("enrollment_timing.mobile_credential_time", SWEEP_CREDENTIAL),
            "scheduled_at": None,
            "digest_at": None,
        }
        if str(get_value(self.config, "run_mode", "automatic")) == "scheduled":
            events["scheduled_at"] = next_occurrence(
                now, get_value(self.config, "scheduled_time", "02:00"),
                already_ran_today=(self._scheduled_last_run() == today),
            ).isoformat()
        if bool(get_value(self.config, "notifications.send_daily_digest", False)):
            events["digest_at"] = when("notifications.daily_digest_time", SWEEP_DIGEST)
        return events

    def status(self) -> dict[str, Any]:
        """Everything the dashboard, the tray tooltip and the status endpoint show."""
        counts = managed_summary(self.state.data)
        stats = self.state.stats()
        return {
            "state": self._state_name,
            "activity": self._activity,
            "mode": "live" if not self.dry_run else "dry_run",
            "runner": self.runner,
            "version": __version__,
            "customer": get_value(self.config, "customer", ""),
            "timezone": str(get_value(self.config, "timezone", "UTC")),
            "started_at": self._started_at.isoformat() if self._started_at else None,
            "last_poll_at": self._last_poll_at.isoformat() if self._last_poll_at else None,
            "last_cycle": self._last_summary.as_dict() if self._last_summary else None,
            "last_error": self._last_error,
            "consecutive_failures": self._consecutive_failures,
            "config": {
                "path": str(self.config_path),
                "reloads": self._reload_count,
                "last_reload_at": self._last_reload_at.isoformat() if self._last_reload_at else None,
                "last_reload_summary": self._last_reload_summary,
                "watching": True,
            },
            "next": self.next_events(),
            "progress": {
                **self._progress,
                "observed_calls_per_minute": self._rate.calls_per_minute,
                "eta_seconds": estimate_transfer(
                    max(0, int(self._progress.get("total", 0)) - int(self._progress.get("done", 0))),
                    int(get_value(self.config, "alocity_api.max_requests_per_minute", 100) or 100),
                    observed_calls_per_minute=self._rate.calls_per_minute,
                    calls_per_resident=2 if self._progress.get("phase") == "creating" else 1,
                ).seconds_remaining if self._progress.get("total") else 0.0,
            },
            "sweeps_today": {
                "invitations_sent": self._sweeps_today["invitations"],
                "credentials_issued": self._sweeps_today["credentials"],
            },
            "counters": {**counts, **{key: stats.get(key) for key in (
                "cycles_total", "users_created_total", "invitations_sent_total",
                "credentials_issued_total", "users_deleted_total",
            )}},
            "vendor": {
                "mode": get_value(self.config, "vendor_source.mode", "local_folder"),
                "last_file_name": stats.get("last_file_name"),
                "last_file_at": stats.get("last_file_at"),
                "expected_daily_by": get_value(self.config, "vendor_source.expected_daily_by", ""),
                "received_today": self.file_received_on(local_now(self.config).date().isoformat()),
            },
            "api": {
                "authenticated": bool(self.client and self.client.is_authenticated),
                "token_expires_at": (
                    self.client.token_expires_at.isoformat()
                    if self.client and self.client.token_expires_at else None
                ),
                "requests_this_run": self.client.request_count if self.client else 0,
                # Should read 1 for an ordinary run, and 2 for a backfill long enough to
                # outlive one token. A climbing number means something else is
                # authenticating against this account and cutting the run's token away.
                "tokens_this_run": self.client.token_count if self.client else 0,
                "rate_used_last_minute": self.client.limiter.used_in_window if self.client else 0,
                "rate_limit": int(get_value(self.config, "alocity_api.max_requests_per_minute", 100) or 100),
            },
        }

    def _on_progress(self, phase: str, done: int, total: int) -> None:
        """Publish how far through a long run we are, for anything watching."""
        self._progress = {"phase": phase, "done": done, "total": total}
        if self.client is not None:
            self._rate.observe(self.client.request_count)
        self._write_status()

    def _set_state(self, state: str, activity: str) -> None:
        self._state_name = state
        self._activity = activity
        if state == runtime.STATE_IDLE:
            # Nothing is in flight, so nothing should still be showing a progress bar at
            # 100% and an ETA of zero. Idle means idle.
            self._progress = {"phase": "idle", "done": 0, "total": 0}
            self._rate.reset()
        self._write_status()

    def _write_status(self) -> None:
        if not self.publish_status:
            return
        try:
            runtime.write_status(self.status())
        except Exception:  # pragma: no cover - telemetry only
            pass

    def _on_provisioner_event(self, kind: str, message: str, fields: dict[str, Any]) -> None:
        self.bus.publish(kind, message, **fields)
        self.history.record_action(
            kind,
            message,
            email=fields.get("email"),
            user_id=fields.get("user_id"),
            detail=fields.get("detail"),
            mode="dry_run" if self.dry_run else "live",
        )


def next_events_from_config(
    config: dict[str, Any],
    state: dict[str, Any] | None = None,
) -> dict[str, str | None]:
    """The same schedule, computed without a running engine.

    Lets the desktop application show when each thing *would* fire even while nothing is
    running — which is exactly when someone is most likely to be asking.
    """
    from .state_store import read_snapshot

    state = state if state is not None else read_snapshot(get_value(config, "state_file", None))
    sweeps = state.get("sweeps", {}) if isinstance(state, dict) else {}
    now = local_now(config)
    today = now.date().isoformat()

    def when(hhmm_key: str, sweep: str) -> str:
        return next_occurrence(
            now,
            get_value(config, hhmm_key, "00:00"),
            already_ran_today=(sweeps.get(f"{sweep}_last_run_date") == today),
        ).isoformat()

    events: dict[str, str | None] = {
        "poll_at": None,
        "selfie_at": when("enrollment_timing.selfie_invitation_time", SWEEP_SELFIE),
        "credential_at": when("enrollment_timing.mobile_credential_time", SWEEP_CREDENTIAL),
        "scheduled_at": None,
        "digest_at": None,
    }
    if str(get_value(config, "run_mode", "automatic")) == "scheduled":
        events["scheduled_at"] = when("scheduled_time", "scheduled")
    if bool(get_value(config, "notifications.send_daily_digest", False)):
        events["digest_at"] = when("notifications.daily_digest_time", SWEEP_DIGEST)
    return events


def run_once(config: dict[str, Any], *, dry_run: bool | None = None, limit: int = 0) -> CycleSummary | None:
    """A single cycle, start to finish — what ``--once`` runs."""
    engine = Engine(config, dry_run=dry_run, limit=limit)
    with engine:
        summary = engine.run_cycle(trigger="manual")
        if summary is None:
            logger.info("No unprocessed export was waiting; nothing to do.")
        return summary


def run_service_loop(
    config: dict[str, Any],
    *,
    dry_run: bool | None = None,
    limit: int = 0,
    runner: str = "console",
    stop_event: threading.Event | None = None,
) -> None:
    """The persistent loop — what the Windows Service and ``run.py`` without ``--once`` run."""
    engine = Engine(config, dry_run=dry_run, limit=limit, runner=runner)
    with engine:
        engine.run_forever(stop_event)
