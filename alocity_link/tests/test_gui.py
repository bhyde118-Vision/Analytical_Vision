"""Desktop application smoke tests.

Rendered offscreen, so they run on a build agent with no display. They check that every
screen builds, that the settings form round-trips the whole configuration, and that the
clocks pick up the schedule — the three things most likely to break silently.
"""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PySide6", reason="the desktop application needs PySide6")

from PySide6.QtWidgets import QApplication  # noqa: E402

from alocity_link.schema import get_value, iter_fields, set_value  # noqa: E402


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance() or QApplication([])
    yield application


@pytest.fixture
def context(app, config, home):
    from alocity_link.config import save_config
    from alocity_link.gui.context import AppContext

    save_config(config, home / "config.json", backup=False)
    return AppContext(config, home / "config.json")


def test_every_page_builds(context, app):
    from alocity_link.gui.main import PAGES

    for group, title, page_class in PAGES:
        page = page_class(context)
        assert page is not None, f"{group} / {title}"
        assert getattr(page, "title", None), f"{title} has no title attribute"
        app.processEvents()


def test_the_main_window_builds_and_shows_the_mode(context, app):
    from alocity_link.gui.main import MainWindow

    window = MainWindow(context)
    app.processEvents()

    assert "Williams Island" in window.windowTitle()
    assert window.mode_pill.text() == "DRY RUN"

    set_value(context.config, "execution_mode.mode", "live")
    context.apply(context.config, persist=False)
    assert window.mode_pill.text() == "LIVE"


def test_settings_form_covers_every_schema_field(context, app):
    from alocity_link.gui.pages.settings import SettingsPage

    page = SettingsPage(context)
    for field in iter_fields():
        assert field.path in page.editors, f"{field.path} has no editor"


def test_settings_round_trip_preserves_the_configuration(context, app):
    from alocity_link.gui.pages.settings import SettingsPage

    page = SettingsPage(context)
    collected = page.collect()

    for field in iter_fields():
        original = get_value(context.config, field.path)
        loaded = get_value(collected, field.path)
        if isinstance(original, str) and isinstance(loaded, str):
            assert loaded.strip() == original.strip(), field.path
        else:
            assert loaded == original, field.path


def test_editing_a_field_marks_the_form_dirty_and_saves(context, app, home):
    import json

    from alocity_link.gui.pages.settings import SettingsPage

    page = SettingsPage(context)
    page.editors["customer"].set_value("Edited Towers")
    page._on_edited()

    assert page._dirty is True
    page.save()

    saved = json.loads((home / "config.json").read_text(encoding="utf-8"))
    assert saved["customer"] == "Edited Towers"
    assert page._dirty is False


def test_an_invalid_setting_blocks_saving(context, app):
    from alocity_link.gui.pages.settings import SettingsPage

    page = SettingsPage(context)
    page.editors["alocity_api.access_key"].set_value("")
    page._on_edited()

    assert page.save_button.isEnabled() is False


def test_dependent_fields_are_disabled_when_irrelevant(context, app):
    from alocity_link.gui.pages.settings import SettingsPage

    page = SettingsPage(context)
    page.show_advanced.setChecked(True)

    # Local-folder mode is configured, so the FTP host is not in play.
    assert page.editors["vendor_source.ftp.host"].editor.isEnabled() is False

    page.editors["vendor_source.mode"].set_value("ftp")
    page._on_edited()
    assert page.editors["vendor_source.ftp.host"].editor.isEnabled() is True


def test_the_column_map_editor_round_trips(context, app):
    from alocity_link.gui.pages.settings import SettingsPage

    page = SettingsPage(context)
    editor = page.editors["vendor_source.column_map"]
    assert editor.value() == get_value(context.config, "vendor_source.column_map")


def test_the_dashboard_shows_the_schedule_with_no_engine_running(context, app):
    from alocity_link.gui.pages.dashboard import DashboardPage

    page = DashboardPage(context)
    page.on_status({"state": "stopped", "stale": True, "counters": {}, "next": {}})
    app.processEvents()

    assert page.clock_selfie._target is not None
    assert "08:10" in page.clock_selfie._at.text()


def test_the_dashboard_reflects_a_finished_cycle(context, app):
    from alocity_link.gui.pages.dashboard import DashboardPage

    page = DashboardPage(context)
    page.on_status({
        "state": "idle",
        "activity": "idle",
        "runner": "service",
        "counters": {"managed_total": 12, "selfie_pending": 2, "credential_pending": 1},
        "last_cycle": {
            "filename": "WI_EXPORT.csv", "new_users_created": 4, "already_provisioned": 8,
            "removal_candidates": 0, "skipped_rows": 1, "vendor_rows": 13,
            "duration_seconds": 2.5, "errors": [], "trigger": "poll",
            "finished_at": "2026-08-06T08:10:00+00:00",
        },
        "next": {"selfie_at": "2026-08-07T08:10:00-04:00"},
    })
    app.processEvents()

    assert page.card_tracked._value.text() == "12"
    assert page.card_selfie._value.text() == "2"
    assert page.cycle_grid.value_label("File").text() == "WI_EXPORT.csv"


def test_the_residents_page_lists_what_state_knows(context, app, home):
    from alocity_link.gui.pages.residents import ResidentsPage
    from alocity_link.state_store import StateStore

    store = StateStore(home / "state/state.json")
    store.load()
    store.record_provisioned("jane@example.com", "id-1")
    store.save()

    page = ResidentsPage(context)
    page.reload()
    app.processEvents()

    assert page.table.rowCount() == 1
    assert page.table.item(0, 0).text() == "jane@example.com"


def test_the_service_page_reports_a_missing_service(context, app):
    from alocity_link.gui.pages.service import ServicePage

    page = ServicePage(context)
    app.processEvents()
    assert page.service_grid.value_label("Status") is not None


def test_the_theme_produces_a_stylesheet_for_both_modes():
    from alocity_link.gui.theme import stylesheet

    for theme in ("dark", "light"):
        css = stylesheet(theme)
        assert "QPushButton#Primary" in css
        assert "{{" not in css  # every placeholder was substituted
