"""Member-number QR credentials.

The format is settled: six digits, always left-padded with zeros — 075235 — and a
dependent shares the primary's number with a single uppercase letter appended directly,
with no space or separator: 075235A, 075235B. The QR encodes that string as plain text,
with no URL wrapper and no prefix, so a scan returns exactly ``075235`` or ``075235A``.

Reading, validating and rendering are built here. Whether the number is also *sent* to
Alocity depends on one configuration value — the field name on Create User — which is the
only part still waiting on an answer from Alocity (spec v5 open item #7).
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence

from . import paths
from .errors import AlocityLinkError
from .logging_setup import get_logger
from .models import VendorRecord
from .schema import get_value

logger = get_logger("qr")

QR_AVAILABLE = True
try:  # pragma: no cover - import guard
    import qrcode
    from qrcode.constants import ERROR_CORRECT_M
except ImportError:  # pragma: no cover
    QR_AVAILABLE = False


@dataclass(frozen=True)
class QrResult:
    member_number: str
    path: Path
    label: str = ""


def render_qr_image(text: str, *, box_size: int = 8, border: int = 2):
    """Render one QR as a PIL image. Raises if the QR library is unavailable."""
    if not QR_AVAILABLE:  # pragma: no cover - packaging guard
        raise AlocityLinkError(
            "QR generation needs the 'qrcode' package, which is not installed in this build."
        )
    code = qrcode.QRCode(version=None, error_correction=ERROR_CORRECT_M,
                         box_size=box_size, border=border)
    code.add_data(text)
    code.make(fit=True)
    return code.make_image(fill_color="black", back_color="white").convert("RGB")


def render_qr_png(text: str) -> bytes:
    """One QR as PNG bytes — used by the desktop application's preview."""
    import io

    buffer = io.BytesIO()
    render_qr_image(text).save(buffer, format="PNG")
    return buffer.getvalue()


def save_qr(text: str, target: str | Path, *, label: str = "") -> Path:
    """Write one QR to disk, with an optional caption printed beneath it."""
    from PIL import Image, ImageDraw

    image = render_qr_image(text)
    caption = label or text

    if caption:
        padding = 28
        canvas = Image.new("RGB", (image.width, image.height + padding), "white")
        canvas.paste(image, (0, 0))
        draw = ImageDraw.Draw(canvas)
        try:
            text_width = draw.textlength(caption)
        except Exception:  # pragma: no cover - very old Pillow
            text_width = len(caption) * 6
        draw.text(((canvas.width - text_width) / 2, image.height + 6), caption, fill="black")
        image = canvas

    path = Path(target)
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, format="PNG")
    return path


def batch_generate(
    entries: Sequence[tuple[str, str]],
    folder: str | Path | None = None,
) -> list[QrResult]:
    """Generate a QR per ``(member_number, label)`` pair. Returns what was written."""
    output = Path(folder) if folder else paths.exports_dir() / "qr"
    output.mkdir(parents=True, exist_ok=True)

    results: list[QrResult] = []
    for payload, label in entries:
        if not payload:
            continue
        # Name the file after the label when there is one — a folder of card numbers is
        # useless to whoever has to hand the right code to the right resident.
        stem = (label or payload).split("·")[0].strip() or payload
        safe = "".join(character for character in stem if character.isalnum()) or "credential"
        path = save_qr(payload, output / f"{safe}.png", label=label or payload)
        results.append(QrResult(member_number=payload, path=path, label=label))

    logger.info("Generated %d QR credential(s) into %s.", len(results), output)
    return results


def entries_from_records(
    records: Iterable[VendorRecord],
    config: dict[str, Any] | None = None,
) -> list[tuple[str, str]]:
    """``(payload, label)`` per resident who has a member number.

    The payload is what the QR encodes, which is a configured choice — the member number
    itself, the derived card number, its hex form, or a template. The label printed under
    the code is always the human-readable member number, so a printed sheet stays sortable
    by the number staff actually use.
    """
    entries: list[tuple[str, str]] = []
    for record in records:
        if not record.member_number:
            continue
        entries.append((
            payload_for(record.member_number, config),
            f"{record.member_number} · {record.display_name}",
        ))
    return entries


def payload_for(member_number: str, config: dict[str, Any] | None = None) -> str:
    """What a QR should encode for one member number, given the configured layout."""
    if not config:
        return member_number
    from .credentials import CredentialError, payload_from_config

    try:
        return payload_from_config(member_number, config)
    except CredentialError as exc:
        logger.warning("Falling back to the plain member number for %s: %s", member_number, exc)
        return member_number


def entries_for(member_numbers: Iterable[str], config: dict[str, Any] | None = None) -> list[tuple[str, str]]:
    """``(payload, label)`` for a list of member numbers typed or pasted by hand."""
    return [
        (payload_for(number, config), number)
        for number in (str(value).strip() for value in member_numbers)
        if number
    ]


def contact_sheet(results: Sequence[QrResult], target: str | Path, *, columns: int = 4) -> Path:
    """Lay the generated codes out on a single printable PNG sheet."""
    from PIL import Image

    if not results:
        raise ValueError("There is nothing to lay out — generate some codes first.")

    tiles = [Image.open(result.path) for result in results]
    tile_width = max(tile.width for tile in tiles)
    tile_height = max(tile.height for tile in tiles)
    rows = (len(tiles) + columns - 1) // columns

    sheet = Image.new("RGB", (columns * tile_width + 40, rows * tile_height + 40), "white")
    for index, tile in enumerate(tiles):
        row, column = divmod(index, columns)
        sheet.paste(tile, (20 + column * tile_width, 20 + row * tile_height))

    path = Path(target)
    path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(path, format="PNG")
    return path


def export_csv(results: Sequence[QrResult], target: str | Path) -> Path:
    """A manifest of what was generated, for whoever prints or distributes them."""
    path = Path(target)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["member_number", "label", "file"])
        for result in results:
            writer.writerow([result.member_number, result.label, result.path.name])
    return path


def output_folder(config: dict[str, Any]) -> Path:
    return paths.resolve_under_root(
        str(get_value(config, "member_number.qr_output_folder", "./exports/qr") or "./exports/qr")
    )
