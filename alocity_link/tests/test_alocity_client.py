"""The Alocity client: the envelope, the retry ladder, rate limiting and pagination."""

from __future__ import annotations

import json
from typing import Any

import pytest

from alocity_link.alocity_client import AlocityClient, RateLimiter, _jwt_expiry
from alocity_link.errors import ApiError, AuthError, RateLimitError, UserNotFoundError


class FakeResponse:
    def __init__(self, status_code: int = 200, payload: Any = None, text: str | None = None,
                 headers: dict[str, str] | None = None) -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = text if text is not None else json.dumps(payload)
        self.headers = headers or {}

    @property
    def ok(self) -> bool:
        return 200 <= self.status_code < 300

    def json(self) -> Any:
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


def envelope(payload: Any = None, events: list[dict[str, str]] | None = None) -> dict[str, Any]:
    return {"hasErrors": bool(events), "applicationEvents": events or [], "payload": payload}


class FakeSession:
    """Replays a queued list of responses and records what was asked for."""

    def __init__(self, responses: list[FakeResponse]) -> None:
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def request(self, method, url, json=None, params=None, headers=None, timeout=None, verify=True):
        self.calls.append({
            "method": method, "url": url, "json": json, "params": params, "headers": headers or {},
        })
        if not self.responses:
            raise AssertionError(f"No queued response for {method} {url}")
        return self.responses.pop(0)


def make_client(responses: list[FakeResponse], **kwargs) -> tuple[AlocityClient, FakeSession]:
    session = FakeSession(responses)
    client = AlocityClient(
        "https://api.example.test/v1/integration-management",
        "test-key",
        session=session,
        **kwargs,
    )
    return client, session


TOKEN = "header.eyJleHAiOjQ4ODM5NTUyMDB9.signature"  # exp = 2124-10-06


# ---------------------------------------------------------------- authentication

def test_authenticate_exchanges_the_access_key():
    client, session = make_client([FakeResponse(200, envelope(TOKEN))])
    assert client.authenticate() == TOKEN
    assert session.calls[0]["json"] == {"accessKey": "test-key"}
    assert session.calls[0]["url"].endswith("/accesstoken")
    assert client.is_authenticated


def test_token_is_reused_rather_than_refetched_per_call():
    """Generating a new token invalidates the previous one, so one per run is the rule."""
    client, session = make_client([
        FakeResponse(200, envelope(TOKEN)),
        FakeResponse(200, envelope([])),
        FakeResponse(200, envelope([])),
    ])
    client.authenticate()
    client.get_groups()
    client.get_groups()

    token_calls = [call for call in session.calls if call["url"].endswith("/accesstoken")]
    assert len(token_calls) == 1


def test_token_can_be_an_object():
    client, _ = make_client([FakeResponse(200, envelope({"token": TOKEN}))])
    assert client.authenticate() == TOKEN


def test_inactive_access_key_raises_auth_error_with_guidance():
    client, _ = make_client([FakeResponse(200, envelope(events=[
        {"code": "error_accesskey_is_inactive", "message": "inactive"}
    ]))])
    with pytest.raises(AuthError) as excinfo:
        client.authenticate()
    assert "deactivat" in str(excinfo.value).lower()


def test_bearer_token_is_attached_to_every_other_call():
    client, session = make_client([
        FakeResponse(200, envelope(TOKEN)),
        FakeResponse(200, envelope([])),
    ])
    client.authenticate()
    client.get_groups()
    assert session.calls[-1]["headers"]["Authorization"] == f"Bearer {TOKEN}"


def test_jwt_expiry_is_read_for_display():
    assert _jwt_expiry(TOKEN) is not None
    assert _jwt_expiry("not-a-jwt") is None


# --------------------------------------------------------------------- envelope

def test_http_200_with_has_errors_is_a_failure():
    """An HTTP 200 carrying hasErrors: true is a business failure, not a success."""
    client, _ = make_client([
        FakeResponse(200, envelope(TOKEN)),
        FakeResponse(200, envelope(events=[
            {"code": "error_phonenumber_invalid_format", "message": "bad phone"}
        ])),
    ])
    client.authenticate()
    with pytest.raises(ApiError) as excinfo:
        client.create_user({"email": "a@b.com"})

    assert excinfo.value.has_event_code("error_phonenumber_invalid_format")
    assert "bad phone" in str(excinfo.value)


def test_user_not_found_is_recognised_specifically():
    client, _ = make_client([
        FakeResponse(200, envelope(TOKEN)),
        FakeResponse(200, envelope(events=[{"code": "error_user_not_found", "message": "gone"}])),
    ])
    client.authenticate()
    with pytest.raises(UserNotFoundError):
        client.create_mobile_credential("some-id")


def test_a_plain_text_unauthorized_body_is_preserved():
    """A 401 with a non-JSON body was observed live; it must not fail silently."""
    client, _ = make_client([
        FakeResponse(200, envelope(TOKEN)),
        FakeResponse(401, None, text="Unauthorized access"),
        FakeResponse(200, envelope(TOKEN)),
        FakeResponse(401, None, text="Unauthorized access"),
    ])
    client.authenticate()
    with pytest.raises(ApiError) as excinfo:
        client.get_groups()
    assert "Unauthorized access" in (excinfo.value.raw_body or "")


# ------------------------------------------------------------------ retry ladder

def test_401_triggers_one_reauthentication_and_a_retry():
    client, session = make_client([
        FakeResponse(200, envelope(TOKEN)),           # first authenticate
        FakeResponse(401, None, text="Unauthorized"),  # the call
        FakeResponse(200, envelope("new-token")),      # re-authenticate
        FakeResponse(200, envelope([{"id": 1, "name": "WI MEMBERS"}])),  # the retry
    ])
    client.authenticate()
    groups = client.get_groups()

    assert groups == [{"id": 1, "name": "WI MEMBERS"}]
    assert len([call for call in session.calls if call["url"].endswith("/accesstoken")]) == 2


def test_429_waits_for_retry_after_then_retries(monkeypatch):
    slept: list[float] = []
    monkeypatch.setattr("alocity_link.alocity_client.time.sleep", slept.append)

    client, _ = make_client([
        FakeResponse(200, envelope(TOKEN)),
        FakeResponse(429, None, text="slow down", headers={"Retry-After": "7"}),
        FakeResponse(200, envelope([])),
    ])
    client.authenticate()
    client.get_groups()
    assert slept == [7.0]


def test_429_gives_up_after_the_retry_budget(monkeypatch):
    monkeypatch.setattr("alocity_link.alocity_client.time.sleep", lambda _seconds: None)
    client, _ = make_client(
        [FakeResponse(200, envelope(TOKEN))] + [FakeResponse(429, None, text="no")] * 3,
        max_retries=3,
    )
    client.authenticate()
    with pytest.raises(RateLimitError):
        client.get_groups()


def test_business_rejections_are_never_retried():
    client, session = make_client([
        FakeResponse(200, envelope(TOKEN)),
        FakeResponse(200, envelope(events=[{"code": "error_email_already_used"}])),
    ])
    client.authenticate()
    with pytest.raises(ApiError):
        client.create_user({"email": "a@b.com"})
    assert len(session.calls) == 2


# ---------------------------------------------------------------- rate limiting

def test_rate_limiter_pauses_once_the_window_is_full():
    slept: list[float] = []
    limiter = RateLimiter(3)

    for _ in range(3):
        limiter.acquire(sleeper=slept.append)
    assert slept == []

    limiter.acquire(sleeper=lambda seconds: slept.append(seconds) or limiter._timestamps.clear())
    assert slept and slept[0] > 0


def test_rate_limiter_reports_window_use():
    limiter = RateLimiter(10)
    limiter.acquire()
    limiter.acquire()
    assert limiter.used_in_window == 2


# ------------------------------------------------------------------- pagination

def test_get_users_pages_until_a_short_page():
    page_one = [{"id": f"id{index}", "email": f"user{index}@example.com"} for index in range(200)]
    page_two = [{"id": "id200", "email": "user200@example.com"}]

    client, session = make_client([
        FakeResponse(200, envelope(TOKEN)),
        FakeResponse(200, envelope(page_one)),
        FakeResponse(200, envelope(page_two)),
    ])
    client.authenticate()
    users = client.get_users()

    assert len(users) == 201
    assert session.calls[1]["params"] == {"pageNumber": 1, "pageSize": 200}
    assert session.calls[2]["params"] == {"pageNumber": 2, "pageSize": 200}


def test_user_field_variants_are_tolerated():
    client, _ = make_client([
        FakeResponse(200, envelope(TOKEN)),
        FakeResponse(200, envelope([{"userId": "abc", "emailAddress": "A@Example.com",
                                     "givenName": "Jane", "surname": "Doe"}])),
    ])
    client.authenticate()
    user = client.get_users()[0]
    assert user.user_id == "abc"
    assert user.email == "a@example.com"
    assert user.display_name == "Jane Doe"


# ----------------------------------------------------------------------- groups

def test_numeric_group_id_skips_the_lookup():
    client, session = make_client([FakeResponse(200, envelope(TOKEN))])
    client.authenticate()
    assert client.resolve_group_id(group_id="765", group_name="WI MEMBERS") == "765"
    assert len(session.calls) == 1


def test_group_name_is_resolved_then_cached():
    client, session = make_client([
        FakeResponse(200, envelope(TOKEN)),
        FakeResponse(200, envelope([{"id": 765, "name": "WI MEMBERS"}])),
    ])
    client.authenticate()
    assert client.resolve_group_id(group_id=None, group_name="wi members") == "765"
    assert client.resolve_group_id(group_id=None, group_name="WI MEMBERS") == "765"
    assert len([call for call in session.calls if call["url"].endswith("/groups")]) == 1


def test_unknown_group_name_lists_what_is_available():
    client, _ = make_client([
        FakeResponse(200, envelope(TOKEN)),
        FakeResponse(200, envelope([{"id": 1, "name": "STAFF"}])),
    ])
    client.authenticate()
    with pytest.raises(ApiError) as excinfo:
        client.resolve_group_id(group_id=None, group_name="RESIDENTS")
    assert "STAFF" in str(excinfo.value)


# ---------------------------------------------------------------- request shapes

def test_create_user_returns_the_new_id():
    client, session = make_client([
        FakeResponse(200, envelope(TOKEN)),
        FakeResponse(200, envelope("8f14e45f-ceea-467a-9f1b-2c3d4e5f6a7b")),
    ])
    client.authenticate()
    user_id = client.create_user({"email": "jane@example.com"})
    assert user_id == "8f14e45f-ceea-467a-9f1b-2c3d4e5f6a7b"


def test_group_association_body_is_a_plain_array():
    client, session = make_client([
        FakeResponse(200, envelope(TOKEN)),
        FakeResponse(200, envelope({})),
    ])
    client.authenticate()
    client.associate_users_with_group("765", ["user-1"])
    assert session.calls[-1]["json"] == ["user-1"]
    assert session.calls[-1]["url"].endswith("/group/765/users")


def test_selfie_invitation_carries_a_validity_window():
    client, session = make_client([
        FakeResponse(200, envelope(TOKEN)),
        FakeResponse(200, envelope({})),
    ])
    client.authenticate()
    client.create_selfie_invitation("user-1", valid_days=7)

    body = session.calls[-1]["json"]
    assert body["subjectUserId"] == "user-1"
    assert body["sendByEmail"] is True
    assert body["validFrom"] < body["expiresOn"]


def test_selfie_invitation_needs_a_channel():
    client, _ = make_client([FakeResponse(200, envelope(TOKEN))])
    client.authenticate()
    with pytest.raises(ApiError):
        client.create_selfie_invitation("user-1", send_by_email=False, send_by_text=False)


def test_mobile_credential_sends_no_body():
    client, session = make_client([
        FakeResponse(200, envelope(TOKEN)),
        FakeResponse(200, envelope({})),
    ])
    client.authenticate()
    client.create_mobile_credential("user-1")
    assert session.calls[-1]["json"] is None
    assert session.calls[-1]["url"].endswith("/mobile-credential/user-1")


def test_observer_sees_every_exchange():
    seen = []
    client, _ = make_client([FakeResponse(200, envelope(TOKEN))])
    client.observer = seen.append
    client.authenticate()

    assert len(seen) == 1
    assert seen[0].method == "POST"
    assert "Bearer" not in json.dumps(seen[0].redacted_headers())
