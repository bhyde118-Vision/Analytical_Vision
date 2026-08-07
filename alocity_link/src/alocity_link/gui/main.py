"""The desktop application: window, navigation, tray icon and first-run setup."""

from __future__ import annotations

import sys
from typing import Any

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QAction, QCloseEvent
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QStatusBar,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME, __version__, connectivity, paths, runtime
from ..config import load_config, save_config, write_example_config
from ..errors import ConfigError
from ..logging_setup import get_logger, setup_logging
from ..schema import default_config, get_value
from ..status_server import start_if_enabled
from .context import AppContext
from .pages.live import LivePage
from .pages.residents import ResidentsPage
from .pages import settings_hub
from .pages.settings_hub import SettingsHubPage
from .theme import app_icon, base_font, logo_pixmap, stylesheet
from .widgets import Banner, StatusLight

logger = get_logger("gui.main")

#: ``(group, title, page class)``. Three screens, because two of them are where the work
#: actually happens and the third is everywhere else. The product had eleven sidebar
#: entries; nine of them were places you went once, and having them at the top level made
#: the two that matter daily harder to find. They are all still here, as tabs inside
#: Settings — see ``pages/settings_hub.py``.
PAGES = (
    ("Operate", "Live transfer", LivePage),
    ("Operate", "Residents", ResidentsPage),
    ("Set up", "Settings", SettingsHubPage),
)


#: Which tab of Settings each connection light opens — a red light you cannot act on is
#: decoration. All three now land on the same screen and pick the right tab.
LIGHT_TAB = {
    connectivity.VENDOR: settings_hub.TAB_FEED,
    connectivity.ALOCITY: settings_hub.TAB_DIAGNOSTICS,
    connectivity.SERVICE: settings_hub.TAB_BACKGROUND,
}


def page_index(title: str) -> int:
    """Where a page sits in the sidebar. Looked up by name so inserting one is safe."""
    for index, (_group, page_title, _page) in enumerate(PAGES):
        if page_title == title:
            return index
    return 0


class MainWindow(QMainWindow):
    def __init__(self, context: AppContext) -> None:
        super().__init__()
        self.context = context
        self._pages: list[QWidget] = []
        self._probes: dict[str, Any] = {}
        self._closing = False

        self.setWindowTitle(f"{APP_NAME} — {context.customer}")
        self.setWindowIcon(app_icon())
        self.resize(1360, 880)
        self.setMinimumSize(1080, 720)

        central = QWidget()
        self.setCentralWidget(central)
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        layout.addWidget(self._build_sidebar())

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)
        right_layout.addWidget(self._build_header())

        self.toast = Banner()
        self.toast.setVisible(False)
        toast_holder = QWidget()
        toast_layout = QVBoxLayout(toast_holder)
        toast_layout.setContentsMargins(22, 10, 22, 0)
        toast_layout.addWidget(self.toast)
        right_layout.addWidget(toast_holder)

        self.stack = QStackedWidget()
        right_layout.addWidget(self.stack, 1)
        layout.addWidget(right, 1)

        self.setStatusBar(QStatusBar())

        for _group, _title, page_class in PAGES:
            page = page_class(context)
            self._pages.append(page)
            self.stack.addWidget(page)

        self._build_tray()

        context.notify.connect(self._show_toast)
        context.monitor.status.connect(self._on_status)
        context.monitor.status.connect(context.connections.on_status)
        context.connections.probed.connect(self._on_probe)
        context.config_changed.connect(self._on_config_changed)
        context.theme_changed.connect(self._apply_theme)
        context.controller.started.connect(lambda: self._show_toast("Engine started.", "success"))
        context.controller.stopped.connect(lambda: self._show_toast("Engine stopped.", "info"))
        context.controller.failed.connect(lambda message: self._show_toast(message, "danger"))

        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.timeout.connect(self.toast.clear)

        self._select_page(0)
        self._refresh_chrome()

    # ------------------------------------------------------------------ layout
    def _build_sidebar(self) -> QWidget:
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(214)

        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(0, 18, 0, 14)
        layout.setSpacing(4)

        brand = QHBoxLayout()
        brand.setContentsMargins(16, 0, 16, 14)
        brand.setSpacing(10)
        logo = QLabel()
        logo.setPixmap(logo_pixmap(38))
        brand.addWidget(logo, 0)

        text = QVBoxLayout()
        text.setSpacing(0)
        name = QLabel("Alocity Link")
        name.setObjectName("SidebarTitle")
        self.sidebar_subtitle = QLabel(self.context.customer)
        self.sidebar_subtitle.setObjectName("SidebarSubtitle")
        self.sidebar_subtitle.setWordWrap(True)
        text.addWidget(name)
        text.addWidget(self.sidebar_subtitle)
        brand.addLayout(text, 1)
        layout.addLayout(brand)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        current_group = ""
        for index, (group, title, _page) in enumerate(PAGES):
            if group != current_group:
                current_group = group
                heading = QLabel(group.upper())
                heading.setObjectName("NavHeading")
                layout.addSpacing(10 if index else 0)
                layout.addWidget(heading)

            button = QPushButton(title)
            button.setObjectName("NavButton")
            button.setCheckable(True)
            button.clicked.connect(lambda _checked=False, target=index: self._select_page(target))
            self.nav_group.addButton(button, index)
            layout.addWidget(button)

        layout.addStretch(1)
        layout.addWidget(self._build_lights())

        footer = QVBoxLayout()
        footer.setContentsMargins(16, 0, 16, 0)
        footer.setSpacing(6)
        self.sidebar_state = QLabel("Engine: unknown")
        self.sidebar_state.setObjectName("SidebarSubtitle")
        self.sidebar_state.setWordWrap(True)
        version = QLabel(f"v{__version__}")
        version.setObjectName("SidebarSubtitle")
        footer.addWidget(self.sidebar_state)
        footer.addWidget(version)
        layout.addLayout(footer)
        return sidebar

    def _build_lights(self) -> QWidget:
        """The three connection lights, on every screen rather than on one of them.

        Vendor feed, Alocity and the Windows Service are the three things that can be
        down, and the answer is wanted at a glance from wherever you happen to be — not
        after navigating to a diagnostics page.
        """
        holder = QWidget()
        holder.setObjectName("Transparent")
        layout = QVBoxLayout(holder)
        layout.setContentsMargins(16, 8, 14, 8)
        layout.setSpacing(2)

        heading = QLabel("CONNECTIONS")
        heading.setObjectName("NavHeading")
        layout.addWidget(heading)

        theme = self.context.theme
        self.lights = {
            connectivity.VENDOR: StatusLight("Vendor feed", theme),
            connectivity.ALOCITY: StatusLight("Alocity API", theme),
            connectivity.SERVICE: StatusLight("Windows Service", theme),
        }
        for name, light in self.lights.items():
            light.clicked.connect(lambda _checked=False, target=name: self._open_light_target(target))
            layout.addWidget(light)

        self.button_check = QPushButton("Check now")
        self.button_check.setObjectName("NavButton")
        self.button_check.clicked.connect(self._check_connections)
        layout.addWidget(self.button_check)
        return holder

    def _build_header(self) -> QWidget:
        header = QFrame()
        header.setObjectName("Header")
        header.setFixedHeight(76)

        layout = QHBoxLayout(header)
        layout.setContentsMargins(22, 12, 22, 12)
        layout.setSpacing(12)

        titles = QVBoxLayout()
        titles.setSpacing(1)
        self.page_title = QLabel("Dashboard")
        self.page_title.setObjectName("PageTitle")
        self.page_subtitle = QLabel("")
        self.page_subtitle.setObjectName("PageSubtitle")
        titles.addWidget(self.page_title)
        titles.addWidget(self.page_subtitle)
        layout.addLayout(titles, 1)

        self.button_setup = QPushButton("Setup wizard")
        self.button_setup.clicked.connect(self.open_setup_wizard)
        layout.addWidget(self.button_setup, 0, Qt.AlignRight)

        self.mode_pill = QLabel("DRY RUN")
        self.mode_pill.setObjectName("PillDryRun")
        layout.addWidget(self.mode_pill, 0, Qt.AlignRight)

        self.state_pill = QLabel("STOPPED")
        self.state_pill.setObjectName("PillNeutral")
        layout.addWidget(self.state_pill, 0, Qt.AlignRight)

        self.button_engine = QPushButton("Start engine")
        self.button_engine.setObjectName("Primary")
        self.button_engine.clicked.connect(self._toggle_engine)
        layout.addWidget(self.button_engine, 0, Qt.AlignRight)
        return header

    def _build_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = None
            return

        self.tray = QSystemTrayIcon(app_icon(), self)
        self.tray.setToolTip(f"{APP_NAME} — {self.context.customer}")

        menu = QMenu()
        show = QAction("Open Alocity Link", self)
        show.triggered.connect(self._restore_window)
        dashboard = QAction("Dashboard", self)
        dashboard.triggered.connect(lambda: (self._restore_window(), self._select_page(0)))
        quit_action = QAction("Quit", self)
        quit_action.triggered.connect(self._quit)
        menu.addAction(show)
        menu.addAction(dashboard)
        menu.addSeparator()
        menu.addAction(quit_action)

        self.tray.setContextMenu(menu)
        self.tray.activated.connect(
            lambda reason: self._restore_window() if reason == QSystemTrayIcon.Trigger else None
        )
        self.tray.show()

    # ---------------------------------------------------------------- behaviour
    def _select_page(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        page = self._pages[index]
        self.page_title.setText(getattr(page, "title", PAGES[index][1]))
        self.page_subtitle.setText(getattr(page, "subtitle", ""))
        button = self.nav_group.button(index)
        if button is not None:
            button.setChecked(True)

    def _open_light_target(self, light: str) -> None:
        """Clicking a connection light opens the tab that can do something about it."""
        self._select_page(page_index("Settings"))
        hub = self._pages[page_index("Settings")]
        show_tab = getattr(hub, "show_tab", None)
        if callable(show_tab):
            show_tab(LIGHT_TAB.get(light, settings_hub.TAB_ALL))

    def _refresh_chrome(self) -> None:
        live = self.context.live
        self.mode_pill.setText("LIVE" if live else "DRY RUN")
        self.mode_pill.setObjectName("PillLive" if live else "PillDryRun")
        self.mode_pill.style().unpolish(self.mode_pill)
        self.mode_pill.style().polish(self.mode_pill)
        self.sidebar_subtitle.setText(self.context.customer)
        self.setWindowTitle(f"{APP_NAME} — {self.context.customer} — {self.context.mode_label}")

        running = self.context.controller.running
        self.button_engine.setText("Stop engine" if running else "Start engine")

        self.statusBar().showMessage(
            f"{self.context.customer}  ·  {self.context.config_path}  ·  "
            f"installation {paths.app_root()}"
        )

    def _on_config_changed(self, _config: dict[str, Any]) -> None:
        self._refresh_chrome()

    def _on_status(self, status: dict[str, Any]) -> None:
        state = str(status.get("state", "stopped"))
        activity = str(status.get("activity") or "")
        runner = str(status.get("runner") or "")

        self.state_pill.setText(state.upper())
        self.sidebar_state.setText(
            f"Engine: {state}" + (f"\n{activity}" if activity else "")
            + (f"\nrunner: {runner}" if runner else "")
        )
        if self.tray is not None:
            nxt = (status.get("next") or {}).get("selfie_at")
            countdown = runtime.humanize_seconds(runtime.seconds_until(nxt)) if nxt else "—"
            self.tray.setToolTip(
                f"{APP_NAME} — {self.context.customer}\n"
                f"{state.title()} · {self.context.mode_label}\n"
                f"Next selfie sweep in {countdown}"
            )
        self.button_engine.setText("Stop engine" if self.context.controller.running else "Start engine")

    def open_setup_wizard(self) -> None:
        """The guided first-run setup — also reachable at any time from the header."""
        from .pages.setup_wizard import SetupWizard

        wizard = SetupWizard(self.context, self)
        if wizard.exec() == wizard.DialogCode.Accepted:
            self._select_page(0)

    def _toggle_engine(self) -> None:
        if self.context.controller.running:
            self.context.controller.stop()
            return

        errors = [issue for issue in self.context.issues() if issue.is_error]
        if errors:
            QMessageBox.warning(
                self, "Configuration is not usable",
                "\n".join(f"• {issue.path}: {issue.message}" for issue in errors),
            )
            self._select_page(page_index("Settings"))
            return

        if self.context.live and QMessageBox.question(
            self, "Start in LIVE mode",
            "The engine is set to LIVE. Real Alocity users will be created and real "
            "invitations sent to residents.\n\nStart it?",
        ) != QMessageBox.Yes:
            return

        self.context.controller.start(loop=True)
        self._refresh_chrome()

    def _on_probe(self, probe) -> None:
        self._probes[probe.name] = probe
        light = self.lights.get(probe.name)
        if light is not None:
            light.set_probe(probe)

    def _check_connections(self) -> None:
        self.context.connections.check_now()
        self._show_toast("Checking the vendor feed, Alocity and the service…", "info")

    def _show_toast(self, message: str, level: str = "info") -> None:
        self.toast.set_text(message, level)
        self._toast_timer.start(9000 if level in ("danger", "warning") else 5000)

    def _apply_theme(self, theme: str) -> None:
        application = QApplication.instance()
        if application is not None:
            application.setStyleSheet(stylesheet(theme))
        for light in self.lights.values():
            light.set_theme(theme)
        for page in self._pages:
            if hasattr(page, "refresh_static"):
                page.refresh_static()

    def _restore_window(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _quit(self) -> None:
        self._closing = True
        self.close()

    def _closing_message(self) -> tuple[str, "QSystemTrayIcon.MessageIcon"]:
        """What closing the window actually means for syncing.

        "Still running in the tray" is only reassuring if something is still syncing. When
        nothing is — no service installed, no engine running — that is exactly the moment
        to say so, rather than leaving a property to discover it a day later.
        """
        service = self._probes.get(connectivity.SERVICE)
        if service is not None and service.state == connectivity.OK:
            return (
                "Closed to the tray. The Windows Service keeps syncing — it does not need "
                "this window open.",
                QSystemTrayIcon.Information,
            )
        if self.context.controller.running:
            return (
                "Closed to the tray. The engine is still running inside this application, "
                "so it stops if you quit. Install the Windows Service to survive a logout.",
                QSystemTrayIcon.Warning,
            )
        return (
            "Closed to the tray — but nothing is syncing. No Windows Service is running "
            "and the engine is stopped. Install the service from the Service screen.",
            QSystemTrayIcon.Warning,
        )

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt contract
        minimize = bool(get_value(self.context.config, "ui.minimize_to_tray", True))
        if not self._closing and minimize and self.tray is not None:
            event.ignore()
            self.hide()
            message, level = self._closing_message()
            self.tray.showMessage(APP_NAME, message, level, 6000)
            return

        if self.context.controller.running:
            if QMessageBox.question(
                self, "The engine is running here",
                "The sync engine is running inside this application. Closing stops it.\n\n"
                "If this machine should keep syncing, install the Windows Service on the "
                "Service tab instead.\n\nClose anyway?",
            ) != QMessageBox.Yes:
                event.ignore()
                self._closing = False
                return
            self.context.controller.stop()

        self.context.monitor.stop()
        self.context.connections.stop()
        if self.tray is not None:
            self.tray.hide()
        event.accept()


# --------------------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------------------

def _ensure_config() -> dict[str, Any]:
    """Load config.json, creating a starter file on a first run."""
    paths.ensure_runtime_dirs()
    write_example_config()

    try:
        return load_config(validate_now=False)
    except ConfigError:
        starter = default_config()
        save_config(starter, paths.config_path(), backup=False)
        logger.info("Created a starter configuration at %s.", paths.config_path())
        return load_config(validate_now=False)


def launch(argv: list[str] | None = None) -> int:
    """Open the desktop application. Returns the process exit code."""
    application = QApplication(argv if argv is not None else sys.argv)
    application.setApplicationName(APP_NAME)
    application.setApplicationVersion(__version__)
    application.setOrganizationName("Alocity")
    application.setWindowIcon(app_icon())
    application.setQuitOnLastWindowClosed(False)

    config = _ensure_config()
    setup_logging(config, console=True)

    application.setFont(base_font(10))
    theme = str(get_value(config, "ui.theme", "dark") or "dark")
    application.setStyleSheet(stylesheet(theme))

    context = AppContext(config)
    window = MainWindow(context)

    status_server = start_if_enabled(config)
    if status_server is not None:
        application.aboutToQuit.connect(status_server.stop)

    context.monitor.start()
    context.connections.start()

    if bool(get_value(config, "ui.start_minimized", False)) and window.tray is not None:
        window.hide()
    else:
        window.show()

    from .pages.setup_wizard import should_offer_setup

    if should_offer_setup(config):
        # A first run: nothing is configured yet, so start where the answers are.
        QTimer.singleShot(300, window.open_setup_wizard)
    else:
        issues = [issue for issue in context.issues() if issue.is_error]
        if issues:
            QTimer.singleShot(400, lambda: context.toast(
                f"{len(issues)} setting(s) need attention before the engine can run — see Settings.",
                "danger",
            ))

    return application.exec()


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(launch())
