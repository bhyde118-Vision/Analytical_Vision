"""Member number to 36-bit credential, in every configured layout."""

from __future__ import annotations

import pytest

from alocity_link.credentials import (
    DEFAULT_BITS,
    MODE_DIGITS_ONLY,
    MODE_DIGITS_WITH_SUFFIX,
    MODE_FACILITY_SHIFT,
    PAYLOAD_CARD_NUMBER,
    PAYLOAD_HEX,
    PAYLOAD_MEMBER_NUMBER,
    PAYLOAD_TEMPLATE,
    CredentialError,
    build_credential,
    credential_from_config,
    describe_layout,
    payload_from_config,
    split_member_number,
    suffix_index,
)
from alocity_link.schema import set_value


# ------------------------------------------------------------------- parsing

@pytest.mark.parametrize(
    "raw,expected",
    [("075235", (75235, "")), ("075235A", (75235, "A")), ("75235b", (75235, "B")), ("0", (0, ""))],
)
def test_member_numbers_split_into_digits_and_suffix(raw, expected):
    assert split_member_number(raw) == expected


@pytest.mark.parametrize("raw", ["", None, "   ", "ABC"])
def test_unusable_member_numbers_are_rejected(raw):
    with pytest.raises(CredentialError):
        split_member_number(raw)


@pytest.mark.parametrize("suffix,index", [("", 0), ("A", 1), ("B", 2), ("Z", 26), ("a", 1)])
def test_suffix_index(suffix, index):
    assert suffix_index(suffix) == index


# --------------------------------------------------------------------- layout

def test_the_default_layout_keeps_the_number_readable():
    credential = build_credential("075235")
    assert credential.card_number == 7523500
    assert credential.member_number == "075235"
    assert credential.bits == DEFAULT_BITS


def test_a_dependent_gets_a_different_credential_from_the_primary():
    """Otherwise 075235 and 075235A would open a door as the same credential."""
    primary = build_credential("075235")
    first = build_credential("075235A")
    second = build_credential("075235B")

    assert primary.card_number != first.card_number != second.card_number
    assert first.card_number == 7523501
    assert second.card_number == 7523502


def test_digits_only_deliberately_shares_a_number():
    assert build_credential("075235A", mode=MODE_DIGITS_ONLY).card_number == 75235
    assert build_credential("075235", mode=MODE_DIGITS_ONLY).card_number == 75235


def test_facility_shift_places_the_code_above_the_member_digits():
    credential = build_credential(
        "075235A", mode=MODE_FACILITY_SHIFT, facility_code=42, facility_bits=8, bits=36
    )
    member_bits = 36 - 8
    assert credential.card_number >> member_bits == 42
    assert credential.card_number & ((1 << member_bits) - 1) == 7523501


def test_facility_shift_needs_a_facility_code():
    with pytest.raises(CredentialError):
        build_credential("075235", mode=MODE_FACILITY_SHIFT, facility_code=None)


def test_a_number_too_wide_for_the_credential_is_reported_not_truncated():
    with pytest.raises(CredentialError) as excinfo:
        build_credential("075235", bits=16)
    assert "does not fit in 16 bits" in str(excinfo.value)


def test_facility_shift_reports_when_the_member_half_is_too_narrow():
    with pytest.raises(CredentialError) as excinfo:
        build_credential("999999A", mode=MODE_FACILITY_SHIFT, facility_code=1,
                         facility_bits=30, bits=36)
    assert "are left after a 30-bit facility code" in str(excinfo.value)


def test_every_member_number_in_the_range_fits_36_bits():
    """6 digits plus a letter is the whole address space Williams Island uses."""
    for number in ("000000", "000001A", "999999", "999999Z"):
        assert build_credential(number).fits


# ------------------------------------------------------------ representations

def test_hex_is_padded_to_the_credential_width():
    credential = build_credential("075235")
    assert credential.as_hex() == "00072CCAC"      # 36 bits -> 9 hex digits
    assert int(credential.as_hex(), 16) == credential.card_number
    assert len(credential.as_hex()) == 9


def test_binary_is_padded_and_grouped():
    credential = build_credential("075235")
    binary = credential.as_binary()
    assert binary.replace(" ", "").__len__() == 36
    assert " " in binary


def test_bits_used_is_reported_for_checking_against_a_reader():
    credential = build_credential("075235")
    assert 0 < credential.bits_used <= credential.bits
    assert credential.as_dict()["bits_used"] == credential.bits_used


# ------------------------------------------------------------------ payloads

def test_payload_modes():
    credential = build_credential("075235A")

    assert credential.payload(PAYLOAD_MEMBER_NUMBER) == "075235A"
    assert credential.payload(PAYLOAD_CARD_NUMBER) == "7523501"
    assert credential.payload(PAYLOAD_HEX) == credential.as_hex()
    assert credential.payload(PAYLOAD_TEMPLATE, "WI-{member}-{card}") == "WI-075235A-7523501"


def test_the_template_exposes_every_part():
    credential = build_credential("075235A", mode=MODE_FACILITY_SHIFT, facility_code=7)
    rendered = credential.payload(PAYLOAD_TEMPLATE, "{facility}/{digits}/{suffix}/{hex}")
    assert rendered.startswith("7/75235/A/")


# ----------------------------------------------------------- from config

def test_configuration_drives_the_layout(config):
    set_value(config, "member_number.credential_bits", 36)
    set_value(config, "member_number.card_number_mode", MODE_DIGITS_WITH_SUFFIX)

    credential = credential_from_config("075235A", config)
    assert credential.card_number == 7523501
    assert payload_from_config("075235A", config) == "075235A"

    set_value(config, "member_number.qr_payload", PAYLOAD_CARD_NUMBER)
    assert payload_from_config("075235A", config) == "7523501"


def test_a_facility_code_is_read_from_configuration(config):
    set_value(config, "member_number.card_number_mode", MODE_FACILITY_SHIFT)
    set_value(config, "member_number.facility_code", "42")

    assert credential_from_config("075235", config).facility_code == 42


def test_the_layout_describes_itself(config):
    description = describe_layout(config)
    assert "36-bit" in description
    assert "plain text" in description

    set_value(config, "member_number.qr_payload", PAYLOAD_HEX)
    assert "hex" in describe_layout(config)
