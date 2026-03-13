from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import webbrowser
from pathlib import Path

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QLabel,
    QPushButton,
    QHBoxLayout,
    QMessageBox,
)


class SettingsPage(QWidget):
    def __init__(self, container: dict) -> None:
        super().__init__()
        self.container = container
        self.project_root = self._resolve_project_root()
        self.logs_dir = self.project_root / "logs"
        self.logs_dir.mkdir(parents=True, exist_ok=True)

        self.pid_file = self.logs_dir / "web_portal.pid"
        self.log_file = self.logs_dir / "web_portal.log"
        self.web_app_path = self.project_root / "app" / "ui" / "web" / "web_portal.py"

        layout = QVBoxLayout(self)

        title = QLabel("Settings")
        title.setObjectName("titleLabel")
        layout.addWidget(title)

        text = QLabel("Operational settings, feature toggles, and web portal controls.")
        text.setObjectName("mutedLabel")
        layout.addWidget(text)

        self.web_status_label = QLabel("Status: Unknown")
        layout.addWidget(self.web_status_label)

        self.web_info_label = QLabel("")
        self.web_info_label.setWordWrap(True)
        self.web_info_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.web_info_label)

        row = QHBoxLayout()

        self.start_button = QPushButton("Start Web Portal")
        self.start_button.clicked.connect(self.start_web_portal)
        row.addWidget(self.start_button)

        self.stop_button = QPushButton("Stop Web Portal")
        self.stop_button.clicked.connect(self.stop_web_portal)
        row.addWidget(self.stop_button)

        self.restart_button = QPushButton("Restart Web Portal")
        self.restart_button.clicked.connect(self.restart_web_portal)
        row.addWidget(self.restart_button)

        self.open_button = QPushButton("Open Web Portal")
        self.open_button.clicked.connect(self.open_web_portal)
        row.addWidget(self.open_button)

        layout.addLayout(row)
        layout.addStretch()

        self.status_timer = QTimer(self)
        self.status_timer.timeout.connect(self.refresh_web_status)
        self.status_timer.start(2000)

        self.refresh_web_status()

    def _resolve_project_root(self) -> Path:
        here = Path(__file__).resolve()
        for candidate in [Path.cwd(), *here.parents]:
            if (candidate / "app" / "ui" / "web" / "web_portal.py").exists():
                return candidate
        return Path.cwd()

    def _get_config(self) -> dict:
        settings_service = self.container.get("settings_service") if isinstance(self.container, dict) else None
        if settings_service is not None:
            try:
                return settings_service.reload()
            except Exception:
                pass
        return {}

    def _get_web_config(self) -> dict:
        config = self._get_config()
        web_cfg = config.get("web", {}) if isinstance(config, dict) else {}
        return web_cfg if isinstance(web_cfg, dict) else {}

    def _get_web_host(self) -> str:
        return str(self._get_web_config().get("host", "0.0.0.0")).strip() or "0.0.0.0"

    def _get_web_port(self) -> int:
        try:
            return int(self._get_web_config().get("port", 8081))
        except Exception:
            return 8081

    def _get_local_ip(self) -> str:
        """
        Best-effort LAN IP detection for showing a usable network URL to phones/tablets.
        """
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                sock.connect(("8.8.8.8", 80))
                ip = sock.getsockname()[0]
            finally:
                sock.close()

            if ip and not ip.startswith("127."):
                return ip
        except Exception:
            pass

        try:
            hostname_ip = socket.gethostbyname(socket.gethostname())
            if hostname_ip and not hostname_ip.startswith("127."):
                return hostname_ip
        except Exception:
            pass

        return "127.0.0.1"

    def _get_external_url(self) -> str:
        """
        URL used for opening the site in a browser.
        Supports:
        - explicit URL in YAML
        - external_url: "auto" for LAN IP auto-detection
        - fallback to host/port
        """
        web_cfg = self._get_web_config()
        external_url = str(web_cfg.get("external_url", "") or "").strip()

        if external_url and external_url.lower() != "auto":
            return external_url

        port = self._get_web_port()

        if external_url.lower() == "auto":
            return f"http://{self._get_local_ip()}:{port}"

        host = self._get_web_host()
        browser_host = "127.0.0.1" if host in ("0.0.0.0", "::") else host
        return f"http://{browser_host}:{port}"

    def _get_access_url(self) -> str:
        """
        Human-friendly URL shown in the GUI for other devices on the network.
        If host is 0.0.0.0 and no explicit external_url is set, show LAN IP.
        """
        web_cfg = self._get_web_config()
        external_url = str(web_cfg.get("external_url", "") or "").strip()

        if external_url:
            if external_url.lower() == "auto":
                return f"http://{self._get_local_ip()}:{self._get_web_port()}"
            return external_url

        host = self._get_web_host()
        if host in ("127.0.0.1", "::"):
            return f"http://{self._get_local_ip()}:{self._get_web_port()}"

        return f"http://{host}:{self._get_web_port()}"

    def _streamlit_command(self) -> list[str]:
        return [
            sys.executable,
            "-m",
            "streamlit",
            "run",
            str(self.web_app_path),
            "--server.port",
            str(self._get_web_port()),
            "--server.address",
            str(self._get_web_host()),
        ]

    def _is_port_open(self) -> bool:
        host = self._get_web_host()
        port = self._get_web_port()
        hosts = ["127.0.0.1", "localhost"] if host in ("0.0.0.0", "::") else [host]

        for candidate in hosts:
            try:
                with socket.create_connection((candidate, port), timeout=0.5):
                    return True
            except Exception:
                pass
        return False

    def _read_pid(self) -> int | None:
        try:
            return int(self.pid_file.read_text(encoding="utf-8").strip()) if self.pid_file.exists() else None
        except Exception:
            return None

    def _write_pid(self, pid: int) -> None:
        self.pid_file.write_text(str(pid), encoding="utf-8")

    def _remove_pid(self) -> None:
        try:
            if self.pid_file.exists():
                self.pid_file.unlink(missing_ok=True)
        except Exception:
            pass

    def _pid_is_running(self, pid: int | None) -> bool:
        if not pid:
            return False

        try:
            if os.name == "nt":
                result = subprocess.run(
                    ["tasklist", "/FI", f"PID eq {pid}"],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                return str(pid) in result.stdout
            os.kill(pid, 0)
            return True
        except Exception:
            return False

    def _cleanup_stale_pid(self) -> None:
        pid = self._read_pid()
        if pid and not self._pid_is_running(pid):
            self._remove_pid()

    def refresh_web_status(self) -> None:
        self._cleanup_stale_pid()

        bind_host = self._get_web_host()
        port = self._get_web_port()
        open_url = self._get_external_url()
        access_url = self._get_access_url()
        pid = self._read_pid()

        port_open = self._is_port_open()
        pid_running = self._pid_is_running(pid)

        if port_open:
            self.web_status_label.setText(f"Status: RUNNING • {access_url}")
            self.web_status_label.setStyleSheet("color: #0f9d58; font-weight: 600;")
            self.open_button.setEnabled(True)
            self.start_button.setEnabled(False)
            self.stop_button.setEnabled(True)
            self.restart_button.setEnabled(True)
        elif pid_running:
            self.web_status_label.setText(f"Status: STARTING... • PID {pid}")
            self.web_status_label.setStyleSheet("color: #f4b400; font-weight: 600;")
            self.open_button.setEnabled(False)
            self.start_button.setEnabled(False)
            self.stop_button.setEnabled(True)
            self.restart_button.setEnabled(True)
        else:
            self.web_status_label.setText("Status: STOPPED")
            self.web_status_label.setStyleSheet("color: #d93025; font-weight: 600;")
            self.open_button.setEnabled(False)
            self.start_button.setEnabled(True)
            self.stop_button.setEnabled(False)
            self.restart_button.setEnabled(True)

        self.web_info_label.setText(
            f"Bind Host: {bind_host}\n"
            f"Port: {port}\n"
            f"Open URL: {open_url}\n"
            f"Access URL: {access_url}\n"
            f"PID File: {self.pid_file}\n"
            f"Log File: {self.log_file}\n"
            f"App Path: {self.web_app_path}"
        )

    def start_web_portal(self) -> None:
        self._cleanup_stale_pid()

        if not self.web_app_path.exists():
            QMessageBox.critical(self, "Missing App", f"Could not find web app:\n{self.web_app_path}")
            return

        if self._is_port_open():
            self.refresh_web_status()
            QMessageBox.information(
                self,
                "Already Running",
                f"Web portal is already running.\n\nAccess URL:\n{self._get_access_url()}",
            )
            return

        try:
            creationflags = 0
            if os.name == "nt":
                creationflags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW

            with open(self.log_file, "a", encoding="utf-8") as log_handle:
                proc = subprocess.Popen(
                    self._streamlit_command(),
                    cwd=str(self.project_root),
                    stdout=log_handle,
                    stderr=log_handle,
                    stdin=subprocess.DEVNULL,
                    creationflags=creationflags,
                    start_new_session=(os.name != "nt"),
                )

            self._write_pid(proc.pid)
            self.refresh_web_status()
        except Exception as exc:
            QMessageBox.critical(self, "Start Failed", str(exc))

    def stop_web_portal(self) -> None:
        self._cleanup_stale_pid()
        pid = self._read_pid()

        if not pid:
            self.refresh_web_status()
            return

        try:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/PID", str(pid), "/T", "/F"],
                    capture_output=True,
                    text=True,
                    check=False,
                )
            else:
                os.killpg(os.getpgid(pid), signal.SIGTERM)
        finally:
            self._remove_pid()
            self.refresh_web_status()

    def restart_web_portal(self) -> None:
        self.stop_web_portal()
        self.start_web_portal()

    def open_web_portal(self) -> None:
        webbrowser.open(self._get_external_url())