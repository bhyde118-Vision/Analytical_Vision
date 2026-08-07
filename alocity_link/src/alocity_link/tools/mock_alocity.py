"""A local stand-in for the Alocity API.

Speaks the same envelope, the same endpoints and the same error codes as the real thing —
including, deliberately, the resurrected-record defect — so the whole product can be
demonstrated, rehearsed and tested end to end without touching a live Alocity account.

    alocity-link-mock --port 8901

Then point ``alocity_api.base_url`` at ``http://127.0.0.1:8901/v1/integration-management``
and use any access key.

This is a test double. It is never used by the shipping pipeline.
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

DEFAULT_PORT = 8901
BASE_PREFIX = "/v1/integration-management"

_GROUPS = [
    {"id": 765, "name": "WI MEMBERS"},
    {"id": 766, "name": "WI STAFF"},
    {"id": 767, "name": "WI CONTRACTORS"},
]


class MockState:
    """Everything the fake account remembers."""

    def __init__(self) -> None:
        self.users: dict[str, dict[str, Any]] = {}
        self.deleted_by_email: dict[str, str] = {}
        self.deleted_by_phone: dict[str, str] = {}
        self.resurrected: set[str] = set()
        self.invitations: list[dict[str, Any]] = []
        self.credentials: list[dict[str, Any]] = []
        self.group_members: dict[str, list[str]] = {}
        self.request_log: list[str] = []

    def seed(self, count: int) -> None:
        for index in range(count):
            user_id = str(uuid.uuid4())
            self.users[user_id] = {
                "id": user_id,
                "email": f"existing{index:04d}@williamsisland.example",
                "firstName": "Existing",
                "lastName": f"Resident{index:04d}",
                "phoneNumber": f"+1954555{index:04d}",
            }

    def create_user(self, body: dict[str, Any]) -> tuple[str, bool]:
        """Returns ``(user_id, resurrected)``, reproducing the soft-delete behaviour."""
        email = str(body.get("email", "")).strip().lower()
        phone = str(body.get("phoneNumber", "")).strip()

        previous = self.deleted_by_email.get(email) or self.deleted_by_phone.get(phone)
        if previous:
            self.resurrected.add(previous)
            self.users[previous] = {**body, "id": previous}
            self.deleted_by_email.pop(email, None)
            self.deleted_by_phone.pop(phone, None)
            return previous, True

        user_id = str(uuid.uuid4())
        self.users[user_id] = {**body, "id": user_id}
        return user_id, False

    def find_by_email(self, email: str) -> dict[str, Any] | None:
        for user in self.users.values():
            if str(user.get("email", "")).lower() == email.lower():
                return user
        return None


def _envelope(payload: Any = None, events: list[dict[str, str]] | None = None) -> dict[str, Any]:
    return {"hasErrors": bool(events), "applicationEvents": events or [], "payload": payload}


def _fake_jwt() -> str:
    header = base64.urlsafe_b64encode(json.dumps({"alg": "HS256", "typ": "JWT"}).encode()).decode().rstrip("=")
    claims = {
        "scopes": ["api_rw"],
        "isAdmin": True,
        "statusType": 2,
        "exp": int(time.time()) + 3600,
        "iss": "mock-alocity",
    }
    body = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"{header}.{body}.mocksignature"


class Handler(BaseHTTPRequestHandler):
    state: MockState
    require_auth: bool = True
    rate_limit: int = 0
    _recent: list[float] = []

    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: D102
        print(f"  {self.command:<7}{self.path}  ->  {args[1] if len(args) > 1 else ''}")

    # ---------------------------------------------------------------- plumbing
    def _path(self) -> str:
        path = urlparse(self.path).path
        return path[len(BASE_PREFIX):] if path.startswith(BASE_PREFIX) else path

    def _body(self) -> Any:
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return None
        try:
            return json.loads(self.rfile.read(length) or b"null")
        except json.JSONDecodeError:
            return None

    def _authorised(self) -> bool:
        if not self.require_auth:
            return True
        return self.headers.get("Authorization", "").startswith("Bearer ")

    def _send(self, code: int, payload: Any) -> None:
        body = json.dumps(payload, indent=2).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _rate_limited(self) -> bool:
        if not self.rate_limit:
            return False
        now = time.monotonic()
        Handler._recent = [stamp for stamp in Handler._recent if now - stamp < 60]
        if len(Handler._recent) >= self.rate_limit:
            return True
        Handler._recent.append(now)
        return False

    # ------------------------------------------------------------------ routes
    def do_GET(self) -> None:  # noqa: N802
        path = self._path()
        self.state.request_log.append(f"GET {path}")

        if self._rate_limited():
            self.send_response(429)
            self.send_header("Retry-After", "5")
            self.end_headers()
            return

        if not self._authorised():
            self._send(401, "Unauthorized access")
            return

        if path == "/user/page":
            query = parse_qs(urlparse(self.path).query)
            page = int(query.get("pageNumber", ["1"])[0])
            size = int(query.get("pageSize", ["200"])[0])
            users = list(self.state.users.values())
            start = (page - 1) * size
            self._send(200, _envelope(users[start:start + size]))
            return

        if path == "/groups":
            self._send(200, _envelope(_GROUPS))
            return

        self._send(404, _envelope(events=[{"code": "error_not_found", "message": f"No route {path}"}]))

    def do_POST(self) -> None:  # noqa: N802
        path = self._path()
        body = self._body()
        self.state.request_log.append(f"POST {path}")

        if path == "/accesstoken":
            key = (body or {}).get("accessKey", "")
            if not key:
                self._send(200, _envelope(events=[
                    {"code": "error_accesskey_is_inactive", "message": "Access key missing or inactive"}
                ]))
                return
            self._send(200, _envelope(_fake_jwt()))
            return

        if self._rate_limited():
            self.send_response(429)
            self.send_header("Retry-After", "5")
            self.end_headers()
            return

        if not self._authorised():
            self._send(401, "Unauthorized access")
            return

        if path == "/user":
            body = body or {}
            phone = str(body.get("phoneNumber", ""))
            if phone and not re.match(r"^\+\d{8,15}$", phone):
                self._send(200, _envelope(events=[
                    {"code": "error_phonenumber_invalid_format",
                     "message": f"'{phone}' is not a valid E.164 number"}
                ]))
                return
            existing = self.state.find_by_email(str(body.get("email", "")))
            if existing:
                self._send(200, _envelope(events=[
                    {"code": "error_email_already_used", "message": "A user with that email exists"}
                ]))
                return
            user_id, resurrected = self.state.create_user(body)
            if resurrected:
                print(f"  ! resurrected record returned for {body.get('email')} -> {user_id}")
            self._send(200, _envelope(user_id))
            return

        group_match = re.match(r"^/group/([^/]+)/users$", path)
        if group_match:
            group_id = group_match.group(1)
            members = self.state.group_members.setdefault(group_id, [])
            for user_id in body or []:
                if user_id not in members:
                    members.append(str(user_id))
            self._send(200, _envelope({"groupId": group_id, "memberCount": len(members)}))
            return

        if path == "/selfie-invitation":
            body = body or {}
            if not body.get("sendByEmail") and not body.get("sendByText"):
                self._send(200, _envelope(events=[
                    {"code": "error_invitation_no_channel", "message": "Pick at least one channel"}
                ]))
                return
            if body.get("subjectUserId") not in self.state.users:
                self._send(200, _envelope(events=[
                    {"code": "error_user_not_found", "message": "No such user"}
                ]))
                return
            self.state.invitations.append(body)
            self._send(200, _envelope({"invitationId": str(uuid.uuid4())}))
            return

        credential_match = re.match(r"^/mobile-credential/([^/]+)$", path)
        if credential_match:
            user_id = credential_match.group(1)
            if user_id not in self.state.users:
                self._send(200, _envelope(events=[
                    {"code": "error_user_not_found", "message": "No such user"}
                ]))
                return
            if user_id in self.state.resurrected:
                # The confirmed Alocity-side defect, reproduced on purpose.
                self._send(200, _envelope(events=[
                    {"code": "error_user_not_updated",
                     "message": "The user record could not be updated"}
                ]))
                return
            self.state.credentials.append({"userId": user_id})
            self._send(200, _envelope({"credentialId": str(uuid.uuid4())}))
            return

        self._send(404, _envelope(events=[{"code": "error_not_found", "message": f"No route {path}"}]))

    def do_DELETE(self) -> None:  # noqa: N802
        path = self._path()
        self.state.request_log.append(f"DELETE {path}")

        if not self._authorised():
            self._send(401, "Unauthorized access")
            return

        match = re.match(r"^/user/([^/]+)$", path)
        if not match:
            self._send(404, _envelope(events=[{"code": "error_not_found", "message": f"No route {path}"}]))
            return

        user_id = match.group(1)
        user = self.state.users.pop(user_id, None)
        if user is None:
            self._send(200, _envelope(events=[
                {"code": "error_user_not_found", "message": "No such user"}
            ]))
            return

        # Soft delete: the email and phone stay reserved against this id.
        self.state.deleted_by_email[str(user.get("email", "")).lower()] = user_id
        self.state.deleted_by_phone[str(user.get("phoneNumber", ""))] = user_id
        self._send(200, _envelope({"deleted": user_id}))


def serve(port: int = DEFAULT_PORT, *, seed: int = 0, rate_limit: int = 0) -> ThreadingHTTPServer:
    """Start the mock in a background-capable server object."""
    state = MockState()
    if seed:
        state.seed(seed)
    handler = type("_BoundHandler", (Handler,), {"state": state, "rate_limit": rate_limit})
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    server.mock_state = state  # type: ignore[attr-defined]
    return server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="A local stand-in for the Alocity API.")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--seed", type=int, default=0, help="Pre-create this many existing users.")
    parser.add_argument("--rate-limit", type=int, default=0, help="Requests per minute before 429.")
    args = parser.parse_args(argv)

    server = serve(args.port, seed=args.seed, rate_limit=args.rate_limit)
    print(f"\n  Mock Alocity API on http://127.0.0.1:{args.port}{BASE_PREFIX}")
    print(f"  Seeded users: {args.seed}    Rate limit: {args.rate_limit or 'none'}")
    print("  Point alocity_api.base_url at the URL above and use any access key.\n")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n  Stopped.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
