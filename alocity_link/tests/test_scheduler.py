"""The schedule, and one full cycle end to end against the mock Alocity API."""

from __future__ import annotations

import threading
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from alocity_link import runtime
from alocity_link.schema import set_value
from alocity_link.scheduler import (
    Engine,
    is_due,
    next_events_from_config,
    next_occurrence,
    parse_hhmm,
    within_quiet_hours,
)
from alocity_link.tools import mock_alocity

EASTERN = ZoneInfo("America/New_York")


def at(hour: int, minute: int = 0, day: int = 6) -> datetime:
    return datetime(2026, 8, day, hour, minute, tzinfo=EASTERN)


# ------------------------------------------------------------------- time rules

def test_parse_hhmm():
    assert parse_hhmm("08:10").hour == 8
    assert parse_hhmm("08:10").minute == 10
    assert parse_hhmm("nonsense") == parse_hhmm("00:00")


def test_next_occurrence_is_today_when_the_time_has_not_passed():
    assert next_occurrence(at(6, 0), "08:10") == at(8, 10)


def test_next_occurrence_rolls_to_tomorrow_once_the_time_has_passed():
    assert next_occurrence(at(9, 0), "08:10") == at(8, 10, day=7)


def test_next_occurrence_rolls_over_when_today_already_ran():
    assert next_occurrence(at(6, 0), "08:10", already_ran_today=True) == at(8, 10, day=7)


def test_a_sweep_is_due_once_its_time_has_passed():
    assert is_due(at(8, 11), "08:10", None) is True
    assert is_due(at(8, 9), "08:10", None) is False


def test_a_sweep_that_already_ran_today_is_not_due_again():
    """No resident ever receives a duplicate invitation, however often the service restarts."""
    assert is_due(at(9, 0), "08:10", "2026-08-06") is False
    assert is_due(at(9, 0), "08:10", "2026-08-05") is True


def test_a_late_start_still_catches_up_once():
    """A service started at 14:00 still runs the 08:10 sweep that day — exactly once."""
    assert is_due(at(14, 0), "08:10", None) is True


def test_quiet_hours_only_apply_with_immediate_enrollment(config):
    assert within_quiet_hours(config) is False


def test_quiet_hours_window_crossing_midnight(config, monkeypatch):
    set_value(config, "enrollment_timing.enroll_immediately", True)
    set_value(config, "enrollment_timing.quiet_hours_start", "21:00")
    set_value(config, "enrollment_timing.quiet_hours_end", "07:30")

    monkeypatch.setattr("alocity_link.scheduler.local_now", lambda _config: at(23, 35))
    assert within_quiet_hours(config) is True

    monkeypatch.setattr("alocity_link.scheduler.local_now", lambda _config: at(9, 0))
    assert within_quiet_hours(config) is False


def test_next_events_are_computable_without_a_running_engine(config):
    events = next_events_from_config(config)
    assert events["selfie_at"] and events["credential_at"]
    assert runtime.seconds_until(events["selfie_at"]) > 0


def test_scheduled_mode_exposes_its_own_clock(config):
    set_value(config, "run_mode", "scheduled")
    assert next_events_from_config(config)["scheduled_at"] is not None


# --------------------------------------------------------- end to end, mocked API

@pytest.fixture
def mock_api():
    server = mock_alocity.serve(0, seed=2)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server, port
    server.shutdown()
    server.server_close()


@pytest.fixture
def wired(config, export_file, mock_api):
    _server, port = mock_api
    set_value(config, "alocity_api.base_url", f"http://127.0.0.1:{port}/v1/integration-management")
    set_value(config, "group_assignment.default_group_id", "")
    set_value(config, "group_assignment.default_group_name", "WI MEMBERS")
    return config


def test_a_dry_run_cycle_writes_nothing(wired, mock_api):
    server, _port = mock_api
    engine = Engine(wired, dry_run=True, runner="test", publish_status=False)
    with engine:
        summary = engine.run_cycle(trigger="test")

    assert summary is not None
    assert summary.new_users_created == 3
    assert summary.skipped_rows == 3
    assert len(server.mock_state.users) == 2      # only the seeded users exist
    assert server.mock_state.invitations == []


def test_a_dry_run_leaves_the_export_for_the_live_run(wired):
    """Switching to live must pick the same file up, not skip it as already seen."""
    engine = Engine(wired, dry_run=True, runner="test", publish_status=False)
    with engine:
        engine.run_cycle(trigger="test")
        assert engine.find_next_file() is not None


def test_a_live_cycle_creates_groups_and_enrols(wired, mock_api):
    server, _port = mock_api
    engine = Engine(wired, dry_run=False, runner="test", publish_status=False)
    with engine:
        summary = engine.run_cycle(trigger="test")
        invited = engine.run_selfie_sweep()
        issued = engine.run_credential_sweep()

    assert summary.new_users_created == 3
    assert invited == 3 and issued == 3
    assert len(server.mock_state.users) == 5
    assert len(server.mock_state.group_members["765"]) == 3
    assert len(server.mock_state.invitations) == 3
    assert len(server.mock_state.credentials) == 3


def test_rerunning_the_same_export_creates_nobody(wired, mock_api):
    server, _port = mock_api
    engine = Engine(wired, dry_run=False, runner="test", publish_status=False)
    with engine:
        engine.run_cycle(trigger="test")
        second = engine.run_cycle(trigger="test", force=True)

    assert second.new_users_created == 0
    assert second.already_provisioned == 3
    assert len(server.mock_state.users) == 5


def test_a_processed_export_is_not_picked_up_again(wired):
    engine = Engine(wired, dry_run=False, runner="test", publish_status=False)
    with engine:
        engine.run_cycle(trigger="test")
        assert engine.run_cycle(trigger="test") is None


def test_a_sweep_runs_at_most_once_per_day(wired):
    engine = Engine(wired, dry_run=False, runner="test", publish_status=False)
    with engine:
        engine.run_cycle(trigger="test")
        assert engine.run_selfie_sweep() == 3
        assert engine.run_selfie_sweep() == 0


def test_deletion_is_off_by_default(wired, mock_api, export_file):
    server, _port = mock_api
    engine = Engine(wired, dry_run=False, runner="test", publish_status=False)
    with engine:
        engine.run_cycle(trigger="test")
        # An export that has lost everybody.
        export_file.write_text(
            "member#,surname,given name,phone,alt.phone,email addr\n"
            "052634,Doe,Jane,954-893-2884,,jane.doe@example.com\n",
            encoding="utf-8",
        )
        summary = engine.run_cycle(trigger="test", force=True)

    assert summary.users_deleted == 0
    assert len(server.mock_state.users) == 5


def test_a_truncated_export_blocks_deletion_even_with_the_gates_open(wired, mock_api, export_file):
    server, _port = mock_api
    set_value(wired, "user_lifecycle.enable_delete_user", True)
    set_value(wired, "user_lifecycle.only_delete_managed_users", True)

    engine = Engine(wired, dry_run=False, runner="test", publish_status=False)
    with engine:
        engine.run_cycle(trigger="test")
        export_file.write_text(
            "member#,surname,given name,phone,alt.phone,email addr\n"
            "052634,Doe,Jane,954-893-2884,,jane.doe@example.com\n",
            encoding="utf-8",
        )
        summary = engine.run_cycle(trigger="test", force=True)

    assert summary.anomalies
    assert summary.users_deleted == 0
    assert len(server.mock_state.users) == 5


def test_the_preview_never_writes(wired, mock_api):
    server, _port = mock_api
    engine = Engine(wired, dry_run=False, runner="test", publish_status=False)
    with engine:
        preview = engine.preview_cycle()

    assert preview["file"].endswith(".csv")
    assert len(preview["result"].net_new) == 3
    assert len(server.mock_state.users) == 2


def test_status_reports_the_clocks_and_counters(wired):
    engine = Engine(wired, dry_run=True, runner="test", publish_status=False)
    with engine:
        engine.run_cycle(trigger="test")
        status = engine.status()

    assert status["mode"] == "dry_run"
    assert status["api"]["authenticated"] is True
    assert status["next"]["selfie_at"]
    assert status["last_cycle"]["new_users_created"] == 3


def test_the_heartbeat_file_is_published(wired, home):
    engine = Engine(wired, dry_run=True, runner="test", publish_status=True)
    with engine:
        engine.run_cycle(trigger="test")
        published = runtime.read_status()
        assert published["state"] in ("idle", "working")
        assert published["stale"] is False

    assert runtime.read_status()["state"] == "stopped"


def test_a_second_engine_cannot_start(wired):
    from alocity_link.errors import StateLockError

    first = Engine(wired, dry_run=True, runner="test", publish_status=False)
    first.start()
    try:
        second = Engine(wired, dry_run=True, runner="test", publish_status=False)
        with pytest.raises(StateLockError):
            second.start()
    finally:
        first.close()


def test_the_loop_stops_promptly_when_asked(wired):
    engine = Engine(wired, dry_run=True, runner="test", publish_status=False)
    stop = threading.Event()
    with engine:
        thread = threading.Thread(target=engine.run_forever, args=(stop,), daemon=True)
        thread.start()
        stop.set()
        thread.join(timeout=15)
        assert not thread.is_alive()


# --------------------------------------------------------- progress and the ETA feed

def test_progress_is_reported_as_the_run_goes(wired):
    """The live view reads this, and so does the Windows Service's heartbeat file."""
    seen: list[tuple[str, int, int]] = []
    engine = Engine(wired, dry_run=False, runner="test", publish_status=False)
    with engine:
        engine.provisioner._on_progress = lambda *args: seen.append(args)
        engine.run_cycle(trigger="test")

    phases = [phase for phase, _done, _total in seen]
    assert "creating" in phases
    assert seen[-1][1] == seen[-1][2]          # the last report is complete


def test_an_idle_engine_publishes_no_progress(wired):
    """A finished run must not leave the bar sitting at 100% for the rest of the day."""
    engine = Engine(wired, dry_run=False, runner="test", publish_status=False)
    with engine:
        engine.run_cycle(trigger="test")
        progress = engine.status()["progress"]

    assert progress["phase"] == "idle"
    assert progress["total"] == 0
    assert progress["eta_seconds"] == 0.0


def test_the_status_carries_an_eta_while_a_run_is_under_way(wired):
    engine = Engine(wired, dry_run=False, runner="test", publish_status=False)
    with engine:
        engine._on_progress("creating", 100, 4500)
        progress = engine.status()["progress"]

    # 4,400 left at two calls each, 100 a minute: 88 minutes.
    assert progress["eta_seconds"] == pytest.approx(5280.0)
    assert progress["done"] == 100


def test_a_sweep_eta_counts_one_call_per_resident(wired):
    engine = Engine(wired, dry_run=False, runner="test", publish_status=False)
    with engine:
        engine._on_progress("inviting", 0, 4500)
        assert engine.status()["progress"]["eta_seconds"] == pytest.approx(2700.0)


def test_changing_only_the_throttle_does_not_re_authenticate(wired):
    """A new token invalidates the old one, so a mid-backfill re-auth is not acceptable."""
    engine = Engine(wired, dry_run=True, runner="test", publish_status=False)
    with engine:
        token = engine.client.token
        set_value(engine.config, "alocity_api.max_requests_per_minute", 250)
        engine._apply_config(
            engine.config,
            [("alocity_api.max_requests_per_minute", 100, 250)],
        )

        assert engine.client.token == token
        assert engine.client.limiter.max_per_minute == 250
