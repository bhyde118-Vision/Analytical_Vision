"""The live transfer screen.

This is the screen someone watches during a rollout, so the two things it promises are
tested: the colour beside a name means what the legend says it means, and the throttle
reaches the running engine without a restart.
"""

from __future__ import annotations

import json
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PySide6", reason="the desktop application needs PySide6")

from PySide6.QtWidgets import QApplication  # noqa: E402

from alocity_link.gui.pages.live import DONE, FAILED, PARTIAL, WAITING  # noqa: E402


@pytest.fixture(scope="module")
def app():
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def populated_state(home):
    """Four residents, one in each of the four states the page shows."""
    from alocity_link.models import ManagedUser
    from alocity_link.state_store import StateStore

    store = StateStore(home / "state/state.json")
    store.load()
    store.record_provisioned("done@example.com", "u-1", selfie_pending=False,
                             credential_pending=False)
    store.record_provisioned("partial@example.com", "u-2", selfie_pending=True,
                             credential_pending=True)
    broken = ManagedUser(email="failed@example.com", user_id="u-3", provisioned_at="",
                         selfie_pending=False, credential_pending=False,
                         last_error="Alocity rejected the phone number")
    store.update_managed(broken)
    store.record_provisioned("resurrected@example.com", "u-9", selfie_pending=False,
                             credential_pending=False)
    store.record_bad_user_id("u-9", "deleted in Alocity but still returned by search")
    store.save()
    return store


@pytest.fixture
def context(app, config, home, export_file, populated_state):
    from alocity_link.config import save_config
    from alocity_link.gui.context import AppContext

    save_config(config, home / "config.json", backup=False)
    return AppContext(config, home / "config.json")


@pytest.fixture
def page(context, app):
    from alocity_link.gui.pages.live import LivePage

    widget = LivePage(context)
    app.processEvents()
    return widget


def state_of(page, email: str) -> str:
    return next(row["state"] for row in page._rows if row["email"] == email)


# ------------------------------------------------------------------------- the colours

def test_a_fully_enrolled_resident_is_green(page):
    assert state_of(page, "done@example.com") == DONE


def test_a_resident_still_waiting_on_an_invitation_is_amber(page):
    assert state_of(page, "partial@example.com") == PARTIAL


def test_a_resident_with_an_error_is_red(page):
    assert state_of(page, "failed@example.com") == FAILED


def test_a_known_bad_alocity_id_is_red_even_without_an_error(page):
    """Alocity's resurrected-record defect leaves a user that looks fine and is not."""
    assert state_of(page, "resurrected@example.com") == FAILED


def test_the_reason_is_on_the_row_not_just_the_colour(page):
    row = next(item for item in page._rows if item["email"] == "failed@example.com")
    assert "phone number" in row["detail"]


def test_the_counts_match_the_rows(page):
    assert page.card_done._value.text() == "1"
    assert page.card_partial._value.text() == "1"
    assert page.card_failed._value.text() == "2"


def test_problems_are_listed_before_everything_else(page):
    """Whoever is watching a rollout wants the failures without scrolling."""
    assert page._rows[0]["state"] == FAILED


def test_the_dot_column_uses_the_palette_not_arbitrary_colours(page, context):
    from alocity_link.gui.theme import colours

    palette = colours(context.theme)
    seen = {
        page.table.item(row, 0).foreground().color().name().lower()
        for row in range(page.table.rowCount())
    }
    assert palette["danger"].lower() in seen
    assert palette["success"].lower() in seen


# ------------------------------------------------------------------ the waiting export

def test_the_waiting_export_adds_everyone_not_yet_transferred(page, app):
    page.load_export()
    for _ in range(200):
        app.processEvents()
        if any(row["state"] == WAITING for row in page._rows):
            break
        import time

        time.sleep(0.01)

    waiting = [row["email"] for row in page._rows if row["state"] == WAITING]
    assert "jane.doe@example.com" in waiting
    assert "done@example.com" not in waiting


def test_the_filter_narrows_the_table(page, app):
    page.filter.setCurrentIndex([page.filter.itemData(index) for index in
                                 range(page.filter.count())].index(FAILED))
    app.processEvents()
    assert page.table.rowCount() == 2


def test_the_search_box_matches_an_email_address(page, app):
    page.search.setText("partial@")
    app.processEvents()
    assert page.table.rowCount() == 1


# ------------------------------------------------------------------------- the throttle

def test_the_throttle_starts_at_the_configured_limit(page):
    assert page.spin.value() == 100
    assert page.slider.value() == 100


def test_the_slider_and_the_box_stay_in_step(page):
    page.slider.setValue(250)
    assert page.spin.value() == 250
    page.spin.setValue(60)
    assert page.slider.value() == 60


def test_applying_the_throttle_writes_it_to_config_json(page, context, home):
    page.spin.setValue(300)
    page.apply_throttle()

    saved = json.loads((home / "config.json").read_text(encoding="utf-8"))
    assert saved["alocity_api"]["max_requests_per_minute"] == 300


def test_raising_it_above_the_documented_limit_warns(page, context):
    levels: list[str] = []
    context.notify.connect(lambda _message, level: levels.append(level))

    page.spin.setValue(400)
    page.apply_throttle()
    assert levels == ["warning"]


def test_lowering_it_does_not_warn(page, context):
    levels: list[str] = []
    context.notify.connect(lambda _message, level: levels.append(level))

    page.spin.setValue(40)
    page.apply_throttle()
    assert levels == ["success"]


def test_an_unapplied_change_says_so(page):
    page.spin.setValue(200)
    assert "not applied yet" in page.throttle_note.text()


def test_the_rate_table_shows_what_each_setting_buys(page):
    rates = [page.rates.item(row, 0).text() for row in range(page.rates.rowCount())]
    assert rates == ["50", "100", "200", "300", "600"]


# --------------------------------------------------------------------------- the ETA

def test_an_idle_engine_shows_no_progress(page):
    page.on_status({"state": "idle", "progress": {"phase": "idle", "done": 0, "total": 0}})
    assert page.eta.text() == "Idle"
    assert page.bar.format() == "nothing in flight"


def test_a_run_in_flight_shows_the_phase_and_the_remaining_time(page):
    page.on_status({
        "state": "running",
        "progress": {"phase": "creating", "done": 500, "total": 4500,
                     "observed_calls_per_minute": 96.0, "eta_seconds": 5000.0},
        "api": {"rate_limit": 100, "requests_this_run": 1000, "rate_used_last_minute": 96},
    })
    assert page.bar.value() == 500
    assert page.bar.maximum() == 4500
    assert "Creating residents" in page.bar.format()
    assert "remaining" in page.eta.text()
    assert page.card_rate._value.text() == "96"


def test_a_throughput_at_the_ceiling_is_flagged(page, context):
    from alocity_link.gui.theme import colours

    page.on_status({
        "progress": {"phase": "creating", "done": 10, "total": 100,
                     "observed_calls_per_minute": 100.0, "eta_seconds": 108.0},
        "api": {"rate_limit": 100},
    })
    assert colours(context.theme)["warning"] in page.card_rate._value.styleSheet()


def test_a_status_without_a_progress_block_does_not_crash(page):
    """The service publishes the heartbeat; an older one may not carry progress."""
    page.on_status({"state": "running"})
    assert page.eta.text() == "Idle"


def test_a_run_in_flight_and_the_sentence_beneath_it_agree(page, app):
    """The headline and the detail must never describe two different populations."""
    page._export_emails = [(f"waiting{index}@example.com", "") for index in range(50)]
    page.reload()
    page.on_status({
        "progress": {"phase": "creating", "done": 10, "total": 50, "eta_seconds": 48.0},
        "api": {"rate_limit": 100},
    })
    assert "40 to go" in page.eta_detail.text()
    assert "48s remaining" == page.eta.text()


def test_when_nothing_is_running_the_headline_is_the_waiting_list(page, app):
    page._export_emails = [(f"waiting{index}@example.com", "") for index in range(50)]
    page.reload()
    page.on_status({"progress": {"phase": "idle", "done": 0, "total": 0},
                    "api": {"rate_limit": 100}})
    assert "once it starts" in page.eta.text()
    assert "50 resident(s) left" in page.eta_detail.text()


def test_the_theme_can_change_without_rebuilding_the_page(page, context, app):
    from alocity_link.schema import set_value

    set_value(context.config, "ui.theme", "light")
    page.refresh_static()
    app.processEvents()

    from alocity_link.gui.theme import colours

    assert colours("light")["accent_dim"] in page.bar.styleSheet()
