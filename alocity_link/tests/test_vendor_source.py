"""Ingestion: phone normalization, column mapping, and the rules for setting rows aside."""

from __future__ import annotations

import pytest

from alocity_link.errors import VendorSourceError
from alocity_link.schema import set_value
from alocity_link.vendor_source import (
    normalize_email,
    normalize_member_number,
    normalize_phone,
    parse_export,
    source_from_config,
)


# ------------------------------------------------------------------ normalization

@pytest.mark.parametrize(
    "raw,expected",
    [
        ("954-893-2884", "+19548932884"),
        ("(954) 893-2885", "+19548932885"),
        ("9545550143", "+19545550143"),
        ("+1 954 555 0177", "+19545550177"),
        ("1-954-555-0152", "+19545550152"),
        ("954.555.0164 x204", "+19545550164"),
        ("  954 555 0164  ", "+19545550164"),
        ("+44 20 7946 0958", "+442079460958"),
    ],
)
def test_phone_normalizes_to_e164(raw, expected):
    """Alocity's validator accepts E.164 only; the dashed NANP form is rejected."""
    assert normalize_phone(raw) == expected


@pytest.mark.parametrize("raw", ["", None, "555-0100", "n/a", "12345", "-"])
def test_unusable_phones_are_rejected(raw):
    assert normalize_phone(raw) is None


def test_phone_honours_a_different_country_code():
    assert normalize_phone("20 7946 0958", "44") == "+442079460958"


def test_email_is_trimmed_and_lowercased():
    assert normalize_email("  Jane.DOE@Example.COM ") == "jane.doe@example.com"


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("75235", "075235"),
        ("075235", "075235"),
        ("075235A", "075235A"),
        ("75235a", "075235A"),
        ("", None),
        ("abc", None),
    ],
)
def test_member_number_format(raw, expected):
    assert normalize_member_number(raw) == expected


def test_member_number_rejects_values_outside_the_pattern():
    assert normalize_member_number("1234567") is None


# ------------------------------------------------------------------------ parsing

def test_parse_produces_clean_records(config, sample_csv):
    result = parse_export(sample_csv, config, filename="export.csv")

    assert [record.email for record in result.records] == [
        "jane.doe@example.com",
        "michael.doe@example.com",
        "sofia.alvarez@example.com",
    ]
    assert result.records[0].phone == "+19548932884"
    assert result.records[2].email == "sofia.alvarez@example.com"  # lower-cased


def test_parse_sets_aside_unusable_rows_with_reasons(config, sample_csv):
    result = parse_export(sample_csv, config, filename="export.csv")
    reasons = {row.row_number: row.reason for row in result.skipped}

    assert reasons[5] == "no email address"
    assert "no last name" in reasons[6]
    assert "phone number is not usable" in reasons[7]


def test_a_single_bad_row_never_stops_the_file(config, sample_csv):
    result = parse_export(sample_csv, config, filename="export.csv")
    assert len(result.records) == 3
    assert len(result.skipped) == 3


def test_duplicate_emails_within_one_file_are_set_aside(config):
    csv_text = (
        "given name,surname,email addr,phone\n"
        "Jane,Doe,jane@example.com,9545550143\n"
        "Jane,Doe,JANE@example.com,9545550144\n"
    )
    result = parse_export(csv_text, config, filename="dupes.csv")
    assert len(result.records) == 1
    assert "duplicate email" in result.skipped[0].reason


def test_byte_order_mark_does_not_break_the_first_header(config):
    """Excel-exported CSVs carry a BOM; without utf-8-sig the first column would not match."""
    data = ("﻿" + "given name,surname,email addr,phone\n"
            "Jane,Doe,jane@example.com,9545550143\n").encode("utf-8-sig")
    result = parse_export(data, config, filename="bom.csv")
    assert len(result.records) == 1


def test_semicolon_delimiter_is_detected(config):
    csv_text = (
        "given name;surname;email addr;phone\n"
        "Jane;Doe;jane@example.com;9545550143\n"
    )
    result = parse_export(csv_text, config, filename="semi.csv")
    assert len(result.records) == 1


def test_missing_mapped_column_stops_the_run_and_names_the_headers(config):
    csv_text = "first,last,mail,tel\nJane,Doe,jane@example.com,9545550143\n"
    with pytest.raises(VendorSourceError) as excinfo:
        parse_export(csv_text, config, filename="wrong.csv")

    message = str(excinfo.value)
    assert "column_map" in message
    assert "first, last, mail, tel" in message


def test_column_map_is_case_insensitive(config):
    csv_text = "GIVEN NAME,Surname,Email Addr,PHONE\nJane,Doe,jane@example.com,9545550143\n"
    assert len(parse_export(csv_text, config, filename="case.csv").records) == 1


def test_unmapped_columns_are_discarded(config, sample_csv):
    """Everything else in the export, including the alternate phone, goes no further."""
    result = parse_export(sample_csv, config, filename="export.csv")
    record = result.records[0]
    assert record.phone == "+19548932884"           # not the alt.phone value
    assert not hasattr(record, "alt_phone")
    body = record.to_create_user_body()
    assert set(body) == {"email", "firstName", "lastName", "phoneNumber", "localeISO2"}


def test_member_number_is_read_only_when_enabled(config, sample_csv):
    set_value(config, "member_number.enabled", True)
    config["vendor_source"]["column_map"]["member#"] = "member_number"

    result = parse_export(sample_csv, config, filename="export.csv")
    assert result.records[0].member_number == "052634"
    assert result.records[1].member_number == "052634A"


def test_member_number_reaches_create_user_only_when_a_field_is_named(config, sample_csv):
    set_value(config, "member_number.enabled", True)
    config["vendor_source"]["column_map"]["member#"] = "member_number"
    record = parse_export(sample_csv, config, filename="export.csv").records[0]

    assert "externalId" not in record.to_create_user_body()
    assert record.to_create_user_body(member_field="externalId")["externalId"] == "052634"


def test_phone_can_be_made_optional(config, sample_csv):
    set_value(config, "vendor_source.require_phone", False)
    result = parse_export(sample_csv, config, filename="export.csv")
    assert any(record.email == "hans.weber@example.com" for record in result.records)


def test_empty_file_is_rejected(config):
    with pytest.raises(VendorSourceError):
        parse_export("   ", config, filename="empty.csv")


# ------------------------------------------------------------------- local folder

def test_local_folder_lists_matching_files_newest_first(config, export_file, home, sample_csv):
    older = home / "sample_data" / "WI_EXPORT_20260805.csv"
    older.write_text(sample_csv, encoding="utf-8")
    import os
    import time

    os.utime(older, (time.time() - 3600, time.time() - 3600))

    source = source_from_config(config)
    files = source.list_files("*.csv")
    assert [file.name for file in files][0] == export_file.name
    assert len(files) == 2


def test_local_folder_ignores_other_extensions(config, export_file, home):
    (home / "sample_data" / "notes.txt").write_text("ignore me", encoding="utf-8")
    assert len(source_from_config(config).list_files("*.csv")) == 1


def test_missing_folder_reports_the_path(config, home):
    set_value(config, "vendor_source.local_folder", "./nowhere")
    with pytest.raises(VendorSourceError) as excinfo:
        source_from_config(config).list_files("*.csv")
    assert "nowhere" in str(excinfo.value)


def test_archiving_moves_the_processed_file(config, export_file, home):
    set_value(config, "vendor_source.archive_processed_files", True)
    source = source_from_config(config)
    source.after_processed(export_file.name)

    assert not export_file.exists()
    assert list((home / "sample_data" / "archive").glob("*.csv"))


def test_ftp_source_is_built_from_config(config):
    set_value(config, "vendor_source.mode", "sftp")
    set_value(config, "vendor_source.ftp.host", "sftp.vendor.test")
    set_value(config, "vendor_source.ftp.port", 22)
    source = source_from_config(config)
    assert "sftp.vendor.test" in source.description


def test_an_export_without_a_member_column_still_parses(config, home):
    """Reading the member number is on by default. That must never break an export.

    The setting means "capture it if the export carries one". An earlier version treated a
    mapped-but-absent member column as a missing required column, which meant turning
    capture on by default would have made every export without one fail outright — far
    worse than not capturing at all.
    """
    from alocity_link.schema import set_value

    set_value(config, "member_number.enabled", True)
    csv_text = "given name,surname,email addr,phone\nJane,Doe,jane@example.com,954-555-0100\n"

    result = parse_export(csv_text.encode("utf-8"), config, filename="no-member.csv")

    assert len(result.records) == 1
    assert result.records[0].email == "jane@example.com"
    assert result.records[0].member_number is None


def test_a_member_column_that_is_present_is_captured(config, home):
    from alocity_link.schema import set_value

    set_value(config, "member_number.enabled", True)
    csv_text = (
        "member#,given name,surname,email addr,phone\n"
        "075235,Jane,Doe,jane@example.com,954-555-0100\n"
    )

    result = parse_export(csv_text.encode("utf-8"), config, filename="with-member.csv")

    assert result.records[0].member_number == "075235"


def test_a_genuinely_required_column_is_still_a_hard_error(config, home):
    """The forgiveness above is for the member number only."""
    csv_text = "given name,surname,phone\nJane,Doe,954-555-0100\n"

    with pytest.raises(VendorSourceError) as caught:
        parse_export(csv_text.encode("utf-8"), config, filename="no-email.csv")

    assert "email" in str(caught.value)
