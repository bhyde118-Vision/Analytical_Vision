"""Exception types for Alocity Link.

Every failure the application raises deliberately falls into one of these buckets so
callers (the scheduler, the GUI, the CLI) can decide what to do without string matching.
"""

from __future__ import annotations


class AlocityLinkError(Exception):
    """Base class for every error this application raises on purpose."""


class ConfigError(AlocityLinkError):
    """Configuration is missing, malformed, or obviously wrong.

    Raised at startup, before anything else runs, with a message that names the exact
    key at fault so the fix does not require reading code.
    """


class VendorSourceError(AlocityLinkError):
    """The vendor export could not be reached, read, or parsed."""


class StateLockError(AlocityLinkError):
    """Another instance already holds the state file lock."""


class TokenHeldElsewhere(AlocityLinkError):
    """A running engine holds the Alocity token, so this process must not take one.

    Alocity issues one valid token per account: asking for a new one invalidates the
    previous holder's. Raised instead of quietly authenticating, because the cost of
    getting this wrong is a backfill that dies half way through for no visible reason.
    """


class ApiError(AlocityLinkError):
    """A call to the Alocity API did not succeed.

    An HTTP 200 carrying ``hasErrors: true`` is a business failure and is raised through
    this same type — see spec v5 section 8.2.
    """

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        event_codes: list[str] | None = None,
        raw_body: str | None = None,
        endpoint: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.event_codes = event_codes or []
        self.raw_body = raw_body
        self.endpoint = endpoint

    def has_event_code(self, code: str) -> bool:
        """True when Alocity returned the given event code (case-insensitive)."""
        code = code.lower()
        return any(code == existing.lower() for existing in self.event_codes)

    def __str__(self) -> str:  # pragma: no cover - formatting only
        parts = [super().__str__()]
        if self.status_code is not None:
            parts.append(f"http={self.status_code}")
        if self.event_codes:
            parts.append("events=" + ",".join(self.event_codes))
        return " | ".join(parts)


class AuthError(ApiError):
    """Authentication with Alocity failed (bad or deactivated access key)."""


class RateLimitError(ApiError):
    """Alocity returned HTTP 429 and the retry budget was exhausted."""


class UserNotFoundError(ApiError):
    """Alocity reports the user no longer exists (``error_user_not_found``).

    Recognised specifically so a departed resident is dropped from local tracking rather
    than retried on every poll for the rest of time.
    """
