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
        raise RuntimeError(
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
    for member_number, label in entries:
        if not member_number:
            continue
        safe = "".join(character for character in member_number if character.isalnum())
        path = save_qr(member_number, output / f"{safe}.png", label=label or member_number)
        results.append(QrResult(member_number=member_number, path=path, label=label))

    logger.info("Generated %d QR credential(s) into %s.", len(results), output)
    return results


def entries_from_records(records: Iterable[VendorRecord]) -> list[tuple[str, str]]:
    return [
        (record.member_number, f"{record.member_number} · {record.display_name}")
        for record in records
        if record.member_number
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
