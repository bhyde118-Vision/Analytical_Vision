"""The daily-delivery watch.

A feed that delivers once a day and then quietly stops is the most common real fault on
this kind of integration, and the failure mode is silence: nothing errors, the service
looks healthy, and residents simply stop being created. Knowing the time the file is
*supposed* to arrive is what turns that into something noticeable the same morning.
"""

from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from alocity_link.schema import set_value
from alocity_link.scheduler import Engine
from alocity_link.tools import mock_alocity

EASTERN = ZoneInfo("America/New_York")


@pytest.fixture
def wired(config, export_file):
    server = mock_alocity.serve(0, seed=2)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    set_value(config, "alocity_api.base_url", f"http://127.0.0.1:{port}/v1/integration-management")
    yield config
    server.shutdown()
    server.server_close()


def at(hour: int, minute: int = 0) -> datetime:
    return datetime.now(EASTERN).replace(hour=hour, minute=minute, second=0, microsecond=0)


def started_before(now: datetime, hours: float = 2) -> datetime:
    """A start time relative to the simulated clock, not to the machine's real one."""
    return (now - timedelta(hours=hours)).astimezone(timezone.utc)


def test_no_expectation_means_no_alert(wired):
    engine = Engine(wired, dry_run=True, runner="test", publish_status=False)
    with engine:
        engine._check_daily_delivery(at(23, 0))
        assert engine.state.sweep_last_run("daily_delivery_alert") is None


def test_nothing_is_said_before_the_expected_time(wired):
    set_value(wired, "vendor_source.expected_daily_by", "06:00")
    engine = Engine(wired, dry_run=True, runner="test", publish_status=False)
    with engine:
        moment = at(5, 30)
        engine._started_at = started_before(moment)
        engine._check_daily_delivery(moment)
        assert engine.state.sweep_last_run("daily_delivery_alert") is None


def test_a_missing_file_past_the_expected_time_is_reported(wired):
    set_value(wired, "vendor_source.expected_daily_by", "06:00")
    engine = Engine(wired, dry_run=True, runner="test", publish_status=False)
    with engine:
        moment = at(9, 0)
        engine._started_at = started_before(moment)
        engine._check_daily_delivery(moment)

        today = datetime.now(EASTERN).date().isoformat()
        assert engine.state.sweep_last_run("daily_delivery_alert") == today


def test_a_file_that_did_arrive_produces_no_alert(wired):
    set_value(wired, "vendor_source.expected_daily_by", "06:00")
    engine = Engine(wired, dry_run=False, runner="test", publish_status=False)
    with engine:
        moment = at(9, 0)
        engine._started_at = started_before(moment)
        engine.run_cycle(trigger="test")           # processes today's export
        engine._check_daily_delivery(moment)

        assert engine.state.sweep_last_run("daily_delivery_alert") is None


def test_it_says_so_once_a_day_not_once_a_poll(wired):
    set_value(wired, "vendor_source.expected_daily_by", "06:00")
    engine = Engine(wired, dry_run=True, runner="test", publish_status=False)
    with engine:
        moment = at(9, 0)
        engine._started_at = started_before(moment)
        for _ in range(5):
            engine._check_daily_delivery(moment)

        actions = engine.history.recent_actions(50)
        alerts = [action for action in actions if "expected" in str(action.get("message", ""))]
        assert len(alerts) <= 1


def test_a_machine_that_just_started_is_given_a_moment(wired):
    """A service starting at 09:00 should not shout before it has had a chance to poll."""
    set_value(wired, "vendor_source.expected_daily_by", "06:00")
    engine = Engine(wired, dry_run=True, runner="test", publish_status=False)
    with engine:
        moment = at(9, 0)
        engine._started_at = moment.astimezone(timezone.utc)   # started this very second
        engine._check_daily_delivery(moment)
        assert engine.state.sweep_last_run("daily_delivery_alert") is None


def test_the_status_reports_whether_today_delivered(wired):
    set_value(wired, "vendor_source.expected_daily_by", "06:00")
    engine = Engine(wired, dry_run=False, runner="test", publish_status=False)
    with engine:
        assert engine.status()["vendor"]["received_today"] is False

        engine.run_cycle(trigger="test")
        status = engine.status()
        assert status["vendor"]["received_today"] is True
        assert status["vendor"]["expected_daily_by"] == "06:00"


def test_a_dry_run_does_not_count_as_a_delivery(wired):
    """Dry runs deliberately leave the file unprocessed, so it has not really been handled."""
    set_value(wired, "vendor_source.expected_daily_by", "06:00")
    engine = Engine(wired, dry_run=True, runner="test", publish_status=False)
    with engine:
        engine.run_cycle(trigger="test")
        assert engine.status()["vendor"]["received_today"] is False


def test_an_optional_time_can_be_cleared_in_the_settings_form(config):
    """A plain time picker would report 00:00 and invent a midnight deadline."""
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")

    from PySide6.QtWidgets import QApplication

    from alocity_link.gui.pages.settings import FieldEditor
    from alocity_link.schema import field_by_path

    QApplication.instance() or QApplication([])
    editor = FieldEditor(field_by_path("vendor_source.expected_daily_by"))

    editor.set_value("")
    assert editor.value() == ""

    editor.set_value("03:15")
    assert editor.value() == "03:15"

    editor.editor.enabled.setChecked(False)
    assert editor.value() == ""
