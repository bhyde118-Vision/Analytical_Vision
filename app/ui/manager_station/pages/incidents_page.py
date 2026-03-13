from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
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


class IncidentsPage(QWidget):
    COL_ID = 0
    COL_STATUS = 1
    COL_SEVERITY = 2
    COL_CATEGORY = 3
    COL_AREA = 4
    COL_TITLE = 5
    COL_OFFENDER = 6
    COL_CREATED = 7
    COL_NOTES = 8

    def __init__(self, container: dict) -> None:
        super().__init__()
        self.container = container
        self.incident_service = self.container.get("incident_service")

        self._rows: list[dict] = []
        self._selected_incident_id: int | None = None

        self.root_layout = QVBoxLayout(self)
        self.root_layout.setSpacing(12)

        title = QLabel("Incidents")
        title.setObjectName("titleLabel")
        self.root_layout.addWidget(title)

        subtitle = QLabel(
            "Review incidents from the employee-facing workflow, add internal notes, and manage status."
        )
        subtitle.setObjectName("mutedLabel")
        self.root_layout.addWidget(subtitle)

        self._build_summary_row()
        self._build_filter_row()
        self._build_action_row()
        self._build_main_split()

        self.refresh_timer = QTimer(self)
        self.refresh_timer.timeout.connect(self.refresh_data)

        self._apply_auto_refresh()
        self.refresh_data()

    def _build_summary_row(self) -> None:
        box = QGroupBox("Incident Summary")
        layout = QGridLayout(box)

        self.active_value = QLabel("--")
        self.active_value.setObjectName("titleLabel")

        self.total_value = QLabel("--")
        self.total_value.setObjectName("titleLabel")

        self.open_value = QLabel("--")
        self.open_value.setObjectName("titleLabel")

        self.monitoring_value = QLabel("--")
        self.monitoring_value.setObjectName("titleLabel")

        self.resolved_value = QLabel("--")
        self.resolved_value.setObjectName("titleLabel")

        layout.addWidget(QLabel("Active"), 0, 0)
        layout.addWidget(self.active_value, 0, 1)

        layout.addWidget(QLabel("Total Loaded"), 0, 2)
        layout.addWidget(self.total_value, 0, 3)

        layout.addWidget(QLabel("Open"), 1, 0)
        layout.addWidget(self.open_value, 1, 1)

        layout.addWidget(QLabel("Monitoring"), 1, 2)
        layout.addWidget(self.monitoring_value, 1, 3)

        layout.addWidget(QLabel("Resolved / Closed"), 1, 4)
        layout.addWidget(self.resolved_value, 1, 5)

        self.root_layout.addWidget(box)

    def _build_filter_row(self) -> None:
        row = QHBoxLayout()

        self.status_combo = QComboBox()
        self.status_combo.addItem("All", "all")
        self.status_combo.addItem("Open", "open")
        self.status_combo.addItem("Monitoring", "monitoring")
        self.status_combo.addItem("Resolved", "resolved")
        self.status_combo.addItem("Closed", "closed")

        self.area_combo = QComboBox()
        self.area_combo.addItem("All Areas", None)

        self.category_combo = QComboBox()
        self.category_combo.addItem("All Categories", None)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search title, offender, or notes")

        self.hint_label = QLabel("Press Enter in search to refresh")
        self.hint_label.setObjectName("mutedLabel")

        row.addWidget(QLabel("Status"))
        row.addWidget(self.status_combo)

        row.addWidget(QLabel("Area"))
        row.addWidget(self.area_combo)

        row.addWidget(QLabel("Category"))
        row.addWidget(self.category_combo)

        row.addWidget(self.search_edit, 1)
        row.addWidget(self.hint_label)

        self.root_layout.addLayout(row)

        self.status_combo.currentIndexChanged.connect(self.refresh_data)
        self.area_combo.currentIndexChanged.connect(self.refresh_data)
        self.category_combo.currentIndexChanged.connect(self.refresh_data)
        self.search_edit.returnPressed.connect(self.refresh_data)

        self._load_filter_choices()

    def _build_action_row(self) -> None:
        row = QHBoxLayout()

        self.refresh_button = QPushButton("Refresh")
        self.auto_refresh_combo = QComboBox()
        self.auto_refresh_combo.addItem("Auto Refresh: Off", 0)
        self.auto_refresh_combo.addItem("Auto Refresh: 5 sec", 5000)
        self.auto_refresh_combo.addItem("Auto Refresh: 10 sec", 10000)

        self.add_note_button = QPushButton("Add Note")
        self.set_monitoring_button = QPushButton("Set Monitoring")
        self.resolve_button = QPushButton("Resolve")
        self.close_button = QPushButton("Close")
        self.reopen_button = QPushButton("Reopen")

        row.addWidget(self.refresh_button)
        row.addWidget(self.auto_refresh_combo)
        row.addSpacing(12)
        row.addWidget(self.add_note_button)
        row.addWidget(self.set_monitoring_button)
        row.addWidget(self.resolve_button)
        row.addWidget(self.close_button)
        row.addWidget(self.reopen_button)
        row.addStretch()

        self.root_layout.addLayout(row)

        self.refresh_button.clicked.connect(self.refresh_data)
        self.auto_refresh_combo.currentIndexChanged.connect(self._apply_auto_refresh)
        self.add_note_button.clicked.connect(self._add_note_to_selected_incident)
        self.set_monitoring_button.clicked.connect(lambda: self._change_selected_status("monitoring"))
        self.resolve_button.clicked.connect(lambda: self._change_selected_status("resolved"))
        self.close_button.clicked.connect(lambda: self._change_selected_status("closed"))
        self.reopen_button.clicked.connect(lambda: self._change_selected_status("open"))

    def _build_main_split(self) -> None:
        splitter = QSplitter(Qt.Horizontal)

        left_widget = QWidget()
        left_layout = QVBoxLayout(left_widget)
        left_layout.setContentsMargins(0, 0, 0, 0)

        self.table = QTableWidget(0, 9)
        self.table.setHorizontalHeaderLabels(
            ["ID", "Status", "Severity", "Category", "Area", "Title", "Offender", "Created", "Notes"]
        )
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.itemSelectionChanged.connect(self._on_selection_changed)
        left_layout.addWidget(self.table)

        right_widget = QWidget()
        right_layout = QVBoxLayout(right_widget)
        right_layout.setContentsMargins(8, 0, 0, 0)

        detail_box = QGroupBox("Incident Detail")
        detail_layout = QFormLayout(detail_box)

        self.detail_id = QLabel("--")
        self.detail_status = QLabel("--")
        self.detail_severity = QLabel("--")
        self.detail_category = QLabel("--")
        self.detail_area = QLabel("--")
        self.detail_title = QLabel("--")
        self.detail_offender = QLabel("--")
        self.detail_created = QLabel("--")
        self.detail_updated = QLabel("--")
        self.detail_resolved = QLabel("--")

        detail_layout.addRow("ID", self.detail_id)
        detail_layout.addRow("Status", self.detail_status)
        detail_layout.addRow("Severity", self.detail_severity)
        detail_layout.addRow("Category", self.detail_category)
        detail_layout.addRow("Area", self.detail_area)
        detail_layout.addRow("Title", self.detail_title)
        detail_layout.addRow("Offender", self.detail_offender)
        detail_layout.addRow("Created", self.detail_created)
        detail_layout.addRow("Updated", self.detail_updated)
        detail_layout.addRow("Resolved", self.detail_resolved)

        right_layout.addWidget(detail_box)

        right_layout.addWidget(QLabel("Timeline / Notes"))
        self.notes_view = QPlainTextEdit()
        self.notes_view.setReadOnly(True)
        self.notes_view.setPlaceholderText("Select an incident to view notes and timeline.")
        right_layout.addWidget(self.notes_view, 1)

        right_layout.addWidget(QLabel("Summary"))
        self.detail_body = QPlainTextEdit()
        self.detail_body.setReadOnly(True)
        self.detail_body.setPlaceholderText("Incident summary will appear here.")
        right_layout.addWidget(self.detail_body, 1)

        splitter.addWidget(left_widget)
        splitter.addWidget(right_widget)
        splitter.setSizes([950, 450])

        self.root_layout.addWidget(splitter, 1)

    def _apply_auto_refresh(self) -> None:
        interval_ms = int(self.auto_refresh_combo.currentData() or 0)
        if interval_ms <= 0:
            self.refresh_timer.stop()
            return
        self.refresh_timer.start(interval_ms)

    def _load_filter_choices(self) -> None:
        if self.incident_service is None:
            return

        current_area = self.area_combo.currentData()
        current_category = self.category_combo.currentData()

        self.area_combo.blockSignals(True)
        self.category_combo.blockSignals(True)

        self.area_combo.clear()
        self.area_combo.addItem("All Areas", None)
        for area in self.incident_service.get_areas():
            self.area_combo.addItem(area.name, area.id)

        self.category_combo.clear()
        self.category_combo.addItem("All Categories", None)
        for category in self.incident_service.get_categories():
            self.category_combo.addItem(category.name, category.id)

        self._set_combo_to_data(self.area_combo, current_area)
        self._set_combo_to_data(self.category_combo, current_category)

        self.area_combo.blockSignals(False)
        self.category_combo.blockSignals(False)

    def refresh_data(self) -> None:
        if self.incident_service is None:
            QMessageBox.warning(self, "Service Missing", "incident_service is not available in the container.")
            return

        self._load_filter_choices()

        self._rows = self.incident_service.get_all_incidents(
            status=self.status_combo.currentData(),
            area_id=self.area_combo.currentData(),
            category_id=self.category_combo.currentData(),
            search_text=self.search_edit.text().strip() or None,
        )

        self.table.setRowCount(0)
        for row_data in self._rows:
            row = self.table.rowCount()
            self.table.insertRow(row)

            values = [
                str(row_data["id"]),
                row_data["status"],
                row_data["severity"],
                row_data["category_name"],
                row_data["area_name"],
                row_data["title"],
                row_data["offender_name"],
                self._fmt_dt(row_data["created_at"]),
                str(row_data["note_count"]),
            ]

            for col, value in enumerate(values):
                item = QTableWidgetItem(value)
                if col == self.COL_ID:
                    item.setData(Qt.UserRole, row_data["id"])
                self.table.setItem(row, col, item)

        self.table.resizeColumnsToContents()
        self._update_summary_labels()

        if self._selected_incident_id is not None:
            self._reselect_current_incident()
        elif self.table.rowCount() > 0:
            self.table.selectRow(0)
        else:
            self._clear_detail()

    def _update_summary_labels(self) -> None:
        total_loaded = len(self._rows)
        open_count = sum(1 for row in self._rows if row["status"] == "open")
        monitoring_count = sum(1 for row in self._rows if row["status"] == "monitoring")
        resolved_count = sum(1 for row in self._rows if row["status"] in ("resolved", "closed"))
        active_count = sum(1 for row in self._rows if row["status"] in ("open", "monitoring"))

        self.total_value.setText(str(total_loaded))
        self.open_value.setText(str(open_count))
        self.monitoring_value.setText(str(monitoring_count))
        self.resolved_value.setText(str(resolved_count))
        self.active_value.setText(str(active_count))

    def _on_selection_changed(self) -> None:
        items = self.table.selectedItems()
        if not items:
            self._selected_incident_id = None
            self._clear_detail()
            return

        row = items[0].row()
        incident_id_item = self.table.item(row, self.COL_ID)
        if incident_id_item is None:
            self._clear_detail()
            return

        incident_id = incident_id_item.data(Qt.UserRole)
        self._selected_incident_id = int(incident_id)
        self._load_selected_detail()

    def _load_selected_detail(self) -> None:
        if self.incident_service is None or self._selected_incident_id is None:
            self._clear_detail()
            return

        incident = self.incident_service.get_incident_by_id(self._selected_incident_id)
        if incident is None:
            self._clear_detail()
            return

        self.detail_id.setText(str(incident["id"]))
        self.detail_status.setText(incident["status"] or "--")
        self.detail_severity.setText(incident["severity"] or "--")
        self.detail_category.setText(incident["category_name"] or "--")
        self.detail_area.setText(incident["area_name"] or "--")
        self.detail_title.setText(incident["title"] or "--")
        self.detail_offender.setText(incident["offender_name"] or "--")
        self.detail_created.setText(self._fmt_dt(incident["created_at"]))
        self.detail_updated.setText(self._fmt_dt(incident["updated_at"]))
        self.detail_resolved.setText(self._fmt_dt(incident["resolved_at"]))

        summary_parts = [
            f"Title: {incident['title'] or '--'}",
            f"Status: {incident['status'] or '--'}",
            f"Severity: {incident['severity'] or '--'}",
            f"Category: {incident['category_name'] or '--'}",
            f"Area: {incident['area_name'] or '--'}",
        ]

        if incident["offender_name"]:
            summary_parts.append(f"Offender / Subject: {incident['offender_name']}")

        if incident["notes"]:
            summary_parts.append("")
            summary_parts.append("Primary Notes:")
            summary_parts.append(incident["notes"])

        self.detail_body.setPlainText("\n".join(summary_parts))

        notes = self.incident_service.get_incident_notes(self._selected_incident_id)
        if not notes:
            self.notes_view.setPlainText("No notes available.")
            return

        lines = []
        for note in notes:
            stamp = self._fmt_dt(getattr(note, "created_at", None))
            note_type = getattr(note, "note_type", "note")
            note_text = getattr(note, "note", "")
            lines.append(f"[{stamp}] ({note_type}) {note_text}")

        self.notes_view.setPlainText("\n\n".join(lines))

    def _clear_detail(self) -> None:
        for widget in (
            self.detail_id,
            self.detail_status,
            self.detail_severity,
            self.detail_category,
            self.detail_area,
            self.detail_title,
            self.detail_offender,
            self.detail_created,
            self.detail_updated,
            self.detail_resolved,
        ):
            widget.setText("--")

        self.notes_view.clear()
        self.detail_body.clear()

    def _add_note_to_selected_incident(self) -> None:
        if self.incident_service is None:
            return

        incident_id = self._get_selected_incident_id()
        if incident_id is None:
            QMessageBox.information(self, "No Incident Selected", "Please select an incident first.")
            return

        note_text, ok = QInputDialog.getMultiLineText(
            self,
            "Add Internal Note",
            "Manager note:",
            "",
        )
        if not ok:
            return

        if not note_text.strip():
            QMessageBox.information(self, "Empty Note", "Note cannot be empty.")
            return

        try:
            success = self.incident_service.add_incident_note(incident_id, note_text.strip())
        except Exception as exc:
            QMessageBox.critical(self, "Add Note Failed", str(exc))
            return

        if not success:
            QMessageBox.warning(self, "Incident Missing", "The selected incident could not be updated.")
            return

        self.refresh_data()

    def _change_selected_status(self, new_status: str) -> None:
        if self.incident_service is None:
            return

        incident_id = self._get_selected_incident_id()
        if incident_id is None:
            QMessageBox.information(self, "No Incident Selected", "Please select an incident first.")
            return

        reason, ok = QInputDialog.getMultiLineText(
            self,
            "Update Incident Status",
            f"Optional note for status change to '{new_status}':",
            "",
        )
        if not ok:
            return

        try:
            success = self.incident_service.update_incident_status(
                incident_id,
                new_status,
                audit_note=reason.strip() or None,
            )
        except Exception as exc:
            QMessageBox.critical(self, "Status Update Failed", str(exc))
            return

        if not success:
            QMessageBox.warning(self, "Incident Missing", "The selected incident could not be updated.")
            return

        self.refresh_data()

    def _get_selected_incident_id(self) -> int | None:
        items = self.table.selectedItems()
        if not items:
            return None

        row = items[0].row()
        item = self.table.item(row, self.COL_ID)
        if item is None:
            return None

        incident_id = item.data(Qt.UserRole)
        if incident_id is None:
            return None

        return int(incident_id)

    def _reselect_current_incident(self) -> None:
        if self._selected_incident_id is None:
            return

        for row in range(self.table.rowCount()):
            item = self.table.item(row, self.COL_ID)
            if item and int(item.data(Qt.UserRole)) == self._selected_incident_id:
                self.table.selectRow(row)
                return

        self._clear_detail()

    @staticmethod
    def _set_combo_to_data(combo: QComboBox, value) -> None:
        for index in range(combo.count()):
            if combo.itemData(index) == value:
                combo.setCurrentIndex(index)
                return
        combo.setCurrentIndex(0)

    @staticmethod
    def _fmt_dt(value) -> str:
        if value is None:
            return "--"
        if isinstance(value, datetime):
            return value.strftime("%Y-%m-%d %H:%M:%S")
        return str(value)