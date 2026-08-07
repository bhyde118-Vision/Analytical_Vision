"""Are the three things this integration depends on actually up?

The vendor's server, the Alocity API, and the Windows Service. Each answer is a
:class:`Probe` — a colour, one line, and the detail behind it — and each is produced the
cheapest way that is honest:

* **Free, from the heartbeat.** A running engine already publishes whether it is
  authenticated and when it last read an export. When the heartbeat is fresh, that is
  better evidence than any test this process could run, and it costs nothing.
* **Probed, when nothing is running.** With no heartbeat there is nothing to read, so the
  vendor source is listed and Alocity is authenticated directly.

The distinction is not an optimisation. **Alocity invalidates the previous token every time
a new one is issued**, so an application that authenticated on a timer would silently break
the running service part-way through a backfill. :func:`may_authenticate` is the guard, and
nothing in this module calls Alocity without asking it first.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from . import runtime
from .schema import get_value

#: Probe states, in order of how much they should worry someone.
OK = "ok"
DEGRADED = "degraded"
DOWN = "down"
UNKNOWN = "unknown"
OFF = "off"

VENDOR = "vendor"
ALOCITY = "alocity"
SERVICE = "service"


@dataclass(frozen=True)
class Probe:
    """One dependency, as of one moment."""

    name: str
    state: str
    summary: str
    detail: str = ""
    source: str = ""
    checked_at: str | None = None

    @property
    def healthy(self) -> bool:
        return self.state == OK


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# --------------------------------------------------------------------------------------
# Free: what a running engine already tells us
# --------------------------------------------------------------------------------------

def heartbeat_is_live(status: dict[str, Any] | None) -> bool:
    """True when an engine — here or in the service — is currently publishing."""
    if not status:
        return False
    if status.get("stale"):
        return False
    return str(status.get("state", runtime.STATE_STOPPED)) != runtime.STATE_STOPPED


def may_authenticate(status: dict[str, Any] | None) -> bool:
    """Whether this process may safely ask Alocity for an access token.

    It may not while anything else is running, because a new token invalidates the one that
    engine is using. This is the single rule that keeps a status light from breaking a
    backfill it was only supposed to report on.
    """
    return not heartbeat_is_live(status)


def interactive_client(
    config: dict[str, Any],
    *,
    observer: Any = None,
    status: dict[str, Any] | None = None,
):
    """The Alocity client for anything the operator triggered from a screen.

    Two rules in one call, so that no screen has to remember either:

    * **One token per process.** Every screen shares a single client, so a token taken by
      the Settings test button is the token the API console uses afterwards. Nothing in the
      application authenticates per button press.
    * **Never while an engine is running.** If the service — or an engine started from this
      window — holds the token, taking another would invalidate it mid-cycle. That raises
      :class:`TokenHeldElsewhere` rather than silently breaking the run.

    :raises TokenHeldElsewhere: when something else is running and holds the token.
    """
    from .alocity_client import shared_client
    from .errors import TokenHeldElsewhere

    status = runtime.read_status() if status is None else status
    if not may_authenticate(status):
        runner = str((status or {}).get("runner") or "engine")
        raise TokenHeldElsewhere(
            f"The {runner} is running and holds the Alocity access token. Alocity only "
            f"keeps one token valid per account, so asking for another here would break "
            f"the cycle that is using it.\n\n"
            f"Stop the service (or the run in this window) and try again — or read the "
            f"Alocity connection light, which reports what the {runner} is seeing without "
            f"taking a token at all."
        )
    return shared_client(config, observer=observer)


def alocity_from_status(status: dict[str, Any] | None) -> Probe | None:
    """The Alocity light, taken from the heartbeat. ``None`` when there is no heartbeat."""
    if not heartbeat_is_live(status):
        return None

    api = (status or {}).get("api") or {}
    runner = str((status or {}).get("runner") or "engine")
    error = str((status or {}).get("last_error") or "")

    if api.get("authenticated"):
        expires = api.get("token_expires_at")
        detail = f"Token held by the {runner}."
        if expires:
            detail += f" Expires {_clock(expires)}."
        detail += (
            f" {api.get('requests_this_run', 0)} request(s) this run, "
            f"{api.get('rate_used_last_minute', 0)} of "
            f"{api.get('rate_limit', 100)} in the last minute."
        )

        # One token per run is the expected shape; a second is normal on a backfill that
        # outlives one. Beyond that, something else on this account keeps authenticating
        # and knocking this run's token out — worth saying plainly, because the symptom
        # otherwise looks like random 401s.
        tokens = int(api.get("tokens_this_run") or 0)
        contested = tokens > 2
        if tokens:
            detail += f" {tokens} token(s) taken this run."
        if contested:
            detail += (
                "\n\nThat is more than a long run needs. Alocity keeps one token valid per "
                "account, so something else — another copy of this application, or another "
                "integration — is authenticating and invalidating this one."
            )

        state = DEGRADED if (error or contested) else OK
        summary = "Authenticated"
        if error:
            summary = "Authenticated, with errors"
        elif contested:
            summary = "Authenticated, token contested"
        return Probe(ALOCITY, state, summary,
                     detail if not error else f"{detail}\n\nLast error: {error}",
                     source="heartbeat", checked_at=status.get("written_at"))

    return Probe(ALOCITY, DOWN, "Not authenticated",
                 error or f"The {runner} is running but holds no Alocity token.",
                 source="heartbeat", checked_at=status.get("written_at"))


def vendor_from_status(status: dict[str, Any] | None) -> Probe | None:
    """The vendor light from the heartbeat — but only when it has something to say.

    A running engine that has never read a file proves nothing about the feed, so that case
    returns ``None`` and lets the real probe answer.
    """
    if not heartbeat_is_live(status):
        return None

    vendor = (status or {}).get("vendor") or {}
    last_at = vendor.get("last_file_at")
    if not last_at:
        return None

    mode = str(vendor.get("mode", "local_folder"))
    name = vendor.get("last_file_name") or "an export"
    if vendor.get("received_today"):
        return Probe(VENDOR, OK, "Today's file received",
                     f"{name} at {_clock(last_at)}, over {mode}.",
                     source="heartbeat", checked_at=status.get("written_at"))

    expected = vendor.get("expected_daily_by")
    return Probe(
        VENDOR, DEGRADED, "No file yet today",
        f"Last was {name} at {_clock(last_at)}, over {mode}."
        + (f" Today's was expected by {expected}." if expected else ""),
        source="heartbeat", checked_at=status.get("written_at"),
    )


# --------------------------------------------------------------------------------------
# Probed: when nothing is running
# --------------------------------------------------------------------------------------

def probe_vendor(config: dict[str, Any]) -> Probe:
    """List the vendor source. Read-only, and safe to repeat."""
    from .errors import AlocityLinkError
    from .vendor_source import source_from_config

    pattern = str(get_value(config, "vendor_source.file_pattern", "*.csv"))
    try:
        source = source_from_config(config)
        files = source.list_files(pattern)
    except AlocityLinkError as exc:
        return Probe(VENDOR, DOWN, "Unreachable", str(exc), source="probe", checked_at=_now())
    except Exception as exc:  # pragma: no cover - transport-specific failures
        return Probe(VENDOR, DOWN, "Unreachable", f"{type(exc).__name__}: {exc}",
                     source="probe", checked_at=_now())

    if not files:
        return Probe(
            VENDOR, DEGRADED, "Connected, nothing waiting",
            f"Reached {source.description}, but nothing there matches {pattern}. Either the "
            f"vendor has not delivered yet, or the pattern is wrong.",
            source="probe", checked_at=_now(),
        )

    newest = files[0]
    return Probe(
        VENDOR, OK, "Connected",
        f"{source.description} — {len(files)} matching file(s). Newest is {newest.name}, "
        f"{newest.size:,} bytes, modified {newest.modified_display}.",
        source="probe", checked_at=_now(),
    )


def probe_alocity(config: dict[str, Any]) -> Probe:
    """Authenticate against Alocity and read one page of users.

    Only ever called when :func:`may_authenticate` has said so — this takes a token, and
    taking one invalidates whatever token an engine already holds.
    """
    from .alocity_client import shared_client
    from .errors import AlocityLinkError

    if not str(get_value(config, "alocity_api.access_key", "") or "").strip():
        return Probe(ALOCITY, OFF, "No access key",
                     "Set the Alocity access key in Settings, or run the setup wizard.",
                     source="probe", checked_at=_now())

    try:
        # The shared client, so the light refreshing on its timer costs one token an hour
        # rather than one token per refresh. Most checks spend no token at all: they reuse
        # the one already held and simply confirm it still works.
        client = shared_client(config)
        # A status light answers now or not at all. The engine's retry ladder is right for
        # a cycle that must not fail over one blip, and wrong here: a mistyped base URL
        # would leave the light spinning through 2s, 4s and 8s of back-off.
        client.max_retries = 1
        client.timeout = min(client.timeout, 10)
        fresh = not client.token_is_usable
        client.ensure_authenticated()
        # One row, not the whole directory. This runs on a timer; reading 4,500 users to
        # light a lamp green would cost more than the thing it is reporting on.
        client.raw_request("GET", "/user/page", params={"pageNumber": 1, "pageSize": 1})
    except AlocityLinkError as exc:
        return Probe(ALOCITY, DOWN, "Failed", str(exc), source="probe", checked_at=_now())
    except Exception as exc:  # pragma: no cover - network-specific failures
        return Probe(ALOCITY, DOWN, "Failed", f"{type(exc).__name__}: {exc}",
                     source="probe", checked_at=_now())

    expires = client.token_expires_at
    return Probe(
        ALOCITY, OK, "Authenticated",
        ("Took a new token. " if fresh else "Reused the token already held. ")
        + "The API answered."
        + (f" Token expires {expires.astimezone():%H:%M}." if expires else ""),
        source="probe", checked_at=_now(),
    )


def probe_service() -> Probe:
    """Ask Windows about the service. Cheap, and safe at any time."""
    from .service import service_control

    if not service_control.IS_WINDOWS:
        return Probe(SERVICE, OFF, "Not on Windows",
                     "Windows Services exist only on Windows. Everything else in this "
                     "application works here.",
                     source="sc", checked_at=_now())

    status = service_control.query()
    detail = f"{service_control.SERVICE_NAME} — {status.state.title()}."
    if status.pid:
        detail += f" Process {status.pid}."
    if status.start_type:
        detail += f" Start type {status.start_type}."

    if status.running:
        return Probe(SERVICE, OK, "Running",
                     detail + "\n\nIt keeps running when this window is closed.",
                     source="sc", checked_at=_now())
    if status.installed:
        return Probe(SERVICE, DOWN, status.state.title(),
                     detail + "\n\nStart it from the Service screen.",
                     source="sc", checked_at=_now())
    return Probe(SERVICE, OFF, "Not installed",
                 "Nothing will run once this window is closed. Install the service from the "
                 "Service screen so syncing survives a logout or a reboot.",
                 source="sc", checked_at=_now())


# --------------------------------------------------------------------------------------
# Placeholders and helpers
# --------------------------------------------------------------------------------------

def unknown(name: str, reason: str = "Not checked yet.") -> Probe:
    return Probe(name, UNKNOWN, "Not checked", reason)


def alocity_idle_placeholder() -> Probe:
    """What the Alocity light says before its first probe, with nothing running."""
    return Probe(ALOCITY, UNKNOWN, "Not checked",
                 "Nothing is running, so there is no token to report on. The next check "
                 "will authenticate directly.")


def worst(probes: list[Probe]) -> str:
    """The state a single summary should show for a set of probes."""
    for state in (DOWN, DEGRADED, UNKNOWN, OFF):
        if any(probe.state == state for probe in probes):
            return state
    return OK if probes else UNKNOWN


def _clock(iso_timestamp: Any) -> str:
    try:
        return datetime.fromisoformat(str(iso_timestamp)).astimezone().strftime("%H:%M")
    except (TypeError, ValueError):
        return str(iso_timestamp)
