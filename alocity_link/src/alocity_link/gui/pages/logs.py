"""The log screen: the activity log, live, with a filter and a search box.

The log is the record of what actually happened, and in dry-run it is a precise preview of
what a live run would do — every intended write is written with a ``[DRY RUN]`` prefix.
Tailing it here saves a trip to the folder and a text editor that locks the file.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QTextCursor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ...logging_setup import log_path, rotated_log_files
from ..context import AppContext
from ..theme import colours, mono_font

LEVELS = ("ALL", "DEBUG", "INFO", "WARNING", "ERROR")
MAX_LINES = 4000


class LogsPage(QWidget):
    title = "Logs"
    subtitle = "The activity log, tailed live"

    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.context = context
        self._offset = 0
        self._current: Path | None = None
        self._lines: list[str] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(10)

        layout.addLayout(self._build_toolbar())

        self.view = QPlainTextEdit()
        self.view.setReadOnly(True)
        self.view.setFont(mono_font(9))
        self.view.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.view.setMaximumBlockCount(MAX_LINES + 200)
        layout.addWidget(self.view, 1)

        self.status = QLabel("")
        self.status.setObjectName("Muted")
        layout.addWidget(self.status)

        self._timer = QTimer(self)
        self._timer.setInterval(1500)
        self._timer.timeout.connect(self._tail)

        context.config_changed.connect(lambda _config: self.reload_files())
        self.reload_files()

    def _build_toolbar(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(8)

        self.file_picker = QComboBox()
        self.file_picker.currentIndexChanged.connect(self._on_file_changed)
        row.addWidget(self.file_picker, 2)

        self.level = QComboBox()
        self.level.addItems(LEVELS)
        self.level.setCurrentText("ALL")
        self.level.currentTextChanged.connect(self._render)
        row.addWidget(self.level, 0)

        self.search = QLineEdit()
        self.search.setPlaceholderText("Filter lines containing…")
        self.search.textChanged.connect(self._render)
        row.addWidget(self.search, 2)

        self.follow = QCheckBox("Follow")
        self.follow.setChecked(True)
        self.follow.toggled.connect(self._on_follow)
        row.addWidget(self.follow)

        reload_button = QPushButton("Reload")
        reload_button.clicked.connect(self.reload_current)
        row.addWidget(reload_button)

        open_folder = QPushButton("Open folder")
        open_folder.clicked.connect(self._open_folder)
        row.addWidget(open_folder)

        copy = QPushButton("Copy visible")
        copy.clicked.connect(self._copy)
        row.addWidget(copy)
        return row

    # -------------------------------------------------------------------- data
    def reload_files(self) -> None:
        self.file_picker.blockSignals(True)
        self.file_picker.clear()
        files = rotated_log_files(self.context.config)
        if not files:
            self.file_picker.addItem(f"{log_path(self.context.config)} (not created yet)", None)
        for path in files:
            label = path.name + ("  · current" if path.suffix != ".1" and path.name.endswith(".log") else "")
            self.file_picker.addItem(label, str(path))
        self.file_picker.blockSignals(False)
        self.file_picker.setCurrentIndex(0)
        self._on_file_changed()

    def _on_file_changed(self) -> None:
        data = self.file_picker.currentData()
        self._current = Path(data) if data else None
        self.reload_current()

    def reload_current(self) -> None:
        self._lines = []
        self._offset = 0
        if self._current is None or not self._current.exists():
            self.view.setPlainText("The log file does not exist yet — it is created the first "
                                   "time the engine runs.")
            self.status.setText("")
            return
        self._read_new()
        self._render()
        if self.follow.isChecked():
            self._timer.start()

    def _read_new(self) -> bool:
        if self._current is None or not self._current.exists():
            return False
        try:
            size = self._current.stat().st_size
            if size < self._offset:  # the file rotated underneath us
                self._offset = 0
                self._lines = []
            with open(self._current, "r", encoding="utf-8", errors="replace") as handle:
                handle.seek(self._offset)
                chunk = handle.read()
                self._offset = handle.tell()
        except OSError as exc:
            self.status.setText(f"Could not read the log: {exc}")
            return False

        if not chunk:
            return False
        self._lines.extend(chunk.splitlines())
        if len(self._lines) > MAX_LINES:
            self._lines = self._lines[-MAX_LINES:]
        return True

    # ----------------------------------------------------------------- display
    def _render(self) -> None:
        palette = colours(self.context.theme)
        level = self.level.currentText()
        needle = self.search.text().strip().lower()

        def keep(line: str) -> bool:
            # Every line is "<date> <time> <LEVEL> <component> <message>", so the level is
            # the third whitespace-separated field. Matching it there rather than anywhere
            # in the line stops a message that merely mentions "ERROR" from being filtered
            # in as one.
            if level != "ALL":
                parts = line.split(maxsplit=3)
                if len(parts) < 3 or parts[2] != level:
                    return False
            return not needle or needle in line.lower()

        visible = [line for line in self._lines if keep(line)]
        self.view.clear()
        for line in visible[-MAX_LINES:]:
            self.view.appendHtml(_colourise(line, palette))
        self.view.moveCursor(QTextCursor.End)
        self.status.setText(
            f"{len(visible)} of {len(self._lines)} line(s)"
            + (f" · {self._current}" if self._current else "")
        )

    def _tail(self) -> None:
        if self._read_new():
            self._render()

    def _on_follow(self, following: bool) -> None:
        if following:
            self._timer.start()
        else:
            self._timer.stop()

    def _open_folder(self) -> None:
        target = log_path(self.context.config).parent
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    def _copy(self) -> None:
        from PySide6.QtWidgets import QApplication

        QApplication.clipboard().setText(self.view.toPlainText())
        self.context.toast("Visible log copied to the clipboard.", "success")

    def showEvent(self, event) -> None:  # noqa: N802 - Qt contract
        super().showEvent(event)
        if self.follow.isChecked():
            self._timer.start()

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt contract
        super().hideEvent(event)
        self._timer.stop()


def _colourise(line: str, palette: dict) -> str:
    escaped = (
        line.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    )
    if " ERROR " in line or " CRITICAL " in line:
        colour = palette["danger"]
    elif " WARNING " in line:
        colour = palette["warning"]
    elif "[DRY RUN]" in line:
        colour = palette["dry_run"]
    elif " DEBUG " in line:
        colour = palette["text_muted"]
    else:
        colour = palette["text"]
    return f'<span style="color:{colour}">{escaped}</span>'
