"""The live end-to-end check, driven against the in-process mock.

The command exists to be pointed at a real Alocity account, which no test can do. What is
testable — and what matters most — is that it behaves itself: that it cleans up after
itself even when something fails, that read-only really writes nothing, and that a failure
part-way through is reported rather than swallowed.

The cleanup guarantee is the one worth being strict about. A check that leaves a stray
resident on a customer's live account every time it fails is worse than no check.
"""

from __future__ import annotations

import threading

import pytest

from alocity_link import livecheck
from alocity_link.schema import default_config, set_value
from alocity_link.tools import mock_alocity


@pytest.fixture
def live(home):
    """A mock Alocity on a real socket, and a configuration pointed at it."""
    server = mock_alocity.serve(0, seed=4)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    config = default_config()
    set_value(config, "alocity_api.base_url",
              f"http://127.0.0.1:{port}/v1/integration-management")
    set_value(config, "alocity_api.access_key", "test-key")
    set_value(config, "group_assignment.default_group_name", "WI MEMBERS")

    yield config, server

    server.shutdown()
    server.server_close()


def run(config, **kwargs):
    return livecheck.run(config, email="tester@example.com", phone="+19545550100", **kwargs)


# ------------------------------------------------------------------------ the happy path

def test_every_endpoint_the_product_uses_is_exercised(live):
    config, _server = live
    result = run(config)

    names = [step.name for step in result.steps]
    assert "Authenticate" in names
    assert "Read the user directory" in names
    assert "Read the access groups" in names
    assert "Create a user" in names
    assert "Associate the user with the access group" in names
    assert "Create a selfie invitation (face enrollment)" in names
    assert "Create a mobile credential" in names
    assert "Delete the test user" in names
    assert result.ok, [step.detail for step in result.failures]


def test_one_token_covers_the_whole_check(live):
    config, _server = live
    result = run(config)
    assert result.tokens_used == 1
    assert result.requests_used > 5


def test_it_deletes_the_user_it_created(live):
    """The account must be left exactly as it was found."""
    config, server = live
    before = set(server.mock_state.users)

    result = run(config)

    assert result.created_user_id
    assert result.cleaned_up
    assert set(server.mock_state.users) == before, "a test resident was left behind"


def test_the_test_user_is_unmistakeable():
    """Nobody should have to wonder whether this is a real resident."""
    identity = livecheck.test_identity("tester@example.com", "+1")

    assert livecheck.MARKER in identity["email"]
    assert identity["email"].startswith("tester+")
    assert identity["email"].endswith("@example.com")
    assert "Live Check" in identity["lastName"]


def test_repeated_runs_do_not_collide(live):
    """Alocity enforces unique addresses, so a second run must not reuse the first's."""
    first = livecheck.test_identity("tester@example.com", "+1")["email"]
    import time

    time.sleep(1.1)
    second = livecheck.test_identity("tester@example.com", "+1")["email"]
    assert first != second


# --------------------------------------------------------------------------- read-only

def test_read_only_writes_nothing(live):
    config, server = live
    before = dict(server.mock_state.users)

    result = run(config, skip_writes=True)

    assert result.created_user_id is None
    assert server.mock_state.users == before
    assert [step.name for step in result.steps] == [
        "Authenticate", "Read the user directory", "Read the access groups",
    ]


# ---------------------------------------------------------------------------- failures

def test_an_unconfigured_group_is_not_reported_as_a_broken_api(live):
    """No group set yet is a setup gap, not an endpoint failure."""
    config, _server = live
    set_value(config, "group_assignment.default_group_name", "")
    set_value(config, "group_assignment.default_group_id", "")

    result = run(config, skip_writes=True)

    groups = next(step for step in result.steps if step.name == "Read the access groups")
    assert groups.ok, "reading the groups worked; only resolving one was not asked for"
    assert "No access group is configured" in groups.detail


def test_the_configured_group_is_used_when_no_override_is_given(live):
    """The normal case: check the account the way this installation is actually set up."""
    config, _server = live
    result = run(config, skip_writes=True)

    groups = next(step for step in result.steps if step.name == "Read the access groups")
    assert groups.ok
    assert "resolves to 765" in groups.detail


def test_a_bad_key_fails_at_the_first_step_and_stops(live):
    """One wrong credential should not read as nine separate failures."""
    config, _server = live
    set_value(config, "alocity_api.base_url", "http://127.0.0.1:1/v1/integration-management")

    result = run(config)

    assert not result.ok
    assert len(result.steps) == 1
    assert result.steps[0].name == "Authenticate"
    assert result.created_user_id is None


def test_a_failure_after_creation_still_deletes_the_user(live, monkeypatch):
    """The guarantee that matters: a broken run must not litter a live account."""
    config, server = live

    from alocity_link.alocity_client import AlocityClient

    def explode(self, user_id):
        raise RuntimeError("Alocity said no")

    monkeypatch.setattr(AlocityClient, "create_mobile_credential", explode)

    before = set(server.mock_state.users)
    result = run(config)

    assert not result.ok
    assert result.created_user_id, "the user was created"
    assert result.cleaned_up, "…and must still have been deleted"
    assert set(server.mock_state.users) == before


def test_a_failing_step_records_why(live, monkeypatch):
    config, _server = live

    from alocity_link.alocity_client import AlocityClient

    monkeypatch.setattr(
        AlocityClient, "create_selfie_invitation",
        lambda self, *a, **k: (_ for _ in ()).throw(RuntimeError("mail server refused")),
    )

    result = run(config)
    failed = [step for step in result.steps if not step.ok]
    assert failed
    assert "mail server refused" in failed[0].detail
    assert "RuntimeError" in failed[0].detail


def test_steps_are_reported_as_they_happen(live):
    """The command prints each line as it goes, rather than after a long silence."""
    config, _server = live
    seen: list[str] = []

    run(config, emit=lambda step: seen.append(step.name))

    assert seen == [step.name for step in run(config).steps]
