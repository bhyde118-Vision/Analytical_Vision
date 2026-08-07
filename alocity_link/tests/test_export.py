"""The resident export: which columns, in what order, under what headings.

The member number is the reason this exists in its current form. Alocity does not yet
receive it, so until that field is confirmed this CSV is the only way to get the numbers
out of the product — which makes "can I control the headings" a real requirement rather
than a nicety.
"""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from alocity_link import export


def read(path: Path) -> list[list[str]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.reader(handle))


RESIDENTS = [
    {
        "member_number": "075235", "email": "jane.doe@example.com",
        "first_name": "Jane", "last_name": "Doe", "status": "Enrolled",
        "user_id": "id-1", "provisioned_at": "2026-08-07T02:00:10Z",
        "selfie_sent_at": "2026-08-07T08:10:01Z", "credential_issued_at": None,
        "selfie_pending": False, "credential_pending": True, "last_error": None,
    },
    {
        "member_number": None, "email": "no.number@example.com",
        "first_name": "Sam", "last_name": "Reyes", "status": "Not transferred",
        "user_id": "", "provisioned_at": "", "selfie_sent_at": None,
        "credential_issued_at": None, "selfie_pending": True,
        "credential_pending": True, "last_error": "phone rejected",
    },
]


# ------------------------------------------------------------------ the default layout

def test_the_default_layout_leads_with_the_member_number():
    """It is the one column the product holds and Alocity does not."""
    layout = export.resolve_layout(None)
    assert layout[0] == ("member_number", "Member number")


def test_the_default_layout_round_trips_through_the_stored_form():
    assert export.resolve_layout(export.default_layout()) == export.resolve_layout(None)


def test_writing_with_no_configuration_still_produces_a_file(tmp_path):
    path = export.write_csv(RESIDENTS, tmp_path / "out.csv")
    rows = read(path)
    assert rows[0][0] == "Member number"
    assert len(rows) == 3


# --------------------------------------------------------------------- customisation

def test_headings_can_be_renamed(tmp_path):
    path = export.write_csv(
        RESIDENTS, tmp_path / "out.csv",
        configured=[
            {"key": "member_number", "heading": "Member #"},
            {"key": "email", "heading": "E-mail"},
        ],
    )
    assert read(path)[0] == ["Member #", "E-mail"]


def test_the_column_order_is_respected(tmp_path):
    path = export.write_csv(
        RESIDENTS, tmp_path / "out.csv",
        configured=[{"key": "email", "heading": ""}, {"key": "member_number", "heading": ""}],
    )
    rows = read(path)
    assert rows[0] == ["Email address", "Member number"]
    assert rows[1] == ["jane.doe@example.com", "075235"]


def test_a_blank_heading_falls_back_to_the_standard_name(tmp_path):
    """Clearing the box in the interface must not produce a nameless column."""
    path = export.write_csv(
        RESIDENTS, tmp_path / "out.csv",
        configured=[{"key": "member_number", "heading": "   "}],
    )
    assert read(path)[0] == ["Member number"]


def test_columns_can_be_dropped(tmp_path):
    path = export.write_csv(
        RESIDENTS, tmp_path / "out.csv", configured=[{"key": "email", "heading": "Email"}]
    )
    rows = read(path)
    assert rows[0] == ["Email"]
    assert all(len(row) == 1 for row in rows)


# ------------------------------------------------------------------------ robustness

def test_a_plain_list_of_keys_is_understood(tmp_path):
    """What an earlier version wrote, and what a person editing the JSON would type."""
    path = export.write_csv(
        RESIDENTS, tmp_path / "out.csv", configured=["email", "member_number"]
    )
    assert read(path)[0] == ["Email address", "Member number"]


def test_an_unknown_column_is_ignored_rather_than_fatal():
    """A column removed in a later version must not break a saved export."""
    layout = export.resolve_layout(
        [{"key": "email", "heading": ""}, {"key": "column_that_no_longer_exists", "heading": "x"}]
    )
    assert layout == [("email", "Email address")]


def test_an_empty_selection_falls_back_to_the_default():
    assert export.resolve_layout([]) == export.resolve_layout(None)
    assert export.resolve_layout([{"key": "nonsense", "heading": ""}]) == export.resolve_layout(None)


def test_rubbish_entries_are_skipped():
    assert export.resolve_layout([None, 42, {"key": "email", "heading": "E"}]) == [("email", "E")]


# ----------------------------------------------------------------------- the values

def test_a_missing_value_is_blank_not_the_word_none(tmp_path):
    """`None` in a spreadsheet cell is a bug people notice immediately."""
    path = export.write_csv(
        RESIDENTS, tmp_path / "out.csv",
        configured=[{"key": "member_number", "heading": "M"},
                    {"key": "credential_issued_at", "heading": "C"}],
    )
    assert read(path)[2] == ["", ""]


def test_booleans_read_as_yes_and_no(tmp_path):
    path = export.write_csv(
        RESIDENTS, tmp_path / "out.csv",
        configured=[{"key": "selfie_pending", "heading": "S"},
                    {"key": "credential_pending", "heading": "C"}],
    )
    rows = read(path)
    assert rows[1] == ["No", "Yes"]
    assert rows[2] == ["Yes", "Yes"]


def test_the_file_opens_cleanly_in_excel(tmp_path):
    """utf-8-sig, so accented names are not mojibake; no blank line between rows."""
    path = export.write_csv(
        [{"email": "josé.álvarez@example.com"}], tmp_path / "out.csv",
        configured=[{"key": "email", "heading": "Email"}],
    )
    raw = path.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf"), "no byte-order mark — Excel will mangle accents"
    assert b"\r\n\r\n" not in raw, "blank line between rows"
    assert "josé.álvarez@example.com" in path.read_text(encoding="utf-8-sig")


def test_the_export_is_written_where_it_is_asked_for(tmp_path):
    target = tmp_path / "nested" / "deeper" / "out.csv"
    assert export.write_csv(RESIDENTS, target).exists()


def test_the_suggested_filename_is_sortable():
    name = export.suggested_filename()
    assert name.startswith("residents-") and name.endswith(".csv")


# ---------------------------------------------------------------- the settings editor

@pytest.mark.parametrize("configured", [None, export.default_layout(), ["email"]])
def test_the_editor_round_trips_whatever_is_stored(app, configured):
    """What the editor writes back must mean the same as what it was given."""
    pytest.importorskip("PySide6")
    from alocity_link.gui.pages.settings import ExportColumnsEditor

    editor = ExportColumnsEditor()
    editor.set_value(configured)
    assert export.resolve_layout(editor.value()) == export.resolve_layout(configured)


def test_the_editor_lists_every_column_including_the_unticked_ones(app):
    """"Can I get the member number out?" is unanswerable if unticked columns are hidden."""
    pytest.importorskip("PySide6")
    from alocity_link.gui.pages.settings import ExportColumnsEditor

    editor = ExportColumnsEditor()
    editor.set_value(["email"])
    assert editor.table.rowCount() == len(export.COLUMNS)
    assert [entry["key"] for entry in editor.value()] == ["email"]
