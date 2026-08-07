"""The dashboard: what is happening, what happens next, and what just happened.

The clock row is the part that matters most day to day. A service that runs quietly is
hard to trust; showing exactly when the next poll, the next selfie sweep and the next
credential sweep fire — with a live countdown to each — turns "it's running" into
something an operator can actually see.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ...schema import get_value
from ..context import AppContext
from ..engine_bridge import Task
from ..theme import colours
from ..widgets import (
    ActivityFeed,
    Banner,
    BarChart,
    CountdownCard,
    KeyValueGrid,
    StatCard,
    card,
    format_timestamp,
    section_title,
)


class DashboardPage(QWidget):
    title = "Dashboard"
    subtitle = "Live state, the next scheduled runs, and the last cycle"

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
        layout.setSpacing(16)

        self.banner = Banner()
        layout.addWidget(self.banner)

        layout.addWidget(self._build_stats())
        layout.addWidget(section_title(
            "Next scheduled runs",
            "Every countdown below comes from the engine itself — the same clock the "
            "service uses to decide when to act.",
        ))
        layout.addWidget(self._build_clocks())

        middle = QHBoxLayout()
        middle.setSpacing(16)
        middle.addWidget(self._build_last_cycle(), 3)
        middle.addWidget(self._build_actions(), 2)
        layout.addLayout(middle)

        bottom = QHBoxLayout()
        bottom.setSpacing(16)
        bottom.addWidget(self._build_chart(), 3)
        bottom.addWidget(self._build_feed(), 4)
        layout.addLayout(bottom)

        layout.addStretch(1)

        context.monitor.status.connect(self.on_status)
        context.monitor.tick.connect(self.on_tick)
        context.monitor.events.connect(self.on_events)
        context.config_changed.connect(lambda _config: self.refresh_static())

        self.refresh_static()
        self.refresh_history()

    # ------------------------------------------------------------------ layout
    def _build_stats(self) -> QWidget:
        holder = QWidget()
        grid = QGridLayout(holder)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(12)

        self.card_state = StatCard("Engine", "—", "waiting for a heartbeat")
        self.card_mode = StatCard("Mode", "—", "")
        self.card_tracked = StatCard("Residents tracked", "0", "created by this integration")
        self.card_selfie = StatCard("Awaiting selfie", "0", "invitation not yet sent")
        self.card_credential = StatCard("Awaiting credential", "0", "credential not yet issued")
        self.card_errors = StatCard("Last cycle errors", "0", "")

        for index, widget in enumerate(
            (self.card_state, self.card_mode, self.card_tracked,
             self.card_selfie, self.card_credential, self.card_errors)
        ):
            grid.addWidget(widget, 0, index)
            grid.setColumnStretch(index, 1)
        return holder

    def _build_clocks(self) -> QWidget:
        holder = QWidget()
        grid = QGridLayout(holder)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(12)

        self.clock_poll = CountdownCard("Next file poll")
        self.clock_selfie = CountdownCard("Selfie invitations")
        self.clock_credential = CountdownCard("Mobile credentials")
        self.clock_scheduled = CountdownCard("Scheduled cycle")
        self.clock_digest = CountdownCard("Daily digest")

        for index, widget in enumerate(
            (self.clock_poll, self.clock_selfie, self.clock_credential,
             self.clock_scheduled, self.clock_digest)
        ):
            grid.addWidget(widget, 0, index)
            grid.setColumnStretch(index, 1)
        return holder

    def _build_last_cycle(self) -> QWidget:
        frame, layout = card()
        layout.addWidget(section_title("Last cycle"))

        self.cycle_grid = KeyValueGrid()
        for key in (
            "File", "Finished", "Trigger", "Usable rows", "Set aside",
            "Created", "Already provisioned", "Removal candidates", "Duration", "Errors",
        ):
            self.cycle_grid.add(key)
        layout.addWidget(self.cycle_grid)
        layout.addStretch(1)
        return frame

    def _build_actions(self) -> QWidget:
        frame, layout = card()
        layout.addWidget(section_title(
            "Run something now",
            "Manual runs use the same code path as the service, and honour the same mode.",
        ))

        self.button_preview = QPushButton("Preview next export  (never writes)")
        self.button_preview.setObjectName("Primary")
        self.button_cycle = QPushButton("Run one cycle now")
        self.button_selfie = QPushButton("Send pending selfie invitations")
        self.button_credential = QPushButton("Issue pending mobile credentials")
        self.button_test = QPushButton("Test the Alocity connection")

        for button in (
            self.button_preview, self.button_cycle, self.button_selfie,
            self.button_credential, self.button_test,
        ):
            button.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
            layout.addWidget(button)

        self.action_result = QLabel("")
        self.action_result.setObjectName("Muted")
        self.action_result.setWordWrap(True)
        layout.addWidget(self.action_result)
        layout.addStretch(1)

        self.button_preview.clicked.connect(self._on_preview)
        self.button_cycle.clicked.connect(self._on_run_cycle)
        self.button_selfie.clicked.connect(self._on_selfie)
        self.button_credential.clicked.connect(self._on_credential)
        self.button_test.clicked.connect(self._on_test)
        return frame

    def _build_chart(self) -> QWidget:
        frame, layout = card()
        layout.addWidget(section_title("Last 30 days"))
        self.chart = BarChart(self.context.theme)
        layout.addWidget(self.chart)
        self.totals_label = QLabel("")
        self.totals_label.setObjectName("Muted")
        layout.addWidget(self.totals_label)
        return frame

    def _build_feed(self) -> QWidget:
        frame, layout = card()
        header = QHBoxLayout()
        header.addWidget(section_title("Activity"), 1)
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.refresh_history)
        header.addWidget(refresh, 0, Qt.AlignRight)
        layout.addLayout(header)

        self.feed = ActivityFeed(self.context.theme)
        self.feed.setMinimumHeight(190)
        layout.addWidget(self.feed)
        return frame

    # ----------------------------------------------------------------- updates
    def refresh_static(self) -> None:
        palette = colours(self.context.theme)
        live = self.context.live
        self.card_mode.set_value(
            self.context.mode_label,
            "real users, invitations and credentials" if live
            else "reads for real, writes nothing",
        )
        self.card_mode.set_accent(palette["live"] if live else palette["dry_run"])

        for widget in (self.chart, self.feed):
            widget.set_theme(self.context.theme)
        for clock in (self.clock_poll, self.clock_selfie, self.clock_credential,
                      self.clock_scheduled, self.clock_digest):
            clock.set_theme(self.context.theme)

        errors = [issue for issue in self.context.issues() if issue.is_error]
        if errors:
            self.banner.set_text(
                f"{len(errors)} configuration problem(s) must be fixed before the engine can "
                f"run: {errors[0].path} — {errors[0].message}",
                "danger",
            )
        elif live:
            self.banner.set_text(
                "LIVE mode — every cycle creates real Alocity users and sends real "
                "invitations to residents.",
                "warning",
            )
        else:
            self.banner.set_text(
                "DRY RUN — the engine authenticates and reads the real directory, so these "
                "numbers are genuine, but no write is ever sent.",
                "info",
            )

    def refresh_history(self) -> None:
        Task.submit(self.context.history.daily_totals, self._apply_chart, None, 30)
        Task.submit(self.context.history.totals, self._apply_totals, None)

    def _apply_chart(self, rows: list[dict[str, Any]]) -> None:
        self.chart.set_data(rows)

    def _apply_totals(self, totals: dict[str, int]) -> None:
        self.totals_label.setText(
            f"Since installation: {totals.get('cycles', 0)} cycles · "
            f"{totals.get('created', 0)} residents created · "
            f"{totals.get('invited', 0)} invitations · "
            f"{totals.get('credentialed', 0)} credentials · "
            f"{totals.get('errors', 0)} errors"
        )

    def on_status(self, status: dict[str, Any]) -> None:
        palette = colours(self.context.theme)
        state = str(status.get("state", "stopped"))
        activity = str(status.get("activity") or "")
        runner = str(status.get("runner") or "")

        pretty = {
            "working": "Working", "idle": "Idle", "starting": "Starting",
            "stopped": "Stopped", "error": "Error",
        }.get(state, state.title())
        self.card_state.set_value(
            pretty,
            f"{activity} · {runner}" if activity and runner else (activity or "not running"),
        )
        self.card_state.set_accent({
            "working": palette["accent"],
            "idle": palette["success"],
            "starting": palette["warning"],
            "error": palette["danger"],
            "stopped": palette["text_muted"],
        }.get(state))

        counters = status.get("counters") or {}
        self.card_tracked.set_value(counters.get("managed_total", 0))
        sweeps = status.get("sweeps_today") or {}
        self.card_selfie.set_value(
            counters.get("selfie_pending", 0),
            f"invitation not yet sent · {sweeps.get('invitations_sent', 0)} sent today",
        )
        self.card_credential.set_value(
            counters.get("credential_pending", 0),
            f"credential not yet issued · {sweeps.get('credentials_issued', 0)} issued today",
        )

        last = status.get("last_cycle") or {}
        errors = last.get("errors") or []
        self.card_errors.set_value(len(errors), (errors[0][:80] + "…") if errors else "clean")
        self.card_errors.set_accent(palette["danger"] if errors else None)

        self.cycle_grid.set("File", last.get("filename") or "—")
        self.cycle_grid.set("Finished", format_timestamp(last.get("finished_at")))
        self.cycle_grid.set("Trigger", str(last.get("trigger") or "—"))
        usable = int(last.get("vendor_rows") or 0) - int(last.get("skipped_rows") or 0)
        self.cycle_grid.set("Usable rows", str(usable if last else "—"))
        self.cycle_grid.set("Set aside", str(last.get("skipped_rows", "—")))
        self.cycle_grid.set("Created", str(last.get("new_users_created", "—")))
        self.cycle_grid.set("Already provisioned", str(last.get("already_provisioned", "—")))
        self.cycle_grid.set("Removal candidates", str(last.get("removal_candidates", "—")))
        duration = last.get("duration_seconds")
        self.cycle_grid.set("Duration", f"{float(duration):.1f}s" if duration is not None else "—")
        self.cycle_grid.set("Errors", "\n".join(errors[:5]) if errors else "none")

        nxt = status.get("next") or {}
        if not nxt.get("selfie_at"):
            # Nothing is publishing a heartbeat — show what the configuration says would
            # happen, so the schedule is visible even while the engine is stopped.
            from ...scheduler import next_events_from_config

            nxt = {**next_events_from_config(self.context.config), **{k: v for k, v in nxt.items() if v}}

        self.clock_poll.set_target(nxt.get("poll_at"), label="engine is not running")
        self.clock_selfie.set_target(
            nxt.get("selfie_at"),
            label=self._sweep_label("enrollment_timing.selfie_invitation_time", nxt.get("selfie_at")),
        )
        self.clock_credential.set_target(
            nxt.get("credential_at"),
            label=self._sweep_label("enrollment_timing.mobile_credential_time", nxt.get("credential_at")),
        )
        self.clock_scheduled.set_target(nxt.get("scheduled_at"), label="automatic mode — not used")
        self.clock_digest.set_target(nxt.get("digest_at"), label="digest disabled")

    def _sweep_label(self, config_key: str, iso_timestamp: str | None) -> str:
        configured = get_value(self.context.config, config_key, "")
        when = format_timestamp(iso_timestamp, "%a %d %b")
        return f"daily at {configured} · next {when}" if iso_timestamp else f"daily at {configured}"

    def on_tick(self) -> None:
        for clock in (self.clock_poll, self.clock_selfie, self.clock_credential,
                      self.clock_scheduled, self.clock_digest):
            clock.tick()

    def on_events(self, events: list) -> None:
        self.feed.set_events(events[-200:])

    # ----------------------------------------------------------------- actions
    def _engine(self):
        engine = self.context.controller.engine
        if engine is None:
            self.action_result.setText(
                "Start the engine first — use Start on the toolbar, or run it as a service "
                "and use the Service tab."
            )
        return engine

    def _on_preview(self) -> None:
        engine = self._engine()
        if engine is None:
            return
        self.action_result.setText("Reading the export and the Alocity directory…")
        Task.submit(engine.preview_cycle, self._show_preview, self._show_error)

    def _show_preview(self, preview: dict[str, Any]) -> None:
        if not preview.get("file"):
            self.action_result.setText(preview.get("message", "Nothing to preview."))
            return
        result = preview["result"]
        self.action_result.setText(
            f"{preview['file']}: {len(result.net_new)} net-new, "
            f"{len(result.already_provisioned)} already provisioned, "
            f"{len(result.removal_candidates)} removal candidates, "
            f"{len(preview['skipped'])} rows set aside. Nothing was written."
        )
        self.context.toast(f"Preview of {preview['file']} complete.", "success")

    def _on_run_cycle(self) -> None:
        engine = self._engine()
        if engine is None:
            return
        self.action_result.setText("Running a cycle…")
        Task.submit(lambda: engine.run_cycle(trigger="manual"), self._show_cycle, self._show_error)

    def _show_cycle(self, summary: Any) -> None:
        if summary is None:
            self.action_result.setText("No unprocessed export was waiting; nothing to do.")
            return
        self.action_result.setText(summary.log_line())
        self.refresh_history()

    def _on_selfie(self) -> None:
        engine = self._engine()
        if engine is None:
            return
        self.action_result.setText("Sending pending selfie invitations…")
        Task.submit(
            lambda: engine.run_selfie_sweep(force=True),
            lambda count: self._show_sweep("invitation", count),
            self._show_error,
        )

    def _on_credential(self) -> None:
        engine = self._engine()
        if engine is None:
            return
        self.action_result.setText("Issuing pending mobile credentials…")
        Task.submit(
            lambda: engine.run_credential_sweep(force=True),
            lambda count: self._show_sweep("credential", count),
            self._show_error,
        )

    def _show_sweep(self, noun: str, count: int) -> None:
        self.action_result.setText(f"{count} {noun}(s) processed.")
        self.refresh_history()

    def _on_test(self) -> None:
        from ... import connectivity

        self.action_result.setText("Checking the Alocity connection…")

        def work() -> str:
            client = connectivity.interactive_client(self.context.config)
            reused = client.token_is_usable
            client.ensure_authenticated()
            users = client.get_users()
            expiry = client.token_expires_at
            return (
                ("Connected, on the token already held. " if reused else "Authenticated. ")
                + f"{len(users)} user(s) readable"
                + (f", token expires {expiry.astimezone():%H:%M}." if expiry else ".")
            )

        Task.submit(work, self._show_ok, self._show_error)

    def _show_ok(self, message: str) -> None:
        self.action_result.setText(message)
        self.context.toast(message, "success")

    def _show_error(self, message: str) -> None:
        self.action_result.setText(message)
        self.context.toast(message, "danger")
