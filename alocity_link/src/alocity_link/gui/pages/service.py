"""The service screen: is it installed, is it running, and when did it last do anything.

Two different things can be driving the sync — the Windows Service, or this application —
and both are shown here side by side, because "is it actually running?" is the first
question anyone asks and the hardest one to answer from a log file.

The timeline at the bottom answers the second question: when did the invitations actually
go out, and when is the next batch due.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ... import SERVICE_NAME, runtime
from ...schema import get_value
from ...service import service_control
from ...state_store import read_snapshot
from ..context import AppContext
from ..engine_bridge import Task
from ..theme import colours, mono_font
from ..widgets import (
    Banner,
    CountdownCard,
    KeyValueGrid,
    card,
    format_timestamp,
    section_title,
)


class ServicePage(QWidget):
    title = "Service"
    subtitle = "The Windows Service, its schedule, and when each process last ran"

    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.context = context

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
        top.addWidget(self._build_service_card(), 3)
        top.addWidget(self._build_engine_card(), 2)
        layout.addLayout(top)

        layout.addWidget(section_title(
            "Schedule",
            "What the running engine will do next. These are the engine's own timings, not a "
            "copy of the configuration.",
        ))
        layout.addWidget(self._build_clocks())

        layout.addWidget(self._build_timeline())
        layout.addWidget(self._build_event_log())
        layout.addStretch(1)

        context.monitor.status.connect(self.on_status)
        context.monitor.tick.connect(self.on_tick)
        context.controller.started.connect(self.refresh)
        context.controller.stopped.connect(self.refresh)

        self.refresh()

    # ------------------------------------------------------------------ layout
    def _build_service_card(self) -> QWidget:
        frame, layout = card()
        header = QHBoxLayout()
        header.addWidget(section_title(f"Windows Service — {SERVICE_NAME}"), 1)
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.refresh)
        header.addWidget(refresh, 0, Qt.AlignRight)
        layout.addLayout(header)

        self.service_grid = KeyValueGrid()
        for key in ("Status", "Process id", "Start type", "Recovery", "Binary", "Heartbeat",
                    "Settings"):
            self.service_grid.add(key, mono=(key == "Binary"))
        layout.addWidget(self.service_grid)

        buttons = QGridLayout()
        buttons.setSpacing(8)
        self.button_install = QPushButton("Install service")
        self.button_install.setObjectName("Primary")
        self.button_start = QPushButton("Start")
        self.button_stop = QPushButton("Stop")
        self.button_restart = QPushButton("Restart")
        self.button_uninstall = QPushButton("Uninstall")
        self.button_uninstall.setObjectName("Danger")

        for index, button in enumerate(
            (self.button_install, self.button_start, self.button_stop,
             self.button_restart, self.button_uninstall)
        ):
            buttons.addWidget(button, index // 3, index % 3)
        layout.addLayout(buttons)

        self.button_install.clicked.connect(lambda: self._action("install"))
        self.button_start.clicked.connect(lambda: self._action("start"))
        self.button_stop.clicked.connect(lambda: self._action("stop"))
        self.button_restart.clicked.connect(lambda: self._action("restart"))
        self.button_uninstall.clicked.connect(self._confirm_uninstall)

        self.service_output = QLabel("")
        self.service_output.setObjectName("Muted")
        self.service_output.setWordWrap(True)
        layout.addWidget(self.service_output)
        return frame

    def _build_engine_card(self) -> QWidget:
        frame, layout = card()
        layout.addWidget(section_title(
            "Run it from this application",
            "For a machine where the service is not installed yet, or to rehearse a cycle "
            "with the log in front of you. Only one of the two may run at a time — they "
            "share a state file lock.",
        ))

        self.engine_state = QLabel("Not running here")
        self.engine_state.setObjectName("CardValue")
        layout.addWidget(self.engine_state)

        row = QHBoxLayout()
        self.button_engine_start = QPushButton("Start engine here")
        self.button_engine_start.setObjectName("Primary")
        self.button_engine_stop = QPushButton("Stop")
        row.addWidget(self.button_engine_start)
        row.addWidget(self.button_engine_stop)
        row.addStretch(1)
        layout.addLayout(row)

        self.button_engine_start.clicked.connect(self._start_engine)
        self.button_engine_stop.clicked.connect(self._stop_engine)

        self.engine_note = QLabel("")
        self.engine_note.setObjectName("Muted")
        self.engine_note.setWordWrap(True)
        layout.addWidget(self.engine_note)
        layout.addStretch(1)
        return frame

    def _build_clocks(self) -> QWidget:
        holder = QWidget()
        grid = QGridLayout(holder)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(12)

        self.clock_poll = CountdownCard("Next file poll")
        self.clock_selfie = CountdownCard("Next selfie sweep")
        self.clock_credential = CountdownCard("Next credential sweep")
        self.clock_scheduled = CountdownCard("Next scheduled cycle")

        for index, widget in enumerate(
            (self.clock_poll, self.clock_selfie, self.clock_credential, self.clock_scheduled)
        ):
            grid.addWidget(widget, 0, index)
            grid.setColumnStretch(index, 1)
        return holder

    def _build_timeline(self) -> QWidget:
        frame, layout = card()
        header = QHBoxLayout()
        header.addWidget(section_title(
            "When things actually ran",
            "Every cycle, sweep and resident action this installation has recorded, newest "
            "first — including the exact moment each invitation went out.",
        ), 1)
        reload_button = QPushButton("Reload")
        reload_button.clicked.connect(self.refresh_timeline)
        header.addWidget(reload_button, 0, Qt.AlignRight | Qt.AlignTop)
        layout.addLayout(header)

        self.sweep_summary = QLabel("")
        self.sweep_summary.setObjectName("Muted")
        self.sweep_summary.setWordWrap(True)
        layout.addWidget(self.sweep_summary)

        self.timeline = QTableWidget(0, 4)
        self.timeline.setHorizontalHeaderLabels(["When", "What", "Who", "Detail"])
        self.timeline.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.timeline.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.timeline.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.timeline.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.timeline.verticalHeader().setVisible(False)
        self.timeline.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.timeline.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.timeline.setMinimumHeight(240)
        layout.addWidget(self.timeline)
        return frame

    def _build_event_log(self) -> QWidget:
        frame, layout = card()
        header = QHBoxLayout()
        header.addWidget(section_title(
            "Windows event log",
            "What Windows itself recorded about the service — the place a failed start "
            "shows up when the application log has nothing.",
        ), 1)
        load = QPushButton("Read the event log")
        load.clicked.connect(self._load_event_log)
        header.addWidget(load, 0, Qt.AlignRight | Qt.AlignTop)
        layout.addLayout(header)

        self.event_log = QPlainTextEdit()
        self.event_log.setReadOnly(True)
        self.event_log.setFont(mono_font(9))
        self.event_log.setMaximumHeight(170)
        self.event_log.setPlaceholderText("Not loaded.")
        layout.addWidget(self.event_log)
        return frame

    # ----------------------------------------------------------------- refresh
    def refresh(self) -> None:
        Task.submit(service_control.query, self._apply_service_status, self._show_error)
        self.refresh_timeline()
        self._refresh_engine_card()

    def _apply_service_status(self, status: service_control.ServiceStatus) -> None:
        palette = colours(self.context.theme)
        self.service_grid.set("Status", status.summary)
        self.service_grid.set("Process id", str(status.pid) if status.pid else "—")
        self.service_grid.set("Start type", status.start_type or "—")
        self.service_grid.set("Recovery", status.failure_actions or "—")
        self.service_grid.set("Binary", status.binary_path or "—")

        label = self.service_grid.value_label("Status")
        if label is not None:
            label.setStyleSheet(
                f"color: {palette['success'] if status.running else palette['text_muted']}; font-weight: 600;"
            )

        self.button_install.setEnabled(not status.installed)
        self.button_start.setEnabled(status.installed and not status.running)
        self.button_stop.setEnabled(status.running)
        self.button_restart.setEnabled(status.installed)
        self.button_uninstall.setEnabled(status.installed)

        if not service_control.IS_WINDOWS:
            self.banner.set_text(
                "Windows Services are only available on Windows. Everything else in this "
                "application works here; the service buttons will not.",
                "info",
            )
        elif not service_control.is_admin():
            self.banner.set_text(
                "Installing, starting or stopping a service needs administrator rights. "
                "This application is not running elevated.",
                "warning",
            )
            self.banner.set_action("Restart as administrator", self._elevate)
        elif not status.installed:
            self.banner.set_text(
                "The service is not installed. Install it so the sync keeps running after a "
                "reboot, with nobody logged in.",
                "warning",
            )
        elif status.running:
            self.banner.set_text(
                f"{SERVICE_NAME} is running and set to {status.start_type or 'start automatically'}.",
                "success",
            )
        else:
            self.banner.set_text(f"{SERVICE_NAME} is installed but stopped.", "warning")

    def _refresh_engine_card(self) -> None:
        running = self.context.controller.running
        self.engine_state.setText("Running in this application" if running else "Not running here")
        self.button_engine_start.setEnabled(not running)
        self.button_engine_stop.setEnabled(running)
        self.engine_note.setText(
            f"Mode: {self.context.mode_label}. "
            + ("Closing the window stops it." if running else
               "Starting here takes the state lock, so the service must be stopped first.")
        )

    def refresh_timeline(self) -> None:
        Task.submit(lambda: self.context.history.recent_actions(200), self._apply_timeline, None)

        state = read_snapshot(get_value(self.context.config, "state_file", None))
        sweeps = state.get("sweeps", {})
        stats = state.get("stats", {})
        self.sweep_summary.setText(
            f"Selfie sweep last ran {sweeps.get('selfie_last_run_date') or 'never'} · "
            f"credential sweep {sweeps.get('credential_last_run_date') or 'never'} · "
            f"last export {stats.get('last_file_name') or 'none'} "
            f"({format_timestamp(stats.get('last_file_at'))}) · "
            f"{stats.get('cycles_total') or 0} cycles in total"
        )

    def _apply_timeline(self, rows: list[dict[str, Any]]) -> None:
        self.timeline.setRowCount(0)
        palette = colours(self.context.theme)
        pretty = {
            "created": "Resident created",
            "invited": "Invitation sent",
            "credentialed": "Credential issued",
            "deleted": "Resident deleted",
            "would_create": "Would create (dry run)",
            "would_invite": "Would invite (dry run)",
            "would_credential": "Would issue (dry run)",
            "would_delete": "Would delete (dry run)",
            "sweep_selfie": "Selfie sweep",
            "sweep_credential": "Credential sweep",
            "known_issue": "Known issue",
            "error": "Error",
            "warning": "Warning",
        }

        for row in rows:
            index = self.timeline.rowCount()
            self.timeline.insertRow(index)
            kind = str(row.get("kind", ""))
            cells = [
                format_timestamp(row.get("at"), "%d %b %H:%M:%S"),
                pretty.get(kind, kind.replace("_", " ").title()),
                str(row.get("email") or "—"),
                str(row.get("message") or row.get("detail") or ""),
            ]
            for column, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if kind in ("error", "known_issue"):
                    item.setForeground(palette_colour(palette["danger"]))
                elif kind.startswith("would_"):
                    item.setForeground(palette_colour(palette["text_muted"]))
                self.timeline.setItem(index, column, item)

    def on_status(self, status: dict[str, Any]) -> None:
        nxt = status.get("next") or {}
        if not nxt.get("selfie_at"):
            from ...scheduler import next_events_from_config

            nxt = {**next_events_from_config(self.context.config), **{k: v for k, v in nxt.items() if v}}

        self.clock_poll.set_target(nxt.get("poll_at"), label="engine is not running")
        self.clock_selfie.set_target(nxt.get("selfie_at"))
        self.clock_credential.set_target(nxt.get("credential_at"))
        self.clock_scheduled.set_target(nxt.get("scheduled_at"), label="automatic mode — not used")

        age = status.get("age_seconds")
        if status.get("state") == runtime.STATE_STOPPED and status.get("stale"):
            heartbeat = "no engine is publishing a heartbeat"
        else:
            heartbeat = f"{runtime.humanize_seconds(age)} ago · {status.get('runner', '?')}"
        self.service_grid.set("Heartbeat", heartbeat)

        # Make the settings watch visible: it is the reason no restart is needed.
        watch = status.get("config") or {}
        if watch.get("watching"):
            reloads = int(watch.get("reloads") or 0)
            last = watch.get("last_reload_at")
            summary = str(watch.get("last_reload_summary") or "")
            text = "watched — changes apply on the next poll"
            if reloads:
                text += (
                    f" · {reloads} applied so far, last {format_timestamp(last, '%d %b %H:%M')}"
                )
                if summary:
                    text += f" ({summary[:90]}{'…' if len(summary) > 90 else ''})"
            self.service_grid.set("Settings", text)
        else:
            self.service_grid.set(
                "Settings", "watched while the engine runs — changes apply on the next poll"
            )

        self._refresh_engine_card()

    def on_tick(self) -> None:
        for clock in (self.clock_poll, self.clock_selfie, self.clock_credential, self.clock_scheduled):
            clock.tick()

    # ----------------------------------------------------------------- actions
    def _action(self, name: str) -> None:
        self.service_output.setText(f"{name.title()}…")
        Task.submit(getattr(service_control, name), self._show_result, self._show_error)

    def _confirm_uninstall(self) -> None:
        if QMessageBox.question(
            self, "Remove the service",
            f"Remove {SERVICE_NAME} from this machine?\n\n"
            "Configuration, state and logs are left in place, so reinstalling later resumes "
            "rather than starting over.",
        ) == QMessageBox.Yes:
            self._action("uninstall")

    def _show_result(self, result: service_control.ServiceResult) -> None:
        self.service_output.setText(result.message)
        self.context.toast(result.message, "success" if result.ok else "danger")
        self.refresh()

    def _show_error(self, message: str) -> None:
        self.service_output.setText(message)
        self.context.toast(message, "danger")

    def _elevate(self) -> None:
        if service_control.relaunch_as_admin():
            self.context.toast("Restarting with administrator rights…", "info")
        else:
            QMessageBox.information(
                self, "Could not elevate",
                "Close the application and reopen it with 'Run as administrator'.",
            )

    def _start_engine(self) -> None:
        errors = [issue for issue in self.context.issues() if issue.is_error]
        if errors:
            QMessageBox.warning(
                self, "Configuration is not usable",
                "\n".join(f"• {issue.path}: {issue.message}" for issue in errors),
            )
            return
        if self.context.live and QMessageBox.question(
            self, "Start in LIVE mode",
            "The engine is set to LIVE. Real Alocity users will be created and real "
            "invitations sent to residents.\n\nStart it?",
        ) != QMessageBox.Yes:
            return
        self.context.controller.start(loop=True)
        self._refresh_engine_card()

    def _stop_engine(self) -> None:
        self.context.controller.stop()
        self._refresh_engine_card()

    def _load_event_log(self) -> None:
        self.event_log.setPlainText("Reading…")
        Task.submit(service_control.event_log_tail, self.event_log.setPlainText, self._show_error, 30)


def palette_colour(value: str):
    from PySide6.QtGui import QBrush, QColor

    return QBrush(QColor(value))
