import os
from datetime import datetime

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel, QGridLayout, QHBoxLayout, QFrame

from app.ui.manager_station.widgets.stat_card import StatCard


class OverviewPage(QWidget):
    REFRESH_MS = 1500

    def __init__(self, container: dict) -> None:
        super().__init__()
        self.container = container

        self.settings_service = self.container.get("settings_service")
        self.occupancy_service = self.container.get("occupancy_service")
        self.incident_service = self.container.get("incident_service")
        self.camera_service = self.container.get("camera_service")
        self.backup_service = self.container.get("backup_service")

        config = self.settings_service.get_all() if self.settings_service else {}

        self.venue_name = (
            config.get("venue", {}).get("display_name")
            or config.get("venue", {}).get("company_name")
            or "Analytical Vision"
        )

        self.root_layout = QVBoxLayout(self)
        self.root_layout.setSpacing(18)

        self.area_card_widgets: dict[int, StatCard] = {}

        self._build_header()
        self._build_stat_grid()
        self._build_area_section()
        self._build_footer()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh_data)
        self.timer.start(self.REFRESH_MS)

        self.refresh_data()

    def _build_header(self) -> None:
        hero_frame = QFrame()
        hero_layout = QHBoxLayout(hero_frame)
        hero_layout.setContentsMargins(20, 20, 20, 20)
        hero_layout.setSpacing(24)

        logo_label = QLabel()
        logo_label.setAlignment(Qt.AlignCenter)
        logo_label.setMinimumWidth(220)

        base_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../.."))
        logo_png = os.path.join(base_dir, "assets", "icons", "VisionLogo.png")
        logo_ico = os.path.join(base_dir, "assets", "icons", "Vision.ico")

        pixmap = None
        if os.path.exists(logo_png):
            pixmap = QPixmap(logo_png)
        elif os.path.exists(logo_ico):
            pixmap = QPixmap(logo_ico)

        if pixmap and not pixmap.isNull():
            logo_label.setPixmap(
                pixmap.scaled(180, 180, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            )
        else:
            logo_label.setText("Analytical\nVision")
            logo_label.setStyleSheet("font-size: 22pt; font-weight: 700; color: #FFFFFF;")

        hero_layout.addWidget(logo_label, 0, Qt.AlignVCenter)

        text_layout = QVBoxLayout()
        text_layout.setSpacing(8)

        welcome_label = QLabel("Welcome back")
        welcome_label.setObjectName("mutedLabel")
        welcome_label.setStyleSheet("font-size: 11pt; color: #8B949E;")

        venue_label = QLabel(self.venue_name)
        venue_label.setObjectName("titleLabel")
        venue_label.setStyleSheet("font-size: 28pt; font-weight: 800; color: #FFFFFF;")

        subtitle_label = QLabel(
            "Your venue command center for occupancy, incidents, health, and operations."
        )
        subtitle_label.setWordWrap(True)
        subtitle_label.setObjectName("mutedLabel")
        subtitle_label.setStyleSheet("font-size: 12pt; color: #B8C1CC;")

        self.status_badge = QLabel("System overview ready")
        self.status_badge.setStyleSheet(
            "font-size: 11pt; font-weight: 600; color: #7EE787; "
            "background-color: #1A1F24; padding: 8px 12px; border-radius: 8px;"
        )
        self.status_badge.setMaximumWidth(260)

        text_layout.addWidget(welcome_label)
        text_layout.addWidget(venue_label)
        text_layout.addWidget(subtitle_label)
        text_layout.addSpacing(8)
        text_layout.addWidget(self.status_badge, 0, Qt.AlignLeft)
        text_layout.addStretch()

        hero_layout.addLayout(text_layout, 1)
        self.root_layout.addWidget(hero_frame)

    def _build_stat_grid(self) -> None:
        self.stats_grid = QGridLayout()
        self.stats_grid.setSpacing(14)

        self.venue_total_card = StatCard("Venue Total", "0", "Current venue headcount")
        self.crowd_state_card = StatCard("Crowd State", "Slow", "Derived from current count")
        self.active_incidents_card = StatCard("Active Incidents", "0", "Open + monitoring")

        self.camera_health_card = StatCard("Camera Health", "Unknown", "Camera status summary")
        self.last_backup_card = StatCard("Last Backup", "Unknown", "Backup service status")
        self.last_event_card = StatCard("Last Event", "None", "Most recent occupancy event")

        self.stats_grid.addWidget(self.venue_total_card, 0, 0)
        self.stats_grid.addWidget(self.crowd_state_card, 0, 1)
        self.stats_grid.addWidget(self.active_incidents_card, 0, 2)

        self.stats_grid.addWidget(self.camera_health_card, 1, 0)
        self.stats_grid.addWidget(self.last_backup_card, 1, 1)
        self.stats_grid.addWidget(self.last_event_card, 1, 2)

        self.root_layout.addLayout(self.stats_grid)

    def _build_area_section(self) -> None:
        self.area_section_label = QLabel("Area Totals")
        self.area_section_label.setObjectName("titleLabel")
        self.area_section_label.setStyleSheet("font-size: 18pt; font-weight: 700; color: #FFFFFF;")
        self.root_layout.addWidget(self.area_section_label)

        self.area_grid = QGridLayout()
        self.area_grid.setSpacing(14)
        self.root_layout.addLayout(self.area_grid)

    def _build_footer(self) -> None:
        self.last_refresh_label = QLabel("Last Refresh: --")
        self.last_refresh_label.setObjectName("mutedLabel")
        self.root_layout.addWidget(self.last_refresh_label)

        self.root_layout.addStretch()

    def _clear_area_cards(self) -> None:
        while self.area_grid.count():
            item = self.area_grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self.area_card_widgets.clear()

    def _rebuild_area_cards(self, area_counts: list) -> None:
        self._clear_area_cards()

        if not area_counts:
            empty_card = StatCard("No Areas", "0", "No area count rows found yet")
            self.area_grid.addWidget(empty_card, 0, 0)
            return

        for idx, area_count in enumerate(area_counts):
            area_name = getattr(area_count, "area_name", None)
            if not area_name:
                area_name = f"Area {area_count.area_id}"

            current_count = int(getattr(area_count, "current_count", 0) or 0)

            card = StatCard(area_name, str(current_count), f"Area ID: {area_count.area_id}")
            row = idx // 3
            col = idx % 3

            self.area_grid.addWidget(card, row, col)
            self.area_card_widgets[area_count.area_id] = card

    def refresh_data(self) -> None:
        # Venue total + crowd state
        venue_count = self.occupancy_service.get_current_venue_count() if self.occupancy_service else None
        if venue_count:
            current_count = int(venue_count.current_count or 0)
            crowd_state = str(venue_count.crowd_state or "slow").replace("_", " ").title()

            self.venue_total_card.set_value(str(current_count))
            self.crowd_state_card.set_value(crowd_state)

            if crowd_state.lower() == "slow":
                self.status_badge.setText("System Live • Crowd Slow")
                self.status_badge.setStyleSheet(
                    "font-size: 11pt; font-weight: 600; color: #7EE787; "
                    "background-color: #1A1F24; padding: 8px 12px; border-radius: 8px;"
                )
            elif crowd_state.lower() == "moderate":
                self.status_badge.setText("System Live • Crowd Moderate")
                self.status_badge.setStyleSheet(
                    "font-size: 11pt; font-weight: 600; color: #F2CC60; "
                    "background-color: #1A1F24; padding: 8px 12px; border-radius: 8px;"
                )
            else:
                self.status_badge.setText(f"System Live • Crowd {crowd_state}")
                self.status_badge.setStyleSheet(
                    "font-size: 11pt; font-weight: 600; color: #FF7B72; "
                    "background-color: #1A1F24; padding: 8px 12px; border-radius: 8px;"
                )
        else:
            self.venue_total_card.set_value("0")
            self.crowd_state_card.set_value("Unknown")
            self.status_badge.setText("System Live • Waiting for count data")
            self.status_badge.setStyleSheet(
                "font-size: 11pt; font-weight: 600; color: #8B949E; "
                "background-color: #1A1F24; padding: 8px 12px; border-radius: 8px;"
            )

        # Incidents
        active_incidents = self.incident_service.get_active_incident_count() if self.incident_service else 0
        self.active_incidents_card.set_value(str(active_incidents))

        # Camera health
        if self.camera_service:
            enabled_cameras = self.camera_service.get_enabled_cameras()
            camera_count = len(enabled_cameras)
            if camera_count == 0:
                self.camera_health_card.set_value("Offline")
                self.camera_health_card.set_subtitle("0 enabled cameras")
            else:
                self.camera_health_card.set_value("Online")
                self.camera_health_card.set_subtitle(f"{camera_count} enabled camera(s)")
        else:
            self.camera_health_card.set_value("Unknown")
            self.camera_health_card.set_subtitle("Camera service unavailable")

        # Last backup
        last_backup = self.backup_service.get_last_backup() if self.backup_service else None
        if last_backup:
            status_text = str(last_backup.status or "unknown").title()
            self.last_backup_card.set_value(status_text)
            self.last_backup_card.set_subtitle(f"Started: {last_backup.started_at}")
        else:
            self.last_backup_card.set_value("Never")
            self.last_backup_card.set_subtitle("No backups recorded yet")

        # Last event
        last_event = self.occupancy_service.get_last_event() if self.occupancy_service else None
        if last_event:
            direction = str(last_event.direction_label or "").title()
            event_type = str(last_event.event_type or "event").replace("_", " ").title()

            if direction:
                self.last_event_card.set_value(f"{event_type} • {direction}")
            else:
                self.last_event_card.set_value(event_type)

            subtitle = f"{last_event.event_date} {last_event.event_time}"
            if last_event.occupancy_count_after is not None:
                subtitle += f" • Count: {last_event.occupancy_count_after}"
            self.last_event_card.set_subtitle(subtitle)
        else:
            self.last_event_card.set_value("None")
            self.last_event_card.set_subtitle("No occupancy events recorded yet")

        # Area totals
        area_counts = self.occupancy_service.get_area_counts() if self.occupancy_service else []
        self._rebuild_area_cards(area_counts)

        self.last_refresh_label.setText(
            f"Last Refresh: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
        )