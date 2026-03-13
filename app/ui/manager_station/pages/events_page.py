from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QColor, QBrush
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QComboBox,
    QAbstractItemView,
    QHeaderView,
)


class EventsPage(QWidget):
    def __init__(self, container: dict) -> None:
        super().__init__()
        self.container = container
        self.occupancy_service = self.container.get("occupancy_service")

        self.all_rows: list[dict] = []

        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        title = QLabel("Events")
        title.setObjectName("titleLabel")
        layout.addWidget(title)

        text = QLabel(
            "Live occupancy activity log including tripwire events, area transitions, and manual overrides."
        )
        text.setObjectName("mutedLabel")
        layout.addWidget(text)

        controls_layout = QHBoxLayout()

        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText(
            "Search by event type, area, camera, direction, count, or notes..."
        )
        self.search_box.textChanged.connect(self.apply_filters)
        controls_layout.addWidget(self.search_box, 1)

        self.auto_refresh_combo = QComboBox()
        self.auto_refresh_combo.addItem("Auto Refresh: Off", 0)
        self.auto_refresh_combo.addItem("Auto Refresh: 3 sec", 3000)
        self.auto_refresh_combo.addItem("Auto Refresh: 5 sec", 5000)
        self.auto_refresh_combo.addItem("Auto Refresh: 10 sec", 10000)
        self.auto_refresh_combo.currentIndexChanged.connect(self._apply_auto_refresh)
        controls_layout.addWidget(self.auto_refresh_combo)

        self.refresh_button = QPushButton("Refresh")
        self.refresh_button.clicked.connect(self.refresh_data)
        controls_layout.addWidget(self.refresh_button)

        layout.addLayout(controls_layout)

        self.summary_label = QLabel("0 events loaded")
        self.summary_label.setObjectName("mutedLabel")
        layout.addWidget(self.summary_label)

        self.table = QTableWidget(0, 10)
        self.table.setHorizontalHeaderLabels(
            [
                "Event ID",
                "Business Day",
                "Event Date",
                "Event Time",
                "Area",
                "Camera",
                "Event Type",
                "Direction",
                "Count",
                "Notes",
            ]
        )
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)

        self.table.setStyleSheet(
            """
            QTableWidget {
                background-color: #111827;
                color: #E5E7EB;
                gridline-color: #374151;
                alternate-background-color: #1F2937;
                selection-background-color: #2563EB;
                selection-color: #FFFFFF;
                border: 1px solid #374151;
            }
            QHeaderView::section {
                background-color: #1F2937;
                color: #E5E7EB;
                padding: 6px;
                border: 1px solid #374151;
                font-weight: bold;
            }
            QTableWidget::item {
                background-color: #111827;
                color: #E5E7EB;
                padding: 4px;
            }
            QTableWidget::item:selected {
                background-color: #2563EB;
                color: #FFFFFF;
            }
            """
        )

        header = self.table.horizontalHeader()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(5, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(6, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(7, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(8, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(9, QHeaderView.Stretch)

        layout.addWidget(self.table)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh_data)

        self.refresh_data()

    def _apply_auto_refresh(self) -> None:
        interval_ms = int(self.auto_refresh_combo.currentData() or 0)
        if interval_ms <= 0:
            self.timer.stop()
        else:
            self.timer.start(interval_ms)

    def _today_business_day(self) -> str:
        return datetime.utcnow().strftime("%Y-%m-%d")

    def _display_event_type(self, event_type: str) -> str:
        normalized = str(event_type or "").strip().lower()

        mapping = {
            "tripwire_crossing": "Tripwire Crossing",
            "area_transition": "Area Transition",
            "override": "Manual Override",
            "manual_adjust": "Manual Override",
            "manual_set": "Manual Override",
        }

        return mapping.get(normalized, normalized.replace("_", " ").title())

    def _display_direction(self, direction: str) -> str:
        normalized = str(direction or "").strip().lower()

        mapping = {
            "enter": "Enter",
            "exit": "Exit",
            "set": "Set",
        }

        return mapping.get(normalized, normalized.title() if normalized else "")

    def _display_camera_name(self, row: dict) -> str:
        event_type = str(row.get("event_type", "")).strip().lower()
        camera_name = str(row.get("camera_name", "") or "").strip()

        if event_type in {"override", "manual_adjust", "manual_set"}:
            return "Manual"

        return camera_name or "N/A"

    def _event_type_accent(self, event_type: str) -> tuple[QColor | None, QColor | None]:
        normalized = str(event_type or "").strip().lower()

        if normalized in {"override", "manual_adjust", "manual_set"}:
            return QColor("#F59E0B"), QColor("#111827")  # amber
        if normalized == "tripwire_crossing":
            return QColor("#60A5FA"), QColor("#111827")  # blue
        if normalized == "area_transition":
            return QColor("#A78BFA"), QColor("#111827")  # purple

        return None, None

    def refresh_data(self) -> None:
        if not self.occupancy_service:
            self.all_rows = []
            self.populate_table([])
            self.summary_label.setText("Occupancy service unavailable")
            return

        today_business_day = self._today_business_day()
        self.all_rows = self.occupancy_service.get_enriched_events_for_business_day(
            today_business_day,
            limit=500,
        )
        self.apply_filters()

    def apply_filters(self) -> None:
        search_text = self.search_box.text().strip().lower()

        if not search_text:
            self.populate_table(self.all_rows)
            self.summary_label.setText(f"{len(self.all_rows)} events loaded")
            return

        filtered: list[dict] = []

        for row in self.all_rows:
            haystack = " ".join(
                [
                    str(row.get("event_id", "")),
                    str(row.get("business_day", "")),
                    str(row.get("event_date", "")),
                    str(row.get("event_time", "")),
                    str(row.get("area_name", "")),
                    str(row.get("camera_name", "")),
                    str(row.get("event_type", "")),
                    str(row.get("direction", "")),
                    str(row.get("occupancy_count", "")),
                    str(row.get("notes", "")),
                ]
            ).lower()

            if search_text in haystack:
                filtered.append(row)

        self.populate_table(filtered)
        self.summary_label.setText(f"{len(filtered)} matching events")

    def populate_table(self, rows: list[dict]) -> None:
        self.table.setRowCount(0)

        base_fg = QColor("#E5E7EB")
        alt_bg_even = QColor("#111827")
        alt_bg_odd = QColor("#1F2937")

        for row_idx, row in enumerate(rows):
            self.table.insertRow(row_idx)

            display_camera = self._display_camera_name(row)
            display_event_type = self._display_event_type(str(row.get("event_type", "")))
            display_direction = self._display_direction(str(row.get("direction", "")))

            values = [
                str(row.get("event_id", "")),
                str(row.get("business_day", "")),
                str(row.get("event_date", "")),
                str(row.get("event_time", "")),
                str(row.get("area_name", "")),
                display_camera,
                display_event_type,
                display_direction,
                str(row.get("occupancy_count", "")),
                str(row.get("notes", "")),
            ]

            accent_bg, accent_fg = self._event_type_accent(str(row.get("event_type", "")))
            row_bg = alt_bg_even if row_idx % 2 == 0 else alt_bg_odd

            for col_idx, value in enumerate(values):
                item = QTableWidgetItem(value)

                if col_idx in {0, 8}:
                    item.setTextAlignment(Qt.AlignCenter)

                if col_idx in {1, 2, 3, 4, 5, 6, 7}:
                    item.setTextAlignment(Qt.AlignVCenter | Qt.AlignLeft)

                item.setForeground(QBrush(base_fg))
                item.setBackground(QBrush(row_bg))

                # Accent only the Event Type column so the whole row doesn't turn unreadable
                if col_idx == 6 and accent_bg is not None and accent_fg is not None:
                    item.setBackground(QBrush(accent_bg))
                    item.setForeground(QBrush(accent_fg))

                self.table.setItem(row_idx, col_idx, item)

        self.table.resizeRowsToContents()