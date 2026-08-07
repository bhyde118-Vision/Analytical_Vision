"""Turning a member number into a credential number, and into what a QR carries.

Williams Island's member number is six digits, always left-padded with zeros — 075235 —
with a single uppercase letter appended for a dependent: 075235A. Alocity's QR credentials
use a 36-bit card number, so something has to map one onto the other.

The exact bit layout Alocity expects has not been confirmed, so nothing here is hard-coded.
Every part of the mapping — the width in bits, whether a facility code is included and how
wide it is, how the dependent letter is folded in, and what the QR actually encodes — is a
setting. When Alocity confirms the layout, it is a configuration change and a regenerated
batch, not a code change and a rebuild.

The desktop application shows all the representations side by side (member number, decimal
card number, hex, binary, bits used) so the right one can be recognised at a glance and
checked against a reader.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from .logging_setup import get_logger
from .schema import get_value

logger = get_logger("credentials")

# Card-number composition
MODE_DIGITS_WITH_SUFFIX = "digits_with_suffix"
MODE_DIGITS_ONLY = "digits_only"
MODE_FACILITY_SHIFT = "facility_shift"

# What the QR image encodes
PAYLOAD_MEMBER_NUMBER = "member_number"
PAYLOAD_CARD_NUMBER = "card_number"
PAYLOAD_HEX = "hex"
PAYLOAD_TEMPLATE = "template"

DEFAULT_BITS = 36

_DIGITS = re.compile(r"\d+")


class CredentialError(ValueError):
    """The member number cannot be expressed in the configured credential format."""


@dataclass(frozen=True)
class Credential:
    """One resident's credential, in every representation that might be asked for."""

    member_number: str
    base_digits: int
    suffix: str
    suffix_index: int
    card_number: int
    bits: int
    facility_code: int | None = None
    facility_bits: int = 0
    mode: str = MODE_DIGITS_WITH_SUFFIX

    # ------------------------------------------------------------ representations
    @property
    def capacity(self) -> int:
        """The largest card number the configured width can hold."""
        return (1 << self.bits) - 1

    @property
    def fits(self) -> bool:
        return 0 <= self.card_number <= self.capacity

    @property
    def bits_used(self) -> int:
        return max(1, self.card_number.bit_length())

    def as_hex(self) -> str:
        """Zero-padded to the configured width — 36 bits is 9 hex digits."""
        width = (self.bits + 3) // 4
        return f"{self.card_number:0{width}X}"

    def as_binary(self, grouped: bool = True) -> str:
        raw = f"{self.card_number:0{self.bits}b}"
        if not grouped:
            return raw
        # Group from the right so the low-order bits line up when comparing readers.
        chunks = [raw[max(0, index - 4):index] for index in range(len(raw), 0, -4)]
        return " ".join(reversed([chunk for chunk in chunks if chunk]))

    def as_dict(self) -> dict[str, Any]:
        return {
            "member_number": self.member_number,
            "card_number": self.card_number,
            "hex": self.as_hex(),
            "binary": self.as_binary(),
            "bits": self.bits,
            "bits_used": self.bits_used,
            "facility_code": self.facility_code,
            "fits": self.fits,
            "mode": self.mode,
        }

    def payload(self, mode: str = PAYLOAD_MEMBER_NUMBER, template: str = "{member}") -> str:
        """What the QR image encodes."""
        if mode == PAYLOAD_CARD_NUMBER:
            return str(self.card_number)
        if mode == PAYLOAD_HEX:
            return self.as_hex()
        if mode == PAYLOAD_TEMPLATE:
            return template.format(
                member=self.member_number,
                card=self.card_number,
                hex=self.as_hex(),
                facility=self.facility_code if self.facility_code is not None else "",
                digits=self.base_digits,
                suffix=self.suffix,
            )
        return self.member_number


def suffix_index(suffix: str) -> int:
    """``""`` -> 0, ``A`` -> 1 … ``Z`` -> 26.

    A dependent shares the primary's number, so the letter has to survive into the card
    number — otherwise 075235 and 075235A would open the same door as the same credential.
    """
    if not suffix:
        return 0
    letter = suffix.strip().upper()[:1]
    if not letter.isalpha():
        return 0
    return ord(letter) - ord("A") + 1


def split_member_number(member_number: str) -> tuple[int, str]:
    """``075235A`` -> ``(75235, "A")``."""
    text = str(member_number or "").strip().upper()
    if not text:
        raise CredentialError("No member number was given.")

    suffix = ""
    if text[-1].isalpha():
        suffix = text[-1]
        text = text[:-1]

    digits = "".join(_DIGITS.findall(text))
    if not digits:
        raise CredentialError(f"'{member_number}' contains no digits to build a credential from.")
    return int(digits), suffix


def build_credential(
    member_number: str,
    *,
    bits: int = DEFAULT_BITS,
    mode: str = MODE_DIGITS_WITH_SUFFIX,
    facility_code: int | None = None,
    facility_bits: int = 8,
    pad_to: int = 6,
) -> Credential:
    """Compose the credential number for one member number."""
    base, suffix = split_member_number(member_number)
    index = suffix_index(suffix)
    normalized = f"{str(base).rjust(pad_to, '0')}{suffix}"

    if mode == MODE_DIGITS_ONLY:
        card = base
    elif mode == MODE_FACILITY_SHIFT:
        if facility_code is None:
            raise CredentialError(
                "The facility-shift layout needs a facility code; set member_number.facility_code."
            )
        member_bits = max(1, bits - facility_bits)
        value = base * 100 + index
        if value.bit_length() > member_bits:
            raise CredentialError(
                f"Member number {normalized} needs {value.bit_length()} bits but only "
                f"{member_bits} are left after a {facility_bits}-bit facility code."
            )
        card = (facility_code << member_bits) | value
    else:
        # The default: two decimal places carry the dependent letter, which keeps the
        # printed number readable — 075235A becomes 7523501.
        card = base * 100 + index

    credential = Credential(
        member_number=normalized,
        base_digits=base,
        suffix=suffix,
        suffix_index=index,
        card_number=card,
        bits=bits,
        facility_code=facility_code,
        facility_bits=facility_bits,
        mode=mode,
    )

    if not credential.fits:
        raise CredentialError(
            f"Card number {card} does not fit in {bits} bits (the maximum is "
            f"{credential.capacity}). Widen member_number.credential_bits, or use a layout "
            f"that leaves more room."
        )
    return credential


def credential_from_config(member_number: str, config: dict[str, Any]) -> Credential:
    """Build a credential using the installation's configured layout."""
    facility_raw = str(get_value(config, "member_number.facility_code", "") or "").strip()
    facility_code = int(facility_raw) if facility_raw.isdigit() else None

    return build_credential(
        member_number,
        bits=int(get_value(config, "member_number.credential_bits", DEFAULT_BITS) or DEFAULT_BITS),
        mode=str(get_value(config, "member_number.card_number_mode", MODE_DIGITS_WITH_SUFFIX)),
        facility_code=facility_code,
        facility_bits=int(get_value(config, "member_number.facility_bits", 8) or 8),
        pad_to=int(get_value(config, "member_number.pad_to_length", 6) or 6),
    )


def payload_from_config(member_number: str, config: dict[str, Any]) -> str:
    """What this installation's QR images encode for a given member number."""
    credential = credential_from_config(member_number, config)
    return credential.payload(
        mode=str(get_value(config, "member_number.qr_payload", PAYLOAD_MEMBER_NUMBER)),
        template=str(get_value(config, "member_number.qr_payload_template", "{member}") or "{member}"),
    )


def describe_layout(config: dict[str, Any]) -> str:
    """A one-line description of the configured layout, for the interface and the log."""
    bits = int(get_value(config, "member_number.credential_bits", DEFAULT_BITS) or DEFAULT_BITS)
    mode = str(get_value(config, "member_number.card_number_mode", MODE_DIGITS_WITH_SUFFIX))
    payload = str(get_value(config, "member_number.qr_payload", PAYLOAD_MEMBER_NUMBER))
    facility = str(get_value(config, "member_number.facility_code", "") or "").strip()

    layout = {
        MODE_DIGITS_ONLY: "the member digits alone",
        MODE_FACILITY_SHIFT: f"facility code {facility or '(unset)'} shifted above the member digits",
    }.get(mode, "the member digits with the dependent letter in the last two places")

    encodes = {
        PAYLOAD_CARD_NUMBER: "the decimal card number",
        PAYLOAD_HEX: "the card number in hex",
        PAYLOAD_TEMPLATE: "a custom template",
    }.get(payload, "the member number as plain text")

    return f"{bits}-bit card number from {layout}; the QR encodes {encodes}."
