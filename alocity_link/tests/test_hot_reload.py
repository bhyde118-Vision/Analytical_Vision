"""Settings changed while the service runs must take effect without a restart.

This is the behaviour someone relies on when they edit a setting in the desktop
application, close it, and walk away: the service is still running, and the next cycle uses
the new value — including a new enrollment time.
"""

from __future__ import annotations

import json
import threading
import time

import pytest

from alocity_link.config import describe_changes, diff, flatten, save_config
from alocity_link.schema import get_value, set_value
from alocity_link.scheduler import Engine
from alocity_link.tools import mock_alocity


# --------------------------------------------------------------------------- diffing

def test_flatten_reports_leaves_by_dotted_path(config):
    flat = flatten(config)
    assert flat["enrollment_timing.selfie_invitation_time"] == "08:10"
    assert flat["execution_mode.mode"] == "dry_run"


def test_a_column_map_is_reported_as_one_change(config):
    after = json.loads(json.dumps(config))
    after["vendor_source"]["column_map"]["member#"] = "member_number"

    changes = diff(config, after)
    assert len(changes) == 1
    assert changes[0][0] == "vendor_source.column_map"


def test_secrets_are_never_shown_in_a_change_summary(config):
    after = json.loads(json.dumps(config))
    set_value(after, "alocity_api.access_key", "a-brand-new-secret")

    changes = diff(config, after)
    summary = describe_changes(changes)
    assert "a-brand-new-secret" not in summary
    assert "test-access-key" not in summary
    assert "•••" in summary


def test_unchanged_configurations_produce_no_changes(config):
    assert diff(config, json.loads(json.dumps(config))) == []


# ----------------------------------------------------------------------- reloading

@pytest.fixture
def wired(config, export_file, home):
    server = mock_alocity.serve(0, seed=2)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()

    set_value(config, "alocity_api.base_url", f"http://127.0.0.1:{port}/v1/integration-management")
    save_config(config, home / "config.json", backup=False)
    config["_config_path"] = str(home / "config.json")

    yield config, server, home
    server.shutdown()
    server.server_close()


def rewrite(home, **changes):
    """Edit config.json the way the desktop application would, and move its timestamp."""
    payload = json.loads((home / "config.json").read_text(encoding="utf-8"))
    for path, value in changes.items():
        set_value(payload, path, value)
    (home / "config.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    stamp = time.time() + 2
    import os

    os.utime(home / "config.json", (stamp, stamp))


def test_a_changed_enrollment_time_is_picked_up_without_a_restart(wired):
    config, _server, home = wired
    engine = Engine(config, dry_run=True, runner="test", publish_status=False)
    with engine:
        before = engine.next_events()["selfie_at"]

        rewrite(home, **{"enrollment_timing.selfie_invitation_time": "17:45"})
        assert engine.reload_config_if_changed() is True

        assert get_value(engine.config, "enrollment_timing.selfie_invitation_time") == "17:45"
        assert engine.next_events()["selfie_at"] != before
        assert "17:45" in (engine._last_reload_summary or "")


def test_the_poll_interval_and_run_mode_follow_the_file(wired):
    config, _server, home = wired
    engine = Engine(config, dry_run=True, runner="test", publish_status=False)
    with engine:
        rewrite(home, **{"vendor_source.poll_interval_seconds": 300, "run_mode": "scheduled"})
        engine.reload_config_if_changed()

        assert get_value(engine.config, "vendor_source.poll_interval_seconds") == 300
        assert get_value(engine.config, "run_mode") == "scheduled"


def test_switching_to_live_takes_effect_on_the_next_cycle(wired):
    config, server, home = wired
    engine = Engine(config, runner="test", publish_status=False)  # mode comes from the file
    with engine:
        assert engine.dry_run is True
        engine.run_cycle(trigger="test")
        assert len(server.mock_state.users) == 2  # dry run wrote nothing

        rewrite(home, **{"execution_mode.mode": "live"})
        engine.reload_config_if_changed()

        assert engine.dry_run is False
        assert engine.provisioner.dry_run is False
        engine.run_cycle(trigger="test", force=True)
        assert len(server.mock_state.users) == 5


def test_a_mode_forced_on_the_command_line_survives_a_reload(wired):
    """`--dry-run` is a promise to the person who typed it, not a default."""
    config, server, home = wired
    engine = Engine(config, dry_run=True, runner="test", publish_status=False)
    with engine:
        rewrite(home, **{"execution_mode.mode": "live"})
        engine.reload_config_if_changed()

        assert engine.dry_run is True
        engine.run_cycle(trigger="test")
        assert len(server.mock_state.users) == 2


def test_an_invalid_configuration_is_refused_and_the_service_keeps_running(wired):
    config, _server, home = wired
    engine = Engine(config, dry_run=True, runner="test", publish_status=False)
    with engine:
        rewrite(home, **{"alocity_api.access_key": "REPLACE_ME"})

        assert engine.reload_config_if_changed() is False
        assert get_value(engine.config, "alocity_api.access_key") == "test-access-key"
        assert engine.client is not None


def test_unreadable_json_is_refused_and_the_service_keeps_running(wired):
    config, _server, home = wired
    engine = Engine(config, dry_run=True, runner="test", publish_status=False)
    with engine:
        (home / "config.json").write_text("{ half written", encoding="utf-8")
        import os

        stamp = time.time() + 2
        os.utime(home / "config.json", (stamp, stamp))

        assert engine.reload_config_if_changed() is False
        assert get_value(engine.config, "customer") == "Williams Island"


def test_an_untouched_file_is_not_reloaded(wired):
    config, _server, home = wired
    engine = Engine(config, dry_run=True, runner="test", publish_status=False)
    with engine:
        assert engine.reload_config_if_changed() is False
        assert engine._reload_count == 0


def test_a_changed_vendor_feed_is_reconnected(wired, home):
    config, _server, _home = wired
    engine = Engine(config, dry_run=True, runner="test", publish_status=False)
    with engine:
        (home / "other_feed").mkdir(exist_ok=True)
        rewrite(home, **{"vendor_source.local_folder": "./other_feed"})
        engine.reload_config_if_changed()

        assert "other_feed" in engine.source.description


def test_the_reload_is_reported_in_the_status(wired):
    config, _server, home = wired
    engine = Engine(config, dry_run=True, runner="test", publish_status=False)
    with engine:
        rewrite(home, **{"customer": "Renamed Towers"})
        engine.reload_config_if_changed()

        status = engine.status()
        assert status["config"]["reloads"] == 1
        assert "customer" in status["config"]["last_reload_summary"]
        assert status["customer"] == "Renamed Towers"


def test_the_running_loop_reloads_on_its_own(wired):
    """The end-to-end version: nobody calls reload — the loop notices."""
    config, _server, home = wired
    engine = Engine(config, dry_run=True, runner="test", publish_status=False)
    set_value(engine.config, "vendor_source.poll_interval_seconds", 5)

    stop = threading.Event()
    with engine:
        thread = threading.Thread(target=engine.run_forever, args=(stop,), daemon=True)
        thread.start()
        try:
            rewrite(home, **{"enrollment_timing.mobile_credential_time": "19:30"})
            deadline = time.time() + 20
            while time.time() < deadline and engine._reload_count == 0:
                time.sleep(0.2)
        finally:
            stop.set()
            thread.join(timeout=15)

    assert engine._reload_count == 1
    assert get_value(engine.config, "enrollment_timing.mobile_credential_time") == "19:30"
