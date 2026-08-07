"""Tools: member-number QR credentials, and the housekeeping jobs.

The QR half is the built part of spec v5 open item #7 — the format is settled, so the
codes can be generated and printed today. What is still waiting on Alocity is only which
field on Create User should carry the number, and that is one setting away.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ... import paths, qr
from ...schema import get_value
from ...state_store import read_snapshot
from ..context import AppContext
from ..engine_bridge import Task
from ..theme import colours, mono_font
from ..widgets import Banner, card, section_title


class ToolsPage(QWidget):
    title = "Tools"
    subtitle = "Member-number QR credentials, exports and housekeeping"

    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.context = context

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(12)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_qr_tab(), "QR credentials")
        self.tabs.addTab(self._build_maintenance_tab(), "Maintenance")
        layout.addWidget(self.tabs, 1)

    # --------------------------------------------------------------------- QR
    def _build_qr_tab(self) -> QWidget:
        holder = QWidget()
        layout = QVBoxLayout(holder)
        layout.setContentsMargins(0, 12, 0, 0)
        layout.setSpacing(12)

        layout.addWidget(Banner(
            "Six digits, always left-padded with zeros — 075235 — with a single uppercase "
            "letter appended for a dependent: 075235A. Alocity's QR credentials use a 36-bit "
            "card number, so the member number is folded into that width using the layout set "
            "in Settings → Member number & QR. Every representation is shown below: confirm "
            "the one your readers expect, then generate the batch.",
            "info",
        ))

        top = QHBoxLayout()
        top.setSpacing(12)

        single, single_layout = card()
        single_layout.addWidget(section_title("One code"))
        self.number_input = QLineEdit()
        self.number_input.setPlaceholderText("075235 or 075235A")
        self.number_input.textChanged.connect(self._preview)
        single_layout.addWidget(self.number_input)

        self.preview_label = QLabel("Type a member number to preview its code.")
        self.preview_label.setAlignment(Qt.AlignCenter)
        self.preview_label.setMinimumHeight(200)
        single_layout.addWidget(self.preview_label)

        self.credential_view = QPlainTextEdit()
        self.credential_view.setReadOnly(True)
        self.credential_view.setFont(mono_font(9))
        # Six lines, one of which wraps: anything shorter hides the line that says what
        # the QR actually encodes, which is the whole point of the panel.
        self.credential_view.setMinimumHeight(150)
        self.credential_view.setMaximumHeight(170)
        self.credential_view.setPlaceholderText(
            "The card number in every form — decimal, hex and binary — so it can be checked "
            "against what a reader expects."
        )
        single_layout.addWidget(self.credential_view)

        save_row = QHBoxLayout()
        save_one = QPushButton("Save this code…")
        save_one.clicked.connect(self._save_single)
        save_row.addWidget(save_one)
        save_row.addStretch(1)
        single_layout.addLayout(save_row)
        top.addWidget(single, 2)

        batch, batch_layout = card()
        batch_layout.addWidget(section_title(
            "A batch",
            "One member number per line, or pull every number out of the export waiting at "
            "the vendor source.",
        ))
        self.batch_input = QPlainTextEdit()
        self.batch_input.setPlaceholderText("075235\n075235A\n075236")
        batch_layout.addWidget(self.batch_input, 1)

        buttons = QGridLayout()
        from_export = QPushButton("Load from the waiting export")
        generate = QPushButton("Generate")
        generate.setObjectName("Primary")
        sheet = QPushButton("Generate + contact sheet")
        open_folder = QPushButton("Open the output folder")
        buttons.addWidget(from_export, 0, 0)
        buttons.addWidget(generate, 0, 1)
        buttons.addWidget(sheet, 1, 0)
        buttons.addWidget(open_folder, 1, 1)
        batch_layout.addLayout(buttons)

        from_export.clicked.connect(self._load_from_export)
        generate.clicked.connect(lambda: self._generate(False))
        sheet.clicked.connect(lambda: self._generate(True))
        open_folder.clicked.connect(self._open_output)

        self.qr_status = QLabel("")
        self.qr_status.setObjectName("Muted")
        self.qr_status.setWordWrap(True)
        batch_layout.addWidget(self.qr_status)
        top.addWidget(batch, 3)

        layout.addLayout(top)

        from ...credentials import describe_layout

        layout.addWidget(Banner(f"Credential layout: {describe_layout(self.context.config)}", "info"))

        field = str(get_value(self.context.config, "member_number.send_to_alocity_field", "") or "")
        layout.addWidget(Banner(
            f"Member numbers are currently sent to Alocity in the '{field}' field on Create User."
            if field else
            "Member numbers are read and rendered locally, but not sent to Alocity: no field is "
            "named in Settings → Member number & QR. Name the field Alocity confirms and it "
            "ships on the next cycle — no code change.",
            "success" if field else "warning",
        ))
        layout.addStretch(1)
        return holder

    def _preview(self) -> None:
        from ...credentials import CredentialError, credential_from_config

        text = self.number_input.text().strip()
        if not text:
            self.preview_label.setText("Type a member number to preview its code.")
            self.preview_label.setPixmap(QPixmap())
            self.credential_view.clear()
            return

        try:
            credential = credential_from_config(text, self.context.config)
        except CredentialError as exc:
            self.preview_label.setPixmap(QPixmap())
            self.preview_label.setText(str(exc))
            self.credential_view.clear()
            return

        payload = qr.payload_for(text, self.context.config)
        self.credential_view.setPlainText(
            f"member number   {credential.member_number}\n"
            f"card number     {credential.card_number}\n"
            f"hex             {credential.as_hex()}\n"
            f"binary          {credential.as_binary()}\n"
            f"bits used       {credential.bits_used} of {credential.bits}\n"
            f"QR encodes      {payload}"
        )

        try:
            data = qr.render_qr_png(payload)
        except Exception as exc:
            self.preview_label.setText(str(exc))
            return

        pixmap = QPixmap()
        pixmap.loadFromData(data)
        self.preview_label.setPixmap(
            pixmap.scaled(200, 200, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        )

    def _save_single(self) -> None:
        text = self.number_input.text().strip()
        if not text:
            return
        target, _ = QFileDialog.getSaveFileName(
            self, "Save the QR code", str(qr.output_folder(self.context.config) / f"{text}.png"),
            "PNG images (*.png)",
        )
        if not target:
            return
        qr.save_qr(qr.payload_for(text, self.context.config), target, label=text)
        self.context.toast(f"Saved {target}.", "success")

    def _load_from_export(self) -> None:
        self.qr_status.setText("Reading the waiting export…")
        Task.submit(self._read_export_numbers, self._numbers_loaded,
                    lambda message: self.qr_status.setText(message))

    def _read_export_numbers(self) -> list[str]:
        from ...errors import VendorSourceError
        from ...vendor_source import parse_export, source_from_config

        config = self.context.config
        source = source_from_config(config)
        pattern = str(get_value(config, "vendor_source.file_pattern", "*.csv"))
        files = source.list_files(pattern)
        if not files:
            raise VendorSourceError(f"No file at the vendor source matches {pattern}.")

        if not bool(get_value(config, "member_number.enabled", False)):
            raise VendorSourceError(
                "Member numbers are not being read. Turn on Settings → Member number & QR → "
                "'Read the member number from the export' and map a column to member_number."
            )

        parsed = parse_export(source.read_file(files[0].name), config, filename=files[0].name)
        return [record.member_number for record in parsed.records if record.member_number]

    def _numbers_loaded(self, numbers: list[str]) -> None:
        self.batch_input.setPlainText("\n".join(numbers))
        self.qr_status.setText(f"{len(numbers)} member number(s) loaded from the export.")

    def _generate(self, with_sheet: bool) -> None:
        numbers = [line.strip() for line in self.batch_input.toPlainText().splitlines() if line.strip()]
        if not numbers:
            QMessageBox.information(self, "Nothing to generate", "Add at least one member number.")
            return

        folder = qr.output_folder(self.context.config)
        self.qr_status.setText(f"Generating {len(numbers)} code(s)…")

        def work() -> str:
            results = qr.batch_generate(qr.entries_for(numbers, self.context.config), folder)
            manifest = qr.export_csv(results, folder / "manifest.csv")
            message = f"{len(results)} code(s) written to {folder}. Manifest: {manifest.name}."
            if with_sheet:
                sheet = qr.contact_sheet(results, folder / "contact_sheet.png")
                message += f" Contact sheet: {sheet.name}."
            return message

        Task.submit(work, lambda message: self._qr_done(message),
                    lambda message: self.qr_status.setText(message))

    def _qr_done(self, message: str) -> None:
        self.qr_status.setText(message)
        self.context.toast(message, "success")

    def _open_output(self) -> None:
        folder = qr.output_folder(self.context.config)
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    # ------------------------------------------------------------ maintenance
    def _build_maintenance_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        holder = QWidget()
        scroll.setWidget(holder)

        layout = QVBoxLayout(holder)
        layout.setContentsMargins(0, 12, 12, 12)
        layout.setSpacing(14)

        selftest_card, selftest_layout = card()
        selftest_layout.addWidget(section_title(
            "Self-test",
            "Builds a throwaway installation, starts a built-in mock Alocity API, and drives "
            "a complete dry run and live run through it — ingestion, reconciliation, user "
            "creation, both sweeps, idempotency and state. Nothing real is read or written. "
            "If this passes, everything except your own credentials and connectivity is "
            "known good.",
        ))

        selftest_row = QHBoxLayout()
        self.selftest_button = QPushButton("Run the self-test")
        self.selftest_button.setObjectName("Primary")
        self.selftest_button.clicked.connect(self._run_selftest)
        selftest_row.addWidget(self.selftest_button)
        selftest_row.addStretch(1)
        selftest_layout.addLayout(selftest_row)

        self.selftest_output = QPlainTextEdit()
        self.selftest_output.setReadOnly(True)
        self.selftest_output.setFont(mono_font(9))
        self.selftest_output.setMaximumHeight(220)
        self.selftest_output.setPlaceholderText("Not run yet.")
        selftest_layout.addWidget(self.selftest_output)
        layout.addWidget(selftest_card)

        state_card, state_layout = card()
        state_layout.addWidget(section_title(
            "State file",
            "The service's memory: which residents this integration created, which exports "
            "have been processed, and which sweeps have already run today. Losing it is "
            "recoverable — Alocity remains the authority on who exists — but it costs the "
            "record of which residents are 'ours', which is what the second deletion gate uses.",
        ))
        self.state_view = QPlainTextEdit()
        self.state_view.setReadOnly(True)
        self.state_view.setFont(mono_font(9))
        self.state_view.setMinimumHeight(200)
        state_layout.addWidget(self.state_view)

        row = QHBoxLayout()
        for label, handler in (
            ("Reload", self._load_state),
            ("Back it up…", self._backup_state),
            ("Forget processed files", self._forget_files),
            ("Open the state folder", self._open_state_folder),
        ):
            button = QPushButton(label)
            button.clicked.connect(handler)
            row.addWidget(button)
        row.addStretch(1)
        state_layout.addLayout(row)
        layout.addWidget(state_card)

        history_card, history_layout = card()
        history_layout.addWidget(section_title(
            "Run history",
            "The local database behind the dashboard chart and the timeline. Pruning removes "
            "rows past the retention window in Settings.",
        ))
        self.history_label = QLabel("")
        self.history_label.setObjectName("Muted")
        history_layout.addWidget(self.history_label)

        history_row = QHBoxLayout()
        prune = QPushButton("Prune now")
        prune.clicked.connect(self._prune)
        export = QPushButton("Export the cycle history to CSV…")
        export.clicked.connect(self._export_history)
        history_row.addWidget(prune)
        history_row.addWidget(export)
        history_row.addStretch(1)
        history_layout.addLayout(history_row)
        layout.addWidget(history_card)

        folders_card, folders_layout = card()
        folders_layout.addWidget(section_title("Folders"))
        folder_row = QHBoxLayout()
        for label, target in (
            ("Installation", paths.app_root),
            ("Logs", paths.default_log_dir),
            ("Exports", paths.exports_dir),
            ("Config backups", paths.config_backup_dir),
        ):
            button = QPushButton(label)
            button.clicked.connect(lambda _checked=False, fn=target: self._open(fn()))
            folder_row.addWidget(button)
        folder_row.addStretch(1)
        folders_layout.addLayout(folder_row)
        layout.addWidget(folders_card)
        layout.addStretch(1)

        self._load_state()
        self._refresh_history_label()
        return scroll

    def _state_path(self):
        from ...state_store import StateStore

        return StateStore(get_value(self.context.config, "state_file", None)).path

    def _load_state(self) -> None:
        import json

        state = read_snapshot(get_value(self.context.config, "state_file", None))
        summary = {
            "version": state.get("version"),
            "updated_at": state.get("updated_at"),
            "managed_users": len(state.get("managed_users", {})),
            "processed_files": len(state.get("processed_files", {})),
            "known_bad_user_ids": state.get("known_bad_user_ids", {}),
            "sweeps": state.get("sweeps", {}),
            "stats": state.get("stats", {}),
        }
        self.state_view.setPlainText(
            f"{self._state_path()}\n\n" + json.dumps(summary, indent=2, default=str)
        )

    def _backup_state(self) -> None:
        import shutil

        source = self._state_path()
        if not source.exists():
            QMessageBox.information(self, "No state yet", "The state file has not been created.")
            return
        target, _ = QFileDialog.getSaveFileName(
            self, "Back up the state file", str(paths.exports_dir() / "state-backup.json"),
            "JSON files (*.json)",
        )
        if target:
            shutil.copy2(source, target)
            self.context.toast(f"State backed up to {target}.", "success")

    def _forget_files(self) -> None:
        engine = self.context.controller.engine
        if engine is None:
            QMessageBox.information(
                self, "The engine is not running here",
                "Start the engine in this application first — the state file is locked by "
                "whichever process is running.",
            )
            return
        if QMessageBox.question(
            self, "Forget processed exports",
            "Clear the record of which exports have been processed?\n\n"
            "The next cycle will pick up the newest matching file again. Residents who "
            "already exist in Alocity are still skipped, so this does not create duplicates.",
        ) != QMessageBox.Yes:
            return
        engine.state.data["processed_files"] = {}
        engine.state.save()
        self._load_state()
        self.context.toast("Processed-file history cleared.", "success")

    def _open_state_folder(self) -> None:
        self._open(self._state_path().parent)

    def _refresh_history_label(self) -> None:
        Task.submit(
            self.context.history.totals,
            lambda totals: self.history_label.setText(
                f"{totals.get('cycles', 0)} cycles · {totals.get('created', 0)} residents created · "
                f"{totals.get('invited', 0)} invitations · {totals.get('credentialed', 0)} credentials · "
                f"{totals.get('errors', 0)} errors  —  {paths.history_db_path()}"
            ),
            None,
        )

    def _prune(self) -> None:
        days = int(get_value(self.context.config, "history.retention_days", 365) or 365)
        Task.submit(
            lambda: self.context.history.prune(days),
            lambda removed: self._pruned(removed, days),
            None,
        )

    def _pruned(self, removed: int, days: int) -> None:
        self.context.toast(f"Removed {removed} row(s) older than {days} days.", "success")
        self._refresh_history_label()

    def _export_history(self) -> None:
        import csv

        target, _ = QFileDialog.getSaveFileName(
            self, "Export the cycle history", str(paths.exports_dir() / "cycle_history.csv"),
            "CSV files (*.csv)",
        )
        if not target:
            return

        rows = self.context.history.recent_cycles(5000)
        if not rows:
            QMessageBox.information(self, "Nothing to export", "No cycles have been recorded yet.")
            return
        with open(target, "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)
        self.context.toast(f"Exported {len(rows)} cycle(s) to {target}.", "success")

    def _run_selftest(self) -> None:
        from ...selftest import run_self_test, summary_line

        self.selftest_button.setEnabled(False)
        self.selftest_output.setPlainText("Running…\n")

        def work():
            return run_self_test()

        def done(result) -> None:
            palette = colours(self.context.theme)
            self.selftest_button.setEnabled(True)
            self.selftest_output.clear()
            for check in result.checks:
                colour = palette["success"] if check.ok else palette["danger"]
                mark = "PASS" if check.ok else "FAIL"
                self.selftest_output.appendHtml(
                    f'<span style="color:{colour}">{mark}</span>  '
                    f'{check.name.ljust(40).replace(" ", "&nbsp;")}'
                    f'<span style="color:{palette["text_muted"]}">{check.detail}</span>'
                )
            self.selftest_output.appendHtml(
                f'<br><span style="color:{palette["success"] if result.ok else palette["danger"]}">'
                f"{summary_line(result)}</span>"
            )
            self.context.toast(summary_line(result), "success" if result.ok else "danger")

        def failed(message: str) -> None:
            self.selftest_button.setEnabled(True)
            self.selftest_output.setPlainText(message)

        Task.submit(work, done, failed)

    def _open(self, path: Path) -> None:
        path.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
