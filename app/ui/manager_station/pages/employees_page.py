from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)


class EmployeesPage(QWidget):
    COL_ID = 0
    COL_ACTIVE = 1
    COL_ROLE = 2
    COL_FULL_NAME = 3
    COL_USERNAME = 4
    COL_PIN = 5
    COL_CREATED = 6

    def __init__(self, container: dict) -> None:
        super().__init__()
        self.container = container
        self.employee_service = self.container.get("employee_service")

        self._rows: list[dict] = []
        self._selected_employee_id: int | None = None

        root = QVBoxLayout(self)
        root.setSpacing(12)

        title = QLabel("Employees")
        title.setObjectName("titleLabel")
        root.addWidget(title)

        subtitle = QLabel("Manage employee access, roles, usernames, and PINs for Streamlit and admin workflows.")
        subtitle.setObjectName("mutedLabel")
        root.addWidget(subtitle)

        self._build_summary(root)
        self._build_filters(root)
        self._build_actions(root)
        self._build_split(root)

        self.refresh_data()

    def _build_summary(self, root: QVBoxLayout) -> None:
        box = QGroupBox("Employee Summary")
        layout = QGridLayout(box)

        self.total_value = QLabel("--")
        self.total_value.setObjectName("titleLabel")

        self.active_value = QLabel("--")
        self.active_value.setObjectName("titleLabel")

        self.inactive_value = QLabel("--")
        self.inactive_value.setObjectName("titleLabel")

        layout.addWidget(QLabel("Total Employees"), 0, 0)
        layout.addWidget(self.total_value, 0, 1)
        layout.addWidget(QLabel("Active"), 0, 2)
        layout.addWidget(self.active_value, 0, 3)
        layout.addWidget(QLabel("Inactive"), 0, 4)
        layout.addWidget(self.inactive_value, 0, 5)

        root.addWidget(box)

    def _build_filters(self, root: QVBoxLayout) -> None:
        row = QHBoxLayout()

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search full name or username")

        self.role_combo = QComboBox()
        self.role_combo.addItem("All Roles", "all")

        self.active_combo = QComboBox()
        self.active_combo.addItem("All", "all")
        self.active_combo.addItem("Active Only", "active")
        self.active_combo.addItem("Inactive Only", "inactive")

        row.addWidget(self.search_edit, 1)
        row.addWidget(QLabel("Role"))
        row.addWidget(self.role_combo)
        row.addWidget(QLabel("Status"))
        row.addWidget(self.active_combo)

        root.addLayout(row)

        self.search_edit.returnPressed.connect(self.refresh_data)
        self.role_combo.currentIndexChanged.connect(self.refresh_data)
        self.active_combo.currentIndexChanged.connect(self.refresh_data)

    def _build_actions(self, root: QVBoxLayout) -> None:
        row = QHBoxLayout()

        self.refresh_button = QPushButton("Refresh")
        self.new_button = QPushButton("New Employee")
        self.save_button = QPushButton("Save Selected")
        self.enable_button = QPushButton("Enable")
        self.disable_button = QPushButton("Disable")
        self.reset_pin_button = QPushButton("Reset PIN")

        row.addWidget(self.refresh_button)
        row.addWidget(self.new_button)
        row.addWidget(self.save_button)
        row.addWidget(self.enable_button)
        row.addWidget(self.disable_button)
        row.addWidget(self.reset_pin_button)
        row.addStretch()

        self.refresh_button.clicked.connect(self.refresh_data)
        self.new_button.clicked.connect(self._create_employee)
        self.save_button.clicked.connect(self._save_selected)
        self.enable_button.clicked.connect(lambda: self._set_selected_active(True))
        self.disable_button.clicked.connect(lambda: self._set_selected_active(False))
        self.reset_pin_button.clicked.connect(self._reset_selected_pin)

        root.addLayout(row)

    def _build_split(self, root: QVBoxLayout) -> None:
        splitter = QSplitter(Qt.Horizontal)

        left_widget = QWidget()
        left_layout = QVBoxLayout(left_widget)
        left_layout.setContentsMargins(0, 0, 0, 0)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            ["ID", "Active", "Role", "Full Name", "Username", "PIN", "Created"]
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

        editor_box = QGroupBox("Selected Employee")
        form = QFormLayout(editor_box)

        self.id_label = QLabel("--")
        self.active_check = QCheckBox("Active")

        self.full_name_edit = QLineEdit()
        self.full_name_edit.setPlaceholderText("Employee full name")

        self.username_edit = QLineEdit()
        self.username_edit.setPlaceholderText("Username for Streamlit login")

        self.role_edit = QComboBox()
        if self.employee_service is not None:
            for role in self.employee_service.get_role_options():
                self.role_edit.addItem(role, role)

        self.pin_status_label = QLabel("--")
        self.created_label = QLabel("--")
        self.updated_label = QLabel("--")

        form.addRow("ID", self.id_label)
        form.addRow("", self.active_check)
        form.addRow("Full Name", self.full_name_edit)
        form.addRow("Username", self.username_edit)
        form.addRow("Role", self.role_edit)
        form.addRow("PIN Status", self.pin_status_label)
        form.addRow("Created", self.created_label)
        form.addRow("Updated", self.updated_label)

        right_layout.addWidget(editor_box)
        right_layout.addStretch()

        splitter.addWidget(left_widget)
        splitter.addWidget(right_widget)
        splitter.setSizes([950, 450])

        root.addWidget(splitter, 1)

    def refresh_data(self) -> None:
        if self.employee_service is None:
            QMessageBox.warning(self, "Service Missing", "employee_service is not available in the container.")
            return

        current_role = self.role_combo.currentData()

        self.role_combo.blockSignals(True)
        self.role_combo.clear()
        self.role_combo.addItem("All Roles", "all")
        for role in self.employee_service.get_role_options():
            self.role_combo.addItem(role, role)
        self._set_combo_to_data(self.role_combo, current_role)
        self.role_combo.blockSignals(False)

        active_choice = self.active_combo.currentData()
        if active_choice == "active":
            active_only = True
        elif active_choice == "inactive":
            active_only = False
        else:
            active_only = None

        self._rows = self.employee_service.get_all_employees(
            search_text=self.search_edit.text().strip() or None,
            role=self.role_combo.currentData(),
            active_only=active_only,
        )

        self.table.setRowCount(0)
        for row_data in self._rows:
            row = self.table.rowCount()
            self.table.insertRow(row)

            values = [
                str(row_data["id"]),
                "Yes" if row_data["is_active"] else "No",
                row_data["role"] or "--",
                row_data["full_name"] or "--",
                row_data["username"] or "--",
                "Set" if row_data["has_pin"] else "Missing",
                self._fmt_dt(row_data["created_at"]),
            ]

            for col, value in enumerate(values):
                item = QTableWidgetItem(value)
                if col == self.COL_ID:
                    item.setData(Qt.UserRole, row_data["id"])
                self.table.setItem(row, col, item)

        self.table.resizeColumnsToContents()
        self._update_summary()

        if self._selected_employee_id is not None:
            self._reselect_current()
        elif self.table.rowCount() > 0:
            self.table.selectRow(0)
        else:
            self._clear_editor()

    def _update_summary(self) -> None:
        total = len(self._rows)
        active = sum(1 for row in self._rows if row["is_active"])
        inactive = total - active

        self.total_value.setText(str(total))
        self.active_value.setText(str(active))
        self.inactive_value.setText(str(inactive))

    def _on_selection_changed(self) -> None:
        items = self.table.selectedItems()
        if not items:
            self._selected_employee_id = None
            self._clear_editor()
            return

        row = items[0].row()
        id_item = self.table.item(row, self.COL_ID)
        if id_item is None:
            self._clear_editor()
            return

        employee_id = int(id_item.data(Qt.UserRole))
        self._selected_employee_id = employee_id

        row_data = next((r for r in self._rows if r["id"] == employee_id), None)
        if row_data is None:
            self._clear_editor()
            return

        self.id_label.setText(str(row_data["id"]))
        self.active_check.setChecked(bool(row_data["is_active"]))
        self.full_name_edit.setText(row_data["full_name"] or "")
        self.username_edit.setText(row_data["username"] or "")
        self._set_combo_to_data(self.role_edit, row_data["role"] or "ReadOnly")
        self.pin_status_label.setText("PIN is set" if row_data["has_pin"] else "PIN missing")
        self.created_label.setText(self._fmt_dt(row_data["created_at"]))
        self.updated_label.setText(self._fmt_dt(row_data["updated_at"]))

    def _create_employee(self) -> None:
        if self.employee_service is None:
            return

        full_name = self.full_name_edit.text().strip()
        username = self.username_edit.text().strip()

        pin, ok = QInputDialog.getText(
            self,
            "New Employee PIN",
            "Enter PIN for new employee (leave blank to skip):",
        )
        if not ok:
            return

        try:
            employee = self.employee_service.create_employee(
                full_name=full_name,
                username=username,
                pin=pin.strip(),
                role=self.role_edit.currentData(),
                is_active=self.active_check.isChecked(),
            )
        except Exception as exc:
            QMessageBox.critical(self, "Create Employee Failed", str(exc))
            return

        self._selected_employee_id = employee.id
        self.refresh_data()

    def _save_selected(self) -> None:
        if self.employee_service is None:
            return

        if self._selected_employee_id is None:
            QMessageBox.information(self, "No Employee Selected", "Please select an employee first.")
            return

        try:
            ok = self.employee_service.update_employee(
                self._selected_employee_id,
                full_name=self.full_name_edit.text().strip(),
                username=self.username_edit.text().strip(),
                role=self.role_edit.currentData(),
                is_active=self.active_check.isChecked(),
            )
        except Exception as exc:
            QMessageBox.critical(self, "Save Failed", str(exc))
            return

        if not ok:
            QMessageBox.warning(self, "Employee Missing", "The selected employee could not be updated.")
            return

        self.refresh_data()

    def _set_selected_active(self, is_active: bool) -> None:
        if self.employee_service is None:
            return

        if self._selected_employee_id is None:
            QMessageBox.information(self, "No Employee Selected", "Please select an employee first.")
            return

        ok = self.employee_service.set_employee_active(self._selected_employee_id, is_active)
        if not ok:
            QMessageBox.warning(self, "Employee Missing", "The selected employee could not be updated.")
            return

        self.refresh_data()

    def _reset_selected_pin(self) -> None:
        if self.employee_service is None:
            return

        if self._selected_employee_id is None:
            QMessageBox.information(self, "No Employee Selected", "Please select an employee first.")
            return

        pin, ok = QInputDialog.getText(
            self,
            "Reset Employee PIN",
            "Enter a new PIN (leave blank to auto-generate 4 digits):",
        )
        if not ok:
            return

        try:
            new_pin = self.employee_service.reset_pin(self._selected_employee_id, pin.strip() or None)
        except Exception as exc:
            QMessageBox.critical(self, "Reset PIN Failed", str(exc))
            return

        QMessageBox.information(
            self,
            "PIN Updated",
            f"New PIN for employee #{self._selected_employee_id}: {new_pin}",
        )
        self.refresh_data()

    def _reselect_current(self) -> None:
        if self._selected_employee_id is None:
            return

        for row in range(self.table.rowCount()):
            item = self.table.item(row, self.COL_ID)
            if item and int(item.data(Qt.UserRole)) == self._selected_employee_id:
                self.table.selectRow(row)
                return

        self._clear_editor()

    def _clear_editor(self) -> None:
        self.id_label.setText("--")
        self.active_check.setChecked(True)
        self.full_name_edit.clear()
        self.username_edit.clear()
        if self.role_edit.count() > 0:
            self.role_edit.setCurrentIndex(0)
        self.pin_status_label.setText("--")
        self.created_label.setText("--")
        self.updated_label.setText("--")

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