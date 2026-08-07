"""The token rules: one per run, reused until it expires, never stolen from a running engine.

Alocity keeps exactly one token valid per account — issuing a new one invalidates the
previous holder's. That single fact drives everything here:

* A run takes one token and reuses it for every call it can cover.
* A replacement is taken only when the held one is genuinely close to expiring.
* Nothing in the desktop application authenticates while an engine holds the token.

The failure this guards against is quiet and expensive: a backfill that dies half way
through because somebody opened a screen that "just tested the connection".
"""

from __future__ import annotations

import base64
import json
from datetime import datetime, timedelta, timezone

import pytest

from alocity_link import connectivity
from alocity_link.alocity_client import (
    TOKEN_REFRESH_MARGIN_SECONDS,
    reset_shared_client,
    shared_client,
)
from alocity_link.errors import TokenHeldElsewhere

from conftest import FakeResponse, envelope, make_client


def token_expiring_in(seconds: float) -> str:
    """A JWT whose ``exp`` is ``seconds`` from now — the only claim the client reads."""
    exp = int((datetime.now(timezone.utc) + timedelta(seconds=seconds)).timestamp())
    claims = base64.urlsafe_b64encode(json.dumps({"exp": exp}).encode()).decode().rstrip("=")
    return f"header.{claims}.signature"


LONG_LIVED = token_expiring_in(3600)


@pytest.fixture(autouse=True)
def _no_shared_client_leaks():
    """The shared client is process-wide, so it must not leak between tests."""
    reset_shared_client()
    yield
    reset_shared_client()


# ------------------------------------------------------------------ reuse until expiry

def test_one_token_covers_many_calls():
    """The headline rule: a backfill's worth of calls on a single token."""
    client, session = make_client([
        FakeResponse(200, envelope(LONG_LIVED)),
        *[FakeResponse(200, envelope([])) for _ in range(20)],
    ])

    for _ in range(20):
        client.raw_request("GET", "/user/page")

    token_calls = [call for call in session.calls if call["url"].endswith("/accesstoken")]
    assert len(token_calls) == 1
    assert client.token_count == 1


def test_a_healthy_token_is_not_replaced():
    client, _ = make_client([FakeResponse(200, envelope(LONG_LIVED))])
    client.ensure_authenticated()
    assert client.token_count == 1

    client.ensure_authenticated()
    client.ensure_authenticated()
    assert client.token_count == 1, "a valid token was thrown away"


def test_a_token_inside_the_margin_is_replaced_before_it_is_used():
    """The point of the margin: refresh between calls, not as a 401 mid-resident."""
    nearly_done = token_expiring_in(TOKEN_REFRESH_MARGIN_SECONDS - 10)
    client, session = make_client([
        FakeResponse(200, envelope(nearly_done)),
        FakeResponse(200, envelope(LONG_LIVED)),
        FakeResponse(200, envelope([])),
    ])

    client.ensure_authenticated()
    assert client.token_count == 1
    assert not client.token_is_usable, "a token this close to expiry should not be trusted"

    client.raw_request("GET", "/user/page")
    assert client.token_count == 2

    token_calls = [call for call in session.calls if call["url"].endswith("/accesstoken")]
    assert len(token_calls) == 2


def test_a_token_just_outside_the_margin_is_kept():
    """The boundary in the other direction — no needless refresh."""
    client, _ = make_client([
        FakeResponse(200, envelope(token_expiring_in(TOKEN_REFRESH_MARGIN_SECONDS + 60))),
        FakeResponse(200, envelope([])),
    ])
    client.ensure_authenticated()
    assert client.token_is_usable

    client.raw_request("GET", "/user/page")
    assert client.token_count == 1


def test_an_expired_token_is_replaced():
    client, _ = make_client([
        FakeResponse(200, envelope(token_expiring_in(-60))),
        FakeResponse(200, envelope(LONG_LIVED)),
        FakeResponse(200, envelope([])),
    ])
    client.ensure_authenticated()
    assert not client.token_is_usable

    client.raw_request("GET", "/user/page")
    assert client.token_count == 2


def test_an_opaque_token_gets_an_assumed_lifetime():
    """A token with no readable ``exp`` still has to be schedulable."""
    client, _ = make_client([FakeResponse(200, envelope("not-a-jwt"))])
    client.authenticate()

    assert client.token_expires_at is not None
    assert client.token_is_usable
    remaining = client.token_seconds_remaining
    assert remaining is not None and remaining > TOKEN_REFRESH_MARGIN_SECONDS


def test_no_token_reports_no_time_remaining():
    client, _ = make_client([])
    assert client.token_seconds_remaining is None
    assert not client.token_is_usable


# --------------------------------------------------------------------- the 401 fallback

def test_a_token_invalidated_early_is_still_recovered():
    """Belt and braces: the margin is not proof against somebody else taking a token."""
    client, session = make_client([
        FakeResponse(200, envelope(LONG_LIVED)),      # a token with an hour on it
        FakeResponse(401, None, text="Unauthorized"),  # ...which is dead anyway
        FakeResponse(200, envelope(LONG_LIVED)),      # so take another
        FakeResponse(200, envelope([])),              # and the retry succeeds
    ])

    client.raw_request("GET", "/user/page")

    assert client.token_count == 2
    assert len([c for c in session.calls if c["url"].endswith("/accesstoken")]) == 2


# ---------------------------------------------------------------- one token per process

def test_the_shared_client_is_shared(config):
    assert shared_client(config) is shared_client(config)


def test_the_shared_client_survives_a_throttle_change(config):
    """Changing how fast we call must not cost a token."""
    first = shared_client(config)
    config["alocity_api"]["max_requests_per_minute"] = 250

    second = shared_client(config)
    assert second is first, "a throttle change threw a valid token away"
    assert second.limiter.max_per_minute == 250


def test_the_shared_client_survives_a_timeout_change(config):
    first = shared_client(config)
    config["alocity_api"]["timeout_seconds"] = 90

    second = shared_client(config)
    assert second is first
    assert second.timeout == 90


def test_a_new_access_key_gets_a_new_client(config):
    """At that point it is genuinely a different connection."""
    first = shared_client(config)
    config["alocity_api"]["access_key"] = "a-completely-different-key"
    assert shared_client(config) is not first


def test_a_new_base_url_gets_a_new_client(config):
    first = shared_client(config)
    config["alocity_api"]["base_url"] = "https://elsewhere.example.test/v1"
    assert shared_client(config) is not first


def test_resetting_drops_the_shared_client(config):
    first = shared_client(config)
    reset_shared_client()
    assert shared_client(config) is not first


# ------------------------------------------------------- never while an engine is running

def _running_status() -> dict:
    return {"state": "running", "runner": "service", "stale": False}


def test_the_application_will_not_authenticate_while_the_service_runs(config):
    """The rule this whole module exists for."""
    with pytest.raises(TokenHeldElsewhere) as caught:
        connectivity.interactive_client(config, status=_running_status())

    message = str(caught.value)
    assert "service" in message
    assert "one token valid per account" in message


def test_the_message_says_what_to_do_instead(config):
    with pytest.raises(TokenHeldElsewhere) as caught:
        connectivity.interactive_client(config, status=_running_status())

    message = str(caught.value)
    assert "Stop the service" in message
    assert "connection light" in message, "should point at the way to see status for free"


def test_a_stopped_engine_leaves_the_token_free(config):
    stopped = {"state": "stopped", "runner": "service", "stale": False}
    assert connectivity.interactive_client(config, status=stopped) is shared_client(config)


def test_a_stale_heartbeat_leaves_the_token_free(config):
    """A heartbeat nobody has written for minutes is not a running engine."""
    stale = {"state": "running", "runner": "service", "stale": True}
    assert connectivity.interactive_client(config, status=stale) is shared_client(config)


def test_no_heartbeat_at_all_leaves_the_token_free(config):
    assert connectivity.interactive_client(config, status={}) is shared_client(config)


def test_starting_the_engine_releases_the_applications_token(config, monkeypatch):
    """The engine takes its own token, so whatever the window held is already dead."""
    held = shared_client(config)
    assert shared_client(config) is held

    pytest.importorskip("PySide6")
    from alocity_link.gui import engine_bridge

    monkeypatch.setattr(engine_bridge, "_EngineThread", _NeverStarts)
    engine_bridge.EngineController(config).start()

    assert shared_client(config) is not held, "the window kept a token the engine invalidated"


class _NeverStarts:
    """Stands in for the engine thread: connectable signals, and it never runs."""

    def __init__(self, *args, **kwargs) -> None:
        self.started_ok = self.failed = self.stopped = _Signal()

    def start(self) -> None:
        pass


class _Signal:
    def connect(self, *_args, **_kwargs) -> None:
        pass


# ---------------------------------------------------------------- reporting it honestly

def test_the_light_reports_a_contested_token():
    """More tokens than a long run needs means something else keeps taking them."""
    probe = connectivity.alocity_from_status({
        "state": "running", "runner": "service", "stale": False,
        "api": {"authenticated": True, "tokens_this_run": 9, "requests_this_run": 400},
    })

    assert probe is not None
    assert probe.state == connectivity.DEGRADED
    assert "contested" in probe.summary
    assert "another integration" in probe.detail


def test_a_normal_run_is_not_reported_as_contested():
    for tokens in (1, 2):
        probe = connectivity.alocity_from_status({
            "state": "running", "runner": "service", "stale": False,
            "api": {"authenticated": True, "tokens_this_run": tokens},
        })
        assert probe is not None
        assert probe.state == connectivity.OK, f"{tokens} token(s) is normal"
        assert "contested" not in probe.summary
