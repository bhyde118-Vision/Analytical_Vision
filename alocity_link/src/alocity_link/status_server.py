"""An optional read-only status endpoint, for whatever already monitors the site.

Binds to localhost by default and exposes no resident data — only counts, timings and
health. Three routes:

* ``/health``  — 200 while the engine is alive and its last cycle succeeded, 503 otherwise
* ``/status``  — the full runtime status document as JSON
* ``/metrics`` — the same numbers in Prometheus text format
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from . import __version__, runtime
from .logging_setup import get_logger
from .schema import get_value

logger = get_logger("status_server")


class _Handler(BaseHTTPRequestHandler):
    server_version = f"AlocityLink/{__version__}"
    token: str = ""

    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: D102 - quieten stderr
        logger.debug("status endpoint: " + fmt, *args)

    def _authorised(self, query: dict[str, list[str]]) -> bool:
        if not self.token:
            return True
        header = self.headers.get("Authorization", "")
        if header.startswith("Bearer ") and header[7:].strip() == self.token:
            return True
        return query.get("token", [""])[0] == self.token

    def do_GET(self) -> None:  # noqa: N802 - required by BaseHTTPRequestHandler
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)

        if not self._authorised(query):
            self._respond(401, "text/plain", "Unauthorised\n")
            return

        status = runtime.read_status()

        if parsed.path in ("/health", "/healthz", "/"):
            healthy = runtime.is_running(status) and not status.get("last_error")
            body = {
                "status": "ok" if healthy else "degraded",
                "state": status.get("state"),
                "mode": status.get("mode"),
                "last_error": status.get("last_error"),
                "version": __version__,
            }
            self._respond(200 if healthy else 503, "application/json", json.dumps(body, indent=2))
            return

        if parsed.path == "/status":
            self._respond(200, "application/json", json.dumps(status, indent=2, default=str))
            return

        if parsed.path == "/metrics":
            self._respond(200, "text/plain; version=0.0.4", _prometheus(status))
            return

        self._respond(404, "text/plain", "Not found\n")

    def _respond(self, code: int, content_type: str, body: str) -> None:
        payload = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)


def _prometheus(status: dict[str, Any]) -> str:
    counters = status.get("counters") or {}
    last_cycle = status.get("last_cycle") or {}
    api = status.get("api") or {}

    def metric(name: str, value: Any, help_text: str, kind: str = "gauge") -> str:
        try:
            number = float(value or 0)
        except (TypeError, ValueError):
            number = 0.0
        return f"# HELP {name} {help_text}\n# TYPE {name} {kind}\n{name} {number}\n"

    running = 1 if runtime.is_running(status) else 0
    lines = [
        metric("alocity_link_up", running, "1 when the sync engine is alive."),
        metric("alocity_link_live_mode", 1 if status.get("mode") == "live" else 0,
               "1 in live mode, 0 in dry-run."),
        metric("alocity_link_managed_residents", counters.get("managed_total"),
               "Residents this integration created and still tracks."),
        metric("alocity_link_selfie_pending", counters.get("selfie_pending"),
               "Residents awaiting a selfie invitation."),
        metric("alocity_link_credential_pending", counters.get("credential_pending"),
               "Residents awaiting a mobile credential."),
        metric("alocity_link_cycles_total", counters.get("cycles_total"),
               "Cycles completed since installation.", "counter"),
        metric("alocity_link_users_created_total", counters.get("users_created_total"),
               "Residents created since installation.", "counter"),
        metric("alocity_link_invitations_sent_total", counters.get("invitations_sent_total"),
               "Selfie invitations sent since installation.", "counter"),
        metric("alocity_link_credentials_issued_total", counters.get("credentials_issued_total"),
               "Mobile credentials issued since installation.", "counter"),
        metric("alocity_link_last_cycle_errors", len(last_cycle.get("errors") or []),
               "Errors in the most recent cycle."),
        metric("alocity_link_last_cycle_duration_seconds", last_cycle.get("duration_seconds"),
               "Duration of the most recent cycle."),
        metric("alocity_link_api_requests", api.get("requests_this_run"),
               "Alocity API requests made in the current run.", "counter"),
        metric("alocity_link_status_age_seconds", status.get("age_seconds"),
               "Seconds since the engine last published its status."),
    ]
    return "".join(lines)


class StatusServer:
    """Runs the endpoint on a background thread. Stopping it is always safe."""

    def __init__(self, host: str = "127.0.0.1", port: int = 8787, token: str = "") -> None:
        self.host = host
        self.port = port
        self.token = token
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> bool:
        if self._server is not None:
            return True
        handler = type("_BoundHandler", (_Handler,), {"token": self.token})
        try:
            self._server = ThreadingHTTPServer((self.host, self.port), handler)
        except OSError as exc:
            logger.warning("Could not start the status endpoint on %s:%s — %s", self.host, self.port, exc)
            return False
        self._thread = threading.Thread(
            target=self._server.serve_forever, name="alocity-status", daemon=True
        )
        self._thread.start()
        logger.info("Status endpoint listening on http://%s:%s/health", self.host, self.port)
        return True

    def stop(self) -> None:
        if self._server is None:
            return
        try:
            self._server.shutdown()
            self._server.server_close()
        except Exception:  # pragma: no cover - shutdown must not raise
            pass
        self._server = None
        self._thread = None

    @property
    def running(self) -> bool:
        return self._server is not None


def start_if_enabled(config: dict[str, Any]) -> StatusServer | None:
    if not bool(get_value(config, "status_server.enabled", False)):
        return None
    server = StatusServer(
        host=str(get_value(config, "status_server.host", "127.0.0.1") or "127.0.0.1"),
        port=int(get_value(config, "status_server.port", 8787) or 8787),
        token=str(get_value(config, "status_server.token", "") or ""),
    )
    return server if server.start() else None
