"""The only module permitted to talk to the Alocity API.

RULE 1 — ONE DOOR TO ALOCITY. Nothing outside this module calls api.alocity.com. Every
new endpoint goes through here, which is what keeps authentication, retries, rate
limiting and the response envelope in exactly one place.

Behaviours proven against the live API during the proof of concept and preserved here:

* ``POST /accesstoken`` exchanges the long-lived access key for a short-lived JWT.
  Generating a new token invalidates the previous one, so one token is fetched per run
  and reused — never one per call.
* Every response, including successful ones, wraps its result in an envelope. An HTTP
  200 carrying ``hasErrors: true`` is a business failure and is raised, not returned.
* A small number of failures do not use the envelope at all — a plain-text
  ``Unauthorized access`` body has been observed on a 401 — so the raw text is always
  preserved in the error.
* The client throttles itself to the account's documented rate limit rather than
  discovering it by being rejected, and still honours a real 429 with ``Retry-After``.
* Phone numbers must be E.164; normalization happens upstream in ``vendor_source``.
"""

from __future__ import annotations

import base64
import json
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Iterable

import requests

from .errors import ApiError, AuthError, RateLimitError, UserNotFoundError
from .logging_setup import get_logger
from .models import AlocityUser

logger = get_logger("alocity_client")

USER_AGENT = "AlocityLink/1.0 (+https://www.alocity.com)"

#: How long before a token's own expiry to replace it. Alocity's tokens last about an
#: hour; a request that leaves with two minutes on the clock will be answered. The margin
#: exists so a refresh happens *between* calls, at a moment of our choosing, rather than
#: as a 401 in the middle of creating a resident.
TOKEN_REFRESH_MARGIN_SECONDS = 120

#: Assumed lifetime when the token is not a readable JWT and carries no ``exp``. Only used
#: to schedule a refresh; a token that outlives this is replaced early, which costs one
#: extra call an hour, and one that dies sooner is still caught by the 401 path.
TOKEN_ASSUMED_LIFETIME_SECONDS = 3600

# Event codes Alocity returns that the application reacts to by name.
EVENT_USER_NOT_FOUND = "error_user_not_found"
EVENT_ACCESS_KEY_INACTIVE = "error_accesskey_is_inactive"
EVENT_USER_NOT_UPDATED = "error_user_not_updated"
EVENT_PHONE_INVALID = "error_phonenumber_invalid_format"
EVENT_PHONE_IN_USE = "error_phone_number_used_on_same_account"


@dataclass
class Exchange:
    """One request/response pair, exactly as it went over the wire.

    Handed to observers so the API console can show a reproducible example without the
    pipeline having to know anything about the user interface.
    """

    method: str
    url: str
    request_headers: dict[str, str] = field(default_factory=dict)
    request_body: Any = None
    status_code: int | None = None
    response_headers: dict[str, str] = field(default_factory=dict)
    response_text: str = ""
    elapsed_ms: float = 0.0
    error: str | None = None
    at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def redacted_headers(self) -> dict[str, str]:
        headers = dict(self.request_headers)
        if "Authorization" in headers:
            headers["Authorization"] = "Bearer •••"
        return headers

    def pretty_request(self) -> str:
        lines = [f"{self.method} {self.url}"]
        lines += [f"{key}: {value}" for key, value in self.redacted_headers().items()]
        if self.request_body is not None:
            lines.append("")
            lines.append(_pretty_json(self.request_body))
        return "\n".join(lines)

    def pretty_response(self) -> str:
        if self.error and self.status_code is None:
            return f"(no response) {self.error}"
        lines = [f"HTTP {self.status_code}  ({self.elapsed_ms:.0f} ms)"]
        lines += [f"{key}: {value}" for key, value in self.response_headers.items()]
        lines.append("")
        lines.append(_pretty_json(self.response_text))
        return "\n".join(lines)


def _pretty_json(value: Any) -> str:
    if isinstance(value, (dict, list)):
        return json.dumps(value, indent=2, ensure_ascii=False)
    text = str(value or "")
    try:
        return json.dumps(json.loads(text), indent=2, ensure_ascii=False)
    except Exception:
        return text


class RateLimiter:
    """A proactive sliding-window limiter.

    Alocity applies an account-wide limit per minute. Rather than discovering it by being
    rejected, the client pauses before sending a request that would exceed it.
    """

    def __init__(self, max_per_minute: int) -> None:
        self.max_per_minute = max(1, int(max_per_minute))
        self._timestamps: deque[float] = deque()
        self._lock = threading.Lock()
        self.total_waited_seconds = 0.0

    def acquire(self, *, sleeper: Callable[[float], None] = time.sleep) -> float:
        """Block until another request may be sent. Returns how long it waited."""
        waited = 0.0
        while True:
            with self._lock:
                now = time.monotonic()
                while self._timestamps and now - self._timestamps[0] >= 60.0:
                    self._timestamps.popleft()
                if len(self._timestamps) < self.max_per_minute:
                    self._timestamps.append(now)
                    self.total_waited_seconds += waited
                    return waited
                sleep_for = 60.0 - (now - self._timestamps[0]) + 0.01
            sleep_for = max(0.01, min(sleep_for, 60.0))
            logger.debug("Rate limit reached; pausing %.2fs before the next request.", sleep_for)
            sleeper(sleep_for)
            waited += sleep_for

    @property
    def used_in_window(self) -> int:
        with self._lock:
            now = time.monotonic()
            while self._timestamps and now - self._timestamps[0] >= 60.0:
                self._timestamps.popleft()
            return len(self._timestamps)


class AlocityClient:
    """One method per endpoint, and nothing else in the codebase touching HTTP."""

    def __init__(
        self,
        base_url: str,
        access_key: str,
        *,
        max_requests_per_minute: int = 100,
        timeout: int = 30,
        max_retries: int = 3,
        verify_tls: bool = True,
        page_size: int = 200,
        session: requests.Session | None = None,
        observer: Callable[[Exchange], None] | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.access_key = access_key
        self.timeout = timeout
        self.max_retries = max(1, max_retries)
        self.verify_tls = verify_tls
        self.page_size = page_size
        self.limiter = RateLimiter(max_requests_per_minute)
        self.session = session or requests.Session()
        self.observer = observer

        self._token: str | None = None
        self._token_acquired_at: datetime | None = None
        self._token_expires_at: datetime | None = None
        self._group_cache: dict[str, str] = {}
        self.request_count = 0
        #: How many tokens this client has taken. Should be 1 for an ordinary run, and 2
        #: for a backfill long enough to outlive one. Anything higher is worth explaining.
        self.token_count = 0

    # ---------------------------------------------------------------- properties
    @property
    def token(self) -> str | None:
        return self._token

    @property
    def is_authenticated(self) -> bool:
        return bool(self._token)

    @property
    def token_expires_at(self) -> datetime | None:
        return self._token_expires_at

    @property
    def token_acquired_at(self) -> datetime | None:
        return self._token_acquired_at

    # ------------------------------------------------------------------ endpoints
    def authenticate(self) -> str:
        """Endpoint 1 — exchange the access key for a bearer token."""
        payload = self._request(
            "POST",
            "/accesstoken",
            json_body={"accessKey": self.access_key},
            authenticated=False,
            retry_on_401=False,
        )

        token = _extract_token(payload)
        if not token:
            raise AuthError(
                "Alocity accepted the access key but returned no token.",
                endpoint="/accesstoken",
                raw_body=str(payload)[:2000],
            )

        now = datetime.now(timezone.utc)
        self._token = token
        self._token_acquired_at = now
        self._token_expires_at = _jwt_expiry(token) or now + timedelta(
            seconds=TOKEN_ASSUMED_LIFETIME_SECONDS
        )
        self.token_count += 1
        logger.info(
            "Authenticated with Alocity (JWT acquired, valid %s). Token %d this run.",
            _humanise_until(self._token_expires_at, now),
            self.token_count,
        )
        return token

    @property
    def token_seconds_remaining(self) -> float | None:
        """Seconds until the held token expires. ``None`` when there is no token."""
        if not self._token or self._token_expires_at is None:
            return None
        return (self._token_expires_at - datetime.now(timezone.utc)).total_seconds()

    @property
    def token_is_usable(self) -> bool:
        """Whether the held token will still be valid when the next request lands.

        The margin is the point: a token with ninety seconds left is *technically* valid
        and is still replaced, because the alternative is discovering it expired half way
        through a backfill and paying for that with a failed write.
        """
        remaining = self.token_seconds_remaining
        if remaining is None:
            return False
        return remaining > TOKEN_REFRESH_MARGIN_SECONDS

    def ensure_authenticated(self) -> None:
        """Acquire a token only if there isn't a usable one already.

        This is the whole token policy in three lines. One token is fetched and reused for
        every call it can cover — a 4,500-resident backfill is ~9,000 requests on a single
        token — and a replacement is taken only once the held one is genuinely close to
        expiring. Nothing here re-authenticates per call, per cycle or per screen.
        """
        if self.token_is_usable:
            return
        if self._token:
            logger.info(
                "The Alocity token is within %ds of expiring — taking a replacement.",
                TOKEN_REFRESH_MARGIN_SECONDS,
            )
        self.authenticate()

    def get_users(self, *, progress: Callable[[int, int], None] | None = None) -> list[AlocityUser]:
        """Endpoint 2 — every existing Alocity user, page by page.

        The full directory is fetched fresh at the start of every cycle. That is more work
        than consulting local state, and it is what lets the service recover correctly if
        the state file is lost or the installation moves to another machine: Alocity
        remains the authority on what already exists.
        """
        users: list[AlocityUser] = []
        page_number = 1

        while True:
            payload = self._request(
                "GET",
                "/user/page",
                params={"pageNumber": page_number, "pageSize": self.page_size},
            )
            page = _as_list(payload)
            for item in page:
                if isinstance(item, dict):
                    user = AlocityUser.from_payload(item)
                    if user.email:
                        users.append(user)

            if progress:
                progress(page_number, len(users))

            if len(page) < self.page_size:
                break
            page_number += 1
            if page_number > 10_000:  # pragma: no cover - runaway guard
                logger.warning("Stopped paging the user directory at page 10000.")
                break

        logger.info("Read %d Alocity user(s).", len(users))
        return users

    def create_user(self, body: dict[str, Any]) -> str:
        """Endpoint 3 — create a user. Returns the new user id."""
        payload = self._request("POST", "/user", json_body=body)
        user_id = _extract_id(payload)
        if not user_id:
            raise ApiError(
                "Alocity reported success creating the user but returned no id.",
                endpoint="/user",
                raw_body=str(payload)[:2000],
            )
        return user_id

    def associate_users_with_group(self, group_id: str, user_ids: Iterable[str]) -> None:
        """Endpoint 4 — the body is a plain array of user ids."""
        ids = [str(user_id) for user_id in user_ids]
        if not ids:
            return
        self._request("POST", f"/group/{group_id}/users", json_body=ids)

    def create_selfie_invitation(
        self,
        user_id: str,
        *,
        valid_days: int = 7,
        send_by_email: bool = True,
        send_by_text: bool = True,
        valid_from: date | None = None,
    ) -> Any:
        """Endpoint 5 — ask Alocity to send the face-enrollment invitation."""
        if not send_by_email and not send_by_text:
            raise ApiError(
                "A selfie invitation needs at least one delivery channel; Alocity rejects "
                "an invitation with neither email nor text.",
                endpoint="/selfie-invitation",
            )

        start = valid_from or datetime.now(timezone.utc).date()
        expires = date.fromordinal(start.toordinal() + max(1, valid_days))
        return self._request(
            "POST",
            "/selfie-invitation",
            json_body={
                "subjectUserId": user_id,
                "validFrom": start.isoformat(),
                "expiresOn": expires.isoformat(),
                "sendByEmail": bool(send_by_email),
                "sendByText": bool(send_by_text),
            },
        )

    def create_mobile_credential(self, user_id: str) -> Any:
        """Endpoint 6 — issue the credential that turns the phone into a key. No body."""
        return self._request("POST", f"/mobile-credential/{user_id}")

    def delete_user(self, user_id: str) -> Any:
        """Endpoint 7 — remove a resident. Only ever called with both gates open.

        Note that Alocity's delete behaves as a soft delete: recreating a user with the
        same email *or* the same phone number returns the same internal id, and that
        resurrected record permanently fails Create Mobile Credential.
        """
        return self._request("DELETE", f"/user/{user_id}")

    def get_groups(self) -> list[dict[str, Any]]:
        """Supporting lookup — used only when the access group is configured by name."""
        payload = self._request("GET", "/groups")
        return [item for item in _as_list(payload) if isinstance(item, dict)]

    def resolve_group_id(self, *, group_id: str | None, group_name: str | None) -> str:
        """A numeric id wins outright; otherwise resolve the name once and cache it."""
        if group_id:
            return str(group_id)

        if not group_name:
            raise ApiError("No access group is configured.", endpoint="/groups")

        cache_key = group_name.strip().lower()
        if cache_key in self._group_cache:
            return self._group_cache[cache_key]

        groups = self.get_groups()
        for group in groups:
            name = str(group.get("name") or group.get("groupName") or "").strip().lower()
            if name == cache_key:
                resolved = str(group.get("id") or group.get("groupId") or "")
                if resolved:
                    self._group_cache[cache_key] = resolved
                    logger.info("Resolved Alocity group '%s' to id %s.", group_name, resolved)
                    return resolved

        available = ", ".join(
            sorted(str(group.get("name") or group.get("groupName") or "?") for group in groups)
        )
        raise ApiError(
            f"Could not find an Alocity group named '{group_name}'. Groups on this account: "
            f"{available or '(none returned)'}",
            endpoint="/groups",
        )

    def raw_request(
        self,
        method: str,
        path: str,
        *,
        json_body: Any = None,
        params: dict[str, Any] | None = None,
    ) -> Any:
        """Escape hatch for the API console — any method, any path, any body."""
        return self._request(method.upper(), path if path.startswith("/") else f"/{path}",
                             json_body=json_body, params=params)

    # -------------------------------------------------------------------- plumbing
    def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: Any = None,
        params: dict[str, Any] | None = None,
        authenticated: bool = True,
        retry_on_401: bool = True,
    ) -> Any:
        url = f"{self.base_url}{path}"
        attempt = 0
        reauthenticated = False

        while True:
            attempt += 1
            if authenticated:
                self.ensure_authenticated()

            headers = {
                "Accept": "application/json",
                "Content-Type": "application/json",
                "User-Agent": USER_AGENT,
            }
            if authenticated and self._token:
                headers["Authorization"] = f"Bearer {self._token}"

            self.limiter.acquire()
            exchange = Exchange(method=method, url=url, request_headers=headers, request_body=json_body)
            started = time.monotonic()

            try:
                response = self.session.request(
                    method,
                    url,
                    json=json_body,
                    params=params,
                    headers=headers,
                    timeout=self.timeout,
                    verify=self.verify_tls,
                )
            except requests.RequestException as exc:
                exchange.elapsed_ms = (time.monotonic() - started) * 1000
                exchange.error = str(exc)
                self._notify(exchange)
                if attempt < self.max_retries:
                    backoff = min(30.0, 2.0 ** attempt)
                    logger.warning(
                        "%s %s failed to connect (%s). Retrying in %.0fs (attempt %d/%d).",
                        method, path, exc, backoff, attempt, self.max_retries,
                    )
                    time.sleep(backoff)
                    continue
                raise ApiError(f"Could not reach Alocity: {exc}", endpoint=path) from exc

            self.request_count += 1
            exchange.elapsed_ms = (time.monotonic() - started) * 1000
            exchange.status_code = response.status_code
            exchange.response_headers = dict(response.headers)
            exchange.response_text = response.text or ""
            self._notify(exchange)

            # 401 — re-authenticate once, then retry this call. With the expiry margin in
            # ensure_authenticated this should now be rare: reaching here means the token
            # died earlier than its own `exp` claimed, which in practice means something
            # else on the account took a token and invalidated ours.
            if response.status_code == 401 and authenticated and retry_on_401 and not reauthenticated:
                logger.warning(
                    "401 on %s %s with %s left on the token — it was invalidated early, "
                    "most likely because something else authenticated against this "
                    "account. Taking a new token and retrying once.",
                    method, path, _humanise_seconds(self.token_seconds_remaining),
                )
                reauthenticated = True
                self._token = None
                try:
                    self.authenticate()
                except AuthError:
                    raise
                continue

            # 429 — honour Retry-After and retry.
            if response.status_code == 429:
                if attempt < self.max_retries:
                    retry_after = _retry_after_seconds(response.headers.get("Retry-After"), attempt)
                    logger.warning(
                        "Rate limited by Alocity on %s %s. Waiting %.0fs (attempt %d/%d).",
                        method, path, retry_after, attempt, self.max_retries,
                    )
                    time.sleep(retry_after)
                    continue
                raise RateLimitError(
                    "Alocity rate limit exceeded and the retry budget is exhausted.",
                    status_code=429,
                    endpoint=path,
                    raw_body=response.text[:2000],
                )

            return self._unwrap(response, path)

    def _unwrap(self, response: requests.Response, path: str) -> Any:
        """Turn a response into a payload, or into the most specific error available."""
        text = response.text or ""

        try:
            body = response.json()
        except ValueError:
            body = None

        if body is None or not isinstance(body, dict):
            if response.ok:
                return body if body is not None else text
            raise _classify(
                f"Alocity returned HTTP {response.status_code} for {path} with a non-JSON body.",
                status_code=response.status_code,
                event_codes=[],
                raw_body=text[:2000],
                endpoint=path,
            )

        has_errors = bool(body.get("hasErrors"))
        events = _event_codes(body.get("applicationEvents"))

        if response.ok and not has_errors:
            return body.get("payload", body)

        message = _event_message(body.get("applicationEvents")) or (
            f"Alocity rejected {path}" if response.ok else f"Alocity returned HTTP {response.status_code} for {path}"
        )
        raise _classify(
            message,
            status_code=response.status_code,
            event_codes=events,
            raw_body=text[:2000],
            endpoint=path,
        )

    def _notify(self, exchange: Exchange) -> None:
        logger.debug("%s %s -> %s (%.0f ms)", exchange.method, exchange.url,
                     exchange.status_code, exchange.elapsed_ms)
        if self.observer:
            try:
                self.observer(exchange)
            except Exception:  # pragma: no cover - an observer must never break a cycle
                logger.debug("API observer raised; ignoring.", exc_info=True)


# ------------------------------------------------------------------------ helpers

def _classify(
    message: str,
    *,
    status_code: int | None,
    event_codes: list[str],
    raw_body: str | None,
    endpoint: str,
) -> ApiError:
    lowered = [code.lower() for code in event_codes]
    kwargs = dict(status_code=status_code, event_codes=event_codes, raw_body=raw_body, endpoint=endpoint)

    if EVENT_USER_NOT_FOUND in lowered:
        return UserNotFoundError(message, **kwargs)
    if EVENT_ACCESS_KEY_INACTIVE in lowered:
        return AuthError(
            f"{message} — the access key has been deactivated on Alocity's side. Reissuing a "
            "key in the portal deactivates every other key on the account.",
            **kwargs,
        )
    if status_code == 401:
        return AuthError(message, **kwargs)
    if status_code == 429:
        return RateLimitError(message, **kwargs)
    return ApiError(message, **kwargs)


def _event_codes(events: Any) -> list[str]:
    codes: list[str] = []
    for event in _as_list(events):
        if isinstance(event, dict):
            code = event.get("code") or event.get("eventCode") or event.get("key")
            if code:
                codes.append(str(code))
        elif isinstance(event, str):
            codes.append(event)
    return codes


def _event_message(events: Any) -> str:
    parts: list[str] = []
    for event in _as_list(events):
        if isinstance(event, dict):
            code = event.get("code") or event.get("eventCode") or ""
            message = event.get("message") or event.get("description") or ""
            parts.append(" ".join(str(piece) for piece in (code, message) if piece).strip())
        elif isinstance(event, str):
            parts.append(event)
    return "; ".join(part for part in parts if part)


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        for key in ("items", "results", "content", "data", "users", "groups"):
            nested = value.get(key)
            if isinstance(nested, list):
                return nested
        return [value]
    return [value]


def _extract_token(payload: Any) -> str:
    if isinstance(payload, str):
        return payload.strip()
    if isinstance(payload, dict):
        for key in ("token", "accessToken", "access_token", "jwt", "bearerToken"):
            value = payload.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return ""


def _extract_id(payload: Any) -> str:
    if isinstance(payload, str):
        return payload.strip()
    if isinstance(payload, dict):
        for key in ("id", "userId", "user_id", "uuid"):
            value = payload.get(key)
            if value:
                return str(value)
    return ""


def _retry_after_seconds(header_value: str | None, attempt: int) -> float:
    if header_value:
        try:
            return max(1.0, float(header_value))
        except ValueError:
            pass
    return min(60.0, 5.0 * attempt)


def _humanise_seconds(seconds: float | None) -> str:
    """``None`` -> "no token"; otherwise a rounded, readable duration."""
    if seconds is None:
        return "no token"
    if seconds <= 0:
        return "0s"
    if seconds < 90:
        return f"{int(seconds)}s"
    minutes = seconds / 60
    if minutes < 90:
        return f"{int(round(minutes))}m"
    return f"{minutes / 60:.1f}h"


def _humanise_until(expires_at: datetime | None, now: datetime) -> str:
    if expires_at is None:
        return "an unknown time"
    return _humanise_seconds((expires_at - now).total_seconds())


def _jwt_expiry(token: str) -> datetime | None:
    """Read ``exp`` out of a JWT without verifying it — for display only."""
    try:
        payload_segment = token.split(".")[1]
        padding = "=" * (-len(payload_segment) % 4)
        claims = json.loads(base64.urlsafe_b64decode(payload_segment + padding))
        exp = claims.get("exp")
        if exp:
            return datetime.fromtimestamp(int(exp), tz=timezone.utc)
    except Exception:
        return None
    return None


def client_from_config(
    config: dict[str, Any],
    *,
    observer: Callable[[Exchange], None] | None = None,
) -> AlocityClient:
    """Build a client straight from a validated configuration dictionary.

    This mints a *new* client, and therefore a new token the first time it is used. That
    is right for the engine, which owns its token for the length of a run. It is wrong for
    anything in the desktop application — use :func:`shared_client` there.
    """
    from .schema import get_value

    return AlocityClient(
        base_url=str(get_value(config, "alocity_api.base_url", "")),
        access_key=str(get_value(config, "alocity_api.access_key", "")),
        max_requests_per_minute=int(get_value(config, "alocity_api.max_requests_per_minute", 100)),
        timeout=int(get_value(config, "alocity_api.timeout_seconds", 30)),
        max_retries=int(get_value(config, "alocity_api.max_retries", 3)),
        verify_tls=bool(get_value(config, "alocity_api.verify_tls", True)),
        page_size=int(get_value(config, "alocity_api.page_size", 200)),
        observer=observer,
    )


# --------------------------------------------------------------------------------------
# One token per process
# --------------------------------------------------------------------------------------
#
# The desktop application touches Alocity from a dozen places: the API console, the
# connection tests on Settings and the Dashboard, the directory load on Residents, both
# tests in the setup wizard. Building a client per button press would take a token per
# button press, and because Alocity invalidates the previous token on every issue, that
# would mean every click quietly cut the ground out from under the last one — and out from
# under a running service.
#
# So the whole process shares one client, and therefore one token, kept until it expires.

_SHARED_LOCK = threading.Lock()
_SHARED_CLIENT: AlocityClient | None = None
_SHARED_IDENTITY: tuple | None = None


def _connection_identity(config: dict[str, Any]) -> tuple:
    """The settings that make a token what it is.

    Deliberately excludes the throttle, the timeout and the retry budget: those change how
    a client behaves but not who it is authenticated as, so changing them must not throw a
    perfectly good token away.
    """
    from .schema import get_value

    return (
        str(get_value(config, "alocity_api.base_url", "")).rstrip("/"),
        str(get_value(config, "alocity_api.access_key", "")),
        bool(get_value(config, "alocity_api.verify_tls", True)),
        int(get_value(config, "alocity_api.page_size", 200)),
    )


def shared_client(
    config: dict[str, Any],
    *,
    observer: Callable[[Exchange], None] | None = None,
) -> AlocityClient:
    """The one client — and the one token — this process uses.

    Returns the same instance for the same credentials, so a token acquired by the Settings
    test button is still the token the API console uses ten minutes later. Settings that do
    not change identity (the throttle, the timeout, the retry budget) are applied to the
    live client in place; a change of base URL or access key builds a new one, because at
    that point it genuinely is a different connection.
    """
    from .schema import get_value

    global _SHARED_CLIENT, _SHARED_IDENTITY

    identity = _connection_identity(config)
    with _SHARED_LOCK:
        if _SHARED_CLIENT is None or _SHARED_IDENTITY != identity:
            _SHARED_CLIENT = client_from_config(config, observer=observer)
            _SHARED_IDENTITY = identity
        else:
            client = _SHARED_CLIENT
            client.limiter.max_per_minute = max(
                1, int(get_value(config, "alocity_api.max_requests_per_minute", 100))
            )
            client.timeout = int(get_value(config, "alocity_api.timeout_seconds", 30))
            client.max_retries = max(1, int(get_value(config, "alocity_api.max_retries", 3)))
            client.observer = observer
        return _SHARED_CLIENT


def reset_shared_client() -> None:
    """Drop the shared client, so the next caller starts a fresh connection.

    Used when the engine is about to run in this process: the engine takes its own token,
    and whatever the application was holding is invalid from that moment.
    """
    global _SHARED_CLIENT, _SHARED_IDENTITY
    with _SHARED_LOCK:
        _SHARED_CLIENT = None
        _SHARED_IDENTITY = None
