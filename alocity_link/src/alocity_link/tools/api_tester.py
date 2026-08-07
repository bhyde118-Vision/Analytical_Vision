"""A standalone endpoint tester, entirely independent of the sync pipeline.

Hits one Alocity endpoint at a time and shows the exact raw request and response — method,
URL, headers and body. It exists so an Alocity support ticket can carry a reproducible
example without anyone having to read application code.

Read-only actions run immediately. Every action that changes real data prints exactly what
it is about to send and requires a typed confirmation word first.
"""

from __future__ import annotations

import json
from typing import Any

from ..alocity_client import AlocityClient, Exchange, client_from_config
from ..errors import ApiError
from ..schema import get_value

CONFIRM_WORD = "CONFIRM"

MENU = """
  Read-only — run immediately
    1  Authenticate                    POST   /accesstoken
    2  Get users (first page)          GET    /user/page
    3  Get all users (every page)      GET    /user/page
    4  Get groups                      GET    /groups

  Writes — require a typed confirmation
    5  Create user                     POST   /user
    6  Associate user with group       POST   /group/{groupId}/users
    7  Create selfie invitation        POST   /selfie-invitation
    8  Create mobile credential        POST   /mobile-credential/{userId}
    9  Delete user                     DELETE /user/{userId}

   10  Raw request (any method/path/body)
    0  Quit
"""


class _Recorder:
    """Keeps the last exchange so it can be printed in full after every action."""

    def __init__(self) -> None:
        self.last: Exchange | None = None

    def __call__(self, exchange: Exchange) -> None:
        self.last = exchange

    def show(self) -> None:
        if self.last is None:
            print("  (no request was sent)")
            return
        print("\n  ── REQUEST ─────────────────────────────────────────────")
        for line in self.last.pretty_request().splitlines():
            print(f"  {line}")
        print("\n  ── RESPONSE ────────────────────────────────────────────")
        for line in self.last.pretty_response().splitlines():
            print(f"  {line}")
        print()


def run_interactive(config: dict[str, Any]) -> int:
    recorder = _Recorder()
    client = client_from_config(config, observer=recorder)

    print("\nAlocity API tester")
    print(f"  Base URL   {client.base_url}")
    print(f"  Rate limit {client.limiter.max_per_minute} requests/minute")
    print("  Nothing here touches the sync pipeline or the state file.\n")

    while True:
        print(MENU)
        try:
            choice = input("  Choice: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0

        if choice in ("0", "q", "quit", "exit"):
            return 0

        try:
            _dispatch(choice, client, config, recorder)
        except ApiError as exc:
            print(f"\n  FAILED: {exc}\n")
            recorder.show()
        except KeyboardInterrupt:
            print("\n  Cancelled.\n")
        except Exception as exc:  # pragma: no cover - interactive tool
            print(f"\n  Unexpected error: {exc}\n")


def _dispatch(choice: str, client: AlocityClient, config: dict[str, Any], recorder: _Recorder) -> None:
    if choice == "1":
        client.authenticate()
        print("\n  Authenticated.")
        if client.token_expires_at:
            print(f"  Token expires {client.token_expires_at.isoformat()}")
        recorder.show()

    elif choice == "2":
        payload = client.raw_request(
            "GET", "/user/page", params={"pageNumber": 1, "pageSize": 10}
        )
        print(f"\n  Returned {len(payload) if isinstance(payload, list) else 1} record(s).")
        recorder.show()

    elif choice == "3":
        users = client.get_users()
        print(f"\n  {len(users)} user(s) across every page.")
        for user in users[:20]:
            print(f"    {user.user_id}  {user.email}")
        if len(users) > 20:
            print(f"    … and {len(users) - 20} more")
        recorder.show()

    elif choice == "4":
        groups = client.get_groups()
        print(f"\n  {len(groups)} group(s):")
        for group in groups:
            print(f"    {group.get('id', '?'):>8}  {group.get('name', '?')}")
        recorder.show()

    elif choice == "5":
        body = {
            "email": _ask("email"),
            "firstName": _ask("first name"),
            "lastName": _ask("last name"),
            "phoneNumber": _ask("phone in E.164 (+19548932884)"),
            "localeISO2": str(get_value(config, "vendor_source.locale_iso2", "en") or "en"),
        }
        if _confirm("POST /user", body):
            user_id = client.create_user(body)
            print(f"\n  Created user id {user_id}")
            recorder.show()

    elif choice == "6":
        group_id = _ask("group id")
        user_id = _ask("user id")
        if _confirm(f"POST /group/{group_id}/users", [user_id]):
            client.associate_users_with_group(group_id, [user_id])
            print("\n  Associated.")
            recorder.show()

    elif choice == "7":
        user_id = _ask("user id")
        days = int(_ask("valid days", "7") or 7)
        if _confirm("POST /selfie-invitation", {"subjectUserId": user_id, "validDays": days}):
            client.create_selfie_invitation(user_id, valid_days=days)
            print("\n  Invitation requested — Alocity delivers it.")
            recorder.show()

    elif choice == "8":
        user_id = _ask("user id")
        if _confirm(f"POST /mobile-credential/{user_id}", None):
            client.create_mobile_credential(user_id)
            print("\n  Credential issued.")
            recorder.show()

    elif choice == "9":
        user_id = _ask("user id")
        print(
            "\n  NOTE: Alocity's delete behaves as a soft delete. Recreating a user with the\n"
            "  same email OR the same phone number returns this same internal id, and that\n"
            "  resurrected record permanently fails Create Mobile Credential."
        )
        if _confirm(f"DELETE /user/{user_id}", None):
            client.delete_user(user_id)
            print("\n  Deleted.")
            recorder.show()

    elif choice == "10":
        method = (_ask("method", "GET") or "GET").upper()
        path = _ask("path, e.g. /user/page")
        raw_body = _ask("JSON body (blank for none)", "")
        body = json.loads(raw_body) if raw_body.strip() else None
        if method in ("GET", "HEAD") or _confirm(f"{method} {path}", body):
            payload = client.raw_request(method, path, json_body=body)
            print("\n  Payload:")
            print("  " + json.dumps(payload, indent=2, default=str).replace("\n", "\n  "))
            recorder.show()

    else:
        print("\n  Unknown choice.\n")


def _ask(label: str, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    value = input(f"    {label}{suffix}: ").strip()
    return value or default


def _confirm(action: str, body: Any) -> bool:
    print(f"\n  About to send: {action}")
    if body is not None:
        print("  Body:")
        print("  " + json.dumps(body, indent=2).replace("\n", "\n  "))
    print(f"\n  This writes to the live Alocity account. Type {CONFIRM_WORD} to proceed.")
    return input("  > ").strip() == CONFIRM_WORD
