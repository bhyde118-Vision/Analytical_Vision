"""What must not happen when a run is cut short.

A service stop, a reboot or a power cut can land in the middle of a cycle or a sweep. The
danger is not the interruption itself — it is recording work as *done* that was not, which
strands whoever was not reached until the next file or the next day.
"""

from __future__ import annotations

import threading
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from alocity_link.provisioning import Provisioner
from alocity_link.schema import set_value
from alocity_link.scheduler import Engine
from alocity_link.state_store import StateStore
from alocity_link.tools import mock_alocity
from tests.test_provisioning import FakeClient, record


@pytest.fixture
def store(home):
    store = StateStore(home / "state/state.json")
    store.load()
    return store


def stop_after(count: int):
    """A should_continue that allows N residents through, then asks to stop."""
    seen = {"n": 0}

    def should_continue() -> bool:
        seen["n"] += 1
        return seen["n"] <= count

    return should_continue


# ----------------------------------------------------------------------- sweeps

def test_an_interrupted_selfie_sweep_reports_that_it_did_not_finish(config, store):
    provisioner = Provisioner(FakeClient(), store, config, dry_run=False)
    for index in range(6):
        store.record_provisioned(f"r{index}@example.com", f"id-{index}")

    result = provisioner.sweep_selfie_invitations(should_continue=stop_after(2))

    assert result.completed is False
    assert result.sent == 2


def test_an_interrupted_credential_sweep_reports_the_same(config, store):
    provisioner = Provisioner(FakeClient(), store, config, dry_run=False)
    for index in range(6):
        store.record_provisioned(f"r{index}@example.com", f"id-{index}")

    result = provisioner.sweep_mobile_credentials(should_continue=stop_after(3))

    assert result.completed is False
    assert result.sent == 3


def test_a_completed_sweep_says_so(config, store):
    provisioner = Provisioner(FakeClient(), store, config, dry_run=False)
    store.record_provisioned("jane@example.com", "id-1")

    assert provisioner.sweep_selfie_invitations().completed is True


def test_an_empty_sweep_counts_as_completed(config, store):
    provisioner = Provisioner(FakeClient(), store, config, dry_run=False)
    result = provisioner.sweep_selfie_invitations()

    assert result.completed is True and result.sent == 0


# ------------------------------------------------------------------ provisioning

def test_an_interrupted_provisioning_run_is_flagged(config, store):
    provisioner = Provisioner(FakeClient(), store, config, dry_run=False)
    records = [record(f"r{index}@example.com") for index in range(10)]

    provisioner.provision_new_users(records, should_continue=stop_after(3))
    assert provisioner.last_run_completed is False


def test_the_flag_resets_on_the_next_run(config, store):
    provisioner = Provisioner(FakeClient(), store, config, dry_run=False)
    provisioner.provision_new_users(
        [record(f"r{index}@example.com") for index in range(10)], should_continue=stop_after(2)
    )
    assert provisioner.last_run_completed is False

    provisioner.provision_new_users([record("later@example.com")])
    assert provisioner.last_run_completed is True


def test_an_empty_run_does_not_leave_a_stale_flag(config, store):
    """Otherwise the next cycle's file would be treated as half-processed for no reason."""
    provisioner = Provisioner(FakeClient(), store, config, dry_run=False)
    provisioner.provision_new_users(
        [record(f"r{index}@example.com") for index in range(5)], should_continue=stop_after(1)
    )
    assert provisioner.last_run_completed is False

    provisioner.provision_new_users([])
    assert provisioner.last_run_completed is True


# ------------------------------------------------------------- through the engine

@pytest.fixture
def wired(config, export_file):
    server = mock_alocity.serve(0, seed=2)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    set_value(config, "alocity_api.base_url", f"http://127.0.0.1:{port}/v1/integration-management")
    yield config, server
    server.shutdown()
    server.server_close()


def test_an_interrupted_cycle_leaves_the_export_unprocessed(wired):
    """Half a file is not a processed file."""
    config, _server = wired
    engine = Engine(config, dry_run=False, runner="test", publish_status=False)
    with engine:
        engine._stop.set()                      # as a service stop would
        summary = engine.run_cycle(trigger="test")

        assert summary is not None
        assert engine.state.is_file_processed(summary.filename) is False
        assert engine.find_next_file() is not None


def test_the_remaining_residents_are_created_on_the_next_cycle(wired):
    config, server = wired
    engine = Engine(config, dry_run=False, runner="test", publish_status=False)
    with engine:
        engine._stop.set()
        engine.run_cycle(trigger="test")
        created_first = len(server.mock_state.users)

        engine._stop.clear()
        second = engine.run_cycle(trigger="test")

        assert second is not None
        assert len(server.mock_state.users) > created_first
        assert engine.state.is_file_processed(second.filename) is True


def test_an_interrupted_sweep_is_not_recorded_as_having_run_today(wired):
    """Otherwise everyone it did not reach waits until tomorrow for an overdue invitation."""
    config, _server = wired
    engine = Engine(config, dry_run=False, runner="test", publish_status=False)
    with engine:
        engine.run_cycle(trigger="test")
        engine._stop.set()
        engine.run_selfie_sweep()

        assert engine.state.sweep_last_run("selfie") is None


def test_a_completed_sweep_is_recorded_as_having_run_today(wired):
    config, _server = wired
    engine = Engine(config, dry_run=False, runner="test", publish_status=False)
    with engine:
        engine.run_cycle(trigger="test")
        engine.run_selfie_sweep()

        today = datetime.now(ZoneInfo(str(config["timezone"]))).date().isoformat()
        assert engine.state.sweep_last_run("selfie") == today


# ------------------------------------------------------------------- sweep totals

def test_todays_sweep_totals_are_reported_and_roll_over(wired):
    config, _server = wired
    engine = Engine(config, dry_run=False, runner="test", publish_status=False)
    with engine:
        engine.run_cycle(trigger="test")
        engine.run_selfie_sweep()

        assert engine.status()["sweeps_today"]["invitations_sent"] == 3

        # A service left running past midnight must not keep yesterday's count.
        engine._roll_sweep_day(datetime.now(timezone.utc).replace(year=2027))
        assert engine.status()["sweeps_today"]["invitations_sent"] == 0


def test_a_cycle_summary_is_not_rewritten_after_it_was_recorded(wired):
    """History rows are a record of what happened, not a live object."""
    config, _server = wired
    engine = Engine(config, dry_run=False, runner="test", publish_status=False)
    with engine:
        summary = engine.run_cycle(trigger="test")
        recorded = engine.history.recent_cycles(1)[0]

        engine.run_selfie_sweep()

        assert summary.invitations_sent == recorded["invitations_sent"]
