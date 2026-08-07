"""Reusable pieces of the interface: cards, countdown clocks, banners, charts, log views."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Callable, Sequence

from PySide6.QtCore import QDateTime, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QTextCursor
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .. import connectivity, runtime
from ..events import Event
from .theme import colours, mono_font


# --------------------------------------------------------------------------------------
# Layout helpers
# --------------------------------------------------------------------------------------

def card(*, spacing: int = 10, margins: tuple[int, int, int, int] = (16, 14, 16, 14)) -> tuple[QFrame, QVBoxLayout]:
    """A surface panel with a vertical layout already installed."""
    frame = QFrame()
    frame.setObjectName("Card")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(*margins)
    layout.setSpacing(spacing)
    return frame, layout


def section_title(text: str, help_text: str = "") -> QWidget:
    holder = QWidget()
    holder.setObjectName("Transparent")
    layout = QVBoxLayout(holder)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(2)
    title = QLabel(text)
    title.setObjectName("SectionTitle")
    layout.addWidget(title)
    if help_text:
        caption = QLabel(help_text)
        caption.setObjectName("SectionHelp")
        caption.setWordWrap(True)
        layout.addWidget(caption)
    return holder


def hline() -> QFrame:
    line = QFrame()
    line.setFrameShape(QFrame.HLine)
    line.setFixedHeight(1)
    return line


# --------------------------------------------------------------------------------------
# Cards
# --------------------------------------------------------------------------------------

class StatCard(QFrame):
    """A single headline number with a label and an optional caption."""

    clicked = Signal()

    def __init__(
        self,
        title: str,
        value: str = "—",
        caption: str = "",
        *,
        accent: str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self.setMinimumWidth(150)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(4)

        self._title = QLabel(title.upper())
        self._title.setObjectName("CardTitle")
        # Six cards across a 1360px window leaves under 200px each; without this, a title
        # as ordinary as "Residents tracked" is silently cut off mid-word.
        self._title.setWordWrap(True)
        self._value = QLabel(value)
        self._value.setObjectName("CardValue")
        self._caption = QLabel(caption)
        self._caption.setObjectName("CardCaption")
        self._caption.setWordWrap(True)

        layout.addWidget(self._title)
        layout.addWidget(self._value)
        layout.addWidget(self._caption)

        if accent:
            self.set_accent(accent)

    def set_value(self, value: Any, caption: str | None = None) -> None:
        self._value.setText(str(value))
        if caption is not None:
            self._caption.setText(caption)

    def set_caption(self, caption: str) -> None:
        self._caption.setText(caption)

    def set_accent(self, colour: str | None) -> None:
        self._value.setStyleSheet(f"color: {colour};" if colour else "")

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt contract
        self.clicked.emit()
        super().mousePressEvent(event)


class CountdownCard(QFrame):
    """A scheduled moment: what it is, when it fires, and how long until it does.

    This is what turns "the service runs at some point" into something an operator can
    actually see — the invitations go out at 08:10, and that is in 4h 12m.
    """

    def __init__(self, title: str, description: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self._target: datetime | None = None
        self._theme = "dark"

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(3)

        self._title = QLabel(title.upper())
        self._title.setObjectName("CardTitle")
        self._countdown = QLabel("—")
        self._countdown.setObjectName("CardValue")
        self._at = QLabel(description)
        self._at.setObjectName("CardCaption")
        self._at.setWordWrap(True)

        layout.addWidget(self._title)
        layout.addWidget(self._countdown)
        layout.addWidget(self._at)

    def set_target(self, iso_timestamp: str | None, *, label: str = "") -> None:
        if not iso_timestamp:
            self._target = None
            self._countdown.setText("—")
            self._at.setText(label or "not scheduled")
            return
        try:
            self._target = datetime.fromisoformat(str(iso_timestamp))
        except ValueError:
            self._target = None
        self._at.setText(label or (self._target.strftime("%a %d %b · %H:%M") if self._target else ""))
        self.tick()

    def tick(self) -> None:
        if self._target is None:
            return
        seconds = runtime.seconds_until(self._target.isoformat())
        if seconds is None:
            self._countdown.setText("—")
            return
        if seconds <= 0:
            self._countdown.setText("due now")
            self._countdown.setStyleSheet(f"color: {colours(self._theme)['accent']};")
            return
        self._countdown.setText(runtime.humanize_seconds(seconds))
        soon = seconds < 300
        self._countdown.setStyleSheet(
            f"color: {colours(self._theme)['accent']};" if soon else ""
        )

    def set_theme(self, theme: str) -> None:
        self._theme = theme


class Banner(QFrame):
    """An inline message strip — validation problems, mode warnings, results."""

    def __init__(self, text: str = "", level: str = "info", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 9, 12, 9)
        layout.setSpacing(10)

        self._label = QLabel(text)
        self._label.setWordWrap(True)
        self._label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self._label, 1)

        self._action = QPushButton()
        self._action.setVisible(False)
        layout.addWidget(self._action, 0, Qt.AlignRight)

        self.set_level(level)
        self.setVisible(bool(text))

    def set_text(self, text: str, level: str | None = None) -> None:
        self._label.setText(text)
        if level:
            self.set_level(level)
        self.setVisible(bool(text))

    def set_level(self, level: str) -> None:
        self.setObjectName({
            "info": "BannerInfo",
            "warning": "BannerWarning",
            "danger": "BannerDanger",
            "error": "BannerDanger",
            "success": "BannerSuccess",
        }.get(level, "BannerInfo"))
        self.style().unpolish(self)
        self.style().polish(self)

    def set_action(self, text: str, callback: Callable[[], None]) -> None:
        self._action.setText(text)
        try:
            self._action.clicked.disconnect()
        except (RuntimeError, TypeError):
            pass
        self._action.clicked.connect(callback)
        self._action.setVisible(True)

    def clear(self) -> None:
        self._label.setText("")
        self._action.setVisible(False)
        self.setVisible(False)


# --------------------------------------------------------------------------------------
# Activity feed and log view
# --------------------------------------------------------------------------------------

_KIND_COLOUR_KEY = {
    "error": "danger",
    "warning": "warning",
    "known_issue": "warning",
    "created": "success",
    "invited": "accent",
    "credentialed": "accent",
    "deleted": "danger",
    "cycle": "text_muted",
    "sweep": "accent",
    "service": "text_muted",
}


class ActivityFeed(QPlainTextEdit):
    """The live event stream, colour-coded by kind."""

    def __init__(self, theme: str = "dark", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setReadOnly(True)
        self.setFont(mono_font(9))
        self.setMaximumBlockCount(2000)
        self.setLineWrapMode(QPlainTextEdit.NoWrap)
        self._theme = theme
        self._seen: set[tuple[str, str]] = set()

    def set_theme(self, theme: str) -> None:
        self._theme = theme

    def append_event(self, event: Event) -> None:
        key = (event.at.isoformat(), event.message)
        if key in self._seen:
            return
        self._seen.add(key)
        if len(self._seen) > 4000:
            self._seen.clear()

        palette = colours(self._theme)
        colour = palette.get(_KIND_COLOUR_KEY.get(event.kind, "text"), palette["text"])
        stamp = event.at.astimezone().strftime("%H:%M:%S")
        self.appendHtml(
            f'<span style="color:{palette["text_muted"]}">{stamp}</span> '
            f'<span style="color:{colour}">{_escape(event.message)}</span>'
        )
        self.moveCursor(QTextCursor.End)

    def set_events(self, events: Sequence[Event]) -> None:
        self.clear()
        self._seen.clear()
        for event in events:
            self.append_event(event)


def _escape(text: str) -> str:
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


# --------------------------------------------------------------------------------------
# Chart
# --------------------------------------------------------------------------------------

class BarChart(QWidget):
    """A compact grouped bar chart for the last N days of activity.

    Hand-painted rather than pulled from a charting library: it keeps the packaged
    executable small and means one less dependency to ship to a customer's machine.
    """

    def __init__(self, theme: str = "dark", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._rows: list[dict[str, Any]] = []
        self._series = [("created", "Created"), ("invited", "Invited"), ("credentialed", "Credentials")]
        self._theme = theme
        self.setMinimumHeight(170)

    def set_theme(self, theme: str) -> None:
        self._theme = theme
        self.update()

    def set_data(self, rows: Sequence[dict[str, Any]]) -> None:
        self._rows = list(rows)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt contract
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        palette = colours(self._theme)

        width, height = self.width(), self.height()
        left, right, top, bottom = 8, 8, 14, 26
        plot_width = max(1, width - left - right)
        plot_height = max(1, height - top - bottom)

        painter.setPen(QPen(QColor(palette["border"]), 1))
        painter.drawLine(left, height - bottom, width - right, height - bottom)

        if not self._rows:
            painter.setPen(QColor(palette["text_muted"]))
            painter.drawText(self.rect(), Qt.AlignCenter, "No history yet")
            return

        peak = max(
            1,
            max(int(row.get(key) or 0) for row in self._rows for key, _ in self._series),
        )

        group_width = plot_width / len(self._rows)
        bar_width = max(1.5, (group_width - 3) / len(self._series))

        for index, row in enumerate(self._rows):
            group_x = left + index * group_width
            for series_index, (key, _label) in enumerate(self._series):
                value = int(row.get(key) or 0)
                if value <= 0:
                    continue
                bar_height = (value / peak) * plot_height
                x = group_x + series_index * bar_width
                y = height - bottom - bar_height
                painter.fillRect(
                    int(x), int(y), max(1, int(bar_width - 1)), int(bar_height),
                    QColor(palette["chart"][series_index % len(palette["chart"])]),
                )

        painter.setPen(QColor(palette["text_muted"]))
        font = painter.font()
        font.setPointSize(8)
        painter.setFont(font)

        first_day = str(self._rows[0].get("day", ""))[5:]
        last_day = str(self._rows[-1].get("day", ""))[5:]
        painter.drawText(left, height - 8, first_day)
        painter.drawText(width - right - 34, height - 8, last_day)
        painter.drawText(left, top, f"peak {peak}")

        legend_x = left + 70
        for series_index, (_key, label) in enumerate(self._series):
            colour = QColor(palette["chart"][series_index % len(palette["chart"])])
            painter.fillRect(legend_x, top - 8, 8, 8, colour)
            painter.drawText(legend_x + 12, top, label)
            legend_x += 26 + painter.fontMetrics().horizontalAdvance(label)


# --------------------------------------------------------------------------------------
# Misc
# --------------------------------------------------------------------------------------

class KeyValueGrid(QWidget):
    """A two-column label/value block used across the detail panels."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Transparent")
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(6)
        self._rows: dict[str, QLabel] = {}

    def add(self, key: str, value: str = "—", *, mono: bool = False) -> QLabel:
        row = QWidget()
        row.setObjectName("Transparent")
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        label = QLabel(key)
        label.setObjectName("Muted")
        label.setMinimumWidth(150)
        label.setAlignment(Qt.AlignLeft | Qt.AlignTop)

        value_label = QLabel(value)
        value_label.setWordWrap(True)
        value_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        if mono:
            value_label.setObjectName("Mono")

        layout.addWidget(label, 0)
        layout.addWidget(value_label, 1)
        self._layout.addWidget(row)
        self._rows[key] = value_label
        return value_label

    def set(self, key: str, value: str) -> None:
        if key in self._rows:
            self._rows[key].setText(str(value))

    def value_label(self, key: str) -> QLabel | None:
        return self._rows.get(key)


def format_timestamp(iso_timestamp: str | None, fmt: str = "%d %b %Y · %H:%M:%S") -> str:
    """Render an ISO timestamp in the viewer's local time, or an em dash."""
    if not iso_timestamp:
        return "—"
    try:
        stamp = datetime.fromisoformat(str(iso_timestamp))
    except ValueError:
        return str(iso_timestamp)
    return stamp.astimezone().strftime(fmt)


def relative_time(iso_timestamp: str | None) -> str:
    seconds = runtime.seconds_until(iso_timestamp)
    if seconds is None:
        return "—"
    if seconds >= 0:
        return f"in {runtime.humanize_seconds(seconds)}"
    return f"{runtime.humanize_seconds(-seconds)} ago"


def qdatetime(value: datetime) -> QDateTime:  # pragma: no cover - trivial adapter
    return QDateTime.fromSecsSinceEpoch(int(value.timestamp()))


# --------------------------------------------------------------------------------------
# Connection lights
# --------------------------------------------------------------------------------------

class StatusLight(QWidget):
    """One dependency: a coloured dot, its name, and one line of current state.

    Clicking it opens the screen that can do something about it — a red light nobody can
    act on is just decoration.
    """

    clicked = Signal()

    _COLOUR_KEY = {
        connectivity.OK: "success",
        connectivity.DEGRADED: "warning",
        connectivity.DOWN: "danger",
        connectivity.UNKNOWN: "text_muted",
        connectivity.OFF: "text_muted",
    }

    def __init__(self, label: str, theme: str = "dark", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Transparent")
        self.setCursor(Qt.PointingHandCursor)
        self._theme = theme

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 2, 0, 2)
        layout.setSpacing(8)

        self._dot = QLabel("●")
        self._dot.setFixedWidth(12)
        layout.addWidget(self._dot, 0, Qt.AlignTop)

        text = QVBoxLayout()
        text.setSpacing(0)
        self._label = QLabel(label)
        self._label.setObjectName("LightLabel")
        self._summary = QLabel("Not checked")
        self._summary.setObjectName("SidebarSubtitle")
        self._summary.setWordWrap(True)
        text.addWidget(self._label)
        text.addWidget(self._summary)
        layout.addLayout(text, 1)

        self.set_probe(connectivity.unknown(label))

    def set_probe(self, probe: "connectivity.Probe") -> None:
        palette = colours(self._theme)
        self._dot.setStyleSheet(
            f"color: {palette[self._COLOUR_KEY.get(probe.state, 'text_muted')]}; font-size: 13px;"
        )
        self._summary.setText(probe.summary)

        checked = ""
        if probe.checked_at:
            checked = f"\n\nChecked {relative_time(probe.checked_at)}"
            if probe.source == "heartbeat":
                checked += " — from the running engine, not a separate test"
        self.setToolTip((probe.detail or probe.summary) + checked)

    def set_theme(self, theme: str) -> None:
        self._theme = theme

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt contract
        self.clicked.emit()
        super().mousePressEvent(event)
