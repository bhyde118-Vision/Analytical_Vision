"""The three connection lights.

One rule matters more than the rest and gets tested from both sides: the application must
never ask Alocity for an access token while something else holds one, because a new token
invalidates the old. A status light that broke a running backfill would be worse than no
status light at all.
"""

from __future__ import annotations

import threading

import pytest

from alocity_link import alocity_client
from alocity_link import connectivity as conn
from alocity_link.schema import set_value
from alocity_link.tools import mock_alocity


@pytest.fixture(autouse=True)
def _fresh_shared_client():
    """The probe reuses a process-wide client, so it must not leak between tests."""
    alocity_client.reset_shared_client()
    yield
    alocity_client.reset_shared_client()


def heartbeat(**overrides) -> dict:
    payload = {
        "state": "working",
        "stale": False,
        "runner": "service",
        "written_at": "2026-08-07T09:00:00+00:00",
        "api": {"authenticated": True, "requests_this_run": 12,
                "rate_used_last_minute": 8, "rate_limit": 100},
        "vendor": {"mode": "ftp", "last_file_name": "WI_EXPORT_20260807.csv",
                   "last_file_at": "2026-08-07T03:02:00+00:00", "received_today": True,
                   "expected_daily_by": "03:00"},
    }
    payload.update(overrides)
    return payload


# ------------------------------------------------------------------- the token rule

def test_a_running_service_means_this_process_must_not_authenticate():
    assert conn.may_authenticate(heartbeat()) is False


def test_a_stale_heartbeat_releases_the_rule():
    assert conn.may_authenticate(heartbeat(stale=True)) is True


def test_a_stopped_engine_releases_the_rule():
    assert conn.may_authenticate(heartbeat(state="stopped")) is True


def test_no_heartbeat_at_all_releases_the_rule():
    assert conn.may_authenticate(None) is True
    assert conn.may_authenticate({}) is True


# --------------------------------------------------------- free, from the heartbeat

def test_the_alocity_light_comes_from_the_heartbeat_when_one_is_running():
    probe = conn.alocity_from_status(heartbeat())
    assert probe is not None
    assert probe.state == conn.OK
    assert probe.source == "heartbeat"
    assert "service" in probe.detail


def test_a_running_engine_holding_no_token_is_red():
    probe = conn.alocity_from_status(heartbeat(api={"authenticated": False}))
    assert probe.state == conn.DOWN


def test_errors_alongside_a_valid_token_are_amber_not_green():
    probe = conn.alocity_from_status(heartbeat(last_error="429 from Alocity"))
    assert probe.state == conn.DEGRADED
    assert "429" in probe.detail


def test_there_is_nothing_to_derive_without_a_heartbeat():
    assert conn.alocity_from_status(None) is None
    assert conn.vendor_from_status(heartbeat(stale=True)) is None


def test_todays_file_having_arrived_is_the_green_vendor_light():
    probe = conn.vendor_from_status(heartbeat())
    assert probe.state == conn.OK
    assert "WI_EXPORT_20260807.csv" in probe.detail


def test_no_file_today_is_amber_and_names_the_deadline():
    probe = conn.vendor_from_status(heartbeat(vendor={
        "mode": "ftp", "last_file_name": "WI_EXPORT_20260806.csv",
        "last_file_at": "2026-08-06T03:02:00+00:00", "received_today": False,
        "expected_daily_by": "03:00",
    }))
    assert probe.state == conn.DEGRADED
    assert "03:00" in probe.detail


def test_an_engine_that_has_never_read_a_file_proves_nothing_about_the_feed():
    """It must fall through to a real probe rather than inventing a green light."""
    assert conn.vendor_from_status(heartbeat(vendor={"mode": "ftp"})) is None


# ------------------------------------------------------------------- real probes

def test_a_reachable_folder_with_a_waiting_file_is_green(config, export_file):
    probe = conn.probe_vendor(config)
    assert probe.state == conn.OK
    assert export_file.name in probe.detail


def test_a_reachable_source_with_nothing_matching_is_amber(config, home):
    set_value(config, "vendor_source.file_pattern", "NOTHING_*.csv")
    probe = conn.probe_vendor(config)
    assert probe.state == conn.DEGRADED
    assert "NOTHING_*.csv" in probe.detail


def test_an_unreachable_ftp_host_is_red_not_a_crash(config, home):
    set_value(config, "vendor_source.mode", "ftp")
    set_value(config, "vendor_source.ftp.host", "127.0.0.1")
    set_value(config, "vendor_source.ftp.port", 1)
    probe = conn.probe_vendor(config)
    assert probe.state == conn.DOWN
    assert probe.detail


def test_alocity_is_green_when_it_answers(config, home):
    server = mock_alocity.serve(0, seed=2)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        set_value(config, "alocity_api.base_url",
                  f"http://127.0.0.1:{port}/v1/integration-management")
        probe = conn.probe_alocity(config)
    finally:
        server.shutdown()
        server.server_close()

    assert probe.state == conn.OK
    assert "The API answered" in probe.detail
    assert "Took a new token" in probe.detail


def test_a_repeated_alocity_check_spends_no_second_token(config, home):
    """This runs on a timer. One token an hour, not one token per refresh."""
    server = mock_alocity.serve(0, seed=2)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        set_value(config, "alocity_api.base_url",
                  f"http://127.0.0.1:{port}/v1/integration-management")
        first = conn.probe_alocity(config)
        second = conn.probe_alocity(config)
        third = conn.probe_alocity(config)
    finally:
        server.shutdown()
        server.server_close()

    assert first.state == second.state == third.state == conn.OK
    assert "Took a new token" in first.detail
    for repeat in (second, third):
        assert "Reused the token already held" in repeat.detail


def test_the_alocity_check_does_not_read_the_whole_directory(config, home):
    """Lighting a lamp green must cost less than the thing it reports on."""
    server = mock_alocity.serve(0, seed=250)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        set_value(config, "alocity_api.base_url",
                  f"http://127.0.0.1:{port}/v1/integration-management")
        set_value(config, "alocity_api.page_size", 200)
        conn.probe_alocity(config)
        client = alocity_client.shared_client(config)
    finally:
        server.shutdown()
        server.server_close()

    # One token, one single-row page. Paging 250 users would have cost several more.
    assert client.request_count == 2, "the status light read more than it needed to"


def test_alocity_with_no_access_key_is_off_rather_than_failed(config, home):
    """A fresh install has not been configured yet. That is not a fault."""
    set_value(config, "alocity_api.access_key", "")
    probe = conn.probe_alocity(config)
    assert probe.state == conn.OFF
    assert "setup wizard" in probe.detail


def test_alocity_that_cannot_be_reached_is_red(config, home):
    set_value(config, "alocity_api.base_url", "http://127.0.0.1:1/v1/integration-management")
    probe = conn.probe_alocity(config)
    assert probe.state == conn.DOWN


def test_the_service_light_is_honest_off_windows():
    probe = conn.probe_service()
    assert probe.name == conn.SERVICE
    assert probe.state in (conn.OK, conn.DOWN, conn.OFF)


# ------------------------------------------------------------------------ summary

def test_the_worst_state_is_what_a_single_summary_should_show():
    ok = conn.Probe("a", conn.OK, "")
    bad = conn.Probe("b", conn.DOWN, "")
    amber = conn.Probe("c", conn.DEGRADED, "")
    assert conn.worst([ok, ok]) == conn.OK
    assert conn.worst([ok, amber]) == conn.DEGRADED
    assert conn.worst([ok, amber, bad]) == conn.DOWN
    assert conn.worst([]) == conn.UNKNOWN


@pytest.mark.parametrize("state", [conn.OK, conn.DEGRADED, conn.DOWN, conn.UNKNOWN, conn.OFF])
def test_every_state_has_a_colour_in_the_interface(state):
    """A state the light cannot colour would render as an invisible dot."""
    pytest.importorskip("PySide6")
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from alocity_link.gui.widgets import StatusLight

    assert state in StatusLight._COLOUR_KEY


# --------------------------------------------------- the monitor, and the token rule

@pytest.fixture
def app():
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def settle(app, times: int = 60) -> None:
    import time

    for _ in range(times):
        app.processEvents()
        time.sleep(0.01)


def test_the_monitor_never_authenticates_while_something_else_holds_the_token(
    app, config, home, monkeypatch
):
    """The rule, enforced end to end rather than only in the pure function."""
    from alocity_link import connectivity
    from alocity_link.gui.engine_bridge import ConnectivityMonitor

    calls: list[str] = []
    monkeypatch.setattr(connectivity, "probe_alocity",
                        lambda _config: calls.append("authenticated") or connectivity.unknown("x"))

    monitor = ConnectivityMonitor(config, 300)
    monitor.on_status(heartbeat())          # a service is running
    monitor.check_now(connectivity.ALOCITY)  # the most forceful thing a user can do
    settle(app)

    assert calls == []


def test_it_does_authenticate_once_nothing_is_running(app, config, home, monkeypatch):
    from alocity_link import connectivity
    from alocity_link.gui.engine_bridge import ConnectivityMonitor

    calls: list[str] = []
    monkeypatch.setattr(connectivity, "probe_alocity",
                        lambda _config: calls.append("authenticated") or connectivity.unknown("x"))

    monitor = ConnectivityMonitor(config, 300)
    monitor.on_status(heartbeat(state="stopped"))
    monitor.check_now(connectivity.ALOCITY)
    settle(app)

    assert calls == ["authenticated"]


def test_a_forced_check_still_reports_something_while_blocked(app, config, home):
    """Pressing Check now must not look broken just because it declined to authenticate."""
    from alocity_link import connectivity
    from alocity_link.gui.engine_bridge import ConnectivityMonitor

    seen: list[object] = []
    monitor = ConnectivityMonitor(config, 300)
    monitor.probed.connect(seen.append)
    monitor.on_status(heartbeat())
    seen.clear()

    monitor.check_now(connectivity.ALOCITY)
    settle(app)

    assert [probe.name for probe in seen] == [connectivity.ALOCITY]
    assert seen[0].source == "heartbeat"


def test_the_vendor_light_prefers_the_heartbeat_over_touching_the_server(
    app, config, home, monkeypatch
):
    """A daily FTP drop should not be listed every few minutes for no reason."""
    from alocity_link import connectivity
    from alocity_link.gui.engine_bridge import ConnectivityMonitor

    calls: list[str] = []
    monkeypatch.setattr(connectivity, "probe_vendor",
                        lambda _config: calls.append("listed") or connectivity.unknown("x"))

    monitor = ConnectivityMonitor(config, 300)
    monitor.on_status(heartbeat())
    monitor._poll_remote()
    settle(app)

    assert calls == []


def test_turning_automatic_checking_off_says_so_rather_than_going_quiet(app, config, home):
    from alocity_link.gui.engine_bridge import ConnectivityMonitor

    seen: list[object] = []
    monitor = ConnectivityMonitor(config, 0)
    monitor.probed.connect(seen.append)
    monitor.start()
    settle(app, 20)
    monitor.stop()

    summaries = {probe.name: probe.summary for probe in seen}
    assert summaries[conn.VENDOR] == "Not checked"
    assert summaries[conn.ALOCITY] == "Not checked"


def test_a_probe_result_actually_reaches_the_light(app, config, home):
    """Qt keeps no strong reference to a plain callable connected to a signal.

    Reporting back through a local closure looked correct and silently dropped every
    result the moment the method that created it returned — the lights simply stayed on
    "Not checked" forever.
    """
    from alocity_link import connectivity
    from alocity_link.gui.engine_bridge import ConnectivityMonitor

    seen: list[object] = []
    monitor = ConnectivityMonitor(config, 0)
    monitor.probed.connect(seen.append)
    monitor._run(connectivity.SERVICE)

    for _ in range(200):
        app.processEvents()
        if seen:
            break
        import time

        time.sleep(0.01)

    assert [probe.name for probe in seen] == [connectivity.SERVICE]
    assert not monitor._in_flight


def test_an_unreachable_alocity_answers_immediately_rather_than_retrying(config, home):
    """A status light answers now or not at all; the engine's back-off is wrong here."""
    import time

    set_value(config, "alocity_api.base_url", "http://127.0.0.1:1/v1/integration-management")
    set_value(config, "alocity_api.max_retries", 3)

    started = time.monotonic()
    probe = conn.probe_alocity(config)
    elapsed = time.monotonic() - started

    assert probe.state == conn.DOWN
    assert elapsed < 5.0, f"took {elapsed:.1f}s — the retry ladder is still being used"


def test_the_window_shows_a_light_for_each_dependency(app, config, home):
    from alocity_link.config import save_config
    from alocity_link.gui.context import AppContext
    from alocity_link.gui.main import LIGHT_TAB, MainWindow, page_index

    save_config(config, home / "config.json", backup=False)
    window = MainWindow(AppContext(config, home / "config.json"))
    settle(app, 10)

    assert set(window.lights) == {conn.VENDOR, conn.ALOCITY, conn.SERVICE}

    settings_index = page_index("Settings")
    hub = window._pages[settings_index]
    for name, tab in LIGHT_TAB.items():
        window.lights[name].clicked.emit()
        assert window.stack.currentIndex() == settings_index, name
        assert hub.tabs.tabText(hub.tabs.currentIndex()) == tab, name
    window.close()


# ------------------------------------------------- what closing the window really means

def _window(app, config, home):
    from alocity_link.config import save_config
    from alocity_link.gui.context import AppContext
    from alocity_link.gui.main import MainWindow

    save_config(config, home / "config.json", backup=False)
    return MainWindow(AppContext(config, home / "config.json"))


def test_closing_says_syncing_continues_when_the_service_is_running(app, config, home):
    window = _window(app, config, home)
    window._on_probe(conn.Probe(conn.SERVICE, conn.OK, "Running"))

    message, _icon = window._closing_message()
    assert "keeps syncing" in message
    window.close()


def test_closing_warns_when_nothing_is_syncing_at_all(app, config, home):
    """The quiet failure this whole panel exists to prevent."""
    window = _window(app, config, home)
    window._on_probe(conn.Probe(conn.SERVICE, conn.OFF, "Not installed"))

    message, _icon = window._closing_message()
    assert "nothing is syncing" in message
    assert "Install the service" in message
    window.close()


def test_closing_warns_when_only_the_in_application_engine_is_running(app, config, home,
                                                                     monkeypatch):
    window = _window(app, config, home)
    window._on_probe(conn.Probe(conn.SERVICE, conn.OFF, "Not installed"))
    monkeypatch.setattr(type(window.context.controller), "running", property(lambda _self: True))

    message, _icon = window._closing_message()
    assert "stops if you quit" in message

    # Undo before closing: with the engine reported as running, close() raises a modal
    # "closing stops it" question that nothing in a headless run can answer.
    monkeypatch.undo()
    window.close()
