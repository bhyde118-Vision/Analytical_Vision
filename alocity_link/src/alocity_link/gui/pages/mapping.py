"""The column mapping screen — which column in the file is which resident detail.

Every other screen can be right and this one wrong, and the result is a service that runs
perfectly and creates nobody. So it is deliberately the plainest screen in the product: the
real columns from the real file down the left, plain English on the right — "surname" is
the **Last name**, "email addr" is the **Email address** — with actual values from the file
in between so there is nothing to guess at.

Underneath it shows exactly what Alocity would receive for the first few residents, which
is the only proof that the mapping is right.
"""

from __future__ import annotations

import json
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...schema import get_value, set_value
from ..context import AppContext
from ..engine_bridge import Task
from ..theme import colours
from ..widgets import Banner, card, section_title

#: Internal field -> what a person calls it. The order is the order they are listed in.
FRIENDLY = (
    ("first_name", "First name", "Given name / forename — shown on the Alocity record"),
    ("last_name", "Last name", "Surname / family name"),
    ("email", "Email address", "The identity key — this is what decides whether a resident already exists"),
    ("phone", "Phone number", "Normalized to +1XXXXXXXXXX on the way in; used if the invite goes by text"),
    ("member_number", "Member number", "Six digits, letter for a dependent — used for QR credentials"),
    ("", "Not used", "Discarded when the file is read; never leaves the property"),
)

REQUIRED = ("first_name", "last_name", "email", "phone")


class MappingPage(QWidget):
    title = "Column mapping"
    subtitle = "Which column in your file is which resident detail"

    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.context = context
        self._headers: list[str] = []
        self._samples: dict[str, list[str]] = {}
        #: The bytes of the export we already read, so changing a mapping never fetches it
        #: again — over FTP that would be a full download on every click.
        self._raw: bytes | None = None
        self._raw_filename: str = ""
        self._combos: dict[str, QComboBox] = {}
        self._dirty = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll)

        body = QWidget()
        scroll.setWidget(body)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(22, 18, 22, 22)
        layout.setSpacing(14)

        self.banner = Banner()
        layout.addWidget(self.banner)
        layout.addWidget(self._build_mapping_card())
        layout.addWidget(self._build_preview_card())
        layout.addWidget(self._build_footer())
        layout.addStretch(1)

        context.config_changed.connect(lambda _config: self.load())
        self.load()
        self.read_export()

    # ------------------------------------------------------------------ layout
    def _build_mapping_card(self) -> QWidget:
        frame, layout = card()

        header = QHBoxLayout()
        header.addWidget(section_title(
            "Your file's columns",
            "Read straight from the newest export at the vendor feed. Set each one to what "
            "it actually contains — anything left as “Not used” is discarded when the file "
            "is read and never leaves the property.",
        ), 1)

        self.read_button = QPushButton("Read the newest export")
        self.read_button.clicked.connect(self.read_export)
        self.detect_button = QPushButton("Detect automatically")
        self.detect_button.setObjectName("Primary")
        self.detect_button.clicked.connect(self.detect)
        header.addWidget(self.detect_button, 0, Qt.AlignTop)
        header.addWidget(self.read_button, 0, Qt.AlignTop)
        layout.addLayout(header)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels([
            "Column in your file", "What is actually in it", "What it is",
        ])
        header_view = self.table.horizontalHeader()
        header_view.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header_view.setSectionResizeMode(1, QHeaderView.Stretch)
        header_view.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        self.table.setMinimumHeight(260)
        layout.addWidget(self.table)

        self.coverage = QLabel("")
        self.coverage.setWordWrap(True)
        layout.addWidget(self.coverage)
        return frame

    def _build_preview_card(self) -> QWidget:
        frame, layout = card()
        layout.addWidget(section_title(
            "What Alocity would receive",
            "The first few residents exactly as this mapping would send them — four fields "
            "and nothing else. If these look right, the mapping is right.",
        ))

        self.preview = QTableWidget(0, 4)
        self.preview.setHorizontalHeaderLabels(["First name", "Last name", "Email address", "Phone"])
        for index in range(4):
            self.preview.horizontalHeader().setSectionResizeMode(index, QHeaderView.Stretch)
        self.preview.verticalHeader().setVisible(False)
        self.preview.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.preview.setMinimumHeight(170)
        layout.addWidget(self.preview)

        self.preview_note = QLabel("")
        self.preview_note.setObjectName("Muted")
        self.preview_note.setWordWrap(True)
        layout.addWidget(self.preview_note)
        return frame

    def _build_footer(self) -> QWidget:
        holder = QWidget()
        holder.setObjectName("Transparent")
        layout = QHBoxLayout(holder)
        layout.setContentsMargins(0, 0, 0, 0)

        self.status = QLabel("")
        self.status.setObjectName("Muted")
        layout.addWidget(self.status, 1)

        revert = QPushButton("Revert")
        revert.clicked.connect(self.load)
        self.save_button = QPushButton("Save the mapping")
        self.save_button.setObjectName("Primary")
        self.save_button.clicked.connect(self.save)
        layout.addWidget(revert)
        layout.addWidget(self.save_button)
        return holder

    # -------------------------------------------------------------------- data
    def current_map(self) -> dict[str, str]:
        """The mapping as the table currently shows it."""
        mapping: dict[str, str] = {}
        for header, combo in self._combos.items():
            internal = combo.currentData()
            if internal:
                mapping[header] = internal
        return mapping

    def load(self) -> None:
        """Draw the table from the saved mapping, adding rows for unknown columns."""
        saved = dict(get_value(self.context.config, "vendor_source.column_map", {}) or {})
        headers = list(self._headers)
        for header in saved:
            if header not in headers:
                headers.append(header)

        self.table.setRowCount(0)
        self._combos.clear()

        lowered = {key.strip().lower(): value for key, value in saved.items()}
        for header in headers:
            self._add_row(header, lowered.get(header.strip().lower(), ""))

        self._dirty = False
        self._refresh_coverage()

    def _add_row(self, header: str, internal: str) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)

        name = QTableWidgetItem(header)
        name.setToolTip(header)
        self.table.setItem(row, 0, name)

        samples = self._samples.get(header.strip().lower(), [])
        sample_text = "   ·   ".join(samples) if samples else "(read the export to see values)"
        sample = QTableWidgetItem(sample_text)
        sample.setForeground(_brush(colours(self.context.theme)["text_muted"]))
        self.table.setItem(row, 1, sample)

        combo = QComboBox()
        for value, label, help_text in FRIENDLY:
            combo.addItem(label, value)
            combo.setItemData(combo.count() - 1, help_text, Qt.ToolTipRole)
        index = combo.findData(internal or "")
        combo.setCurrentIndex(index if index >= 0 else combo.findData(""))
        combo.currentIndexChanged.connect(self._on_changed)
        combo.setMinimumWidth(210)
        self.table.setCellWidget(row, 2, combo)
        self._combos[header] = combo

    def _on_changed(self) -> None:
        self._dirty = True
        self._refresh_coverage()
        self._refresh_preview()

    def _refresh_coverage(self) -> None:
        palette = colours(self.context.theme)
        mapping = self.current_map()
        assigned = list(mapping.values())
        missing = [name for name in REQUIRED if name not in assigned]
        duplicates = sorted({name for name in assigned if assigned.count(name) > 1})

        friendly = {value: label for value, label, _help in FRIENDLY}

        if duplicates:
            self.coverage.setText(
                "Two columns are set to the same thing: "
                + ", ".join(friendly.get(name, name) for name in duplicates)
                + ". Only one of them will be used."
            )
            self.coverage.setStyleSheet(f"color: {palette['danger']};")
            self.save_button.setEnabled(False)
        elif missing:
            self.coverage.setText(
                "Still to identify: " + ", ".join(friendly.get(name, name) for name in missing)
                + ". Every resident needs all four before anyone can be created."
            )
            self.coverage.setStyleSheet(f"color: {palette['warning']};")
            self.save_button.setEnabled(False)
        else:
            extra = " Member numbers are being read too." if "member_number" in assigned else ""
            self.coverage.setText(f"All four required details are identified.{extra}")
            self.coverage.setStyleSheet(f"color: {palette['success']};")
            self.save_button.setEnabled(True)

        self.status.setText("Unsaved changes" if self._dirty else "Saved")

    # -------------------------------------------------------------- the export
    def read_export(self) -> None:
        self.read_button.setEnabled(False)
        self.banner.set_text("Reading the newest export from the vendor feed…", "info")
        config = self.context.config

        def work() -> dict[str, Any]:
            from ...errors import VendorSourceError
            from ...vendor_source import detect_delimiter, source_from_config

            source = source_from_config(config)
            pattern = str(get_value(config, "vendor_source.file_pattern", "*.csv"))
            files = source.list_files(pattern)
            if not files:
                raise VendorSourceError(
                    f"Nothing at {source.description} matches {pattern}. Check the Vendor feed page."
                )

            newest = files[0]
            data = source.read_file(newest.name)
            encoding = str(get_value(config, "vendor_source.encoding", "utf-8-sig"))
            text = data.decode(encoding, errors="replace") if isinstance(data, bytes) else data
            text = text.lstrip("﻿")

            import csv
            import io

            delimiter = detect_delimiter(text, str(get_value(config, "vendor_source.delimiter", "auto")))
            reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
            headers = [str(name or "").strip() for name in (reader.fieldnames or [])]

            samples: dict[str, list[str]] = {header.lower(): [] for header in headers}
            for row_index, row in enumerate(reader):
                if row_index >= 3:
                    break
                for header in headers:
                    value = str(row.get(header) or "").strip()
                    if value:
                        samples[header.lower()].append(value)

            return {
                "file": newest.name, "headers": headers, "samples": samples,
                "count": len(files), "raw": data,
            }

        Task.submit(work, self._export_read, self._export_failed)

    def _export_read(self, result: dict[str, Any]) -> None:
        self.read_button.setEnabled(True)
        self._headers = result["headers"]
        self._samples = result["samples"]
        self._raw = result.get("raw")
        self._raw_filename = str(result.get("file") or "")
        self.banner.set_text(
            f"Read {result['file']} — {len(self._headers)} column(s). The values beside each "
            f"column come straight out of that file.",
            "success",
        )
        self.load()
        self._refresh_preview()

    def _export_failed(self, message: str) -> None:
        self.read_button.setEnabled(True)
        self.banner.set_text(
            f"{message} You can still set the mapping by hand below.", "warning"
        )

    def detect(self) -> None:
        """Propose a mapping from the headers, then let a person confirm it."""
        from ...vendor_source import suggest_column_map

        if not self._headers:
            self.banner.set_text("Read the export first — detection works from its real headers.", "warning")
            return

        suggestion = suggest_column_map(self._headers)
        if not suggestion:
            self.banner.set_text(
                "None of these column names could be matched automatically. Set them by hand — "
                "the values beside each one should make it obvious.",
                "warning",
            )
            return

        lowered = {key.strip().lower(): value for key, value in suggestion.items()}
        for header, combo in self._combos.items():
            internal = lowered.get(header.strip().lower(), "")
            index = combo.findData(internal)
            combo.setCurrentIndex(index if index >= 0 else combo.findData(""))

        friendly = {value: label for value, label, _help in FRIENDLY}
        self.banner.set_text(
            "Proposed: "
            + ",  ".join(f"{header} = {friendly.get(internal, internal)}"
                         for header, internal in suggestion.items())
            + ".  Check the preview below, then save.",
            "info",
        )
        self._on_changed()

    def _refresh_preview(self) -> None:
        mapping = self.current_map()
        if not self._headers or not mapping or self._raw is None:
            return

        probe = json.loads(json.dumps(
            {key: value for key, value in self.context.config.items() if not key.startswith("_")}
        ))
        set_value(probe, "vendor_source.column_map", mapping)
        config = probe

        raw = self._raw
        filename = self._raw_filename

        def work() -> dict[str, Any]:
            from ...vendor_source import parse_export

            parsed = parse_export(raw, config, filename=filename)
            return {
                "records": [record.to_create_user_body() for record in parsed.records[:6]],
                "usable": len(parsed.records),
                "skipped": [f"row {row.row_number}: {row.reason}" for row in parsed.skipped[:4]],
                "skipped_total": len(parsed.skipped),
            }

        Task.submit(work, self._preview_ready, self._preview_failed)

    def _preview_ready(self, result: dict[str, Any]) -> None:
        self.preview.setRowCount(0)
        for body in result.get("records", []):
            row = self.preview.rowCount()
            self.preview.insertRow(row)
            for column, key in enumerate(("firstName", "lastName", "email", "phoneNumber")):
                self.preview.setItem(row, column, QTableWidgetItem(str(body.get(key, ""))))

        palette = colours(self.context.theme)
        usable = result.get("usable", 0)
        skipped = result.get("skipped_total", 0)
        note = f"{usable} usable resident(s) from this file, {skipped} row(s) set aside."
        if result.get("skipped"):
            note += "  " + "; ".join(result["skipped"])
        self.preview_note.setText(note)
        self.preview_note.setStyleSheet(
            f"color: {palette['success'] if usable else palette['danger']};"
        )

    def _preview_failed(self, message: str) -> None:
        self.preview.setRowCount(0)
        self.preview_note.setText(
            f"{message}  —  usually a column that has not been identified yet."
        )
        self.preview_note.setStyleSheet(f"color: {colours(self.context.theme)['warning']};")

    # ------------------------------------------------------------------- save
    def save(self) -> None:
        config = json.loads(json.dumps(
            {key: value for key, value in self.context.config.items() if not key.startswith("_")}
        ))
        mapping = self.current_map()
        set_value(config, "vendor_source.column_map", mapping)
        set_value(config, "member_number.enabled", "member_number" in mapping.values())

        self.context.apply(config, persist=True)
        self._dirty = False
        self._refresh_coverage()
        self.context.toast(
            "Column mapping saved. A running service picks it up on its next poll — no "
            "restart needed.",
            "success",
        )


def _brush(colour: str):
    from PySide6.QtGui import QBrush, QColor

    return QBrush(QColor(colour))
