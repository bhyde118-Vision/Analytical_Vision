"""Alerts and the daily digest.

The service is silent when healthy. This is how it speaks up when it is not — and the
one-message daily summary that proves it is still working when it is.

Nothing here ever raises into a cycle. A webhook that is down must not stop residents
being provisioned.
"""

from __future__ import annotations

import json
import smtplib
import ssl
import urllib.error
import urllib.request
from datetime import datetime, timezone
from email.message import EmailMessage
from typing import Any

from .logging_setup import get_logger
from .schema import get_value

logger = get_logger("notifications")

LEVEL_INFO = "info"
LEVEL_WARNING = "warning"
LEVEL_ERROR = "error"

_LEVEL_COLOUR = {LEVEL_INFO: "2FB4C4", LEVEL_WARNING: "E0A030", LEVEL_ERROR: "D64545"}


class Notifier:
    """Sends to whichever channels are configured, and quietly does nothing otherwise."""

    def __init__(self, config: dict[str, Any]) -> None:
        self.config = config
        self.customer = str(get_value(config, "customer", "Alocity") or "Alocity")

    # ------------------------------------------------------------------ enabled
    @property
    def enabled(self) -> bool:
        return bool(get_value(self.config, "notifications.enabled", False))

    @property
    def webhook_url(self) -> str:
        return str(get_value(self.config, "notifications.webhook_url", "") or "").strip()

    @property
    def smtp_host(self) -> str:
        return str(get_value(self.config, "notifications.smtp.host", "") or "").strip()

    @property
    def channels(self) -> list[str]:
        channels = []
        if self.webhook_url:
            channels.append("webhook")
        if self.smtp_host:
            channels.append("email")
        return channels

    # --------------------------------------------------------------------- send
    def send(self, subject: str, body: str, *, level: str = LEVEL_INFO, force: bool = False) -> bool:
        """Deliver one message. Returns True if at least one channel accepted it."""
        if not self.enabled and not force:
            return False

        delivered = False
        if self.webhook_url:
            delivered = self._send_webhook(subject, body, level) or delivered
        if self.smtp_host:
            delivered = self._send_email(subject, body) or delivered

        if not delivered and (self.webhook_url or self.smtp_host):
            logger.warning("Alert '%s' could not be delivered on any configured channel.", subject)
        return delivered

    def alert_cycle_failure(self, errors: list[str], filename: str = "") -> None:
        if not bool(get_value(self.config, "notifications.alert_on_cycle_failure", True)):
            return
        detail = "\n".join(f"• {error}" for error in errors[:20])
        more = f"\n… and {len(errors) - 20} more" if len(errors) > 20 else ""
        self.send(
            f"Alocity Link — cycle errors at {self.customer}",
            f"{len(errors)} error(s) during the cycle"
            + (f" for {filename}" if filename else "")
            + f":\n\n{detail}{more}",
            level=LEVEL_ERROR,
        )

    def alert_auth_failure(self, message: str) -> None:
        if not bool(get_value(self.config, "notifications.alert_on_auth_failure", True)):
            return
        self.send(
            f"Alocity Link — authentication failed at {self.customer}",
            f"{message}\n\nThe most common cause is a reissued access key: reissuing in the "
            f"Alocity portal deactivates every other key on the account.",
            level=LEVEL_ERROR,
        )

    def alert_stale_feed(self, hours: float, last_file: str | None) -> None:
        self.send(
            f"Alocity Link — no export received at {self.customer}",
            f"No new resident export has arrived for {hours:.1f} hours."
            + (f" The last file processed was {last_file}." if last_file else "")
            + "\n\nNothing is broken on this side — the feed itself has not delivered.",
            level=LEVEL_WARNING,
        )

    def alert_anomaly(self, anomalies: list[str]) -> None:
        self.send(
            f"Alocity Link — export anomaly at {self.customer}",
            "\n".join(f"• {item}" for item in anomalies),
            level=LEVEL_WARNING,
        )

    def send_digest(self, digest: dict[str, Any], *, extra: str = "") -> bool:
        lines = [
            f"Alocity Link daily summary — {self.customer}",
            f"Generated {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}",
            "",
            f"Cycles run                : {digest.get('cycles', 0)}",
            f"Residents created         : {digest.get('created', 0)}",
            f"Selfie invitations sent   : {digest.get('invited', 0)}",
            f"Mobile credentials issued : {digest.get('credentialed', 0)}",
            f"Residents deleted         : {digest.get('deleted', 0)}",
            f"Rows set aside            : {digest.get('skipped', 0)}",
            f"Errors                    : {digest.get('errors', 0)}",
            f"Last cycle finished       : {digest.get('last_cycle') or 'never'}",
        ]
        if extra:
            lines += ["", extra]
        level = LEVEL_ERROR if int(digest.get("errors") or 0) else LEVEL_INFO
        return self.send(f"Alocity Link — daily summary for {self.customer}", "\n".join(lines), level=level)

    def test(self) -> tuple[bool, str]:
        """Used by the Test button in the desktop application."""
        if not self.channels:
            return False, "No webhook URL and no SMTP host are configured."
        ok = self.send(
            f"Alocity Link — test message from {self.customer}",
            "This is a test alert from Alocity Link. If you can read this, alerting works.",
            level=LEVEL_INFO,
            force=True,
        )
        return ok, ("Delivered to: " + ", ".join(self.channels)) if ok else "Delivery failed — check the log."

    # ----------------------------------------------------------------- channels
    def _send_webhook(self, subject: str, body: str, level: str) -> bool:
        url = self.webhook_url
        payload = _webhook_payload(url, subject, body, level)
        request = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "User-Agent": "AlocityLink/1.0"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                return 200 <= response.status < 300
        except urllib.error.HTTPError as exc:
            logger.warning("Webhook rejected the alert: HTTP %s %s", exc.code, exc.reason)
        except Exception as exc:
            logger.warning("Webhook delivery failed: %s", exc)
        return False

    def _send_email(self, subject: str, body: str) -> bool:
        recipients = [
            str(address).strip()
            for address in (get_value(self.config, "notifications.smtp.recipients", []) or [])
            if str(address).strip()
        ]
        sender = str(get_value(self.config, "notifications.smtp.from_address", "") or "").strip()
        if not recipients or not sender:
            return False

        message = EmailMessage()
        message["Subject"] = subject
        message["From"] = sender
        message["To"] = ", ".join(recipients)
        message.set_content(body)

        host = self.smtp_host
        port = int(get_value(self.config, "notifications.smtp.port", 587) or 587)
        use_tls = bool(get_value(self.config, "notifications.smtp.use_tls", True))
        username = str(get_value(self.config, "notifications.smtp.username", "") or "")
        password = str(get_value(self.config, "notifications.smtp.password", "") or "")

        try:
            if port == 465:
                server: smtplib.SMTP = smtplib.SMTP_SSL(host, port, timeout=30,
                                                        context=ssl.create_default_context())
            else:
                server = smtplib.SMTP(host, port, timeout=30)
                if use_tls:
                    server.starttls(context=ssl.create_default_context())
            with server:
                if username:
                    server.login(username, password)
                server.send_message(message)
            return True
        except Exception as exc:
            logger.warning("Email alert could not be sent: %s", exc)
            return False


def _webhook_payload(url: str, subject: str, body: str, level: str) -> dict[str, Any]:
    """Shape the payload for whichever service the URL points at."""
    lowered = url.lower()

    if "slack.com" in lowered or "hooks.slack" in lowered:
        return {"text": f"*{subject}*\n{body}"}

    if "office.com" in lowered or "office365" in lowered or "outlook" in lowered or "teams" in lowered:
        return {
            "@type": "MessageCard",
            "@context": "https://schema.org/extensions",
            "themeColor": _LEVEL_COLOUR.get(level, "2FB4C4"),
            "summary": subject,
            "title": subject,
            "text": body.replace("\n", "\n\n"),
        }

    return {
        "source": "alocity-link",
        "level": level,
        "subject": subject,
        "message": body,
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
