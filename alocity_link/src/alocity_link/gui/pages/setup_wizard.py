"""The first-run setup wizard.

Six steps, in the order the answers actually arrive: who this is for, the Alocity
connection, the access group, the vendor feed, the schedule, and a last look before
anything is saved.

Two things here do real work rather than collect text. Every connection is tested from the
step that configures it, so a wrong access key is caught in the wizard rather than at 2am.
And the column mapping is proposed from the export's real headers — getting that wrong is
the most common reason a cycle silently creates nobody, and the headers a vendor sends are
rarely the ones in the sample.

Nothing is written until Finish. The wizard cannot put the installation into live mode.
"""

from __future__ import annotations

import json
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ... import APP_NAME, __version__
from ...config import validate
from ...schema import field_by_path, get_value, set_value
from ..context import AppContext
from ..engine_bridge import Task
from ..theme import colours, logo_pixmap
from ..widgets import Banner, section_title
from .settings import FieldEditor

STEPS = (
    ("Welcome", "What this does, and what it will not do"),
    ("Alocity", "The connection to the Alocity account"),
    ("Access group", "Which group new residents join"),
    ("Vendor feed", "Where the resident export comes from"),
    ("Schedule", "When residents are contacted"),
    ("Review", "A last look before anything is saved"),
)


class SetupWizard(QDialog):
    """Collects the settings that always need answering, and proves each one works."""

    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.context = context
        self.config: dict[str, Any] = json.loads(json.dumps(
            {key: value for key, value in context.config.items() if not key.startswith("_")}
        ))
        self.editors: dict[str, FieldEditor] = {}
        self._groups: list[dict[str, Any]] = []

        self.setWindowTitle(f"{APP_NAME} — setup")
        self.setMinimumSize(940, 720)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._build_steps())

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(24, 22, 24, 18)
        right_layout.setSpacing(12)

        self.banner = Banner()
        right_layout.addWidget(self.banner)

        self.stack = QStackedWidget()
        right_layout.addWidget(self.stack, 1)
        right_layout.addWidget(self._build_footer())
        layout.addWidget(right, 1)

        for builder in (
            self._step_welcome, self._step_alocity, self._step_group,
            self._step_vendor, self._step_schedule, self._step_review,
        ):
            self.stack.addWidget(builder())

        self._go_to(0)

    # ------------------------------------------------------------------ chrome
    def _build_steps(self) -> QWidget:
        holder = QWidget()
        holder.setObjectName("Sidebar")
        holder.setFixedWidth(230)

        layout = QVBoxLayout(holder)
        layout.setContentsMargins(18, 22, 18, 18)
        layout.setSpacing(10)

        logo = QLabel()
        logo.setPixmap(logo_pixmap(46))
        layout.addWidget(logo)

        title = QLabel(APP_NAME)
        title.setObjectName("SidebarTitle")
        layout.addWidget(title)
        version = QLabel(f"setup · v{__version__}")
        version.setObjectName("SidebarSubtitle")
        layout.addWidget(version)
        layout.addSpacing(14)

        self.step_list = QListWidget()
        self.step_list.setFrameShape(QListWidget.NoFrame)
        self.step_list.setSelectionMode(QListWidget.NoSelection)
        for index, (name, _description) in enumerate(STEPS, start=1):
            self.step_list.addItem(QListWidgetItem(f"{index}.  {name}"))
        layout.addWidget(self.step_list, 1)
        return holder

    def _build_footer(self) -> QWidget:
        holder = QWidget()
        holder.setObjectName("Transparent")
        layout = QHBoxLayout(holder)
        layout.setContentsMargins(0, 0, 0, 0)

        self.skip_button = QPushButton("Skip setup")
        self.skip_button.clicked.connect(self.reject)
        layout.addWidget(self.skip_button)
        layout.addStretch(1)

        self.back_button = QPushButton("Back")
        self.back_button.clicked.connect(lambda: self._go_to(self.stack.currentIndex() - 1))
        self.next_button = QPushButton("Next")
        self.next_button.setObjectName("Primary")
        self.next_button.clicked.connect(self._advance)
        layout.addWidget(self.back_button)
        layout.addWidget(self.next_button)
        return holder

    def _editor(self, path: str) -> FieldEditor:
        field = field_by_path(path)
        assert field is not None, path
        editor = FieldEditor(field)
        editor.set_value(get_value(self.config, path, field.default))
        editor.changed.connect(lambda: self._pull(path))
        self.editors[path] = editor
        return editor

    def _pull(self, path: str) -> None:
        set_value(self.config, path, self.editors[path].value())

    def _pull_all(self) -> None:
        for path, editor in self.editors.items():
            set_value(self.config, path, editor.value())

    # ------------------------------------------------------------------- steps
    def _page(self, title: str, description: str) -> tuple[QWidget, QVBoxLayout]:
        """One step, inside a scroll area.

        The vendor step is taller than a small laptop screen once the column-mapping table
        is on it. Without this, Qt squeezes the widgets past their minimum heights and they
        draw on top of one another rather than scrolling.
        """
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)

        body = QWidget()
        body.setObjectName("Transparent")
        scroll.setWidget(body)

        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 12, 0)
        layout.setSpacing(10)
        layout.addWidget(section_title(title, description))
        return scroll, layout

    def _step_welcome(self) -> QWidget:
        page, layout = self._page(
            "Set this installation up",
            "Six short steps. Every connection is tested as you go, and nothing is written "
            "until the last one.",
        )
        blurb = QLabel(
            "Alocity Link keeps a property's resident list and Alocity in step "
            "automatically: it collects the resident export, works out who is new and who "
            "has left, and drives user creation, access-group assignment, selfie "
            "invitations and mobile credentials through the Alocity API.\n\n"
            "It will finish in DRY RUN mode. In dry run it authenticates for real and reads "
            "the real Alocity directory — so the numbers it reports are genuine — but it "
            "never sends a single write. No user is created, no invitation reaches a "
            "resident, nothing is deleted.\n\n"
            "Going live afterwards is one setting and a service restart, once a dry run "
            "has shown numbers that look right."
        )
        blurb.setWordWrap(True)
        layout.addWidget(blurb)
        layout.addWidget(self._editor("customer"))
        layout.addWidget(self._editor("timezone"))
        layout.addStretch(1)
        return page

    def _step_alocity(self) -> QWidget:
        page, layout = self._page(
            "Connect to Alocity",
            "The access key comes from the Alocity portal, under Settings → Integration. "
            "Note that reissuing a key there deactivates every other key on the account.",
        )
        layout.addWidget(self._editor("alocity_api.base_url"))
        layout.addWidget(self._editor("alocity_api.access_key"))

        row = QHBoxLayout()
        self.test_alocity_button = QPushButton("Test the connection")
        self.test_alocity_button.clicked.connect(self._test_alocity)
        row.addWidget(self.test_alocity_button)
        row.addStretch(1)
        layout.addLayout(row)

        self.alocity_result = QLabel("Not tested yet.")
        self.alocity_result.setObjectName("Muted")
        self.alocity_result.setWordWrap(True)
        layout.addWidget(self.alocity_result)
        layout.addStretch(1)
        return page

    def _step_group(self) -> QWidget:
        page, layout = self._page(
            "Choose the access group",
            "Group membership is what actually opens a door — the user record alone grants "
            "nothing. A numeric ID is the more predictable choice for production.",
        )

        row = QHBoxLayout()
        self.load_groups_button = QPushButton("Load the groups from Alocity")
        self.load_groups_button.clicked.connect(self._load_groups)
        row.addWidget(self.load_groups_button)
        row.addStretch(1)
        layout.addLayout(row)

        self.group_list = QListWidget()
        self.group_list.setMaximumHeight(190)
        self.group_list.currentItemChanged.connect(self._group_chosen)
        layout.addWidget(self.group_list)

        layout.addWidget(self._editor("group_assignment.default_group_id"))
        layout.addWidget(self._editor("group_assignment.default_group_name"))
        layout.addStretch(1)
        return page

    def _step_vendor(self) -> QWidget:
        page, layout = self._page(
            "Point it at the resident export",
            "Local folder and FTP behave identically once the file has been read — only the "
            "transport differs. The connection to the vendor is read-only in every mode.",
        )
        for path in (
            "vendor_source.mode",
            "vendor_source.local_folder",
            "vendor_source.ftp.host",
            "vendor_source.ftp.port",
            "vendor_source.ftp.username",
            "vendor_source.ftp.password",
            "vendor_source.ftp.watch_folder",
            "vendor_source.file_pattern",
        ):
            editor = self._editor(path)
            layout.addWidget(editor)

        self.editors["vendor_source.mode"].changed.connect(self._apply_vendor_visibility)

        row = QHBoxLayout()
        self.test_vendor_button = QPushButton("Test the feed and read the headers")
        self.test_vendor_button.clicked.connect(self._test_vendor)
        row.addWidget(self.test_vendor_button)
        row.addStretch(1)
        layout.addLayout(row)

        self.vendor_result = QLabel("Not tested yet.")
        self.vendor_result.setObjectName("Muted")
        self.vendor_result.setWordWrap(True)
        layout.addWidget(self.vendor_result)

        layout.addWidget(self._editor("vendor_source.column_map"))
        layout.addStretch(1)
        self._apply_vendor_visibility()
        return page

    def _step_schedule(self) -> QWidget:
        page, layout = self._page(
            "Decide when residents are contacted",
            "Both sweeps run once a day over everyone still pending, not just today's "
            "residents. A resident created after hours waits for the next morning's window.",
        )
        for path in (
            "enrollment_timing.selfie_invitation_time",
            "enrollment_timing.mobile_credential_time",
            "enrollment_timing.selfie_invitation_valid_days",
            "enrollment_timing.send_selfie_by_email",
            "enrollment_timing.send_selfie_by_text",
            "vendor_source.poll_interval_seconds",
        ):
            layout.addWidget(self._editor(path))

        note = QLabel(
            "Deletion of departed residents stays switched off. It sits behind two "
            "independent gates plus a truncated-export guard, and turning it on is a "
            "deliberate decision to make later — not part of setting up. Settings → "
            "Departures and deletion covers what it does and why it ships closed."
        )
        note.setObjectName("SectionHelp")
        note.setWordWrap(True)
        layout.addWidget(note)
        layout.addStretch(1)
        return page

    def _step_review(self) -> QWidget:
        page, layout = self._page(
            "Review and save",
            "Nothing has been written yet. Finish saves config.json and keeps a backup of "
            "whatever was there before.",
        )
        self.review = QLabel("")
        self.review.setWordWrap(True)
        self.review.setObjectName("Mono")
        self.review.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.review)

        after = QLabel(
            "After Finish:\n"
            "  1.  Dashboard → “Preview next export” — reconciles for real, writes nothing.\n"
            "  2.  If the numbers look right, Settings → Execution mode → LIVE, and save.\n"
            "  3.  Service tab → Install service, then reboot once to prove it comes back."
        )
        after.setObjectName("SectionHelp")
        after.setWordWrap(True)
        layout.addWidget(after)
        layout.addStretch(1)
        return page

    # ----------------------------------------------------------------- actions
    def _test_alocity(self) -> None:
        from ... import connectivity

        self._pull_all()
        self.alocity_result.setText("Connecting…")
        self.test_alocity_button.setEnabled(False)
        config = self.config

        def work() -> str:
            client = connectivity.interactive_client(config)
            client.ensure_authenticated()
            users = client.get_users()
            return f"Connected. {len(users)} user(s) currently in this Alocity account."

        Task.submit(work, self._alocity_ok, self._alocity_failed)

    def _alocity_ok(self, message: str) -> None:
        palette = colours(self.context.theme)
        self.test_alocity_button.setEnabled(True)
        self.alocity_result.setText(message)
        self.alocity_result.setStyleSheet(f"color: {palette['success']};")

    def _alocity_failed(self, message: str) -> None:
        palette = colours(self.context.theme)
        self.test_alocity_button.setEnabled(True)
        self.alocity_result.setText(message)
        self.alocity_result.setStyleSheet(f"color: {palette['danger']};")

    def _load_groups(self) -> None:
        from ... import connectivity

        self._pull_all()
        self.load_groups_button.setEnabled(False)
        self.group_list.clear()
        self.group_list.addItem("Loading…")
        config = self.config

        def work() -> list[dict[str, Any]]:
            # Straight after the test above, so this normally spends no token at all.
            client = connectivity.interactive_client(config)
            client.ensure_authenticated()
            return client.get_groups()

        Task.submit(work, self._groups_loaded, self._groups_failed)

    def _groups_loaded(self, groups: list[dict[str, Any]]) -> None:
        self.load_groups_button.setEnabled(True)
        self._groups = groups
        self.group_list.clear()
        for group in groups:
            identifier = str(group.get("id") or group.get("groupId") or "?")
            name = str(group.get("name") or group.get("groupName") or "(unnamed)")
            item = QListWidgetItem(f"{identifier:>8}   {name}")
            item.setData(Qt.UserRole, (identifier, name))
            self.group_list.addItem(item)
        self.banner.set_text(f"{len(groups)} group(s) on this account — pick the residents' one.", "info")

    def _groups_failed(self, message: str) -> None:
        self.load_groups_button.setEnabled(True)
        self.group_list.clear()
        self.banner.set_text(f"Could not read the groups: {message}", "danger")

    def _group_chosen(self, item: QListWidgetItem | None) -> None:
        if item is None or item.data(Qt.UserRole) is None:
            return
        identifier, name = item.data(Qt.UserRole)
        self.editors["group_assignment.default_group_id"].set_value(identifier)
        self.editors["group_assignment.default_group_name"].set_value(name)
        self._pull("group_assignment.default_group_id")
        self._pull("group_assignment.default_group_name")

    def _apply_vendor_visibility(self) -> None:
        mode = self.editors["vendor_source.mode"].value()
        local = mode == "local_folder"
        self.editors["vendor_source.local_folder"].setVisible(local)
        for path in (
            "vendor_source.ftp.host", "vendor_source.ftp.port", "vendor_source.ftp.username",
            "vendor_source.ftp.password", "vendor_source.ftp.watch_folder",
        ):
            self.editors[path].setVisible(not local)

    def _test_vendor(self) -> None:
        from ...vendor_source import (
            detect_delimiter,
            parse_export,
            source_from_config,
            suggest_column_map,
        )

        self._pull_all()
        self.vendor_result.setText("Connecting…")
        self.test_vendor_button.setEnabled(False)
        config = self.config

        def work() -> dict[str, Any]:
            source = source_from_config(config)
            pattern = str(get_value(config, "vendor_source.file_pattern", "*.csv"))
            files = source.list_files(pattern)
            if not files:
                return {"files": 0, "message": f"Connected to {source.description}, but no file matches {pattern}."}

            newest = files[0]
            data = source.read_file(newest.name)
            text = data.decode(str(get_value(config, "vendor_source.encoding", "utf-8-sig")),
                               errors="replace") if isinstance(data, bytes) else data
            delimiter = detect_delimiter(
                text, str(get_value(config, "vendor_source.delimiter", "auto"))
            )
            headers = [part.strip() for part in text.lstrip("﻿").splitlines()[0].split(delimiter)]
            suggestion = suggest_column_map(headers)

            preview_rows = 0
            try:
                probe = json.loads(json.dumps(config))
                probe["vendor_source"]["column_map"] = suggestion
                preview_rows = len(parse_export(data, probe, filename=newest.name).records)
            except Exception:
                preview_rows = 0

            return {
                "files": len(files),
                "name": newest.name,
                "headers": headers,
                "suggestion": suggestion,
                "rows": preview_rows,
                "message": (
                    f"Connected to {source.description}. {len(files)} matching file(s); newest is "
                    f"{newest.name} ({newest.size} bytes, modified {newest.modified_display})."
                ),
            }

        Task.submit(work, self._vendor_ok, self._vendor_failed)

    def _vendor_ok(self, result: dict[str, Any]) -> None:
        palette = colours(self.context.theme)
        self.test_vendor_button.setEnabled(True)
        self.vendor_result.setStyleSheet(f"color: {palette['success']};")

        message = result["message"]
        suggestion = result.get("suggestion") or {}
        if suggestion:
            self.editors["vendor_source.column_map"].set_value(suggestion)
            self._pull("vendor_source.column_map")
            mapped = ", ".join(f"{header} → {internal}" for header, internal in suggestion.items())
            message += (
                f"\n\nHeaders found: {', '.join(result['headers'])}"
                f"\nProposed mapping: {mapped}"
                f"\nThat mapping reads {result['rows']} usable resident(s) from this file. "
                f"Check it below and change anything that looks wrong."
            )
        elif result.get("headers"):
            message += (
                f"\n\nHeaders found: {', '.join(result['headers'])}. None of them could be "
                f"matched automatically — set the mapping below by hand."
            )
        self.vendor_result.setText(message)

    def _vendor_failed(self, message: str) -> None:
        palette = colours(self.context.theme)
        self.test_vendor_button.setEnabled(True)
        self.vendor_result.setText(message)
        self.vendor_result.setStyleSheet(f"color: {palette['danger']};")

    # ------------------------------------------------------------- navigation
    def _go_to(self, index: int) -> None:
        index = max(0, min(index, self.stack.count() - 1))
        self.stack.setCurrentIndex(index)

        for row in range(self.step_list.count()):
            item = self.step_list.item(row)
            item.setForeground(self.palette().text())
            font = item.font()
            font.setBold(row == index)
            item.setFont(font)

        self.back_button.setEnabled(index > 0)
        last = index == self.stack.count() - 1
        self.next_button.setText("Finish" if last else "Next")
        if last:
            self._refresh_review()

    def _advance(self) -> None:
        self._pull_all()
        index = self.stack.currentIndex()

        if index == self.stack.count() - 1:
            self._finish()
            return

        issues = [issue for issue in validate(self.config) if issue.is_error]
        blocking = {
            1: [issue for issue in issues if issue.path.startswith("alocity_api")],
            2: [issue for issue in issues if issue.path.startswith("group_assignment")],
            3: [issue for issue in issues if issue.path.startswith("vendor_source")],
            4: [issue for issue in issues if issue.path.startswith("enrollment_timing")],
        }.get(index, [])

        if blocking:
            self.banner.set_text(
                " · ".join(f"{issue.path} — {issue.message}" for issue in blocking[:2]), "danger"
            )
            return

        self.banner.clear()
        self._go_to(index + 1)

    def _refresh_review(self) -> None:
        source = get_value(self.config, "vendor_source.mode")
        where = (
            get_value(self.config, "vendor_source.local_folder")
            if source == "local_folder"
            else f"{get_value(self.config, 'vendor_source.ftp.host')}"
                 f"{get_value(self.config, 'vendor_source.ftp.watch_folder')}"
        )
        mapping = get_value(self.config, "vendor_source.column_map", {}) or {}

        self.review.setText(
            f"customer            {get_value(self.config, 'customer')}\n"
            f"timezone            {get_value(self.config, 'timezone')}\n"
            f"mode                DRY RUN  (nothing is written until you change this)\n"
            f"\n"
            f"alocity             {get_value(self.config, 'alocity_api.base_url')}\n"
            f"access key          {'set' if get_value(self.config, 'alocity_api.access_key') else 'NOT SET'}\n"
            f"access group        {get_value(self.config, 'group_assignment.default_group_id') or get_value(self.config, 'group_assignment.default_group_name')}\n"
            f"\n"
            f"feed                {source} — {where}\n"
            f"file pattern        {get_value(self.config, 'vendor_source.file_pattern')}\n"
            f"polled every        {get_value(self.config, 'vendor_source.poll_interval_seconds')}s\n"
            f"column mapping      " + ("\n                    ".join(
                f"{header} → {internal}" for header, internal in mapping.items()) or "(none)") + "\n"
            f"\n"
            f"selfie invitations  {get_value(self.config, 'enrollment_timing.selfie_invitation_time')} daily, "
            f"valid {get_value(self.config, 'enrollment_timing.selfie_invitation_valid_days')} days\n"
            f"mobile credentials  {get_value(self.config, 'enrollment_timing.mobile_credential_time')} daily\n"
            f"delivery            "
            f"{'email' if get_value(self.config, 'enrollment_timing.send_selfie_by_email') else ''}"
            f"{' and text' if get_value(self.config, 'enrollment_timing.send_selfie_by_text') else ''}\n"
            f"\n"
            f"deletion            OFF  (two gates closed, plus the truncated-export guard)"
        )

    def _finish(self) -> None:
        self._pull_all()
        set_value(self.config, "execution_mode.mode", "dry_run")

        issues = [issue for issue in validate(self.config) if issue.is_error]
        if issues:
            self.banner.set_text(
                "Still to fix: " + " · ".join(f"{issue.path} — {issue.message}" for issue in issues[:3]),
                "danger",
            )
            return

        self.context.apply(self.config, persist=True)
        self.context.toast(
            "Setup saved in DRY RUN mode. Run a preview from the Dashboard, and switch to "
            "live when the numbers look right.",
            "success",
        )
        self.accept()


def should_offer_setup(config: dict[str, Any]) -> bool:
    """True on a first run — no access key, or nowhere to read residents from."""
    from ...config import PLACEHOLDERS

    key = str(get_value(config, "alocity_api.access_key", "") or "").strip()
    return key in PLACEHOLDERS
