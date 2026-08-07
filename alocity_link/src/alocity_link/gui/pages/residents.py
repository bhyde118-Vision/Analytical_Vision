"""The residents screen: who this integration has created, and what state they are in.

The local state file knows every resident this installation provisioned and whether their
invitation and credential have gone out. Loading the Alocity directory on top of it fills
in the names and shows anyone who exists in Alocity but was never created from here.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ... import paths
from ...schema import get_value
from ...state_store import read_snapshot
from ..context import AppContext
from ..engine_bridge import Task
from ..theme import colours, mono_font
from ..widgets import Banner, format_timestamp, section_title

FILTERS = (
    ("all", "Everyone tracked"),
    ("selfie", "Awaiting a selfie invitation"),
    ("credential", "Awaiting a mobile credential"),
    ("error", "Last action failed"),
    ("bad", "On a known-bad Alocity record"),
    ("unmanaged", "In Alocity, not created here"),
)

COLUMNS = ("Email", "Name", "Alocity id", "Provisioned", "Selfie", "Credential", "Member #", "Last error")

#: Starting widths, in the order above. The last column takes whatever is left over.
COLUMN_WIDTHS = (250, 150, 140, 135, 100, 100, 90, 240)


class ResidentsPage(QWidget):
    title = "Residents"
    subtitle = "Everyone this integration has provisioned, and what is still pending"

    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.context = context
        self._rows: list[dict[str, Any]] = []
        self._directory: dict[str, Any] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(12)

        self.banner = Banner()
        layout.addWidget(self.banner)
        layout.addLayout(self._build_toolbar())

        splitter = QSplitter(Qt.Vertical)
        splitter.addWidget(self._build_table())
        splitter.addWidget(self._build_detail())
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        layout.addWidget(splitter, 1)

        context.config_changed.connect(lambda _config: self.reload())
        self.reload()

    # ------------------------------------------------------------------ layout
    def _build_toolbar(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(8)

        self.search = QLineEdit()
        self.search.setPlaceholderText("Search by email, name or Alocity id…")
        self.search.textChanged.connect(self._apply_filter)
        row.addWidget(self.search, 2)

        self.filter = QComboBox()
        for value, label in FILTERS:
            self.filter.addItem(label, value)
        self.filter.currentIndexChanged.connect(self._apply_filter)
        row.addWidget(self.filter, 1)

        reload_button = QPushButton("Reload state")
        reload_button.clicked.connect(self.reload)
        row.addWidget(reload_button)

        self.directory_button = QPushButton("Load the Alocity directory")
        self.directory_button.clicked.connect(self._load_directory)
        row.addWidget(self.directory_button)

        export = QPushButton("Export CSV")
        export.clicked.connect(self._export)
        row.addWidget(export)
        return row

    def _build_table(self) -> QWidget:
        holder = QWidget()
        layout = QVBoxLayout(holder)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        self.count_label = QLabel("")
        self.count_label.setObjectName("Muted")
        layout.addWidget(self.count_label)

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(list(COLUMNS))
        header = self.table.horizontalHeader()
        # Sized rather than fitted to content: an Alocity id is a 36-character UUID, and
        # letting it size itself squeezes the email address — the one column anyone reads —
        # down to three letters and an ellipsis. Every column stays draggable.
        header.setSectionResizeMode(QHeaderView.Interactive)
        for index, width in enumerate(COLUMN_WIDTHS):
            self.table.setColumnWidth(index, width)
        header.setStretchLastSection(True)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.itemSelectionChanged.connect(self._on_selected)
        layout.addWidget(self.table, 1)
        return holder

    def _build_detail(self) -> QWidget:
        holder = QWidget()
        layout = QVBoxLayout(holder)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(8)

        header = QHBoxLayout()
        header.addWidget(section_title("Selected resident"), 1)

        self.button_invite = QPushButton("Re-send the selfie invitation")
        self.button_credential = QPushButton("Issue the mobile credential")
        self.button_forget = QPushButton("Stop tracking locally")
        for button in (self.button_invite, self.button_credential, self.button_forget):
            button.setEnabled(False)
            header.addWidget(button)
        layout.addLayout(header)

        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setFont(mono_font(9))
        self.detail.setMinimumHeight(120)
        layout.addWidget(self.detail)

        self.button_invite.clicked.connect(lambda: self._manual_action("invitation"))
        self.button_credential.clicked.connect(lambda: self._manual_action("credential"))
        self.button_forget.clicked.connect(self._forget)
        return holder

    # ------------------------------------------------------------------- data
    def reload(self) -> None:
        state = read_snapshot(get_value(self.context.config, "state_file", None))
        known_bad = set(state.get("known_bad_user_ids", {}).keys())

        rows: list[dict[str, Any]] = []
        for payload in state.get("managed_users", {}).values():
            if not isinstance(payload, dict):
                continue
            user_id = str(payload.get("user_id", ""))
            rows.append({
                "email": str(payload.get("email", "")),
                "name": "",
                "user_id": user_id,
                "provisioned_at": payload.get("provisioned_at"),
                "selfie_pending": bool(payload.get("selfie_pending")),
                "credential_pending": bool(payload.get("credential_pending")),
                "selfie_sent_at": payload.get("selfie_sent_at"),
                "credential_issued_at": payload.get("credential_issued_at"),
                "member_number": payload.get("member_number") or "",
                "last_error": payload.get("last_error") or "",
                "known_bad": user_id in known_bad,
                "managed": True,
            })

        for email, user in self._directory.items():
            existing = next((row for row in rows if row["email"] == email), None)
            if existing:
                existing["name"] = user.display_name
            else:
                rows.append({
                    "email": email,
                    "name": user.display_name,
                    "user_id": user.user_id,
                    "provisioned_at": None,
                    "selfie_pending": False,
                    "credential_pending": False,
                    "selfie_sent_at": None,
                    "credential_issued_at": None,
                    "member_number": "",
                    "last_error": "",
                    "known_bad": False,
                    "managed": False,
                })

        self._rows = sorted(rows, key=lambda row: row["email"])
        self._apply_filter()

    def _load_directory(self) -> None:
        from ... import connectivity

        self.directory_button.setEnabled(False)
        self.banner.set_text("Reading the Alocity user directory…", "info")

        def work() -> dict[str, Any]:
            client = connectivity.interactive_client(self.context.config)
            client.ensure_authenticated()
            return {user.email: user for user in client.get_users()}

        Task.submit(work, self._directory_loaded, self._directory_failed)

    def _directory_loaded(self, directory: dict[str, Any]) -> None:
        self._directory = directory
        self.directory_button.setEnabled(True)
        self.banner.set_text(
            f"{len(directory)} user(s) read from Alocity. Anyone shown without a provisioning "
            f"date exists in Alocity but was not created by this integration.",
            "success",
        )
        self.reload()

    def _directory_failed(self, message: str) -> None:
        self.directory_button.setEnabled(True)
        self.banner.set_text(f"Could not read the Alocity directory: {message}", "danger")

    # ----------------------------------------------------------------- display
    def _apply_filter(self) -> None:
        needle = self.search.text().strip().lower()
        mode = self.filter.currentData()
        palette = colours(self.context.theme)

        def keep(row: dict[str, Any]) -> bool:
            if needle and needle not in (
                f"{row['email']} {row['name']} {row['user_id']} {row['member_number']}".lower()
            ):
                return False
            if mode == "selfie":
                return row["selfie_pending"]
            if mode == "credential":
                return row["credential_pending"]
            if mode == "error":
                return bool(row["last_error"])
            if mode == "bad":
                return row["known_bad"]
            if mode == "unmanaged":
                return not row["managed"]
            return True

        visible = [row for row in self._rows if keep(row)]
        self.table.setRowCount(0)

        for row in visible:
            index = self.table.rowCount()
            self.table.insertRow(index)
            cells = [
                row["email"],
                row["name"] or "—",
                row["user_id"] or "—",
                format_timestamp(row["provisioned_at"], "%d %b %Y %H:%M") if row["provisioned_at"] else "—",
                "pending" if row["selfie_pending"] else (
                    format_timestamp(row["selfie_sent_at"], "%d %b %H:%M") if row["selfie_sent_at"] else "—"
                ),
                "pending" if row["credential_pending"] else (
                    format_timestamp(row["credential_issued_at"], "%d %b %H:%M")
                    if row["credential_issued_at"] else "—"
                ),
                row["member_number"] or "—",
                (row["last_error"][:60] + "…") if len(row["last_error"]) > 60 else row["last_error"],
            ]
            for column, text in enumerate(cells):
                item = QTableWidgetItem(str(text))
                item.setData(Qt.UserRole, row["email"])
                if row["known_bad"]:
                    item.setForeground(_brush(palette["warning"]))
                elif row["last_error"]:
                    item.setForeground(_brush(palette["danger"]))
                elif not row["managed"]:
                    item.setForeground(_brush(palette["text_muted"]))
                self.table.setItem(index, column, item)

        pending_selfie = sum(1 for row in self._rows if row["selfie_pending"])
        pending_credential = sum(1 for row in self._rows if row["credential_pending"])
        self.count_label.setText(
            f"{len(visible)} shown of {len(self._rows)} · {pending_selfie} awaiting an invitation · "
            f"{pending_credential} awaiting a credential"
        )

    def _selected_row(self) -> dict[str, Any] | None:
        items = self.table.selectedItems()
        if not items:
            return None
        email = items[0].data(Qt.UserRole)
        return next((row for row in self._rows if row["email"] == email), None)

    def _on_selected(self) -> None:
        row = self._selected_row()
        if row is None:
            self.detail.clear()
            for button in (self.button_invite, self.button_credential, self.button_forget):
                button.setEnabled(False)
            return

        for button in (self.button_invite, self.button_credential, self.button_forget):
            button.setEnabled(row["managed"])

        lines = [
            f"email             {row['email']}",
            f"name              {row['name'] or '(load the directory to fill this in)'}",
            f"alocity id        {row['user_id']}",
            f"provisioned       {format_timestamp(row['provisioned_at'])}",
            f"selfie            {'pending' if row['selfie_pending'] else format_timestamp(row['selfie_sent_at'])}",
            f"credential        {'pending' if row['credential_pending'] else format_timestamp(row['credential_issued_at'])}",
            f"member number     {row['member_number'] or '—'}",
        ]
        if row["known_bad"]:
            lines.append(
                "\n!! This Alocity id is recorded as a resurrected record. Mobile credential "
                "calls for it fail with error_user_not_updated and only Alocity can repair it. "
                "Face enrollment is unaffected."
            )
        if row["last_error"]:
            lines.append(f"\nlast error        {row['last_error']}")

        self.detail.setPlainText("\n".join(lines))

        Task.submit(
            lambda: self.context.history.actions_for(row["email"], 25),
            self._append_history,
            None,
        )

    def _append_history(self, actions: list[dict[str, Any]]) -> None:
        if not actions:
            return
        lines = ["", "history"]
        for action in actions:
            lines.append(
                f"  {format_timestamp(action.get('at'), '%d %b %H:%M:%S')}  "
                f"{action.get('kind', ''):<16} {action.get('message', '')}"
            )
        self.detail.appendPlainText("\n".join(lines))
        # Appending scrolls to the end, which hides the identity lines the panel opens
        # with. The top is what someone selected the row to read.
        self.detail.verticalScrollBar().setValue(0)

    # ----------------------------------------------------------------- actions
    def _manual_action(self, what: str) -> None:
        row = self._selected_row()
        if row is None:
            return

        engine = self.context.controller.engine
        if engine is None or engine.provisioner is None:
            QMessageBox.information(
                self, "The engine is not running here",
                "Manual actions run through the engine. Start it on the Service tab, or stop "
                "the Windows Service and start the engine in this application.",
            )
            return

        if self.context.live and bool(get_value(self.context.config, "ui.confirm_live_writes", True)):
            if QMessageBox.question(
                self, f"Send a real {what}",
                f"This sends a real {what} to {row['email']} through the live Alocity account.\n\nProceed?",
            ) != QMessageBox.Yes:
                return

        managed = engine.state.get_managed(row["email"])
        if managed is None:
            QMessageBox.warning(self, "Not tracked", "That resident is not in the local state file.")
            return

        if what == "invitation":
            managed.selfie_pending = True
            engine.state.update_managed(managed)
            engine.state.save()
            work = engine.provisioner._send_selfie  # deliberate: one resident, same code path
        else:
            managed.credential_pending = True
            engine.state.update_managed(managed)
            engine.state.save()
            work = engine.provisioner._issue_credential

        Task.submit(
            lambda: work(managed),
            lambda _ok: self._after_action(f"{what.title()} sent to {row['email']}."),
            lambda message: self.context.toast(message, "danger"),
        )

    def _after_action(self, message: str) -> None:
        self.context.toast(message, "success")
        self.reload()

    def _forget(self) -> None:
        row = self._selected_row()
        if row is None:
            return
        engine = self.context.controller.engine
        if engine is None:
            QMessageBox.information(
                self, "The engine is not running here",
                "Start the engine in this application to change local tracking.",
            )
            return
        if QMessageBox.question(
            self, "Stop tracking",
            f"Remove {row['email']} from the local state file?\n\n"
            "Their Alocity account is untouched. They will simply no longer count as a "
            "resident this integration created — which also means the second deletion gate "
            "will never delete them.",
        ) != QMessageBox.Yes:
            return
        engine.state.forget_managed(row["email"])
        engine.state.save()
        self.reload()

    def _export(self) -> None:
        from ... import export

        target, _ = QFileDialog.getSaveFileName(
            self, "Export residents",
            str(paths.exports_dir() / export.suggested_filename()), "CSV files (*.csv)",
        )
        if not target:
            return

        written = export.write_csv(
            (self._export_record(row) for row in self._rows),
            target,
            configured=get_value(self.context.config, "export.columns", None),
        )
        self.context.toast(
            f"Exported {len(self._rows)} resident(s) to {written}. "
            f"Change the columns and headings in Settings → Resident export.",
            "success",
        )

    @staticmethod
    def _export_record(row: dict[str, Any]) -> dict[str, Any]:
        """One table row, in the shape the export module reads.

        The table keeps a single display name because that is what Alocity returns; the
        export splits it, because a spreadsheet that needs sorting by surname cannot do it
        from one column.
        """
        name = str(row.get("name") or "").strip()
        first, _, last = name.partition(" ")

        if not row.get("managed"):
            status = "Not transferred"
        elif row.get("last_error") or row.get("known_bad"):
            status = "Needs attention"
        elif row.get("selfie_pending") or row.get("credential_pending"):
            status = "Awaiting enrollment"
        else:
            status = "Enrolled"

        return {**row, "first_name": first, "last_name": last.strip(), "status": status}


def _brush(colour: str):
    from PySide6.QtGui import QBrush, QColor

    return QBrush(QColor(colour))
