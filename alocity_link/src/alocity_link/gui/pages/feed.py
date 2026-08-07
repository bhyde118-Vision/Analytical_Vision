"""The vendor feed screen — where the daily export comes from, and whether it arrived.

Production runs on FTP: the vendor drops one file a day and this reads it. So this screen
is built around the two questions that actually get asked — *can we reach it?* and *did
today's file turn up?* — with the connection details, the remote listing, and which file is
next all on one page.

Everything here is saved into the same config.json as the rest, so a running service picks
it up on its next poll without a restart.
"""

from __future__ import annotations

import json
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QGridLayout,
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

from ...schema import field_by_path, get_value, set_value
from ...state_store import read_snapshot
from ..context import AppContext
from ..engine_bridge import Task
from ..theme import colours
from ..widgets import Banner, KeyValueGrid, card, format_timestamp, relative_time, section_title
from .settings import FieldEditor

CONNECTION_FIELDS = (
    "vendor_source.ftp.host",
    "vendor_source.ftp.port",
    "vendor_source.ftp.username",
    "vendor_source.ftp.password",
    "vendor_source.ftp.watch_folder",
    "vendor_source.ftp.passive",
    "vendor_source.ftp.private_key_path",
)

FILE_FIELDS = (
    "vendor_source.file_pattern",
    "vendor_source.poll_interval_seconds",
    "vendor_source.encoding",
    "vendor_source.delimiter",
    "vendor_source.archive_processed_files",
    "notifications.alert_on_no_file_hours",
)


class FeedPage(QWidget):
    title = "Vendor feed"
    subtitle = "The daily export: where it comes from, and whether it arrived"

    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.context = context
        self.editors: dict[str, FieldEditor] = {}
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

        top = QHBoxLayout()
        top.setSpacing(14)
        top.addWidget(self._build_connection_card(), 3)
        top.addWidget(self._build_health_card(), 2)
        layout.addLayout(top)

        layout.addWidget(self._build_files_card())
        layout.addWidget(self._build_file_settings_card())
        layout.addWidget(self._build_footer())
        layout.addStretch(1)

        context.config_changed.connect(lambda _config: self.load())
        self.load()
        self.refresh_health()

    # ------------------------------------------------------------------ layout
    def _editor(self, path: str) -> FieldEditor:
        field = field_by_path(path)
        assert field is not None, path
        editor = FieldEditor(field)
        editor.changed.connect(self._on_edited)
        self.editors[path] = editor
        return editor

    def _build_connection_card(self) -> QWidget:
        frame, layout = card()
        layout.addWidget(section_title(
            "Where the file comes from",
            "The vendor's server — not this machine, and not Alocity's. The connection is "
            "read-only in every mode: this lists and retrieves, and never writes, moves or "
            "deletes anything on their side.",
        ))

        layout.addWidget(self._editor("vendor_source.mode"))
        self.editors["vendor_source.mode"].changed.connect(self._apply_mode_visibility)

        layout.addWidget(self._editor("vendor_source.local_folder"))
        for path in CONNECTION_FIELDS:
            layout.addWidget(self._editor(path))

        row = QHBoxLayout()
        self.test_button = QPushButton("Test the connection")
        self.test_button.setObjectName("Primary")
        self.test_button.clicked.connect(self.test_connection)
        row.addWidget(self.test_button)
        row.addStretch(1)
        layout.addLayout(row)

        self.test_result = QLabel("Not tested yet.")
        self.test_result.setObjectName("Muted")
        self.test_result.setWordWrap(True)
        layout.addWidget(self.test_result)
        return frame

    def _build_health_card(self) -> QWidget:
        frame, layout = card()
        layout.addWidget(section_title(
            "Did today's file arrive?",
            "A daily feed that quietly stops is the most common real fault, and nothing else "
            "notices it.",
        ))

        self.health = KeyValueGrid()
        for key in ("Today's file", "Expected by", "Last file received", "When", "Rows read",
                    "Files processed", "Alert if silent for"):
            self.health.add(key)
        layout.addWidget(self.health)

        row = QHBoxLayout()
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.refresh_health)
        row.addWidget(refresh)
        row.addStretch(1)
        layout.addLayout(row)
        layout.addStretch(1)
        return frame

    def _build_files_card(self) -> QWidget:
        frame, layout = card()
        header = QHBoxLayout()
        header.addWidget(section_title(
            "Files at the source",
            "Newest first. The next unprocessed file matching the pattern is the one the "
            "service will pick up.",
        ), 1)
        self.list_button = QPushButton("List the files")
        self.list_button.clicked.connect(self.list_files)
        header.addWidget(self.list_button, 0, Qt.AlignTop)
        layout.addLayout(header)

        self.files = QTableWidget(0, 4)
        self.files.setHorizontalHeaderLabels(["File", "Size", "Modified", "Status"])
        self.files.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        for index in (1, 2, 3):
            self.files.horizontalHeader().setSectionResizeMode(index, QHeaderView.ResizeToContents)
        self.files.verticalHeader().setVisible(False)
        self.files.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.files.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.files.setMinimumHeight(200)
        layout.addWidget(self.files)

        self.files_note = QLabel("")
        self.files_note.setObjectName("Muted")
        self.files_note.setWordWrap(True)
        layout.addWidget(self.files_note)
        return frame

    def _build_file_settings_card(self) -> QWidget:
        frame, layout = card()
        layout.addWidget(section_title(
            "Which files, and how often",
            "The pattern decides what counts as an export. The poll interval is how quickly a "
            "file that lands at 02:00 is noticed.",
        ))
        grid = QGridLayout()
        grid.setSpacing(10)
        for index, path in enumerate(FILE_FIELDS):
            grid.addWidget(self._editor(path), index // 2, index % 2)
        layout.addLayout(grid)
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
        self.save_button = QPushButton("Save the feed settings")
        self.save_button.setObjectName("Primary")
        self.save_button.clicked.connect(self.save)
        layout.addWidget(revert)
        layout.addWidget(self.save_button)
        return holder

    # -------------------------------------------------------------------- data
    def load(self) -> None:
        for path, editor in self.editors.items():
            editor.set_value(get_value(self.context.config, path, editor.field.default))
        self._dirty = False
        self._apply_mode_visibility()
        self.status.setText("Saved")
        self.save_button.setEnabled(False)

    def collect(self) -> dict[str, Any]:
        config = json.loads(json.dumps(
            {key: value for key, value in self.context.config.items() if not key.startswith("_")}
        ))
        for path, editor in self.editors.items():
            set_value(config, path, editor.value())
        return config

    def _on_edited(self) -> None:
        self._dirty = True
        self.status.setText("Unsaved changes")
        self.save_button.setEnabled(True)
        self._apply_mode_visibility()

    def _apply_mode_visibility(self) -> None:
        mode = self.editors["vendor_source.mode"].value()
        local = mode == "local_folder"

        self.editors["vendor_source.local_folder"].setVisible(local)
        for path in CONNECTION_FIELDS:
            editor = self.editors[path]
            if path == "vendor_source.ftp.private_key_path":
                editor.setVisible(mode == "sftp")
            elif path == "vendor_source.ftp.passive":
                editor.setVisible(mode in ("ftp", "ftps"))
            else:
                editor.setVisible(not local)
        self.editors["vendor_source.archive_processed_files"].setVisible(local)

        if mode == "ftp":
            self.banner.set_text(
                "Plain FTP sends the password and the resident data unencrypted. If the vendor "
                "offers FTPS or SFTP on the same server, prefer it — everything downstream is "
                "identical.",
                "warning",
            )
        elif mode == "local_folder":
            self.banner.set_text(
                "Reading a folder on this machine. Switch to FTP once the vendor's host, port "
                "and credentials are known — nothing else about the pipeline changes.",
                "info",
            )
        else:
            self.banner.clear()

    # ------------------------------------------------------------------ actions
    def test_connection(self) -> None:
        config = self.collect()
        self.test_button.setEnabled(False)
        self.test_result.setText("Connecting…")

        def work() -> str:
            from ...vendor_source import source_from_config

            source = source_from_config(config)
            pattern = str(get_value(config, "vendor_source.file_pattern", "*.csv"))
            files = source.list_files(pattern)
            if not files:
                return (
                    f"Connected to {source.description}, but nothing there matches {pattern}. "
                    f"Either the vendor has not delivered yet, or the pattern is wrong."
                )
            newest = files[0]
            return (
                f"Connected to {source.description}. {len(files)} matching file(s); newest is "
                f"{newest.name}, {newest.size:,} bytes, modified {newest.modified_display}."
            )

        Task.submit(work, self._tested_ok, self._tested_failed)

    def _tested_ok(self, message: str) -> None:
        palette = colours(self.context.theme)
        self.test_button.setEnabled(True)
        self.test_result.setText(message)
        self.test_result.setStyleSheet(f"color: {palette['success']};")
        self.list_files()

    def _tested_failed(self, message: str) -> None:
        palette = colours(self.context.theme)
        self.test_button.setEnabled(True)
        self.test_result.setText(message)
        self.test_result.setStyleSheet(f"color: {palette['danger']};")

    def list_files(self) -> None:
        config = self.collect()
        self.list_button.setEnabled(False)
        self.files_note.setText("Listing…")

        state = read_snapshot(get_value(config, "state_file", None))
        processed = set(state.get("processed_files", {}).keys())

        def work() -> list[dict[str, Any]]:
            from ...vendor_source import source_from_config

            source = source_from_config(config)
            pattern = str(get_value(config, "vendor_source.file_pattern", "*.csv"))
            rows: list[dict[str, Any]] = []
            for candidate in source.list_files(pattern):
                rows.append({
                    "name": candidate.name,
                    "size": candidate.size,
                    "modified": candidate.modified_display,
                    "processed": candidate.name in processed,
                })
            return rows

        Task.submit(work, self._files_listed, self._files_failed)

    def _files_listed(self, rows: list[dict[str, Any]]) -> None:
        palette = colours(self.context.theme)
        self.list_button.setEnabled(True)
        self.files.setRowCount(0)

        next_marked = False
        for row in rows:
            index = self.files.rowCount()
            self.files.insertRow(index)

            if row["processed"]:
                status = "already processed"
            elif not next_marked:
                status = "NEXT — this one will be picked up"
                next_marked = True
            else:
                status = "waiting"

            for column, text in enumerate((
                row["name"], f"{row['size']:,}", row["modified"], status,
            )):
                item = QTableWidgetItem(str(text))
                if status.startswith("NEXT"):
                    item.setForeground(_brush(palette["accent"]))
                elif row["processed"]:
                    item.setForeground(_brush(palette["text_muted"]))
                self.files.setItem(index, column, item)

        waiting = sum(1 for row in rows if not row["processed"])
        self.files_note.setText(
            f"{len(rows)} file(s) at the source, {waiting} not yet processed."
            + ("" if waiting else "  Everything there has already been handled.")
        )
        self.refresh_health()

    def _files_failed(self, message: str) -> None:
        self.list_button.setEnabled(True)
        self.files.setRowCount(0)
        self.files_note.setText(message)

    def refresh_health(self) -> None:
        config = self.context.config
        state = read_snapshot(get_value(config, "state_file", None))
        stats = state.get("stats", {})
        processed = state.get("processed_files", {})

        last_name = stats.get("last_file_name")
        last_at = stats.get("last_file_at")
        rows = (processed.get(last_name) or {}).get("rows") if last_name else None

        palette = colours(self.context.theme)

        # "Did today's file arrive?" is the question this panel exists to answer.
        from ...scheduler import local_now

        today = local_now(config).date().isoformat()
        received_today = _processed_on(processed, config, today)
        expected = str(get_value(config, "vendor_source.expected_daily_by", "") or "").strip()
        overdue = bool(expected and not received_today and _past(config, expected))

        self.health.set("Today's file", "arrived" if received_today else "not yet")
        today_label = self.health.value_label("Today's file")
        if today_label is not None:
            today_label.setStyleSheet(
                f"color: {palette['success'] if received_today else (palette['danger'] if overdue else palette['warning'])};"
                " font-weight: 600;"
            )

        self.health.set(
            "Expected by",
            (f"{expected} — overdue" if overdue else expected) if expected
            else "no fixed time set",
        )

        self.health.set("Last file received", last_name or "none yet")
        self.health.set(
            "When",
            f"{format_timestamp(last_at)}  ({relative_time(last_at)})" if last_at else "—",
        )
        self.health.set("Rows read", str(rows) if rows is not None else "—")
        self.health.set("Files processed", str(len(processed)))

        hours = int(get_value(config, "notifications.alert_on_no_file_hours", 0) or 0)
        enabled = bool(get_value(config, "notifications.enabled", False))
        self.health.set(
            "Alert if silent for",
            f"{hours} hours" if (hours and enabled) else
            ("alerting is off — turn it on in Settings" if hours else "not set"),
        )

        label = self.health.value_label("When")
        if label is not None and last_at:
            from ... import runtime

            age = runtime.seconds_until(last_at)
            stale = age is not None and -age > max(1, hours or 36) * 3600
            label.setStyleSheet(f"color: {palette['danger'] if stale else palette['text']};")

    def save(self) -> None:
        from ...config import validate

        config = self.collect()
        errors = [issue for issue in validate(config) if issue.is_error]
        if errors:
            self.banner.set_text(
                "Fix these first: " + " · ".join(f"{issue.path} — {issue.message}" for issue in errors[:3]),
                "danger",
            )
            return

        self.context.apply(config, persist=True)
        self._dirty = False
        self.status.setText("Saved")
        self.save_button.setEnabled(False)
        self.context.toast(
            "Feed settings saved. A running service switches to them on its next poll — no "
            "restart needed.",
            "success",
        )


def _processed_on(processed: dict[str, Any], config: dict[str, Any], day: str) -> bool:
    """Whether any export was processed on the given local date."""
    from datetime import datetime, timezone

    from ...config import tz

    for record in processed.values():
        stamp_text = record.get("processed_at") if isinstance(record, dict) else None
        if not stamp_text:
            continue
        try:
            stamp = datetime.fromisoformat(str(stamp_text))
        except ValueError:
            continue
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        if stamp.astimezone(tz(config)).date().isoformat() == day:
            return True
    return False


def _past(config: dict[str, Any], hhmm: str) -> bool:
    from ...scheduler import local_now, parse_hhmm

    now = local_now(config)
    target = parse_hhmm(hhmm)
    return (now.hour, now.minute) >= (target.hour, target.minute)


def _brush(colour: str):
    from PySide6.QtGui import QBrush, QColor

    return QBrush(QColor(colour))
