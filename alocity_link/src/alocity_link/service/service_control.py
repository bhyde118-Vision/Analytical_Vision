"""Querying and controlling the Windows Service.

Everything the Service tab does goes through here: is it installed, is it running, how is
it configured to behave after a crash, and the install / uninstall / start / stop /
restart actions themselves.

Written so it is safe to import and call on any platform. On anything but Windows every
action returns a clear "not supported here" rather than raising, which is what lets the
desktop application be developed and tested on another operating system.
"""

from __future__ import annotations

import ctypes
import os
import platform
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .. import SERVICE_DESCRIPTION, SERVICE_DISPLAY_NAME, SERVICE_NAME, paths
from ..logging_setup import get_logger

logger = get_logger("service_control")

IS_WINDOWS = platform.system() == "Windows"

#: Restart three times, sixty seconds apart, before Windows gives up for the day.
FAILURE_ACTIONS = "restart/60000/restart/60000/restart/60000"
FAILURE_RESET_SECONDS = 86400

STATE_RUNNING = "RUNNING"
STATE_STOPPED = "STOPPED"
STATE_START_PENDING = "START_PENDING"
STATE_STOP_PENDING = "STOP_PENDING"
STATE_NOT_INSTALLED = "NOT INSTALLED"
STATE_UNKNOWN = "UNKNOWN"


@dataclass
class ServiceResult:
    ok: bool
    message: str
    detail: str = ""

    def __bool__(self) -> bool:  # pragma: no cover - convenience
        return self.ok


@dataclass
class ServiceStatus:
    installed: bool = False
    state: str = STATE_NOT_INSTALLED
    display_name: str = SERVICE_DISPLAY_NAME
    start_type: str = ""
    pid: int | None = None
    binary_path: str = ""
    failure_actions: str = ""
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def running(self) -> bool:
        return self.state == STATE_RUNNING

    @property
    def auto_start(self) -> bool:
        return "AUTO" in (self.start_type or "").upper()

    @property
    def summary(self) -> str:
        if not self.installed:
            return "Not installed"
        if self.running:
            return f"Running (pid {self.pid})" if self.pid else "Running"
        return self.state.replace("_", " ").title()


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------

def is_admin() -> bool:
    """True when this process can install or control a service."""
    if not IS_WINDOWS:
        return os.geteuid() == 0 if hasattr(os, "geteuid") else False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())  # type: ignore[attr-defined]
    except Exception:  # pragma: no cover - defensive
        return False


def service_executable() -> tuple[str, list[str]]:
    """The command that runs the service body: ``(executable, leading arguments)``.

    A packaged build is a single ``AlocityLink.exe`` that runs the service when given
    ``--service``; from source it is the current interpreter running the service module.

    The older builds shipped a separate ``AlocityLinkService.exe``, and an installation
    upgraded in place may still have one registered. It is still honoured when present so
    that an existing service keeps starting, but a fresh install never creates one.
    """
    if paths.is_frozen():
        legacy = Path(sys.executable).parent / "AlocityLinkService.exe"
        if legacy.exists():
            return str(legacy), []
        return str(Path(sys.executable)), ["--service"]
    return sys.executable, ["-m", "alocity_link.service.windows_service"]


def _run(command: list[str], *, timeout: int = 60) -> subprocess.CompletedProcess:
    logger.debug("Running: %s", " ".join(command))
    return subprocess.run(
        command,
        capture_output=True,
        text=True,
        timeout=timeout,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if IS_WINDOWS else 0,
    )


def _unsupported(action: str) -> ServiceResult:
    return ServiceResult(
        False,
        f"Cannot {action}: Windows Services are only available on Windows. "
        f"This machine is running {platform.system()}.",
    )


def _needs_admin(action: str) -> ServiceResult:
    return ServiceResult(
        False,
        f"Administrator rights are required to {action} the service. Close the application "
        f"and reopen it with 'Run as administrator', or use the button on the Service tab.",
    )


# --------------------------------------------------------------------------------------
# Query
# --------------------------------------------------------------------------------------

def query() -> ServiceStatus:
    """Everything ``sc.exe`` knows about the service."""
    if not IS_WINDOWS:
        return ServiceStatus(installed=False, state=STATE_NOT_INSTALLED)

    try:
        result = _run(["sc.exe", "queryex", SERVICE_NAME], timeout=20)
    except Exception as exc:  # pragma: no cover - environment dependent
        logger.debug("sc queryex failed: %s", exc)
        return ServiceStatus(installed=False, state=STATE_UNKNOWN)

    output = f"{result.stdout}\n{result.stderr}"
    if result.returncode != 0 or "does not exist" in output.lower():
        return ServiceStatus(installed=False, state=STATE_NOT_INSTALLED)

    status = ServiceStatus(installed=True, state=_parse_state(output), raw={"queryex": output})
    pid = _search(r"PID\s*:\s*(\d+)", output)
    status.pid = int(pid) if pid and pid != "0" else None

    config = _run(["sc.exe", "qc", SERVICE_NAME], timeout=20)
    if config.returncode == 0:
        status.start_type = _search(r"START_TYPE\s*:\s*\d+\s+(\S+)", config.stdout) or ""
        status.binary_path = _search(r"BINARY_PATH_NAME\s*:\s*(.+)", config.stdout) or ""
        status.display_name = (
            _search(r"DISPLAY_NAME\s*:\s*(.+)", config.stdout) or SERVICE_DISPLAY_NAME
        ).strip()
        status.raw["qc"] = config.stdout

    failure = _run(["sc.exe", "qfailure", SERVICE_NAME], timeout=20)
    if failure.returncode == 0:
        restarts = len(re.findall(r"RESTART\s*--", failure.stdout, flags=re.IGNORECASE))
        status.failure_actions = (
            f"{restarts} automatic restart(s) configured" if restarts else "No restart policy set"
        )
        status.raw["qfailure"] = failure.stdout

    return status


def _parse_state(output: str) -> str:
    match = re.search(r"STATE\s*:\s*\d+\s+(\S+)", output)
    return match.group(1).upper() if match else STATE_UNKNOWN


def _search(pattern: str, text: str) -> str:
    match = re.search(pattern, text)
    return match.group(1).strip() if match else ""


def status() -> ServiceResult:
    current = query()
    return ServiceResult(current.installed, f"{SERVICE_NAME}: {current.summary}", str(current.raw.get("queryex", "")))


# --------------------------------------------------------------------------------------
# Actions
# --------------------------------------------------------------------------------------

def install() -> ServiceResult:
    """Register the service, set it to start at boot, and give it a restart policy."""
    if not IS_WINDOWS:
        return _unsupported("install the service")
    if not is_admin():
        return _needs_admin("install")

    if query().installed:
        return ServiceResult(True, f"{SERVICE_NAME} is already installed.")

    executable, leading = service_executable()
    bin_path = " ".join([f'"{executable}"', *leading]).strip()

    create = _run([
        "sc.exe", "create", SERVICE_NAME,
        "binPath=", bin_path,
        "DisplayName=", SERVICE_DISPLAY_NAME,
        "start=", "auto",
    ])
    if create.returncode != 0:
        return ServiceResult(False, f"Could not create the service: {create.stdout} {create.stderr}".strip())

    _run(["sc.exe", "description", SERVICE_NAME, SERVICE_DESCRIPTION])
    _run(["sc.exe", "failure", SERVICE_NAME,
          "reset=", str(FAILURE_RESET_SECONDS), "actions=", FAILURE_ACTIONS])
    # The service must find its own installation folder even when started by the SCM.
    _set_service_environment()

    started = start()
    message = (
        f"{SERVICE_NAME} installed, set to start automatically at boot, and configured to "
        f"restart itself up to three times, sixty seconds apart, after a failure."
    )
    return ServiceResult(True, message + (" It is now running." if started.ok else
                                          f" It is installed but did not start: {started.message}"))


def _set_service_environment() -> None:
    """Pin the installation root into the service's registry entry.

    The Service Control Manager starts the process in ``C:\\Windows\\System32``, so without
    this a relative path in config.json would resolve somewhere unhelpful.
    """
    try:
        import winreg  # type: ignore[import-not-found]

        key_path = rf"SYSTEM\CurrentControlSet\Services\{SERVICE_NAME}"
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key_path, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(
                key, "Environment", 0, winreg.REG_MULTI_SZ,
                [f"{paths.ROOT_ENV_VAR}={paths.app_root()}"],
            )
    except Exception as exc:  # pragma: no cover - Windows only
        logger.warning("Could not pin the installation root into the service entry: %s", exc)


def uninstall() -> ServiceResult:
    if not IS_WINDOWS:
        return _unsupported("uninstall the service")
    if not is_admin():
        return _needs_admin("uninstall")

    current = query()
    if not current.installed:
        return ServiceResult(True, f"{SERVICE_NAME} is not installed.")

    if current.running:
        stop()

    result = _run(["sc.exe", "delete", SERVICE_NAME])
    if result.returncode != 0:
        return ServiceResult(False, f"Could not remove the service: {result.stdout} {result.stderr}".strip())
    return ServiceResult(True, f"{SERVICE_NAME} has been removed. Configuration, state and logs were left in place.")


def start() -> ServiceResult:
    if not IS_WINDOWS:
        return _unsupported("start the service")
    if not query().installed:
        return ServiceResult(False, f"{SERVICE_NAME} is not installed yet.")
    if not is_admin():
        return _needs_admin("start")

    result = _run(["sc.exe", "start", SERVICE_NAME])
    if result.returncode != 0 and "already been started" not in result.stdout.lower():
        return ServiceResult(False, f"Could not start the service: {result.stdout} {result.stderr}".strip())
    return ServiceResult(True, f"{SERVICE_NAME} start requested.")


def stop() -> ServiceResult:
    if not IS_WINDOWS:
        return _unsupported("stop the service")
    if not query().installed:
        return ServiceResult(False, f"{SERVICE_NAME} is not installed.")
    if not is_admin():
        return _needs_admin("stop")

    result = _run(["sc.exe", "stop", SERVICE_NAME])
    if result.returncode != 0 and "not been started" not in result.stdout.lower():
        return ServiceResult(False, f"Could not stop the service: {result.stdout} {result.stderr}".strip())
    return ServiceResult(True, f"{SERVICE_NAME} stop requested.")


def restart() -> ServiceResult:
    stopped = stop()
    if not stopped.ok and "not been started" not in stopped.message.lower():
        return stopped
    started = start()
    if not started.ok:
        return started
    return ServiceResult(True, f"{SERVICE_NAME} restarted — the new configuration is now in effect.")


def relaunch_as_admin(arguments: str = "") -> bool:
    """Ask Windows to restart this application elevated. Returns True if the prompt appeared."""
    if not IS_WINDOWS:
        return False
    try:
        result = ctypes.windll.shell32.ShellExecuteW(  # type: ignore[attr-defined]
            None, "runas", sys.executable, arguments or " ".join(sys.argv[1:]), str(paths.app_root()), 1
        )
        return int(result) > 32
    except Exception as exc:  # pragma: no cover - Windows only
        logger.warning("Could not relaunch elevated: %s", exc)
        return False


def event_log_tail(count: int = 20) -> str:
    """Recent Windows event-log entries for the service, for the troubleshooting panel."""
    if not IS_WINDOWS:
        return "Windows event log is only available on Windows."
    try:
        result = _run([
            "powershell.exe", "-NoProfile", "-Command",
            f"Get-EventLog -LogName Application -Source '{SERVICE_NAME}' -Newest {count} | "
            f"Format-Table TimeGenerated, EntryType, Message -AutoSize | Out-String -Width 200",
        ], timeout=30)
        return (result.stdout or result.stderr or "").strip() or "No event-log entries found."
    except Exception as exc:  # pragma: no cover - Windows only
        return f"Could not read the event log: {exc}"
