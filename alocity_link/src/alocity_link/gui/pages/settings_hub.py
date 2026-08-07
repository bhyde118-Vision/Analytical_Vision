"""Settings: everything that is not watching a rollout or looking up a resident.

The application used to have eleven screens in three groups. Most of them were not places
anyone *worked* — they were places you went once during setup, or once when something was
wrong. Eleven items in a sidebar makes the two screens that matter daily harder to find,
not easier.

So there are three screens now, and this is the third. What used to be eight separate
sidebar entries are tabs here, in the order they are actually needed:

    Setup            the wizard, and the things it configures
    Vendor feed      where the CSV comes from, and whether today's arrived
    Column mapping   which column is the surname
    Background       the Windows Service: install, start, stop, heartbeat
    All settings     every value in config.json, generated from the schema
    Logs             the activity log, tailed live
    Diagnostics      the API console, the self-test, QR tools, housekeeping
    About            version, paths, licences

Nothing was deleted. The pages are the same widgets that used to sit in the sidebar, so
everything that worked before still works — it is only the way in that changed.
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ...schema import get_value
from ..context import AppContext
from ..widgets import Banner, card, section_title
from .about import AboutPage
from .api_console import ApiConsolePage
from .feed import FeedPage
from .logs import LogsPage
from .mapping import MappingPage
from .service import ServicePage
from .settings import SettingsPage
from .tools import ToolsPage

#: Tab names other code can jump to. Kept as constants because a typo in a string that
#: only runs when a connection light is clicked is a bug nobody finds for weeks.
TAB_SETUP = "Setup"
TAB_FEED = "Vendor feed"
TAB_MAPPING = "Column mapping"
TAB_BACKGROUND = "Background"
TAB_ALL = "All settings"
TAB_LOGS = "Logs"
TAB_DIAGNOSTICS = "Diagnostics"
TAB_ABOUT = "About"


class SettingsHubPage(QWidget):
    """The third screen: setup, configuration and diagnosis, as tabs."""

    title = "Settings"
    subtitle = "Set it up, change it, and find out what it is doing"

    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.context = context

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        layout.addWidget(self.tabs)

        # Built eagerly rather than on first view: these are cheap widgets, and a tab that
        # constructs itself on click makes the first click feel broken.
        self.setup = _SetupTab(context)
        self.feed = FeedPage(context)
        self.mapping = MappingPage(context)
        self.background = ServicePage(context)
        self.all_settings = SettingsPage(context)
        self.logs = LogsPage(context)
        self.diagnostics = _DiagnosticsTab(context)
        self.about = AboutPage(context)

        for name, page in (
            (TAB_SETUP, self.setup),
            (TAB_FEED, self.feed),
            (TAB_MAPPING, self.mapping),
            (TAB_BACKGROUND, self.background),
            (TAB_ALL, self.all_settings),
            (TAB_LOGS, self.logs),
            (TAB_DIAGNOSTICS, self.diagnostics),
            (TAB_ABOUT, self.about),
        ):
            self.tabs.addTab(page, name)

    # ------------------------------------------------------------------ navigation
    def show_tab(self, name: str) -> bool:
        """Bring one tab to the front. Returns False if there is no such tab."""
        for index in range(self.tabs.count()):
            if self.tabs.tabText(index) == name:
                self.tabs.setCurrentIndex(index)
                return True
        return False

    def reload(self) -> None:
        """Let every tab that cares refresh itself after a configuration change."""
        for index in range(self.tabs.count()):
            page = self.tabs.widget(index)
            reload_page = getattr(page, "reload", None)
            if callable(reload_page):
                reload_page()


class _SetupTab(QWidget):
    """The way in for somebody who has just copied the folder onto a machine.

    The guided wizard is a modal dialog — it walks six steps and validates as it goes,
    which a tab cannot do — so this is the front door to it, plus the two facts that tell
    you whether setup has actually been done.
    """

    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.context = context

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(14)

        self.banner = Banner()
        layout.addWidget(self.banner)

        frame, inner = card()
        inner.addWidget(section_title(
            "Guided setup",
            "Six steps, in the order the answers arrive. It reads your real export, proposes "
            "the column mapping, and tests every connection from the step that configures it. "
            "It always finishes in dry-run mode — it cannot put an installation live.",
        ))

        row = QHBoxLayout()
        self.open_button = QPushButton("Open the setup wizard")
        self.open_button.setObjectName("Primary")
        self.open_button.clicked.connect(self._open_wizard)
        row.addWidget(self.open_button)
        row.addStretch(1)
        inner.addLayout(row)
        layout.addWidget(frame)

        summary, summary_inner = card()
        summary_inner.addWidget(section_title("Where this installation stands"))
        self.summary = QLabel("")
        self.summary.setWordWrap(True)
        self.summary.setObjectName("Muted")
        summary_inner.addWidget(self.summary)
        layout.addWidget(summary)

        layout.addStretch(1)

        context.config_changed.connect(lambda _config: self.reload())
        self.reload()

    def _open_wizard(self) -> None:
        window = self.window()
        opener = getattr(window, "open_setup_wizard", None)
        if callable(opener):
            opener()
            return

        # Reachable when the tab is used outside the main window, as in the tests.
        from .setup_wizard import SetupWizard

        SetupWizard(self.context, self).exec()

    def reload(self) -> None:
        config = self.context.config
        key = str(get_value(config, "alocity_api.access_key", "") or "").strip()
        mapping = get_value(config, "vendor_source.column_map", {}) or {}
        source = str(get_value(config, "vendor_source.mode", "local_folder") or "")

        outstanding = []
        if not key or key.lower().startswith("replace"):
            outstanding.append("the Alocity access key is not set")
        if not mapping:
            outstanding.append("no column mapping has been chosen")

        if outstanding:
            self.banner.set_text(
                "Setup is not finished — " + ", and ".join(outstanding) + ".", "warning"
            )
        else:
            self.banner.set_text(
                "Setup looks complete. Changing any of it is safe: the running service picks "
                "settings up on its next poll, without a restart.", "success",
            )

        self.summary.setText(
            f"Customer: {get_value(config, 'customer', '?')}\n"
            f"Vendor feed: {source}\n"
            f"Mode: {'LIVE' if str(get_value(config, 'execution_mode.mode', '')) == 'live' else 'DRY RUN'}\n"
            f"Mapped columns: {len(mapping)}\n"
            f"Timezone: {get_value(config, 'timezone', '?')}"
        )


class _DiagnosticsTab(QWidget):
    """The three things you reach for when something is wrong, behind one tab.

    The API console proves what Alocity actually returned, the tools run the self-test and
    the housekeeping, and both used to be top-level sidebar entries that most installations
    never opened.
    """

    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.context = context

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.inner = QTabWidget()
        self.inner.setDocumentMode(True)
        self.tools = ToolsPage(context)
        self.api_console = ApiConsolePage(context)
        self.inner.addTab(self.tools, "Tools and self-test")
        self.inner.addTab(self.api_console, "API console")
        layout.addWidget(self.inner)

    def reload(self) -> None:
        for page in (self.tools, self.api_console):
            reload_page = getattr(page, "reload", None)
            if callable(reload_page):
                reload_page()
