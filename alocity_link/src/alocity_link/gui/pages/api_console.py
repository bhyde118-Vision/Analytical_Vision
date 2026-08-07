"""The API console: one endpoint at a time, with the exact request and response.

The same idea as the standalone command-line tester, in the window. Read-only calls run
immediately; anything that writes shows what it is about to send and asks first.

It exists so that when something is rejected, the evidence to hand Alocity support is one
click away — method, URL, headers, body, status, and the raw response text.
"""

from __future__ import annotations

import json
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ...alocity_client import Exchange
from ... import connectivity
from ...schema import get_value
from ..context import AppContext
from ..engine_bridge import Task
from ..theme import colours, mono_font
from ..widgets import Banner, section_title

#: ``(key, label, method, path, writes, fields)``
ENDPOINTS = (
    ("auth", "Authenticate", "POST", "/accesstoken", False, ()),
    ("users", "Get users (one page)", "GET", "/user/page", False, ("pageNumber", "pageSize")),
    ("all_users", "Get every user (all pages)", "GET", "/user/page", False, ()),
    ("groups", "Get groups", "GET", "/groups", False, ()),
    ("create", "Create user", "POST", "/user", True, ("email", "firstName", "lastName", "phoneNumber")),
    ("associate", "Associate user with group", "POST", "/group/{groupId}/users", True, ("groupId", "userId")),
    ("selfie", "Create selfie invitation", "POST", "/selfie-invitation", True, ("userId", "validDays")),
    ("credential", "Create mobile credential", "POST", "/mobile-credential/{userId}", True, ("userId",)),
    ("delete", "Delete user", "DELETE", "/user/{userId}", True, ("userId",)),
    ("raw", "Raw request", "GET", "", True, ("method", "path", "body")),
)


class ApiConsolePage(QWidget):
    title = "API console"
    subtitle = "One Alocity endpoint at a time, with the exact request and response"

    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.context = context
        self._exchanges: list[Exchange] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(12)

        self.banner = Banner(
            "Read-only calls run immediately. Anything that writes asks for confirmation "
            "first — and writes here are real, whatever the execution mode says.",
            "info",
        )
        layout.addWidget(self.banner)

        splitter = QSplitter(Qt.Horizontal)
        splitter.addWidget(self._build_left())
        splitter.addWidget(self._build_right())
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 3)
        layout.addWidget(splitter, 1)

        self._on_endpoint_changed()

    # ------------------------------------------------------------------ layout
    def _build_left(self) -> QWidget:
        holder = QWidget()
        layout = QVBoxLayout(holder)
        layout.setContentsMargins(0, 0, 10, 0)
        layout.setSpacing(10)

        layout.addWidget(section_title("Request"))

        self.endpoint = QComboBox()
        for key, label, method, path, writes, _fields in ENDPOINTS:
            self.endpoint.addItem(f"{label}   ({method} {path or 'any'})", key)
        self.endpoint.currentIndexChanged.connect(self._on_endpoint_changed)
        layout.addWidget(self.endpoint)

        self.form_holder = QWidget()
        self.form = QFormLayout(self.form_holder)
        self.form.setContentsMargins(0, 0, 0, 0)
        self.form.setSpacing(8)
        layout.addWidget(self.form_holder)

        self.send = QPushButton("Send")
        self.send.setObjectName("Primary")
        self.send.clicked.connect(self._send)
        layout.addWidget(self.send)

        layout.addWidget(section_title("History"))
        self.history_list = QListWidget()
        self.history_list.currentRowChanged.connect(self._show_history)
        layout.addWidget(self.history_list, 1)
        return holder

    def _build_right(self) -> QWidget:
        holder = QWidget()
        layout = QVBoxLayout(holder)
        layout.setContentsMargins(10, 0, 0, 0)
        layout.setSpacing(10)

        layout.addWidget(section_title("Request sent"))
        self.request_view = QPlainTextEdit()
        self.request_view.setReadOnly(True)
        self.request_view.setFont(mono_font(9))
        layout.addWidget(self.request_view, 2)

        layout.addWidget(section_title("Response"))
        self.response_view = QPlainTextEdit()
        self.response_view.setReadOnly(True)
        self.response_view.setFont(mono_font(9))
        layout.addWidget(self.response_view, 3)

        row = QHBoxLayout()
        copy = QPushButton("Copy both for a support ticket")
        copy.clicked.connect(self._copy)
        row.addWidget(copy)
        row.addStretch(1)
        self.result_label = QLabel("")
        self.result_label.setObjectName("Muted")
        row.addWidget(self.result_label)
        layout.addLayout(row)
        return holder

    def _on_endpoint_changed(self) -> None:
        while self.form.rowCount():
            self.form.removeRow(0)

        key = self.endpoint.currentData()
        spec = next(entry for entry in ENDPOINTS if entry[0] == key)
        self.inputs: dict[str, QLineEdit] = {}

        defaults = {
            "pageNumber": "1",
            "pageSize": "50",
            "validDays": str(get_value(self.context.config, "enrollment_timing.selfie_invitation_valid_days", 7)),
            "groupId": str(get_value(self.context.config, "group_assignment.default_group_id", "") or ""),
            "method": "GET",
            "path": "/user/page",
            "phoneNumber": "+1",
        }

        for name in spec[5]:
            editor = QLineEdit(defaults.get(name, ""))
            editor.setPlaceholderText(_placeholder(name))
            self.inputs[name] = editor
            self.form.addRow(name, editor)

        self.send.setText("Send (writes to the live account)" if spec[4] else "Send")
        self.send.setObjectName("Danger" if spec[4] else "Primary")
        self.send.style().unpolish(self.send)
        self.send.style().polish(self.send)

    # ------------------------------------------------------------------- send
    def _send(self) -> None:
        key = self.endpoint.currentData()
        spec = next(entry for entry in ENDPOINTS if entry[0] == key)
        values = {name: editor.text().strip() for name, editor in self.inputs.items()}

        if spec[4] and key != "raw":
            if QMessageBox.question(
                self, "This writes to Alocity",
                f"{spec[1]} sends a real change to the live Alocity account, regardless of "
                f"the execution mode.\n\nValues:\n"
                + "\n".join(f"  {name}: {value or '(blank)'}" for name, value in values.items())
                + "\n\nProceed?",
            ) != QMessageBox.Yes:
                return

        if key == "raw" and values.get("method", "GET").upper() not in ("GET", "HEAD"):
            if QMessageBox.question(
                self, "This writes to Alocity",
                f"{values.get('method')} {values.get('path')} may change live data. Proceed?",
            ) != QMessageBox.Yes:
                return

        self.result_label.setText("Sending…")
        Task.submit(lambda: self._call(key, values), self._show_result, self._show_error)

    def _call(self, key: str, values: dict[str, str]) -> tuple[Any, Exchange | None]:
        captured: list[Exchange] = []
        # The shared client, so a token taken here survives to the next call instead of
        # this screen minting one per button press. Raises if the service holds the token.
        client = connectivity.interactive_client(self.context.config, observer=captured.append)

        if key == "auth":
            # The one place a *new* token is the point: this button exists to show the
            # /accesstoken exchange itself. Everything else below reuses what it returns.
            payload: Any = client.authenticate()
        elif key == "users":
            client.ensure_authenticated()
            payload = client.raw_request("GET", "/user/page", params={
                "pageNumber": int(values.get("pageNumber") or 1),
                "pageSize": int(values.get("pageSize") or 50),
            })
        elif key == "all_users":
            client.ensure_authenticated()
            users = client.get_users()
            payload = [
                {"id": user.user_id, "email": user.email, "name": user.display_name}
                for user in users
            ]
        elif key == "groups":
            client.ensure_authenticated()
            payload = client.get_groups()
        elif key == "create":
            client.ensure_authenticated()
            payload = client.create_user({
                "email": values.get("email", ""),
                "firstName": values.get("firstName", ""),
                "lastName": values.get("lastName", ""),
                "phoneNumber": values.get("phoneNumber", ""),
                "localeISO2": str(get_value(self.context.config, "vendor_source.locale_iso2", "en")),
            })
        elif key == "associate":
            client.ensure_authenticated()
            client.associate_users_with_group(values.get("groupId", ""), [values.get("userId", "")])
            payload = {"associated": values.get("userId")}
        elif key == "selfie":
            client.ensure_authenticated()
            payload = client.create_selfie_invitation(
                values.get("userId", ""),
                valid_days=int(values.get("validDays") or 7),
                send_by_email=bool(get_value(self.context.config, "enrollment_timing.send_selfie_by_email", True)),
                send_by_text=bool(get_value(self.context.config, "enrollment_timing.send_selfie_by_text", True)),
            )
        elif key == "credential":
            client.ensure_authenticated()
            payload = client.create_mobile_credential(values.get("userId", ""))
        elif key == "delete":
            client.ensure_authenticated()
            payload = client.delete_user(values.get("userId", ""))
        else:
            client.ensure_authenticated()
            body = json.loads(values["body"]) if values.get("body", "").strip() else None
            payload = client.raw_request(
                values.get("method", "GET").upper(), values.get("path", "/"), json_body=body
            )

        return payload, (captured[-1] if captured else None)

    def _show_result(self, result: tuple[Any, Exchange | None]) -> None:
        payload, exchange = result
        if exchange is not None:
            self._exchanges.append(exchange)
            self.history_list.insertItem(0, QListWidgetItem(
                f"{exchange.at.astimezone():%H:%M:%S}  {exchange.method} "
                f"{exchange.url.rsplit('/', 1)[-1]}  → {exchange.status_code}"
            ))
            self.request_view.setPlainText(exchange.pretty_request())
            self.response_view.setPlainText(exchange.pretty_response())

        palette = colours(self.context.theme)
        summary = json.dumps(payload, indent=2, default=str)
        self.result_label.setText(
            f"OK — payload {len(summary)} characters" if summary else "OK"
        )
        self.result_label.setStyleSheet(f"color: {palette['success']};")

    def _show_error(self, message: str) -> None:
        palette = colours(self.context.theme)
        self.result_label.setText(message)
        self.result_label.setStyleSheet(f"color: {palette['danger']};")
        # Even a failure leaves an exchange worth reading.
        if self._exchanges:
            self.request_view.setPlainText(self._exchanges[-1].pretty_request())
            self.response_view.setPlainText(self._exchanges[-1].pretty_response())

    def _show_history(self, row: int) -> None:
        if row < 0 or row >= len(self._exchanges):
            return
        exchange = list(reversed(self._exchanges))[row]
        self.request_view.setPlainText(exchange.pretty_request())
        self.response_view.setPlainText(exchange.pretty_response())

    def _copy(self) -> None:
        from PySide6.QtWidgets import QApplication

        QApplication.clipboard().setText(
            "REQUEST\n" + self.request_view.toPlainText()
            + "\n\nRESPONSE\n" + self.response_view.toPlainText()
        )
        self.context.toast("Request and response copied — the Authorization header is masked.", "success")


def _placeholder(name: str) -> str:
    return {
        "email": "resident@example.com",
        "firstName": "Jane",
        "lastName": "Doe",
        "phoneNumber": "+19548932884  (E.164 — the dashed form is rejected)",
        "userId": "8f14e45f-ceea-467a-9f1b-2c3d4e5f6a7b",
        "groupId": "765",
        "path": "/user/page",
        "method": "GET",
        "body": '{"key": "value"}  — leave blank for none',
    }.get(name, "")
