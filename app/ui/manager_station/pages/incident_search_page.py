from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)


class IncidentSearchPage(QWidget):
    def __init__(self, container: dict) -> None:
        super().__init__()
        self.container = container
        self.incident_service = self.container.get("incident_service")

        self._rows: list[dict] = []

        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        title = QLabel("Incident Search")
        title.setObjectName("titleLabel")
        layout.addWidget(title)

        subtitle = QLabel("Advanced incident search for review, narrowing, and audit-style lookup.")
        subtitle.setObjectName("mutedLabel")
        layout.addWidget(subtitle)

        controls = QHBoxLayout()

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search title, offender, or notes")

        self.status_combo = QComboBox()
        self.status_combo.addItem("All Statuses", "all")
        self.status_combo.addItem("Open", "open")
        self.status_combo.addItem("Monitoring", "monitoring")
        self.status_combo.addItem("Resolved", "resolved")
        self.status_combo.addItem("Closed", "closed")

        self.area_combo = QComboBox()
        self.area_combo.addItem("All Areas", None)

        self.category_combo = QComboBox()
        self.category_combo.addItem("All Categories", None)

        self.refresh_button = QPushButton("Refresh")
        self.auto_refresh_combo = QComboBox()
        self.auto_refresh_combo.addItem("Auto Refresh: Off", 0)
        self.auto_refresh_combo.addItem("Auto Refresh: 5 sec", 5000)
        self.auto_refresh_combo.addItem("Auto Refresh: 10 sec", 10000)

        self.search_button = QPushButton("Search")
        self.reset_button = QPushButton("Reset")

        controls.addWidget(self.search_edit, 1)
        controls.addWidget(QLabel("Status"))
        controls.addWidget(self.status_combo)
        controls.addWidget(QLabel("Area"))
        controls.addWidget(self.area_combo)
        controls.addWidget(QLabel("Category"))
        controls.addWidget(self.category_combo)
        controls.addWidget(self.refresh_button)
        controls.addWidget(self.auto_refresh_combo)
        controls.addWidget(self.search_button)
        controls.addWidget(self.reset_button)

        layout.addLayout(controls)

        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(
            ["ID", "Status", "Severity", "Category", "Area", "Title", "Offender", "Created"]
        )
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.itemSelectionChanged.connect(self._load_preview)
        layout.addWidget(self.table, 1)

        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setPlaceholderText("Select a search result to preview the incident.")
        self.preview.setMinimumHeight(200)
        layout.addWidget(self.preview)

        self.refresh_timer = QTimer(self)
        self.refresh_timer.timeout.connect(self.run_search)

        self.search_edit.returnPressed.connect(self.run_search)
        self.search_button.clicked.connect(self.run_search)
        self.refresh_button.clicked.connect(self.run_search)
        self.reset_button.clicked.connect(self._reset_filters)
        self.auto_refresh_combo.currentIndexChanged.connect(self._apply_auto_refresh)

        self._load_filter_choices()
        self._apply_auto_refresh()
        self.run_search()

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

    def run_search(self) -> None:
        if self.incident_service is None:
            QMessageBox.warning(self, "Service Missing", "incident_service is not available in the container.")
            return

        self._rows = self.incident_service.search_incidents(
            search_text=self.search_edit.text().strip() or None,
            status=self.status_combo.currentData(),
            area_id=self.area_combo.currentData(),
            category_id=self.category_combo.currentData(),
            limit=500,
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
            ]

            for col, value in enumerate(values):
                item = QTableWidgetItem(value)
                if col == 0:
                    item.setData(Qt.UserRole, row_data["id"])
                self.table.setItem(row, col, item)

        self.table.resizeColumnsToContents()

        if self.table.rowCount() > 0:
            self.table.selectRow(0)
        else:
            self.preview.setPlainText("No incidents matched the current search.")

    def _load_preview(self) -> None:
        items = self.table.selectedItems()
        if not items or self.incident_service is None:
            self.preview.clear()
            return

        row = items[0].row()
        id_item = self.table.item(row, 0)
        if id_item is None:
            self.preview.clear()
            return

        incident_id = id_item.data(Qt.UserRole)
        incident = self.incident_service.get_incident_by_id(int(incident_id))
        if incident is None:
            self.preview.setPlainText("Incident not found.")
            return

        notes = self.incident_service.get_incident_notes(int(incident_id))

        lines = [
            f"ID: {incident['id']}",
            f"Title: {incident['title'] or '--'}",
            f"Status: {incident['status'] or '--'}",
            f"Severity: {incident['severity'] or '--'}",
            f"Category: {incident['category_name'] or '--'}",
            f"Area: {incident['area_name'] or '--'}",
            f"Offender / Subject: {incident['offender_name'] or '--'}",
            f"Created: {self._fmt_dt(incident['created_at'])}",
            f"Updated: {self._fmt_dt(incident['updated_at'])}",
            f"Resolved: {self._fmt_dt(incident['resolved_at'])}",
        ]

        if incident["notes"]:
            lines.extend(["", "Primary Notes:", incident["notes"]])

        if notes:
            lines.append("")
            lines.append("Timeline / Notes:")
            for note in notes:
                note_type = getattr(note, "note_type", "note")
                lines.append(f"- [{self._fmt_dt(note.created_at)}] ({note_type}) {note.note}")

        self.preview.setPlainText("\n".join(lines))

    def _reset_filters(self) -> None:
        self.search_edit.clear()
        self.status_combo.setCurrentIndex(0)
        self.area_combo.setCurrentIndex(0)
        self.category_combo.setCurrentIndex(0)
        self.run_search()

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