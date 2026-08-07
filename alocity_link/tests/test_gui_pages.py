"""The column-mapping and vendor-feed screens.

These two are where a deployment is actually set up, so they get their own tests: a wrong
column map produces a service that runs perfectly and creates nobody, and a wrong feed
produces one that never has anything to read.
"""

from __future__ import annotations

import json
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PySide6", reason="the desktop application needs PySide6")

from PySide6.QtWidgets import QApplication  # noqa: E402

from alocity_link.schema import get_value, set_value  # noqa: E402


@pytest.fixture(scope="module")
def app():
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def context(app, config, home, export_file):
    from alocity_link.config import save_config
    from alocity_link.gui.context import AppContext

    save_config(config, home / "config.json", backup=False)
    return AppContext(config, home / "config.json")


def settle(app, times: int = 40) -> None:
    import time

    for _ in range(times):
        app.processEvents()
        time.sleep(0.01)


# ------------------------------------------------------------------- mapping

@pytest.fixture
def mapping(context, app):
    from alocity_link.gui.pages.mapping import MappingPage

    page = MappingPage(context)
    settle(app)
    return page


def test_the_mapping_page_reads_the_real_columns(mapping, app):
    settle(app)
    headers = [mapping.table.item(row, 0).text() for row in range(mapping.table.rowCount())]

    for expected in ("given name", "surname", "email addr", "phone", "alt.phone", "member#"):
        assert expected in headers


def test_it_shows_real_values_beside_each_column(mapping, app):
    settle(app)
    row = next(
        index for index in range(mapping.table.rowCount())
        if mapping.table.item(index, 0).text() == "email addr"
    )
    assert "jane.doe@example.com" in mapping.table.item(row, 1).text()


def test_the_saved_mapping_is_shown_in_plain_english(mapping, app):
    settle(app)
    combo = mapping._combos["surname"]
    assert combo.currentText() == "Last name"
    assert mapping._combos["email addr"].currentText() == "Email address"


def test_an_unmapped_column_reads_as_not_used(mapping, app):
    settle(app)
    assert mapping._combos["alt.phone"].currentText() == "Not used"


def test_detection_proposes_a_mapping(mapping, app):
    settle(app)
    for combo in mapping._combos.values():
        combo.setCurrentIndex(combo.findData(""))

    mapping.detect()
    settle(app)

    assert mapping._combos["given name"].currentData() == "first_name"
    assert mapping._combos["surname"].currentData() == "last_name"
    assert mapping._combos["email addr"].currentData() == "email"
    assert mapping._combos["phone"].currentData() == "phone"
    assert mapping._combos["alt.phone"].currentData() == ""


def test_missing_required_fields_block_saving(mapping, app):
    settle(app)
    mapping._combos["email addr"].setCurrentIndex(mapping._combos["email addr"].findData(""))
    settle(app)

    assert mapping.save_button.isEnabled() is False
    assert "Email address" in mapping.coverage.text()


def test_two_columns_claiming_the_same_field_block_saving(mapping, app):
    settle(app)
    combo = mapping._combos["alt.phone"]
    combo.setCurrentIndex(combo.findData("phone"))
    settle(app)

    assert mapping.save_button.isEnabled() is False
    assert "same thing" in mapping.coverage.text()


def test_a_complete_mapping_saves_and_turns_on_member_numbers(mapping, context, home, app):
    settle(app)
    combo = mapping._combos["member#"]
    combo.setCurrentIndex(combo.findData("member_number"))
    settle(app)

    assert mapping.save_button.isEnabled() is True
    mapping.save()

    saved = json.loads((home / "config.json").read_text(encoding="utf-8"))
    assert saved["vendor_source"]["column_map"]["member#"] == "member_number"
    assert saved["member_number"]["enabled"] is True


def test_the_preview_shows_what_alocity_would_receive(mapping, app):
    settle(app, 80)
    assert mapping.preview.rowCount() >= 1

    emails = [mapping.preview.item(row, 2).text() for row in range(mapping.preview.rowCount())]
    assert "jane.doe@example.com" in emails

    phones = [mapping.preview.item(row, 3).text() for row in range(mapping.preview.rowCount())]
    assert all(phone.startswith("+1") for phone in phones if phone)


# ---------------------------------------------------------------------- feed

@pytest.fixture
def feed(context, app):
    from alocity_link.gui.pages.feed import FeedPage

    page = FeedPage(context)
    settle(app)
    return page


def test_the_feed_page_hides_ftp_fields_in_folder_mode(feed, app):
    assert feed.editors["vendor_source.local_folder"].isVisibleTo(feed) is True
    assert feed.editors["vendor_source.ftp.host"].isVisibleTo(feed) is False


def test_choosing_ftp_reveals_the_connection_fields(feed, app):
    feed.editors["vendor_source.mode"].set_value("ftp")
    feed._on_edited()
    settle(app)

    assert feed.editors["vendor_source.ftp.host"].isVisibleTo(feed) is True
    assert feed.editors["vendor_source.local_folder"].isVisibleTo(feed) is False
    assert "unencrypted" in feed.banner._label.text()


def test_sftp_shows_the_key_field_and_drops_the_passive_toggle(feed, app):
    feed.editors["vendor_source.mode"].set_value("sftp")
    feed._on_edited()
    settle(app)

    assert feed.editors["vendor_source.ftp.private_key_path"].isVisibleTo(feed) is True
    assert feed.editors["vendor_source.ftp.passive"].isVisibleTo(feed) is False


def test_listing_marks_the_file_that_will_be_picked_up_next(feed, app):
    feed.list_files()
    settle(app, 80)

    assert feed.files.rowCount() >= 1
    statuses = [feed.files.item(row, 3).text() for row in range(feed.files.rowCount())]
    assert any(status.startswith("NEXT") for status in statuses)


def test_an_incomplete_ftp_configuration_will_not_save(feed, context, app):
    feed.editors["vendor_source.mode"].set_value("ftp")
    feed.editors["vendor_source.ftp.host"].set_value("")
    feed._on_edited()
    settle(app)

    feed.save()
    assert "Fix these first" in feed.banner._label.text()
    assert get_value(context.config, "vendor_source.mode") == "local_folder"


def test_a_valid_change_saves_to_disk(feed, context, home, app):
    feed.editors["vendor_source.poll_interval_seconds"].set_value(120)
    feed._on_edited()
    feed.save()

    saved = json.loads((home / "config.json").read_text(encoding="utf-8"))
    assert saved["vendor_source"]["poll_interval_seconds"] == 120
    assert feed.save_button.isEnabled() is False


def test_the_health_panel_reports_a_feed_that_has_never_delivered(feed, app):
    assert feed.health.value_label("Last file received").text() == "none yet"


def test_the_health_panel_reports_the_last_file(context, home, app):
    from alocity_link.gui.pages.feed import FeedPage
    from alocity_link.state_store import StateStore

    store = StateStore(home / "state/state.json")
    store.load()
    store.mark_file_processed("WI_EXPORT_20260806.csv", rows=42)
    store.save()

    page = FeedPage(context)
    settle(app)

    assert page.health.value_label("Last file received").text() == "WI_EXPORT_20260806.csv"
    assert page.health.value_label("Rows read").text() == "42"


def test_the_ftp_settings_survive_a_round_trip(feed, context, home, app):
    feed.editors["vendor_source.mode"].set_value("sftp")
    feed.editors["vendor_source.ftp.host"].set_value("sftp.jonas.example.com")
    feed.editors["vendor_source.ftp.port"].set_value(22)
    feed.editors["vendor_source.ftp.username"].set_value("williams")
    feed.editors["vendor_source.ftp.password"].set_value("secret")
    feed.editors["vendor_source.ftp.watch_folder"].set_value("/exports/daily")
    feed._on_edited()
    feed.save()

    saved = json.loads((home / "config.json").read_text(encoding="utf-8"))
    assert saved["vendor_source"]["mode"] == "sftp"
    assert saved["vendor_source"]["ftp"]["host"] == "sftp.jonas.example.com"
    assert saved["vendor_source"]["ftp"]["watch_folder"] == "/exports/daily"


# -------------------------------------------------------------- tools and QR

def test_the_tools_page_shows_every_credential_representation(context, app):
    from alocity_link.gui.pages.tools import ToolsPage

    set_value(context.config, "member_number.enabled", True)
    page = ToolsPage(context)
    page.number_input.setText("075235A")
    settle(app)

    shown = page.credential_view.toPlainText()
    assert "card number     7523501" in shown
    assert "hex             00072CCAD" in shown
    assert "bits used" in shown
    assert "QR encodes      075235A" in shown


def test_an_impossible_credential_is_explained_not_drawn(context, app):
    from alocity_link.gui.pages.tools import ToolsPage

    set_value(context.config, "member_number.credential_bits", 8)
    page = ToolsPage(context)
    page.number_input.setText("075235")
    settle(app)

    assert "does not fit in 8 bits" in page.preview_label.text()
    assert page.credential_view.toPlainText() == ""
