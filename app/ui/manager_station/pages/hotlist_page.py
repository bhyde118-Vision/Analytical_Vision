from __future__ import annotations

from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QLabel,
    QPushButton,
    QHBoxLayout,
    QTableWidget,
    QTableWidgetItem,
    QMessageBox,
    QLineEdit,
    QTextEdit,
    QComboBox,
    QFormLayout,
    QGroupBox,
)


class HotlistPage(QWidget):

    COL_ID = 0

    def __init__(self, container: dict) -> None:
        super().__init__()

        self.container = container
        self.hotlist_service = self.container.get("hotlist_service")

        root = QVBoxLayout(self)

        title = QLabel("Hotlist")
        title.setObjectName("titleLabel")
        root.addWidget(title)

        actions = QHBoxLayout()

        self.refresh_btn = QPushButton("Refresh")
        self.add_btn = QPushButton("Add Person")
        self.archive_btn = QPushButton("Archive")

        actions.addWidget(self.refresh_btn)
        actions.addWidget(self.add_btn)
        actions.addWidget(self.archive_btn)
        actions.addStretch()

        root.addLayout(actions)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["ID", "Name", "Nickname", "Risk", "Status", "Notes"]
        )

        root.addWidget(self.table)

        editor_box = QGroupBox("Create Hotlist Entry")
        form = QFormLayout(editor_box)

        self.name_edit = QLineEdit()
        self.alias_edit = QLineEdit()

        self.risk_combo = QComboBox()
        self.risk_combo.addItems(["green", "yellow", "red"])

        self.status_edit = QLineEdit("banned")
        self.notes_edit = QTextEdit()

        form.addRow("Name", self.name_edit)
        form.addRow("Nickname", self.alias_edit)
        form.addRow("Risk Color", self.risk_combo)
        form.addRow("Status", self.status_edit)
        form.addRow("Notes", self.notes_edit)

        root.addWidget(editor_box)

        self.refresh_btn.clicked.connect(self.refresh)
        self.add_btn.clicked.connect(self.create_person)
        self.archive_btn.clicked.connect(self.archive_selected)

        self.refresh()

    def refresh(self):

        if not self.hotlist_service:
            return

        rows = self.hotlist_service.get_active_hotlist()

        self.table.setRowCount(0)

        for person in rows:

            row = self.table.rowCount()
            self.table.insertRow(row)

            values = [
                person.id,
                person.full_name,
                person.nickname or "",
                person.risk_color,
                person.status_label,
                person.notes or "",
            ]

            for col, value in enumerate(values):
                self.table.setItem(row, col, QTableWidgetItem(str(value)))

        self.table.resizeColumnsToContents()

    def create_person(self):

        try:

            self.hotlist_service.create_person(
                full_name=self.name_edit.text(),
                alias=self.alias_edit.text(),
                risk_level=self.risk_combo.currentText(),
                status_label=self.status_edit.text(),
                notes=self.notes_edit.toPlainText(),
            )

        except Exception as e:
            QMessageBox.critical(self, "Error", str(e))
            return

        self.refresh()

    def archive_selected(self):

        items = self.table.selectedItems()

        if not items:
            QMessageBox.information(self, "Select Row", "Please select a person.")
            return

        row = items[0].row()
        person_id = int(self.table.item(row, self.COL_ID).text())

        self.hotlist_service.archive_person(person_id)

        self.refresh()