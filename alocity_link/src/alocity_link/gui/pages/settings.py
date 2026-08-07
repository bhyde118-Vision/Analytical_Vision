"""The settings screen — every value in config.json, editable, explained and validated.

The form is generated from the schema, so there is no list of fields kept in sync by hand:
adding a setting to ``schema.py`` makes it appear here, with its label, its help text, its
type-appropriate editor and its validation, automatically.

The raw JSON tab is deliberately kept alongside it. Some things are faster to fix by
typing, and a support call sometimes needs the whole file pasted in at once.
"""

from __future__ import annotations

import json
from typing import Any

from PySide6.QtCore import QTime, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from ... import paths
from ...config import merge_defaults, validate
from ...schema import (
    BOOLEAN,
    CHOICE,
    COLUMN_MAP,
    EXPORT_COLUMNS,
    FOLDER,
    INTEGER,
    INTERNAL_FIELDS,
    MULTILINE,
    OPTIONAL_INTERNAL_FIELDS,
    OPTIONAL_TIME,
    PASSWORD,
    SECTIONS,
    STRING_LIST,
    TIME,
    TIMEZONE,
    Field,
    default_config,
    get_value,
    set_value,
)
from ..context import AppContext
from ..engine_bridge import Task
from ..theme import colours, mono_font
from ..widgets import Banner, section_title


def _timezones() -> list[str]:
    try:
        from zoneinfo import available_timezones

        return sorted(available_timezones())
    except Exception:  # pragma: no cover - tiny platforms without tzdata
        return ["UTC", "America/New_York", "America/Chicago", "America/Denver", "America/Los_Angeles"]


class ColumnMapEditor(QWidget):
    """The vendor header → internal field mapping, as an editable two-column table."""

    changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["Column header in the export", "Internal field"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setMinimumHeight(160)
        self.table.itemChanged.connect(lambda _item: self.changed.emit())
        layout.addWidget(self.table)

        buttons = QHBoxLayout()
        add = QPushButton("Add mapping")
        remove = QPushButton("Remove selected")
        add.clicked.connect(lambda: self._add_row("", "first_name"))
        remove.clicked.connect(self._remove_selected)
        buttons.addWidget(add)
        buttons.addWidget(remove)
        buttons.addStretch(1)
        layout.addLayout(buttons)

    def _add_row(self, header: str, internal: str) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        self.table.setItem(row, 0, QTableWidgetItem(header))

        combo = QComboBox()
        combo.addItems(list(INTERNAL_FIELDS) + list(OPTIONAL_INTERNAL_FIELDS))
        if internal in [combo.itemText(index) for index in range(combo.count())]:
            combo.setCurrentText(internal)
        else:
            combo.addItem(internal)
            combo.setCurrentText(internal)
        combo.currentTextChanged.connect(lambda _text: self.changed.emit())
        self.table.setCellWidget(row, 1, combo)

    def _remove_selected(self) -> None:
        for index in sorted({item.row() for item in self.table.selectedItems()}, reverse=True):
            self.table.removeRow(index)
        self.changed.emit()

    def set_value(self, mapping: dict[str, str]) -> None:
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        for header, internal in (mapping or {}).items():
            self._add_row(str(header), str(internal))
        self.table.blockSignals(False)

    def value(self) -> dict[str, str]:
        mapping: dict[str, str] = {}
        for row in range(self.table.rowCount()):
            header_item = self.table.item(row, 0)
            combo = self.table.cellWidget(row, 1)
            header = header_item.text().strip() if header_item else ""
            if header and combo is not None:
                mapping[header] = combo.currentText()
        return mapping


class ExportColumnsEditor(QWidget):
    """Which columns the resident export contains, in what order, under what headings.

    Every available column is always listed — including the ones switched off — because
    the question people actually have is "can I get the member number out of this?", and a
    list that hides what is unticked cannot answer it.
    """

    changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        from ...export import COLUMNS

        self._columns = COLUMNS

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["Include", "Heading in the CSV"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setMinimumHeight(240)
        self.table.itemChanged.connect(self._on_item_changed)
        layout.addWidget(self.table)

        buttons = QHBoxLayout()
        up = QPushButton("Move up")
        down = QPushButton("Move down")
        reset = QPushButton("Reset to the standard layout")
        up.clicked.connect(lambda: self._move(-1))
        down.clicked.connect(lambda: self._move(1))
        reset.clicked.connect(self._reset)
        buttons.addWidget(up)
        buttons.addWidget(down)
        buttons.addWidget(reset)
        buttons.addStretch(1)
        layout.addLayout(buttons)

    # ------------------------------------------------------------------ internals
    def _on_item_changed(self, _item) -> None:
        self.changed.emit()

    def _add_row(self, key: str, heading: str, *, included: bool) -> None:
        from ...export import COLUMNS

        column = next((c for c in COLUMNS if c.key == key), None)
        if column is None:
            return

        row = self.table.rowCount()
        self.table.insertRow(row)

        tick = QTableWidgetItem(column.default_heading)
        tick.setFlags(tick.flags() | Qt.ItemIsUserCheckable)
        tick.setCheckState(Qt.Checked if included else Qt.Unchecked)
        tick.setData(Qt.UserRole, key)
        tick.setToolTip(column.description)
        self.table.setItem(row, 0, tick)

        name = QTableWidgetItem(heading or column.default_heading)
        name.setToolTip("Type over this to rename the column. Clear it for the standard name.")
        self.table.setItem(row, 1, name)

    def _move(self, delta: int) -> None:
        rows = sorted({item.row() for item in self.table.selectedItems()})
        if not rows:
            return
        row = rows[0]
        target = row + delta
        if not (0 <= target < self.table.rowCount()):
            return

        current = self._row_values()
        current.insert(target, current.pop(row))
        self._load(current)
        self.table.selectRow(target)
        self.changed.emit()

    def _row_values(self) -> list[tuple[str, str, bool]]:
        out: list[tuple[str, str, bool]] = []
        for row in range(self.table.rowCount()):
            tick = self.table.item(row, 0)
            name = self.table.item(row, 1)
            if tick is None:
                continue
            out.append((
                str(tick.data(Qt.UserRole) or ""),
                name.text().strip() if name else "",
                tick.checkState() == Qt.Checked,
            ))
        return out

    def _load(self, rows: list[tuple[str, str, bool]]) -> None:
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        for key, heading, included in rows:
            self._add_row(key, heading, included=included)
        self.table.blockSignals(False)

    def _reset(self) -> None:
        from ...export import default_layout

        self.set_value(default_layout())
        self.changed.emit()

    # --------------------------------------------------------------------- value
    def set_value(self, configured: Any) -> None:
        from ...export import resolve_layout

        chosen = resolve_layout(configured)
        chosen_keys = [key for key, _heading in chosen]
        headings = dict(chosen)

        rows = [(key, headings[key], True) for key in chosen_keys]
        # Everything not chosen still appears, unticked and in its natural position.
        rows += [
            (column.key, column.default_heading, False)
            for column in self._columns
            if column.key not in headings
        ]
        self._load(rows)

    def value(self) -> list[dict[str, str]]:
        return [
            {"key": key, "heading": heading}
            for key, heading, included in self._row_values()
            if included and key
        ]


class OptionalTimeEditor(QWidget):
    """A time that may also be "not set".

    A plain time picker cannot express "no fixed delivery time" — it would report 00:00 and
    quietly turn on a midnight deadline nobody asked for.
    """

    def __init__(self, on_change, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Transparent")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self.enabled = QCheckBox("Expect one daily")
        self.time = QTimeEdit()
        self.time.setDisplayFormat("HH:mm")
        self.time.setEnabled(False)

        self.enabled.toggled.connect(self.time.setEnabled)
        self.enabled.toggled.connect(lambda _checked: on_change())
        self.time.timeChanged.connect(lambda _time: on_change())

        layout.addWidget(self.enabled)
        layout.addWidget(self.time)
        layout.addStretch(1)

    def set_value(self, value: Any) -> None:
        text = str(value or "").strip()
        self.enabled.setChecked(bool(text))
        self.time.setEnabled(bool(text))
        hour, _, minute = (text or "00:00").partition(":")
        try:
            self.time.setTime(QTime(int(hour or 0), int(minute or 0)))
        except ValueError:
            self.time.setTime(QTime(0, 0))

    def value(self) -> str:
        return self.time.time().toString("HH:mm") if self.enabled.isChecked() else ""


class FieldEditor(QWidget):
    """One setting: label, the right kind of editor, its help text and its warnings."""

    changed = Signal()

    def __init__(self, field: Field, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.field = field
        self.editor: QWidget

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 10)
        layout.setSpacing(4)

        header = QHBoxLayout()
        header.setSpacing(8)
        label = QLabel(field.label)
        label.setStyleSheet("font-weight: 600;")
        header.addWidget(label)
        if field.danger:
            flag = QLabel("SAFETY")
            flag.setObjectName("PillNeutral")
            header.addWidget(flag)
        if field.advanced:
            flag = QLabel("ADVANCED")
            flag.setObjectName("PillNeutral")
            header.addWidget(flag)
        header.addStretch(1)
        if field.restart_required:
            hint = QLabel("applies on the next poll")
            hint.setObjectName("FieldHelp")
            header.addWidget(hint)
        layout.addLayout(header)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.editor = self._build_editor(field)
        row.addWidget(self.editor, 1)

        if field.kind == FOLDER:
            browse = QPushButton("Browse…")
            browse.clicked.connect(self._browse)
            row.addWidget(browse, 0)
        if field.kind == PASSWORD:
            self._reveal = QPushButton("Show")
            self._reveal.setCheckable(True)
            self._reveal.toggled.connect(self._toggle_reveal)
            row.addWidget(self._reveal, 0)
        if field.unit:
            unit = QLabel(field.unit)
            unit.setObjectName("Muted")
            row.addWidget(unit, 0)

        layout.addLayout(row)

        if field.help:
            help_label = QLabel(field.help)
            help_label.setObjectName("FieldHelp")
            help_label.setWordWrap(True)
            layout.addWidget(help_label)

        path_label = QLabel(field.path)
        path_label.setObjectName("FieldHelp")
        path_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(path_label)

    # ------------------------------------------------------------------ editor
    def _build_editor(self, field: Field) -> QWidget:
        if field.kind == BOOLEAN:
            widget = QCheckBox(field.label)
            widget.setText("")
            widget.stateChanged.connect(lambda _state: self.changed.emit())
            return widget

        if field.kind == INTEGER:
            widget = QSpinBox()
            widget.setRange(field.minimum if field.minimum is not None else -2_147_483_648,
                            field.maximum if field.maximum is not None else 2_147_483_647)
            widget.setGroupSeparatorShown(True)
            widget.valueChanged.connect(lambda _value: self.changed.emit())
            return widget

        if field.kind == CHOICE:
            widget = QComboBox()
            for value, label in field.choices:
                widget.addItem(label, value)
            widget.currentIndexChanged.connect(lambda _index: self.changed.emit())
            return widget

        if field.kind == TIMEZONE:
            widget = QComboBox()
            widget.setEditable(True)
            widget.addItems(_timezones())
            widget.currentTextChanged.connect(lambda _text: self.changed.emit())
            return widget

        if field.kind == TIME:
            widget = QTimeEdit()
            widget.setDisplayFormat("HH:mm")
            widget.timeChanged.connect(lambda _time: self.changed.emit())
            return widget

        if field.kind == OPTIONAL_TIME:
            return OptionalTimeEditor(self.changed.emit)

        if field.kind == COLUMN_MAP:
            widget = ColumnMapEditor()
            widget.changed.connect(self.changed.emit)
            return widget

        if field.kind == EXPORT_COLUMNS:
            widget = ExportColumnsEditor()
            widget.changed.connect(self.changed.emit)
            return widget

        if field.kind in (STRING_LIST, MULTILINE):
            widget = QPlainTextEdit()
            widget.setMaximumHeight(90)
            widget.textChanged.connect(self.changed.emit)
            return widget

        widget = QLineEdit()
        if field.placeholder:
            widget.setPlaceholderText(field.placeholder)
        if field.kind == PASSWORD:
            widget.setEchoMode(QLineEdit.Password)
        widget.textChanged.connect(lambda _text: self.changed.emit())
        return widget

    def _browse(self) -> None:
        current = str(self.value() or "")
        start = str(paths.resolve_under_root(current)) if current else str(paths.app_root())
        chosen = QFileDialog.getExistingDirectory(self, f"Choose a folder for {self.field.label}", start)
        if chosen:
            self.set_value(chosen)

    def _toggle_reveal(self, shown: bool) -> None:
        if isinstance(self.editor, QLineEdit):
            self.editor.setEchoMode(QLineEdit.Normal if shown else QLineEdit.Password)
            self._reveal.setText("Hide" if shown else "Show")

    # ------------------------------------------------------------------ values
    def set_value(self, value: Any) -> None:
        editor = self.editor
        editor.blockSignals(True)
        try:
            if isinstance(editor, OptionalTimeEditor):
                editor.set_value(value)
            elif isinstance(editor, QCheckBox):
                editor.setChecked(bool(value))
            elif isinstance(editor, QSpinBox):
                editor.setValue(int(value or 0))
            elif isinstance(editor, ColumnMapEditor):
                editor.set_value(value or {})
            elif isinstance(editor, ExportColumnsEditor):
                editor.set_value(value)
            elif isinstance(editor, QTimeEdit):
                text = str(value or "00:00")
                hour, _, minute = text.partition(":")
                editor.setTime(QTime(int(hour or 0), int(minute or 0)))
            elif isinstance(editor, QComboBox):
                if self.field.kind == CHOICE:
                    index = editor.findData(value)
                    editor.setCurrentIndex(index if index >= 0 else 0)
                else:
                    editor.setCurrentText(str(value or ""))
            elif isinstance(editor, QPlainTextEdit):
                if isinstance(value, (list, tuple)):
                    editor.setPlainText("\n".join(str(item) for item in value))
                else:
                    editor.setPlainText(str(value or ""))
            elif isinstance(editor, QLineEdit):
                editor.setText("" if value is None else str(value))
        finally:
            editor.blockSignals(False)

    def value(self) -> Any:
        editor = self.editor
        if isinstance(editor, OptionalTimeEditor):
            return editor.value()
        if isinstance(editor, QCheckBox):
            return editor.isChecked()
        if isinstance(editor, QSpinBox):
            return editor.value()
        if isinstance(editor, (ColumnMapEditor, ExportColumnsEditor)):
            return editor.value()
        if isinstance(editor, QTimeEdit):
            return editor.time().toString("HH:mm")
        if isinstance(editor, QComboBox):
            if self.field.kind == CHOICE:
                return editor.currentData()
            return editor.currentText().strip()
        if isinstance(editor, QPlainTextEdit):
            text = editor.toPlainText()
            if self.field.kind == STRING_LIST:
                return [line.strip() for line in text.splitlines() if line.strip()]
            return text
        if isinstance(editor, QLineEdit):
            return editor.text().strip()
        return None

    def set_enabled(self, enabled: bool) -> None:
        self.editor.setEnabled(enabled)
        self.setToolTip("" if enabled else "Not used with the current settings.")


class SettingsPage(QWidget):
    title = "Settings"
    subtitle = "Every value in config.json, with what it does and what it affects"

    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.context = context
        self.editors: dict[str, FieldEditor] = {}
        self._loading = False
        self._dirty = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(12)

        self.banner = Banner()
        layout.addWidget(self.banner)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_form_tab(), "Settings")
        self.tabs.addTab(self._build_json_tab(), "Raw JSON")
        self.tabs.addTab(self._build_tools_tab(), "Backups and tests")
        layout.addWidget(self.tabs, 1)

        layout.addWidget(self._build_footer())

        context.config_changed.connect(self.load_from_context)
        self.load_from_context()

    # ------------------------------------------------------------------ layout
    def _build_form_tab(self) -> QWidget:
        holder = QWidget()
        layout = QHBoxLayout(holder)
        layout.setContentsMargins(0, 12, 0, 0)
        layout.setSpacing(14)

        left = QVBoxLayout()
        left.setSpacing(8)
        self.section_list = QListWidget()
        self.section_list.setMaximumWidth(210)
        self.section_list.setFrameShape(QFrame.NoFrame)
        left.addWidget(self.section_list, 1)

        self.show_advanced = QCheckBox("Show advanced settings")
        self.show_advanced.toggled.connect(self._apply_visibility)
        left.addWidget(self.show_advanced)
        layout.addLayout(left, 0)

        self.pages = QStackedWidget()
        layout.addWidget(self.pages, 1)

        for section in SECTIONS:
            item = QListWidgetItem(section.title)
            item.setData(Qt.UserRole, section.key)
            self.section_list.addItem(item)
            self.pages.addWidget(self._build_section(section))

        self.section_list.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.section_list.setCurrentRow(0)
        return holder

    def _build_section(self, section) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)

        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(4, 4, 14, 12)
        layout.setSpacing(8)
        layout.addWidget(section_title(section.title, section.description))

        for field in section.fields:
            editor = FieldEditor(field)
            editor.changed.connect(self._on_edited)
            self.editors[field.path] = editor
            layout.addWidget(editor)

        layout.addStretch(1)
        scroll.setWidget(body)
        return scroll

    def _build_json_tab(self) -> QWidget:
        holder = QWidget()
        layout = QVBoxLayout(holder)
        layout.setContentsMargins(0, 12, 0, 0)
        layout.setSpacing(8)

        note = QLabel(
            "The whole file, exactly as it sits on disk. Applying here replaces every "
            "setting at once — the form above updates to match. Secrets are shown in full, "
            "so take care with screenshots."
        )
        note.setObjectName("SectionHelp")
        note.setWordWrap(True)
        layout.addWidget(note)

        self.json_editor = QPlainTextEdit()
        self.json_editor.setFont(mono_font(10))
        layout.addWidget(self.json_editor, 1)

        buttons = QHBoxLayout()
        apply_button = QPushButton("Apply to the form")
        apply_button.setObjectName("Primary")
        apply_button.clicked.connect(self._apply_json)
        reformat = QPushButton("Reformat")
        reformat.clicked.connect(self._reformat_json)
        reload_button = QPushButton("Reload from disk")
        reload_button.clicked.connect(self.load_from_context)
        buttons.addWidget(apply_button)
        buttons.addWidget(reformat)
        buttons.addWidget(reload_button)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        return holder

    def _build_tools_tab(self) -> QWidget:
        holder = QWidget()
        layout = QVBoxLayout(holder)
        layout.setContentsMargins(0, 12, 0, 0)
        layout.setSpacing(10)

        layout.addWidget(section_title(
            "Prove it works before you rely on it",
            "Each button uses the same code the service does, with the settings currently "
            "shown in the form.",
        ))

        row = QHBoxLayout()
        for label, handler in (
            ("Test the Alocity connection", self._test_alocity),
            ("Test the vendor feed", self._test_vendor),
            ("Send a test alert", self._test_alert),
        ):
            button = QPushButton(label)
            button.clicked.connect(handler)
            row.addWidget(button)
        row.addStretch(1)
        layout.addLayout(row)

        self.test_output = QPlainTextEdit()
        self.test_output.setReadOnly(True)
        self.test_output.setFont(mono_font(9))
        self.test_output.setMaximumHeight(180)
        layout.addWidget(self.test_output)

        layout.addWidget(section_title(
            "Backups",
            "Every save keeps a timestamped copy of the previous file, so a bad edit is "
            "always one restore away.",
        ))

        self.backup_list = QListWidget()
        self.backup_list.setMaximumHeight(160)
        layout.addWidget(self.backup_list)

        backup_row = QHBoxLayout()
        restore = QPushButton("Restore the selected backup")
        restore.clicked.connect(self._restore_backup)
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self._load_backups)
        open_folder = QPushButton("Open the installation folder")
        open_folder.clicked.connect(self._open_folder)
        backup_row.addWidget(restore)
        backup_row.addWidget(refresh)
        backup_row.addWidget(open_folder)
        backup_row.addStretch(1)
        layout.addLayout(backup_row)
        layout.addStretch(1)

        self._load_backups()
        return holder

    def _build_footer(self) -> QWidget:
        holder = QWidget()
        layout = QHBoxLayout(holder)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        self.status_label = QLabel("")
        self.status_label.setObjectName("Muted")
        layout.addWidget(self.status_label, 1)

        self.revert_button = QPushButton("Revert")
        self.revert_button.clicked.connect(self.load_from_context)
        self.defaults_button = QPushButton("Reset this section to defaults")
        self.defaults_button.clicked.connect(self._reset_section)
        self.save_button = QPushButton("Save changes")
        self.save_button.setObjectName("Primary")
        self.save_button.clicked.connect(self.save)

        layout.addWidget(self.defaults_button)
        layout.addWidget(self.revert_button)
        layout.addWidget(self.save_button)
        return holder

    # ------------------------------------------------------------------- state
    def load_from_context(self, config: dict[str, Any] | None = None) -> None:
        config = config or self.context.config
        self._loading = True
        try:
            for path, editor in self.editors.items():
                editor.set_value(get_value(config, path, editor.field.default))
            self.json_editor.setPlainText(
                json.dumps(
                    {key: value for key, value in config.items() if not key.startswith("_")},
                    indent=2, ensure_ascii=False,
                )
            )
        finally:
            self._loading = False
        self._dirty = False
        self._apply_visibility()
        self._validate_now()

    def collect(self) -> dict[str, Any]:
        """Build a complete configuration from the form."""
        config = json.loads(json.dumps(
            {key: value for key, value in self.context.config.items() if not key.startswith("_")}
        ))
        for path, editor in self.editors.items():
            set_value(config, path, editor.value())
        return merge_defaults(config)

    def _on_edited(self) -> None:
        if self._loading:
            return
        self._dirty = True
        self._apply_visibility()
        self._validate_now()

    def _apply_visibility(self) -> None:
        show_advanced = self.show_advanced.isChecked()
        config = self.collect() if not self._loading else self.context.config

        for path, editor in self.editors.items():
            visible = show_advanced or not editor.field.advanced
            editor.setVisible(visible)

            rule = editor.field.enabled_when
            if rule is None:
                editor.set_enabled(True)
                continue
            other_path, allowed = rule
            editor.set_enabled(get_value(config, other_path, None) in allowed)

    def _validate_now(self) -> None:
        config = self.collect()
        issues = validate(config)
        errors = [issue for issue in issues if issue.is_error]
        warnings = [issue for issue in issues if not issue.is_error]

        if errors:
            self.banner.set_text(
                f"{len(errors)} problem(s) to fix: " +
                " · ".join(f"{issue.path} — {issue.message}" for issue in errors[:3]) +
                (f" (+{len(errors) - 3} more)" if len(errors) > 3 else ""),
                "danger",
            )
        elif warnings:
            self.banner.set_text(
                f"{len(warnings)} warning(s): " +
                " · ".join(f"{issue.path} — {issue.message}" for issue in warnings[:2]) +
                (f" (+{len(warnings) - 2} more)" if len(warnings) > 2 else ""),
                "warning",
            )
        else:
            self.banner.set_text("Configuration is valid.", "success")

        self.save_button.setEnabled(self._dirty and not errors)
        self.status_label.setText(
            "Unsaved changes" if self._dirty else f"Saved · {self.context.config_path}"
        )

    # ------------------------------------------------------------------ actions
    def save(self) -> None:
        config = self.collect()
        issues = validate(config)
        if any(issue.is_error for issue in issues):
            QMessageBox.warning(
                self, "Cannot save",
                "Fix the errors listed at the top of the page first — the service would "
                "refuse to start with this configuration.",
            )
            return

        was_live = self.context.live
        self.context.apply(config, persist=True)
        self._dirty = False
        self._load_backups()
        self._validate_now()

        message = "Settings saved."
        if any(editor.field.restart_required for editor in self.editors.values()):
            message += (
                " A running service picks them up on its next poll — no restart needed."
            )
        if not was_live and self.context.live:
            message = "LIVE mode is now saved. The next cycle will create real users and " \
                      "send real invitations. " + message
        self.context.toast(message, "success")

    def _reset_section(self) -> None:
        index = self.section_list.currentRow()
        if index < 0 or index >= len(SECTIONS):
            return
        section = SECTIONS[index]
        if QMessageBox.question(
            self, "Reset section",
            f"Reset every setting under “{section.title}” to its shipped default?",
        ) != QMessageBox.Yes:
            return
        defaults = default_config()
        for field in section.fields:
            self.editors[field.path].set_value(get_value(defaults, field.path, field.default))
        self._on_edited()

    def _apply_json(self) -> None:
        try:
            parsed = json.loads(self.json_editor.toPlainText())
        except json.JSONDecodeError as exc:
            QMessageBox.warning(
                self, "That is not valid JSON",
                f"Line {exc.lineno}, column {exc.colno}: {exc.msg}",
            )
            return
        if not isinstance(parsed, dict):
            QMessageBox.warning(self, "Unexpected shape", "The file must contain a JSON object.")
            return

        config = merge_defaults(parsed)
        self._loading = True
        try:
            for path, editor in self.editors.items():
                editor.set_value(get_value(config, path, editor.field.default))
        finally:
            self._loading = False
        self._dirty = True
        self._apply_visibility()
        self._validate_now()
        self.tabs.setCurrentIndex(0)
        self.context.toast("Applied to the form. Review it, then Save changes.", "info")

    def _reformat_json(self) -> None:
        try:
            parsed = json.loads(self.json_editor.toPlainText())
        except json.JSONDecodeError as exc:
            QMessageBox.warning(self, "That is not valid JSON", f"Line {exc.lineno}: {exc.msg}")
            return
        self.json_editor.setPlainText(json.dumps(parsed, indent=2, ensure_ascii=False))

    # -------------------------------------------------------------------- tests
    def _append_test(self, text: str, ok: bool = True) -> None:
        palette = colours(self.context.theme)
        colour = palette["success"] if ok else palette["danger"]
        self.test_output.appendHtml(f'<span style="color:{colour}">{text}</span>')

    def _test_alocity(self) -> None:
        from ... import connectivity

        config = self.collect()
        self._append_test("Checking the Alocity connection…")

        def work() -> str:
            # Uses the shared token if one is already held, and refuses outright if the
            # service is running — testing a connection must not break the thing using it.
            client = connectivity.interactive_client(config)
            client.ensure_authenticated()
            users = client.get_users()
            group = client.resolve_group_id(
                group_id=str(get_value(config, "group_assignment.default_group_id", "") or "") or None,
                group_name=str(get_value(config, "group_assignment.default_group_name", "") or "") or None,
            )
            return f"OK — authenticated, {len(users)} user(s) readable, access group resolves to {group}."

        Task.submit(work, lambda text: self._append_test(text, True),
                    lambda text: self._append_test(f"FAILED — {text}", False))

    def _test_vendor(self) -> None:
        from ...vendor_source import source_from_config

        config = self.collect()
        self._append_test("Connecting to the vendor feed…")

        def work() -> str:
            source = source_from_config(config)
            pattern = str(get_value(config, "vendor_source.file_pattern", "*.csv"))
            files = source.list_files(pattern)
            if not files:
                return f"Connected to {source.description}, but no file matches {pattern}."
            newest = files[0]
            return (
                f"OK — {source.description}. {len(files)} matching file(s); newest is "
                f"{newest.name} ({newest.size} bytes, modified {newest.modified_display})."
            )

        Task.submit(work, lambda text: self._append_test(text, True),
                    lambda text: self._append_test(f"FAILED — {text}", False))

    def _test_alert(self) -> None:
        from ...notifications import Notifier

        config = self.collect()
        self._append_test("Sending a test alert…")
        Task.submit(
            lambda: Notifier(config).test(),
            lambda result: self._append_test(
                ("OK — " if result[0] else "FAILED — ") + result[1], bool(result[0])
            ),
            lambda text: self._append_test(f"FAILED — {text}", False),
        )

    # ------------------------------------------------------------------ backups
    def _load_backups(self) -> None:
        self.backup_list.clear()
        folder = paths.config_backup_dir()
        if not folder.exists():
            return
        for path in sorted(folder.glob("config-*.json"), reverse=True)[:60]:
            item = QListWidgetItem(f"{path.stem.replace('config-', '')}   ({path.stat().st_size} bytes)")
            item.setData(Qt.UserRole, str(path))
            self.backup_list.addItem(item)

    def _restore_backup(self) -> None:
        item = self.backup_list.currentItem()
        if item is None:
            QMessageBox.information(self, "Pick a backup", "Select a backup from the list first.")
            return
        path = item.data(Qt.UserRole)
        if QMessageBox.question(
            self, "Restore configuration",
            f"Replace the current configuration with {path}?\n\n"
            "The current file is backed up first, so this is reversible.",
        ) != QMessageBox.Yes:
            return

        try:
            restored = merge_defaults(json.loads(open(path, encoding="utf-8").read()))
        except Exception as exc:
            QMessageBox.warning(self, "Could not restore", str(exc))
            return

        self.context.apply(restored, persist=True)
        self._load_backups()
        self.context.toast("Configuration restored. Restart the service to apply it.", "success")

    def _open_folder(self) -> None:
        from PySide6.QtGui import QDesktopServices
        from PySide6.QtCore import QUrl

        QDesktopServices.openUrl(QUrl.fromLocalFile(str(paths.app_root())))
