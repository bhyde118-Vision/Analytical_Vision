"""The live transfer view: who has reached Alocity, and how long the rest will take.

Green, amber, red, grey — one colour per resident, answering the only question anyone
actually asks during a rollout: *is my list in there yet?*

    green   created in Alocity, invitation sent and credential issued
    amber   created, but still waiting on an invitation or a credential
    red     something failed — the reason is on the row
    grey    in the export, not transferred yet

Beside it, the throttle. Provisioning one resident costs two Alocity calls, so the rate
limit is the whole of the arithmetic: at the documented 100 requests a minute a
4,500-resident backfill is about ninety minutes, and doubling the limit halves that. The
slider shows what each setting is worth before anyone asks Alocity to raise it.
"""

from __future__ import annotations

import json
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ... import runtime
from ...schema import get_value, set_value
from ...state_store import read_snapshot
from ...transfer import compare_rates, estimate_transfer
from ..context import AppContext
from ..engine_bridge import Task
from ..theme import colours
from ..widgets import Banner, StatCard, card, format_timestamp, section_title

DONE = "done"
PARTIAL = "partial"
FAILED = "failed"
WAITING = "waiting"

STATE_LABEL = {
    DONE: "In Alocity · enrolled",
    PARTIAL: "In Alocity · enrolling",
    FAILED: "Failed",
    WAITING: "Not transferred yet",
}

FILTERS = (
    ("all", "Everyone"),
    (WAITING, "Not transferred yet"),
    (PARTIAL, "Still enrolling"),
    (FAILED, "Failed"),
    (DONE, "Fully enrolled"),
)


class LivePage(QWidget):
    title = "Live transfer"
    subtitle = "Who has reached Alocity, how fast, and how long the rest will take"

    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.context = context
        self._rows: list[dict[str, Any]] = []
        self._export_emails: list[tuple[str, str]] = []
        self._applying = False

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
        layout.addWidget(self._build_counts())
        layout.addWidget(self._build_progress())

        middle = QHBoxLayout()
        middle.setSpacing(14)
        middle.addWidget(self._build_throttle(), 2)
        middle.addWidget(self._build_rates(), 3)
        layout.addLayout(middle)

        layout.addWidget(self._build_table())

        context.monitor.status.connect(self.on_status)
        context.config_changed.connect(lambda _config: self.reload())

        self.reload()

    # ------------------------------------------------------------------- layout
    def _build_counts(self) -> QWidget:
        holder = QWidget()
        holder.setObjectName("Transparent")
        grid = QGridLayout(holder)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(12)

        self.card_done = StatCard("In Alocity", "0", "created and fully enrolled")
        self.card_partial = StatCard("Enrolling", "0", "created, invitation or credential pending")
        self.card_failed = StatCard("Failed", "0", "needs attention")
        self.card_waiting = StatCard("Not yet", "0", "in the export, not transferred")
        self.card_rate = StatCard("Throughput", "—", "Alocity calls per minute")

        for index, widget in enumerate(
            (self.card_done, self.card_partial, self.card_failed, self.card_waiting, self.card_rate)
        ):
            grid.addWidget(widget, 0, index)
            grid.setColumnStretch(index, 1)
        return holder

    def _build_progress(self) -> QWidget:
        frame, layout = card()
        layout.addWidget(section_title(
            "Transfer",
            "Live from the running engine — the same numbers whether it runs here or as the "
            "Windows Service.",
        ))

        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.bar.setFormat("nothing in flight")
        self.bar.setMinimumHeight(26)
        # The shared chunk colour is the bright accent, which the caption sits on top of
        # once the bar is half full. A dimmer fill keeps the text legible either side of
        # the boundary.
        self.bar.setStyleSheet(
            f"QProgressBar::chunk {{ background-color: "
            f"{colours(self.context.theme)['accent_dim']}; border-radius: 5px; }}"
        )
        layout.addWidget(self.bar)

        self.eta = QLabel("")
        self.eta.setObjectName("CardValue")
        layout.addWidget(self.eta)

        self.eta_detail = QLabel("")
        self.eta_detail.setObjectName("Muted")
        self.eta_detail.setWordWrap(True)
        layout.addWidget(self.eta_detail)
        return frame

    def _build_throttle(self) -> QWidget:
        frame, layout = card()
        layout.addWidget(section_title(
            "Throttle",
            "Alocity's documented default is 100 requests a minute per account. Raising this "
            "only helps if Alocity has agreed to it for this account — the client simply "
            "obeys whatever number is here.",
        ))

        row = QHBoxLayout()
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(10, 600)
        self.slider.setSingleStep(10)
        self.slider.setPageStep(50)
        self.slider.setTickInterval(100)
        self.slider.setTickPosition(QSlider.TicksBelow)
        self.slider.valueChanged.connect(self._on_slider)

        self.spin = QSpinBox()
        self.spin.setRange(1, 10000)
        self.spin.setSuffix(" /min")
        self.spin.valueChanged.connect(self._on_spin)

        row.addWidget(self.slider, 1)
        row.addWidget(self.spin, 0)
        layout.addLayout(row)

        buttons = QHBoxLayout()
        self.apply_button = QPushButton("Apply the throttle")
        self.apply_button.setObjectName("Primary")
        self.apply_button.clicked.connect(self.apply_throttle)
        reset = QPushButton("Back to 100")
        reset.clicked.connect(lambda: self.spin.setValue(100))
        buttons.addWidget(self.apply_button)
        buttons.addWidget(reset)
        buttons.addStretch(1)
        layout.addLayout(buttons)

        self.throttle_note = QLabel("")
        self.throttle_note.setObjectName("Muted")
        self.throttle_note.setWordWrap(True)
        layout.addWidget(self.throttle_note)
        layout.addStretch(1)
        return frame

    def _build_rates(self) -> QWidget:
        frame, layout = card()
        layout.addWidget(section_title(
            "What each rate is worth",
            "For the residents still waiting, at two calls each.",
        ))

        self.rates = QTableWidget(0, 3)
        self.rates.setHorizontalHeaderLabels(["Requests / minute", "Alocity calls", "Time to finish"])
        for index in range(3):
            self.rates.horizontalHeader().setSectionResizeMode(index, QHeaderView.Stretch)
        self.rates.verticalHeader().setVisible(False)
        self.rates.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.rates.setSelectionMode(QAbstractItemView.NoSelection)
        self.rates.setMinimumHeight(190)
        layout.addWidget(self.rates)
        return frame

    def _build_table(self) -> QWidget:
        frame, layout = card()

        header = QHBoxLayout()
        header.addWidget(section_title(
            "Residents",
            "Green is in Alocity and fully enrolled, amber is created but still enrolling, "
            "red needs attention, grey is waiting its turn.",
        ), 1)

        self.search = QLineEdit()
        self.search.setPlaceholderText("Search…")
        self.search.setMaximumWidth(220)
        self.search.textChanged.connect(self._apply_filter)
        header.addWidget(self.search, 0, Qt.AlignTop)

        self.filter = QComboBox()
        for value, label in FILTERS:
            self.filter.addItem(label, value)
        self.filter.currentIndexChanged.connect(self._apply_filter)
        header.addWidget(self.filter, 0, Qt.AlignTop)

        self.load_button = QPushButton("Include the waiting export")
        self.load_button.clicked.connect(self.load_export)
        header.addWidget(self.load_button, 0, Qt.AlignTop)

        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.reload)
        header.addWidget(refresh, 0, Qt.AlignTop)
        layout.addLayout(header)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["", "Resident", "State", "When", "Detail"])
        head = self.table.horizontalHeader()
        head.setSectionResizeMode(0, QHeaderView.Fixed)
        head.setSectionResizeMode(1, QHeaderView.Stretch)
        head.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        head.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        head.setSectionResizeMode(4, QHeaderView.Stretch)
        self.table.setColumnWidth(0, 34)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.setMinimumHeight(300)
        layout.addWidget(self.table)

        self.count_label = QLabel("")
        self.count_label.setObjectName("Muted")
        layout.addWidget(self.count_label)
        return frame

    def refresh_static(self) -> None:
        """Re-apply everything colour-dependent after a theme change."""
        self.bar.setStyleSheet(
            f"QProgressBar::chunk {{ background-color: "
            f"{colours(self.context.theme)['accent_dim']}; border-radius: 5px; }}"
        )
        self._apply_filter()
        self._refresh_counts()

    # --------------------------------------------------------------------- data
    def reload(self) -> None:
        """Rebuild the list from local state, which is what the engine writes as it goes."""
        state = read_snapshot(get_value(self.context.config, "state_file", None))
        known_bad = set(state.get("known_bad_user_ids", {}).keys())

        rows: list[dict[str, Any]] = []
        for payload in state.get("managed_users", {}).values():
            if not isinstance(payload, dict):
                continue
            email = str(payload.get("email", ""))
            selfie_pending = bool(payload.get("selfie_pending"))
            credential_pending = bool(payload.get("credential_pending"))
            error = str(payload.get("last_error") or "")
            user_id = str(payload.get("user_id", ""))

            if error or user_id in known_bad:
                state_key = FAILED
                detail = error or "on a known-bad Alocity record"
            elif selfie_pending or credential_pending:
                state_key = PARTIAL
                waiting_for = [
                    name for name, pending in
                    (("invitation", selfie_pending), ("credential", credential_pending))
                    if pending
                ]
                detail = "waiting on the " + " and ".join(waiting_for)
            else:
                state_key = DONE
                detail = f"id {user_id}"

            rows.append({
                "email": email,
                "name": "",
                "state": state_key,
                "when": payload.get("credential_issued_at") or payload.get("selfie_sent_at")
                or payload.get("provisioned_at"),
                "detail": detail,
            })

        transferred = {row["email"] for row in rows}
        for email, name in self._export_emails:
            if email not in transferred:
                rows.append({
                    "email": email, "name": name, "state": WAITING,
                    "when": None, "detail": "in the export, not created yet",
                })
            else:
                for row in rows:
                    if row["email"] == email:
                        row["name"] = name

        order = {FAILED: 0, WAITING: 1, PARTIAL: 2, DONE: 3}
        self._rows = sorted(rows, key=lambda row: (order.get(row["state"], 9), row["email"]))
        self._apply_filter()
        self._refresh_counts()
        self._load_throttle()

    def load_export(self) -> None:
        """Add everyone in the waiting export, so the ones still to come are visible too."""
        self.load_button.setEnabled(False)
        self.banner.set_text("Reading the waiting export…", "info")
        config = self.context.config

        def work() -> list[tuple[str, str]]:
            from ...vendor_source import parse_export, source_from_config

            source = source_from_config(config)
            pattern = str(get_value(config, "vendor_source.file_pattern", "*.csv"))
            files = source.list_files(pattern)
            if not files:
                from ...errors import VendorSourceError

                raise VendorSourceError(f"Nothing at {source.description} matches {pattern}.")
            parsed = parse_export(source.read_file(files[0].name), config, filename=files[0].name)
            return [(record.email, record.display_name) for record in parsed.records]

        Task.submit(work, self._export_loaded, self._export_failed)

    def _export_loaded(self, entries: list[tuple[str, str]]) -> None:
        self.load_button.setEnabled(True)
        self._export_emails = entries
        self.banner.set_text(
            f"{len(entries)} resident(s) in the waiting export. Anyone not yet in Alocity is "
            f"listed in grey below.",
            "success",
        )
        self.reload()

    def _export_failed(self, message: str) -> None:
        self.load_button.setEnabled(True)
        self.banner.set_text(message, "warning")

    # ------------------------------------------------------------------ display
    def _apply_filter(self) -> None:
        palette = colours(self.context.theme)
        needle = self.search.text().strip().lower()
        wanted = self.filter.currentData()

        dots = {
            DONE: palette["success"],
            PARTIAL: palette["warning"],
            FAILED: palette["danger"],
            WAITING: palette["text_muted"],
        }

        visible = [
            row for row in self._rows
            if (wanted in ("all", row["state"]))
            and (not needle or needle in f"{row['email']} {row['name']}".lower())
        ]

        self.table.setRowCount(0)
        for row in visible[:2000]:
            index = self.table.rowCount()
            self.table.insertRow(index)

            dot = QTableWidgetItem("●")
            dot.setForeground(_brush(dots[row["state"]]))
            dot.setTextAlignment(Qt.AlignCenter)
            self.table.setItem(index, 0, dot)

            name = row["name"] or row["email"]
            label = name if not row["name"] else f"{row['name']}  ·  {row['email']}"
            for column, text in enumerate(
                (label, STATE_LABEL[row["state"]], format_timestamp(row["when"], "%d %b %H:%M"),
                 row["detail"]),
                start=1,
            ):
                item = QTableWidgetItem(str(text))
                if row["state"] == FAILED:
                    item.setForeground(_brush(palette["danger"]))
                elif row["state"] == WAITING:
                    item.setForeground(_brush(palette["text_muted"]))
                self.table.setItem(index, column, item)

        shown = min(len(visible), 2000)
        self.count_label.setText(
            f"{shown} shown of {len(self._rows)}"
            + ("  ·  first 2,000 rows" if len(visible) > 2000 else "")
        )

    def _refresh_counts(self) -> None:
        palette = colours(self.context.theme)
        counts = {key: 0 for key in (DONE, PARTIAL, FAILED, WAITING)}
        for row in self._rows:
            counts[row["state"]] += 1

        self.card_done.set_value(f"{counts[DONE]:,}")
        self.card_done.set_accent(palette["success"] if counts[DONE] else None)
        self.card_partial.set_value(f"{counts[PARTIAL]:,}")
        self.card_partial.set_accent(palette["warning"] if counts[PARTIAL] else None)
        self.card_failed.set_value(f"{counts[FAILED]:,}")
        self.card_failed.set_accent(palette["danger"] if counts[FAILED] else None)
        self.card_waiting.set_value(f"{counts[WAITING]:,}")

        self._refresh_rates(counts[WAITING])

    def _refresh_rates(self, waiting: int) -> None:
        from ...runtime import humanize_seconds

        sample = waiting or 4500
        self.rates.setRowCount(0)
        for rate, seconds in compare_rates(sample):
            index = self.rates.rowCount()
            self.rates.insertRow(index)
            for column, text in enumerate(
                (f"{rate:,}", f"{sample * 2:,}", humanize_seconds(seconds))
            ):
                item = QTableWidgetItem(text)
                if rate == self.spin.value():
                    item.setForeground(_brush(colours(self.context.theme)["accent"]))
                self.rates.setItem(index, column, item)

        if not waiting:
            self.rates.setToolTip("Nothing is waiting, so these use a 4,500-resident backfill.")

    # ------------------------------------------------------------------- status
    def on_status(self, status: dict[str, Any]) -> None:
        palette = colours(self.context.theme)
        progress = status.get("progress") or {}
        api = status.get("api") or {}

        total = int(progress.get("total") or 0)
        done = int(progress.get("done") or 0)
        phase = str(progress.get("phase") or "idle")
        running = bool(total) and phase != "idle"

        observed = progress.get("observed_calls_per_minute")
        limit = int(api.get("rate_limit") or get_value(
            self.context.config, "alocity_api.max_requests_per_minute", 100) or 100)
        used = int(api.get("rate_used_last_minute") or 0)

        self.card_rate.set_value(
            f"{observed:.0f}" if observed else f"{used}",
            f"of {limit} allowed · {api.get('requests_this_run', 0)} this run",
        )
        self.card_rate.set_accent(
            palette["warning"] if observed and observed >= limit * 0.95 else None
        )

        # The headline and the sentence beneath it must always describe the same thing.
        # While a run is under way that is the run; otherwise it is whoever is still
        # waiting in the export.
        waiting = sum(1 for row in self._rows if row["state"] == WAITING)

        if running:
            self.bar.setRange(0, total)
            self.bar.setValue(done)
            self.bar.setFormat(f"{_phase_label(phase)}  %v of %m  (%p%)")
            self.eta.setText(
                runtime.humanize_seconds(float(progress.get("eta_seconds") or 0)) + " remaining"
            )
            self.eta.setStyleSheet(f"color: {palette['accent']};")
            self.eta_detail.setText(
                f"{_phase_label(phase)} — {done:,} of {total:,}, {max(0, total - done):,} to go."
                + (f" Running at {observed:.0f} Alocity call(s) a minute." if observed else "")
            )
            return

        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.bar.setFormat("nothing in flight")

        if waiting:
            estimate = estimate_transfer(waiting, limit, observed_calls_per_minute=observed)
            self.eta.setText(runtime.humanize_seconds(estimate.seconds_remaining) + " once it starts")
            self.eta.setStyleSheet("")
            self.eta_detail.setText(
                f"{estimate.describe()}  ·  {estimate.calls_remaining:,} Alocity calls at two "
                f"per resident."
            )
            return

        self.eta.setText("Idle")
        self.eta.setStyleSheet("")
        self.eta_detail.setText(
            "Nothing waiting. Use “Include the waiting export” to see who is still to come."
        )

    # ----------------------------------------------------------------- throttle
    def _load_throttle(self) -> None:
        current = int(get_value(self.context.config, "alocity_api.max_requests_per_minute", 100) or 100)
        self._applying = True
        try:
            self.spin.setValue(current)
            self.slider.setValue(min(max(current, self.slider.minimum()), self.slider.maximum()))
        finally:
            self._applying = False
        self._describe_throttle(current)

    def _on_slider(self, value: int) -> None:
        if self._applying:
            return
        self._applying = True
        self.spin.setValue(value)
        self._applying = False
        self._describe_throttle(value)

    def _on_spin(self, value: int) -> None:
        if self._applying:
            return
        self._applying = True
        self.slider.setValue(min(max(value, self.slider.minimum()), self.slider.maximum()))
        self._applying = False
        self._describe_throttle(value)

    def _describe_throttle(self, value: int) -> None:
        from ...runtime import humanize_seconds

        waiting = sum(1 for row in self._rows if row["state"] == WAITING) or 4500
        estimate = estimate_transfer(waiting, value)
        saved = ""
        current = int(get_value(self.context.config, "alocity_api.max_requests_per_minute", 100) or 100)
        if value != current:
            saved = f"  (currently {current}/min — not applied yet)"

        self.throttle_note.setText(
            f"At {value} request(s) a minute, {waiting:,} resident(s) take about "
            f"{humanize_seconds(estimate.limited_seconds)}.{saved}"
        )
        self._refresh_rates(sum(1 for row in self._rows if row["state"] == WAITING))

    def apply_throttle(self) -> None:
        """Save the new limit. A running engine picks it up without re-authenticating."""
        value = self.spin.value()
        config = json.loads(json.dumps(
            {key: item for key, item in self.context.config.items() if not key.startswith("_")}
        ))
        set_value(config, "alocity_api.max_requests_per_minute", value)
        self.context.apply(config, persist=True)

        message = f"Throttle set to {value} request(s) a minute."
        if value > 100:
            message += (
                " Alocity's documented default is 100 — this only takes effect if Alocity has "
                "raised the limit for this account."
            )
        self.context.toast(message, "warning" if value > 100 else "success")
        self._describe_throttle(value)


_PHASE = {
    "creating": "Creating residents",
    "inviting": "Sending invitations",
    "crediting": "Issuing credentials",
    "idle": "Idle",
}


def _phase_label(phase: str) -> str:
    """A phase name added later must show up as itself, not crash this screen."""
    return _PHASE.get(phase, str(phase).replace("_", " ").capitalize() or "Working")


def _brush(colour: str):
    from PySide6.QtGui import QBrush, QColor

    return QBrush(QColor(colour))
