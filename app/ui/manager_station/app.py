import sys

from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QListWidget,
    QMainWindow,
    QStackedWidget,
    QWidget,
)

from app.ui.manager_station.navigation import NAV_ITEMS
from app.ui.manager_station.theme import DARK_STYLESHEET
from app.ui.manager_station.pages.overview_page import OverviewPage
from app.ui.manager_station.pages.live_monitor_page import LiveMonitorPage
from app.ui.manager_station.pages.camera_view_page import CameraViewPage
from app.ui.manager_station.pages.map_builder_page import MapBuilderPage
from app.ui.manager_station.pages.events_page import EventsPage
from app.ui.manager_station.pages.incidents_page import IncidentsPage
from app.ui.manager_station.pages.incident_search_page import IncidentSearchPage
from app.ui.manager_station.pages.incident_settings_page import IncidentSettingsPage
from app.ui.manager_station.pages.hotlist_page import HotlistPage
from app.ui.manager_station.pages.alerts_page import AlertsPage
from app.ui.manager_station.pages.reports_page import ReportsPage
from app.ui.manager_station.pages.export_settings_page import ExportSettingsPage
from app.ui.manager_station.pages.settings_page import SettingsPage
from app.ui.manager_station.pages.employees_page import EmployeesPage
from app.ui.manager_station.pages.health_debug_page import HealthDebugPage
from app.ui.manager_station.pages.backups_page import BackupsPage


PAGE_CLASS_MAP = {
    "Overview": OverviewPage,
    "Live Monitor": LiveMonitorPage,
    "Camera View": CameraViewPage,
    "Map Builder": MapBuilderPage,
    "Events": EventsPage,
    "Incidents/Inquiries": IncidentsPage,
    "Incident Search": IncidentSearchPage,
    "Incident Settings": IncidentSettingsPage,
    "Hotlist": HotlistPage,
    "Alerts": AlertsPage,
    "Reports": ReportsPage,
    "Export Settings": ExportSettingsPage,
    "Settings": SettingsPage,
    "Employees": EmployeesPage,
    "Health / Debug": HealthDebugPage,
    "Backups": BackupsPage,
}


class ManagerStationWindow(QMainWindow):
    def __init__(self, container: dict) -> None:
        super().__init__()
        self.container = container

        self.setWindowTitle("Analytical Vision v2 — Manager Station")
        self.resize(1400, 900)

        root = QWidget()
        self.setCentralWidget(root)

        main_layout = QHBoxLayout(root)

        self.nav_list = QListWidget()
        self.nav_list.addItems(NAV_ITEMS)
        self.nav_list.setFixedWidth(240)

        self.pages = QStackedWidget()

        self._page_index_map = {}
        for page_name in NAV_ITEMS:
            page_cls = PAGE_CLASS_MAP[page_name]
            page_widget = page_cls(container=self.container)
            index = self.pages.addWidget(page_widget)
            self._page_index_map[page_name] = index

        self.nav_list.currentTextChanged.connect(self._change_page)

        main_layout.addWidget(self.nav_list)
        main_layout.addWidget(self.pages, 1)

        self.nav_list.setCurrentRow(0)

    def _change_page(self, page_name: str) -> None:
        index = self._page_index_map.get(page_name, 0)
        self.pages.setCurrentIndex(index)

    def closeEvent(self, event) -> None:
        pipeline_manager = self.container.get("pipeline_manager")
        if pipeline_manager is not None:
            pipeline_manager.stop_all()
        super().closeEvent(event)


def launch_manager_station(container: dict) -> None:
    app = QApplication(sys.argv)
    app.setStyleSheet(DARK_STYLESHEET)

    window = ManagerStationWindow(container=container)
    window.show()

    sys.exit(app.exec())