"""Threading between the interface and the engine.

Three things live here:

* :class:`Task` — run any callable off the interface thread, so nothing ever blocks the
  window (an Alocity directory read across 23 pages takes real seconds).
* :class:`EngineController` — runs the sync engine *inside* the application, for a machine
  where the service is not installed, or while rehearsing before go-live.
* :class:`StatusMonitor` — the read-only view: polls the heartbeat file and the event
  journal so the dashboard shows live clocks whether the engine is in this process or in a
  Windows Service.
* :class:`ConnectivityMonitor` — the three connection lights, taken from the heartbeat when
  something is running and probed directly when nothing is.
"""

from __future__ import annotations

import threading
from functools import partial
from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, QThread, QThreadPool, QTimer, Signal

from .. import connectivity, runtime
from ..config import is_live
from ..errors import AlocityLinkError
from ..events import Event, EventBus, read_journal
from ..logging_setup import get_logger
from ..scheduler import Engine
from ..schema import get_value

logger = get_logger("gui")


# --------------------------------------------------------------------------------------
# Generic background work
# --------------------------------------------------------------------------------------

class _TaskSignals(QObject):
    finished = Signal(object)
    failed = Signal(str)
    progress = Signal(str)


class Task(QRunnable):
    """Run one callable on the thread pool and report back on the interface thread."""

    def __init__(self, work: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
        super().__init__()
        self.signals = _TaskSignals()
        self._work = work
        self._args = args
        self._kwargs = kwargs

    def run(self) -> None:  # noqa: D102 - QRunnable contract
        try:
            result = self._work(*self._args, **self._kwargs)
        except AlocityLinkError as exc:
            self._emit(self.signals.failed, str(exc))
        except Exception as exc:  # pragma: no cover - surfaced in the interface
            logger.exception("Background task failed")
            self._emit(self.signals.failed, f"{type(exc).__name__}: {exc}")
        else:
            self._emit(self.signals.finished, result)

    @staticmethod
    def _emit(signal: Any, payload: Any) -> None:
        """Deliver the result, unless the page that asked for it has already gone.

        A directory read can outlive the screen that started it — closing the window
        mid-request must not raise out of a worker thread.
        """
        try:
            signal.emit(payload)
        except RuntimeError:
            logger.debug("Dropping a background result: its receiver has been destroyed.")

    @staticmethod
    def submit(
        work: Callable[..., Any],
        on_done: Callable[[Any], None] | None = None,
        on_error: Callable[[str], None] | None = None,
        *args: Any,
        **kwargs: Any,
    ) -> "Task":
        task = Task(work, *args, **kwargs)
        if on_done:
            task.signals.finished.connect(on_done)
        if on_error:
            task.signals.failed.connect(on_error)
        QThreadPool.globalInstance().start(task)
        return task


# --------------------------------------------------------------------------------------
# Running the engine inside the application
# --------------------------------------------------------------------------------------

class _EngineThread(QThread):
    """Owns the engine's lifetime on its own thread."""

    started_ok = Signal()
    stopped = Signal()
    failed = Signal(str)

    def __init__(self, config: dict[str, Any], bus: EventBus, dry_run: bool | None, loop: bool) -> None:
        super().__init__()
        self._config = config
        self._bus = bus
        self._dry_run = dry_run
        self._loop = loop
        self._stop_event = threading.Event()
        self.engine: Engine | None = None

    def request_stop(self) -> None:
        self._stop_event.set()
        if self.engine is not None:
            self.engine.stop()

    def run(self) -> None:  # noqa: D102 - QThread contract
        engine = Engine(self._config, dry_run=self._dry_run, runner="desktop", bus=self._bus)
        self.engine = engine
        try:
            engine.start()
        except Exception as exc:
            self.failed.emit(str(exc))
            self.engine = None
            return

        self.started_ok.emit()
        try:
            if self._loop:
                engine.run_forever(self._stop_event)
            else:
                engine.run_cycle(trigger="manual")
        except Exception as exc:  # pragma: no cover - surfaced in the interface
            logger.exception("The engine thread failed")
            self.failed.emit(str(exc))
        finally:
            try:
                engine.close()
            finally:
                self.engine = None
                self.stopped.emit()


class EngineController(QObject):
    """Start, stop and observe an engine running inside this application."""

    event = Signal(object)
    started = Signal()
    stopped = Signal()
    failed = Signal(str)

    def __init__(self, config: dict[str, Any], parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.config = config
        self.bus = EventBus()
        self.bus.subscribe(self._on_event)
        self._thread: _EngineThread | None = None

    def set_config(self, config: dict[str, Any]) -> None:
        self.config = config

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.isRunning()

    @property
    def engine(self) -> Engine | None:
        return self._thread.engine if self._thread else None

    def start(self, *, dry_run: bool | None = None, loop: bool = True) -> None:
        if self.running:
            return
        # The engine is about to take its own token, which invalidates whatever this
        # window was holding. Drop it now, so nothing tries to reuse a token that Alocity
        # has already retired — and so the engine's is the only one in play.
        from ..alocity_client import reset_shared_client
        reset_shared_client()
        thread = _EngineThread(self.config, self.bus, dry_run, loop)
        thread.started_ok.connect(self.started.emit)
        thread.failed.connect(self.failed.emit)
        thread.stopped.connect(self._on_stopped)
        self._thread = thread
        thread.start()

    def stop(self, *, wait_ms: int = 15000) -> None:
        if self._thread is None:
            return
        self._thread.request_stop()
        self._thread.wait(wait_ms)

    def _on_stopped(self) -> None:
        self._thread = None
        self.stopped.emit()

    def _on_event(self, event: Event) -> None:
        self.event.emit(event)

    @property
    def mode_is_live(self) -> bool:
        return is_live(self.config)


# --------------------------------------------------------------------------------------
# Watching whatever is running
# --------------------------------------------------------------------------------------

class StatusMonitor(QObject):
    """Polls the heartbeat file and the event journal.

    Works identically whether the engine runs in this process, in a console window, or in
    the Windows Service — which is exactly the point.
    """

    status = Signal(dict)
    events = Signal(list)
    tick = Signal()

    def __init__(self, interval_ms: int = 1000, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._timer = QTimer(self)
        self._timer.setInterval(max(250, interval_ms))
        self._timer.timeout.connect(self._poll)
        self._last_event_key: tuple[str, str] | None = None
        self._slow_counter = 0
        self.last_status: dict[str, Any] = {}

    def start(self) -> None:
        self._poll()
        self._timer.start()

    def stop(self) -> None:
        self._timer.stop()

    def set_interval(self, interval_ms: int) -> None:
        self._timer.setInterval(max(250, interval_ms))

    def _poll(self) -> None:
        self.tick.emit()

        status = runtime.read_status()
        if status != self.last_status:
            self.last_status = status
            self.status.emit(status)

        # The journal is only re-read a few times a minute; the clocks tick every second.
        self._slow_counter += 1
        if self._slow_counter % 3 != 0:
            return

        journal = read_journal(limit=250)
        if not journal:
            return
        key = (journal[-1].at.isoformat(), journal[-1].message)
        if key != self._last_event_key:
            self._last_event_key = key
            self.events.emit(journal)


# --------------------------------------------------------------------------------------
# Connection lights
# --------------------------------------------------------------------------------------

class ConnectivityMonitor(QObject):
    """Keeps the three connection lights current.

    Two of the three answers are free. A running engine already publishes whether it is
    authenticated and when it last read an export, so while the heartbeat is fresh this
    reads it rather than testing anything — which is both cheaper and better evidence.

    The probes only run when there is no heartbeat to read, and the Alocity probe carries a
    hard rule: it must never acquire a token while another engine holds one, because
    Alocity invalidates the previous token whenever a new one is issued. A status light
    that broke a running backfill would be worse than no status light.
    """

    probed = Signal(object)          # connectivity.Probe

    def __init__(
        self,
        config: dict[str, Any],
        interval_seconds: int = 300,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.config = config
        self._status: dict[str, Any] = {}
        self._in_flight: set[str] = set()
        self._tasks: dict[str, Task] = {}
        self._interval = max(0, int(interval_seconds or 0))

        # The service is asked about often — it is a local query, and "did the service
        # stop?" is the question this whole panel exists to answer quickly.
        self._service_timer = QTimer(self)
        self._service_timer.setInterval(5000)
        self._service_timer.timeout.connect(lambda: self._run(connectivity.SERVICE))

        self._remote_timer = QTimer(self)
        self._remote_timer.setInterval(max(15, self._interval or 300) * 1000)
        self._remote_timer.timeout.connect(self._poll_remote)

    # ------------------------------------------------------------------ control
    def start(self) -> None:
        self._run(connectivity.SERVICE)
        self._service_timer.start()
        if self._interval:
            self._poll_remote()
            self._remote_timer.start()
        else:
            for name in (connectivity.VENDOR, connectivity.ALOCITY):
                self.probed.emit(connectivity.unknown(
                    name, "Automatic checking is off — set it in Settings, or press Check now."
                ))

    def stop(self) -> None:
        self._service_timer.stop()
        self._remote_timer.stop()

    def set_config(self, config: dict[str, Any]) -> None:
        self.config = config
        interval = int(get_value(config, "ui.connection_check_seconds", 300) or 0)
        if interval != self._interval:
            self._interval = max(0, interval)
            self._remote_timer.stop()
            if self._interval:
                self._remote_timer.setInterval(max(15, self._interval) * 1000)
                self._remote_timer.start()

    def on_status(self, status: dict[str, Any]) -> None:
        """Take the free answers from the heartbeat as it arrives."""
        self._status = status
        for derive in (connectivity.alocity_from_status, connectivity.vendor_from_status):
            probe = derive(status)
            if probe is not None:
                self.probed.emit(probe)

    def check_now(self, name: str | None = None) -> None:
        """Run a probe on demand — what the Check now button does."""
        for target in ([name] if name else
                       (connectivity.SERVICE, connectivity.VENDOR, connectivity.ALOCITY)):
            self._run(target, force=True)

    # ------------------------------------------------------------------ probing
    def _poll_remote(self) -> None:
        self._run(connectivity.VENDOR)
        self._run(connectivity.ALOCITY)

    def _run(self, name: str, *, force: bool = False) -> None:
        if name in self._in_flight:
            return

        if name == connectivity.ALOCITY and not connectivity.may_authenticate(self._status):
            # Something is running and holds the account's only valid token. Its own
            # heartbeat already answers this light, so there is nothing to do and a very
            # good reason not to do it.
            if force:
                self.probed.emit(connectivity.alocity_from_status(self._status)
                                 or connectivity.alocity_idle_placeholder())
            return

        if name == connectivity.VENDOR and not force:
            derived = connectivity.vendor_from_status(self._status)
            if derived is not None:
                self.probed.emit(derived)
                return

        config = self.config
        work = {
            connectivity.SERVICE: connectivity.probe_service,
            connectivity.VENDOR: lambda: connectivity.probe_vendor(config),
            connectivity.ALOCITY: lambda: connectivity.probe_alocity(config),
        }[name]

        self._in_flight.add(name)
        # The result goes to a bound method rather than a local closure: Qt does not keep
        # a strong reference to a plain Python callable, so a closure connected here is
        # collected the moment this method returns and the result is silently dropped.
        self._tasks[name] = Task.submit(partial(self._probe, name, work), self._probed)

    @staticmethod
    def _probe(name: str, work: Callable[[], Any]) -> "connectivity.Probe":
        """Run one probe on the worker thread, turning any failure into a red light."""
        try:
            return work()
        except Exception as exc:  # pragma: no cover - transport-specific failures
            logger.debug("Probe %s failed: %s", name, exc)
            return connectivity.Probe(name, connectivity.DOWN, "Failed",
                                      f"{type(exc).__name__}: {exc}")

    def _probed(self, probe: Any) -> None:
        self._in_flight.discard(probe.name)
        self._tasks.pop(probe.name, None)
        self.probed.emit(probe)
