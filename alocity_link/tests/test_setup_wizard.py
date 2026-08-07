"""The setup wizard, and the column-map suggestion behind it."""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from alocity_link.vendor_source import suggest_column_map  # noqa: E402


# ------------------------------------------------------- column-map suggestion

def test_the_sample_export_headers_are_recognised():
    mapping = suggest_column_map(["member#", "surname", "given name", "phone", "alt.phone", "email addr"])
    assert mapping == {
        "email addr": "email",
        "given name": "first_name",
        "surname": "last_name",
        "member#": "member_number",
        "phone": "phone",
    }


def test_the_alternate_phone_never_wins_the_phone_slot():
    """Getting this wrong would send every resident the wrong number, silently."""
    mapping = suggest_column_map(["alt.phone", "phone", "email", "first name", "last name"])
    assert mapping["phone"] == "phone"
    assert "alt.phone" not in mapping


@pytest.mark.parametrize(
    "headers,expected",
    [
        (["First Name", "Last Name", "Email Address", "Mobile Phone", "Work Phone"],
         {"First Name": "first_name", "Last Name": "last_name",
          "Email Address": "email", "Mobile Phone": "phone"}),
        (["forename", "family name", "e-mail", "tel"],
         {"forename": "first_name", "family name": "last_name", "e-mail": "email", "tel": "phone"}),
    ],
)
def test_common_header_spellings(headers, expected):
    assert suggest_column_map(headers) == expected


def test_unrecognisable_headers_produce_nothing_rather_than_a_guess():
    assert suggest_column_map(["a", "b", "c"]) == {}


def test_a_header_is_only_used_once():
    mapping = suggest_column_map(["name", "phone", "phone number", "email"])
    assert list(mapping.values()).count("phone") == 1


# -------------------------------------------------------------------- wizard

pytest.importorskip("PySide6", reason="the desktop application needs PySide6")

from PySide6.QtWidgets import QApplication  # noqa: E402

from alocity_link.schema import get_value, set_value  # noqa: E402


@pytest.fixture(scope="module")
def app():
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def wizard(app, config, home):
    from alocity_link.config import save_config
    from alocity_link.gui.context import AppContext
    from alocity_link.gui.pages.setup_wizard import SetupWizard

    save_config(config, home / "config.json", backup=False)
    return SetupWizard(AppContext(config, home / "config.json"))


def test_a_first_run_is_detected(config):
    from alocity_link.gui.pages.setup_wizard import should_offer_setup

    assert should_offer_setup(config) is False

    set_value(config, "alocity_api.access_key", "REPLACE_ME")
    assert should_offer_setup(config) is True


def test_every_step_builds(wizard):
    from alocity_link.gui.pages.setup_wizard import STEPS

    assert wizard.stack.count() == len(STEPS)
    for index in range(wizard.stack.count()):
        wizard._go_to(index)
        assert wizard.stack.currentIndex() == index


def test_editing_a_step_updates_the_working_copy_not_the_live_config(wizard):
    wizard.editors["customer"].set_value("Wizard Towers")
    wizard._pull_all()

    assert wizard.config["customer"] == "Wizard Towers"
    assert wizard.context.config["customer"] == "Williams Island"


def test_a_step_with_errors_will_not_advance(wizard):
    wizard._go_to(1)
    wizard.editors["alocity_api.access_key"].set_value("")
    wizard._advance()

    assert wizard.stack.currentIndex() == 1
    assert "access_key" in wizard.banner._label.text()


def test_a_valid_step_advances(wizard):
    wizard._go_to(1)
    wizard._advance()
    assert wizard.stack.currentIndex() == 2


def test_the_review_summarises_what_will_be_saved(wizard):
    wizard._go_to(len(wizard.editors) and wizard.stack.count() - 1)
    text = wizard.review.text()

    assert "DRY RUN" in text
    assert "deletion            OFF" in text
    assert get_value(wizard.config, "timezone") in text


def test_finishing_saves_in_dry_run_even_if_live_was_set(wizard, home):
    import json

    set_value(wizard.config, "execution_mode.mode", "live")
    wizard.editors["customer"].set_value("Saved Towers")
    wizard._finish()

    saved = json.loads((home / "config.json").read_text(encoding="utf-8"))
    assert saved["customer"] == "Saved Towers"
    assert saved["execution_mode"]["mode"] == "dry_run"
