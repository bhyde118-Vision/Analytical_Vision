"""About: what this is, where everything lives, and what is still open.

The known-issue and open-item panels are here on purpose. They came out of the proof of
concept, they affect decisions someone has to make, and a document nobody opens is a worse
place for them than the application itself.
"""

from __future__ import annotations

import platform
import sys

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ... import APP_NAME, SERVICE_NAME, __version__, paths
from ...logging_setup import log_path
from ..context import AppContext
from ..theme import logo_pixmap
from ..widgets import KeyValueGrid, card, section_title

KNOWN_ISSUES = [
    (
        "Deleted users are resurrected, and cannot be re-credentialed",
        "Alocity's delete behaves as a soft delete. Creating a user afterwards with the same "
        "email address — or a different email but the same phone number — returns the same "
        "internal user id as the deleted record. That resurrected record succeeds at Create "
        "User, group association and Create Selfie Invitation every time, but permanently "
        "fails Create Mobile Credential with error_user_not_updated.\n\n"
        "Reproduced more than six times across two days, and independently of any application "
        "code using raw curl, urllib and requests. There is no client-side workaround; only "
        "Alocity can repair the record. This application detects it: the first failure records "
        "the id, and any later resident who lands on that id is flagged at creation time.\n\n"
        "The reliable avoidance is not to delete residents in the first place, which is why "
        "deletion ships turned off behind two gates.",
    ),
    (
        "Account-wide 401 — resolved during the proof of concept",
        "For roughly the first twenty-four hours of testing, every endpoint except "
        "/accesstoken returned HTTP 401 with a plain-text 'Unauthorized access' body, while "
        "the token's own claims showed full access (scopes: [api_rw], isAdmin: true). "
        "Confirmed across three independent HTTP clients, which established it as an "
        "account-level state on Alocity's side rather than a client fault. It cleared on its "
        "own. If it recurs, it is an Alocity account issue — not something to debug here.",
    ),
]

OPEN_ITEMS = [
    ("#1", "Enrollment ordering and timing", "IMPLEMENTED, AWAITING CONFIRMATION",
     "Built as two independent daily windows with no ordering dependency, because Alocity's "
     "documentation defines none. A resident created after hours waits for the next window; "
     "'Enroll immediately' in Settings switches that behaviour if it is not what is wanted."),
    ("#2", "Vendor FTP connection details", "READY, AWAITING CREDENTIALS",
     "FTP, FTPS and SFTP are all implemented and testable from Settings → Backups & tests. "
     "Fill in the host, port and credentials, switch the source, and press Test the vendor feed."),
    ("#3", "Alocity authentication and token expiry", "RESOLVED",
     "A static access key is exchanged for a short-lived bearer token at startup, with "
     "automatic re-authentication on a 401."),
    ("#4", "The default access group", "RESOLVED FOR THE POC",
     "765 ('WI MEMBERS') was used and verified. Confirm it is the right group for a real "
     "rollout before going live."),
    ("#5", "Hosting and restart after power loss", "RESOLVED",
     "A Windows Service, set to start automatically at boot and restart itself three times, "
     "sixty seconds apart, after a failure. Install and verify it on the Service tab."),
    ("#6", "Residents who leave", "RESOLVED",
     "Two independent switches, both closed by default, plus a per-cycle ceiling and a "
     "truncated-export guard that refuses to delete when an export suddenly looks short."),
    ("#7", "Member number and QR ownership", "HALF BUILT",
     "Reading, validating and rendering are done — generate codes today on the Tools tab. "
     "What remains is which field on Create User carries the number: name it in Settings and "
     "it ships, with no code change."),
]


class AboutPage(QWidget):
    title = "About"
    subtitle = "Version, locations, known issues and what is still open"

    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.context = context

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll)

        body = QWidget()
        scroll.setWidget(body)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(22, 18, 22, 22)
        layout.setSpacing(14)

        layout.addWidget(self._build_header())
        layout.addWidget(self._build_locations())
        layout.addWidget(self._build_known_issues())
        layout.addWidget(self._build_open_items())
        layout.addStretch(1)

    def _build_header(self) -> QWidget:
        frame, layout = card()
        row = QHBoxLayout()
        row.setSpacing(16)

        logo = QLabel()
        logo.setPixmap(logo_pixmap(72))
        row.addWidget(logo, 0, Qt.AlignTop)

        text = QVBoxLayout()
        text.setSpacing(4)
        title = QLabel(f"{APP_NAME} {__version__}")
        title.setObjectName("PageTitle")
        text.addWidget(title)

        blurb = QLabel(
            "Keeps a property's resident list and Alocity in step automatically, so nobody "
            "re-types a resident into a second system.\n\n"
            "Once a day it collects the resident export — from FTP, SFTP or a watched folder — "
            "works out who is new and who has left, and drives everything Alocity needs "
            "through the Integration Management API: user creation, access-group assignment, "
            "selfie invitations and mobile credentials. Nothing is scripted through a browser, "
            "and nothing is ever written back to the source system."
        )
        blurb.setWordWrap(True)
        blurb.setObjectName("SectionHelp")
        text.addWidget(blurb)
        row.addLayout(text, 1)
        layout.addLayout(row)

        buttons = QHBoxLayout()
        for label, url in (
            ("alocity.com", "https://www.alocity.com"),
            ("API documentation", "https://apidocs.alocity.com"),
            ("Alocity Control Center", "https://control.alocity.com"),
        ):
            button = QPushButton(label)
            button.clicked.connect(lambda _checked=False, target=url: QDesktopServices.openUrl(QUrl(target)))
            buttons.addWidget(button)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        return frame

    def _build_locations(self) -> QWidget:
        frame, layout = card()
        layout.addWidget(section_title("This installation"))

        grid = KeyValueGrid()
        grid.add("Customer", self.context.customer)
        grid.add("Execution mode", self.context.mode_label)
        grid.add("Service name", SERVICE_NAME)
        grid.add("Installation", str(paths.app_root()), mono=True)
        grid.add("Configuration", str(self.context.config_path), mono=True)
        grid.add("State", str(paths.default_state_path()), mono=True)
        grid.add("Log", str(log_path(self.context.config)), mono=True)
        grid.add("Run history", str(paths.history_db_path()), mono=True)
        grid.add("Python", f"{platform.python_version()} ({'packaged' if paths.is_frozen() else 'from source'})")
        grid.add("Platform", f"{platform.system()} {platform.release()} · {platform.machine()}")
        grid.add("Executable", sys.executable, mono=True)
        layout.addWidget(grid)
        return frame

    def _build_known_issues(self) -> QWidget:
        frame, layout = card()
        layout.addWidget(section_title(
            "Known issues",
            "Found during the proof of concept, and not fixable from this codebase.",
        ))
        for heading, detail in KNOWN_ISSUES:
            title = QLabel(heading)
            title.setStyleSheet("font-weight: 600;")
            title.setWordWrap(True)
            body = QLabel(detail)
            body.setObjectName("SectionHelp")
            body.setWordWrap(True)
            body.setTextInteractionFlags(Qt.TextSelectableByMouse)
            layout.addWidget(title)
            layout.addWidget(body)
        return frame

    def _build_open_items(self) -> QWidget:
        frame, layout = card()
        layout.addWidget(section_title(
            "Open items",
            "Carried forward from the specification, with where each one now stands.",
        ))
        for number, heading, status, detail in OPEN_ITEMS:
            row = QHBoxLayout()
            label = QLabel(f"{number}  {heading}")
            label.setStyleSheet("font-weight: 600;")
            label.setWordWrap(True)
            row.addWidget(label, 1)
            pill = QLabel(status)
            pill.setObjectName("PillNeutral")
            row.addWidget(pill, 0, Qt.AlignRight | Qt.AlignTop)
            layout.addLayout(row)

            body = QLabel(detail)
            body.setObjectName("SectionHelp")
            body.setWordWrap(True)
            layout.addWidget(body)
        return frame
