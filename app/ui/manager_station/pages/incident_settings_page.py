from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
    QComboBox,
)


class IncidentSettingsPage(QWidget):
    COL_ID = 0
    COL_ENABLED = 1
    COL_SORT = 2
    COL_NAME = 3
    COL_SEVERITY = 4
    COL_DESCRIPTION = 5

    def __init__(self, container: dict) -> None:
        super().__init__()
        self.container = container
        self.incident_service = self.container.get("incident_service")

        self._rows: list[dict] = []
        self._selected_category_id: int | None = None

        root = QVBoxLayout(self)
        root.setSpacing(12)

        title = QLabel("Incident Settings")
        title.setObjectName("titleLabel")
        root.addWidget(title)

        subtitle = QLabel("Manage the incident categories and options that employee-facing reporting will use.")
        subtitle.setObjectName("mutedLabel")
        root.addWidget(subtitle)

        self._build_summary(root)
        self._build_actions(root)
        self._build_table(root)
        self._build_editor(root)

        self.refresh_data()

    def _build_summary(self, root: QVBoxLayout) -> None:
        box = QGroupBox("Category Summary")
        layout = QGridLayout(box)

        self.total_value = QLabel("--")
        self.total_value.setObjectName("titleLabel")

        self.enabled_value = QLabel("--")
        self.enabled_value.setObjectName("titleLabel")

        self.disabled_value = QLabel("--")
        self.disabled_value.setObjectName("titleLabel")

        layout.addWidget(QLabel("Total Categories"), 0, 0)
        layout.addWidget(self.total_value, 0, 1)
        layout.addWidget(QLabel("Enabled"), 0, 2)
        layout.addWidget(self.enabled_value, 0, 3)
        layout.addWidget(QLabel("Disabled"), 0, 4)
        layout.addWidget(self.disabled_value, 0, 5)

        root.addWidget(box)

    def _build_actions(self, root: QVBoxLayout) -> None:
        row = QHBoxLayout()

        self.refresh_button = QPushButton("Refresh")
        self.new_button = QPushButton("New Category")
        self.save_button = QPushButton("Save Selected")
        self.enable_button = QPushButton("Enable")
        self.disable_button = QPushButton("Disable")

        row.addWidget(self.refresh_button)
        row.addWidget(self.new_button)
        row.addWidget(self.save_button)
        row.addWidget(self.enable_button)
        row.addWidget(self.disable_button)
        row.addStretch()

        self.refresh_button.clicked.connect(self.refresh_data)
        self.new_button.clicked.connect(self._create_category)
        self.save_button.clicked.connect(self._save_selected)
        self.enable_button.clicked.connect(lambda: self._toggle_selected(True))
        self.disable_button.clicked.connect(lambda: self._toggle_selected(False))

        root.addLayout(row)

    def _build_table(self, root: QVBoxLayout) -> None:
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["ID", "Enabled", "Sort", "Name", "Default Severity", "Description"]
        )
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.itemSelectionChanged.connect(self._on_selection_changed)
        root.addWidget(self.table, 1)

    def _build_editor(self, root: QVBoxLayout) -> None:
        box = QGroupBox("Selected Category")
        form = QFormLayout(box)

        self.id_label = QLabel("--")

        self.enabled_check = QCheckBox("Enabled")

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("Category name")

        self.sort_spin = QSpinBox()
        self.sort_spin.setRange(-9999, 9999)

        self.severity_combo = QComboBox()
        self.severity_combo.addItems(["", "info", "low", "medium", "high", "critical"])

        self.description_edit = QPlainTextEdit()
        self.description_edit.setPlaceholderText("Optional description")
        self.description_edit.setMinimumHeight(90)

        form.addRow("ID", self.id_label)
        form.addRow("", self.enabled_check)
        form.addRow("Name", self.name_edit)
        form.addRow("Sort Order", self.sort_spin)
        form.addRow("Default Severity", self.severity_combo)
        form.addRow("Description", self.description_edit)

        root.addWidget(box)

    def refresh_data(self) -> None:
        if self.incident_service is None:
            QMessageBox.warning(self, "Service Missing", "incident_service is not available in the container.")
            return

        self._rows = self.incident_service.get_category_rows(include_disabled=True)

        self.table.setRowCount(0)
        for row_data in self._rows:
            row = self.table.rowCount()
            self.table.insertRow(row)

            values = [
                str(row_data["id"]),
                "Yes" if row_data["is_enabled"] else "No",
                str(row_data["sort_order"]),
                row_data["name"],
                row_data["default_severity"] or "--",
                row_data["description"] or "",
            ]

            for col, value in enumerate(values):
                item = QTableWidgetItem(value)
                if col == self.COL_ID:
                    item.setData(Qt.UserRole, row_data["id"])
                self.table.setItem(row, col, item)

        self.table.resizeColumnsToContents()
        self._update_summary()

        if self._selected_category_id is not None:
            self._reselect_current()
        elif self.table.rowCount() > 0:
            self.table.selectRow(0)
        else:
            self._clear_editor()

    def _update_summary(self) -> None:
        total = len(self._rows)
        enabled = sum(1 for row in self._rows if row["is_enabled"])
        disabled = total - enabled

        self.total_value.setText(str(total))
        self.enabled_value.setText(str(enabled))
        self.disabled_value.setText(str(disabled))

    def _on_selection_changed(self) -> None:
        items = self.table.selectedItems()
        if not items:
            self._selected_category_id = None
            self._clear_editor()
            return

        row = items[0].row()
        id_item = self.table.item(row, self.COL_ID)
        if id_item is None:
            self._clear_editor()
            return

        category_id = int(id_item.data(Qt.UserRole))
        self._selected_category_id = category_id

        row_data = next((r for r in self._rows if r["id"] == category_id), None)
        if row_data is None:
            self._clear_editor()
            return

        self.id_label.setText(str(row_data["id"]))
        self.enabled_check.setChecked(bool(row_data["is_enabled"]))
        self.name_edit.setText(row_data["name"] or "")
        self.sort_spin.setValue(int(row_data["sort_order"] or 0))
        self.severity_combo.setCurrentText(row_data["default_severity"] or "")
        self.description_edit.setPlainText(row_data["description"] or "")

    def _save_selected(self) -> None:
        if self.incident_service is None:
            return

        if self._selected_category_id is None:
            QMessageBox.information(self, "No Category Selected", "Please select a category first.")
            return

        try:
            ok = self.incident_service.update_category(
                self._selected_category_id,
                name=self.name_edit.text().strip(),
                is_enabled=self.enabled_check.isChecked(),
                sort_order=self.sort_spin.value(),
                default_severity=self.severity_combo.currentText(),
                description=self.description_edit.toPlainText().strip(),
            )
        except Exception as exc:
            QMessageBox.critical(self, "Save Failed", str(exc))
            return

        if not ok:
            QMessageBox.warning(self, "Category Missing", "The selected category could not be updated.")
            return

        self.refresh_data()

    def _toggle_selected(self, enabled: bool) -> None:
        if self.incident_service is None:
            return

        if self._selected_category_id is None:
            QMessageBox.information(self, "No Category Selected", "Please select a category first.")
            return

        try:
            ok = self.incident_service.update_category(
                self._selected_category_id,
                is_enabled=enabled,
            )
        except Exception as exc:
            QMessageBox.critical(self, "Update Failed", str(exc))
            return

        if not ok:
            QMessageBox.warning(self, "Category Missing", "The selected category could not be updated.")
            return

        self.refresh_data()

    def _create_category(self) -> None:
        if self.incident_service is None:
            return

        name = self.name_edit.text().strip()
        if not name:
            QMessageBox.information(self, "Missing Name", "Enter a category name in the editor first, then click New Category.")
            return

        try:
            category = self.incident_service.create_category(
                name=name,
                is_enabled=self.enabled_check.isChecked(),
                sort_order=self.sort_spin.value(),
                default_severity=self.severity_combo.currentText(),
                description=self.description_edit.toPlainText().strip(),
            )
        except Exception as exc:
            QMessageBox.critical(self, "Create Failed", str(exc))
            return

        self._selected_category_id = category.id
        self.refresh_data()

    def _reselect_current(self) -> None:
        if self._selected_category_id is None:
            return

        for row in range(self.table.rowCount()):
            item = self.table.item(row, self.COL_ID)
            if item and int(item.data(Qt.UserRole)) == self._selected_category_id:
                self.table.selectRow(row)
                return

        self._clear_editor()

    def _clear_editor(self) -> None:
        self.id_label.setText("--")
        self.enabled_check.setChecked(True)
        self.name_edit.clear()
        self.sort_spin.setValue(0)
        self.severity_combo.setCurrentIndex(0)
        self.description_edit.clear()