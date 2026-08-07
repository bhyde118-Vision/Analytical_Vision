"""The Windows Service wrapper.

Exactly the same code path as the console runner, driven by the Service Control Manager
rather than a terminal. It always loops — ``execution_mode.run_once`` is ignored here —
and it reads the dry-run/live setting from configuration on every start, so going live is
a configuration change plus a service restart, never a redeployment.

The service is also the thing that must survive a power cut: Windows starts it at boot
with nobody logged in, and restarts it automatically after a crash.
"""

from __future__ import annotations

import sys
import threading
from typing import Any

from .. import APP_NAME, SERVICE_DESCRIPTION, SERVICE_DISPLAY_NAME, SERVICE_NAME, __version__, paths
from ..config import load_config
from ..logging_setup import get_logger, setup_logging

logger = get_logger("windows_service")

try:  # pragma: no cover - Windows only
    import servicemanager
    import win32event
    import win32service
    import win32serviceutil

    PYWIN32_AVAILABLE = True
except ImportError:  # pragma: no cover - every other platform
    PYWIN32_AVAILABLE = False
    win32serviceutil = None  # type: ignore[assignment]


def _run_engine(stop_event: threading.Event) -> None:
    """The service body — identical to what the console runner does."""
    paths.ensure_runtime_dirs()
    config = load_config()
    setup_logging(config, console=False, force=True)

    logger.info("%s %s starting as a Windows Service.", APP_NAME, __version__)

    from ..scheduler import Engine
    from ..status_server import start_if_enabled

    status_server = start_if_enabled(config)
    engine = Engine(config, runner="service")
    try:
        with engine:
            engine.run_forever(stop_event)
    finally:
        if status_server:
            status_server.stop()
        logger.info("%s service body has exited.", APP_NAME)


if PYWIN32_AVAILABLE:  # pragma: no cover - Windows only

    class AlocityLinkService(win32serviceutil.ServiceFramework):
        _svc_name_ = SERVICE_NAME
        _svc_display_name_ = SERVICE_DISPLAY_NAME
        _svc_description_ = SERVICE_DESCRIPTION

        def __init__(self, args: Any) -> None:
            super().__init__(args)
            self._wait_handle = win32event.CreateEvent(None, 0, 0, None)
            self._stop_event = threading.Event()

        def SvcStop(self) -> None:  # noqa: N802 - pywin32 contract
            self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
            logger.info("Stop requested by the Service Control Manager.")
            self._stop_event.set()
            win32event.SetEvent(self._wait_handle)

        def SvcDoRun(self) -> None:  # noqa: N802 - pywin32 contract
            servicemanager.LogMsg(
                servicemanager.EVENTLOG_INFORMATION_TYPE,
                servicemanager.PYS_SERVICE_STARTED,
                (self._svc_name_, ""),
            )
            try:
                _run_engine(self._stop_event)
            except Exception:
                logger.exception("The service body failed.")
                servicemanager.LogErrorMsg(
                    f"{SERVICE_NAME} failed to run. See the application log in "
                    f"{paths.default_log_dir()} for the full stack trace."
                )
                raise

else:

    class AlocityLinkService:  # type: ignore[no-redef]
        """Placeholder so the module imports cleanly where pywin32 is unavailable."""

        _svc_name_ = SERVICE_NAME
        _svc_display_name_ = SERVICE_DISPLAY_NAME


def main(argv: list[str] | None = None) -> int:
    """Entry point for both the SCM and ``python -m``."""
    argv = list(argv if argv is not None else sys.argv)

    if not PYWIN32_AVAILABLE:
        print(
            "The Windows Service wrapper needs pywin32, which is only available on Windows.\n"
            "On this platform, run the engine directly:  alocity-link run",
            file=sys.stderr,
        )
        return 1

    # No arguments means the Service Control Manager started us.
    if len(argv) == 1:
        servicemanager.Initialize()
        servicemanager.PrepareToHostSingle(AlocityLinkService)
        servicemanager.StartServiceCtrlDispatcher()
        return 0

    win32serviceutil.HandleCommandLine(AlocityLinkService, argv=argv)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
