"""``alocity-link livecheck`` — prove every endpoint against the real Alocity account.

``verify`` proves the pipeline against a built-in mock: fast, safe, and it never touches a
network. What it cannot prove is that *this account*, with *these credentials*, answers the
way the mock does. That is what this is for.

It exercises the whole API surface the product uses, in the order the product uses it:

    1.  authenticate                      one token, and the expiry it reports
    2.  read the user directory           paging, and the envelope
    3.  read the access groups            and resolve the configured one by name
    4.  create one user                   with a marked, obviously-disposable identity
    5.  associate that user with a group
    6.  create a selfie invitation        the face-enrollment path
    7.  create a mobile credential
    8.  confirm one token covered it all
    9.  delete the user again             so the account is left as it was found

**It writes to the live account.** Steps 4 to 7 create a real user and really send them an
invitation, which is why the address and phone number are yours to supply and why nothing
runs until it has said what it is about to do. Step 9 removes what step 4 made, and if any
step fails the cleanup still runs — a failed run must not leave a stray resident behind.

The test user's email is deliberately unmistakeable: nobody should have to wonder whether
``alocity-link-livecheck+…@`` is a real resident.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from .errors import AlocityLinkError, ApiError
from .schema import get_value

#: Every created user carries this, so an abandoned one is identifiable at a glance.
MARKER = "alocity-link-livecheck"


@dataclass
class Step:
    name: str
    ok: bool
    detail: str = ""
    elapsed_ms: float = 0.0


@dataclass
class LiveCheckResult:
    steps: list[Step] = field(default_factory=list)
    created_user_id: str | None = None
    cleaned_up: bool = False
    tokens_used: int = 0
    requests_used: int = 0

    @property
    def ok(self) -> bool:
        return all(step.ok for step in self.steps)

    @property
    def failures(self) -> list[Step]:
        return [step for step in self.steps if not step.ok]


def test_identity(email: str, phone: str) -> dict[str, str]:
    """The disposable resident this check creates.

    The address is sub-addressed with a timestamp so repeated runs never collide on
    Alocity's uniqueness rules, and so a leftover from a previous run is obvious.
    """
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    local, _, domain = email.partition("@")
    return {
        "email": f"{local}+{MARKER}-{stamp}@{domain}",
        "firstName": "Alocity Link",
        "lastName": f"Live Check {stamp}",
        "phoneNumber": phone,
    }


def run(
    config: dict[str, Any],
    *,
    email: str,
    phone: str,
    group_id: str | None = None,
    group_name: str | None = None,
    skip_writes: bool = False,
    emit: Callable[[Step], None] | None = None,
) -> LiveCheckResult:
    """Drive the whole surface. ``skip_writes`` stops after the read-only steps."""
    from .alocity_client import client_from_config

    result = LiveCheckResult()
    client = client_from_config(config)

    # No override means "whatever this installation is configured to use" — which is the
    # normal case, since the point is to check the account as it is actually set up.
    group_id = group_id or str(
        get_value(config, "group_assignment.default_group_id", "") or ""
    ).strip() or None
    group_name = group_name or str(
        get_value(config, "group_assignment.default_group_name", "") or ""
    ).strip() or None

    def step(name: str, action: Callable[[], str]) -> bool:
        started = time.monotonic()
        try:
            detail = action()
            entry = Step(name, True, detail, (time.monotonic() - started) * 1000)
        except (AlocityLinkError, Exception) as exc:  # noqa: BLE001 - reported, not raised
            kind = type(exc).__name__
            message = str(exc)
            entry = Step(name, False, f"{kind}: {message}", (time.monotonic() - started) * 1000)
        result.steps.append(entry)
        if emit:
            emit(entry)
        return entry.ok

    # ---- read-only -------------------------------------------------------------
    def authenticate() -> str:
        client.authenticate()
        expiry = client.token_expires_at
        remaining = client.token_seconds_remaining or 0
        return (
            f"token acquired, valid {remaining / 60:.0f} more minute(s)"
            + (f", expires {expiry.astimezone():%Y-%m-%d %H:%M %Z}" if expiry else "")
        )

    if not step("Authenticate", authenticate):
        # Nothing below can work, and a wrong key should not look like nine failures.
        return result

    directory: list[Any] = []

    def read_users() -> str:
        directory.extend(client.get_users())
        return f"{len(directory)} user(s) readable"

    step("Read the user directory", read_users)

    resolved: dict[str, str] = {}

    def read_groups() -> str:
        groups = client.get_groups()
        names = ", ".join(str(g.get("name", "?")) for g in groups[:5])
        listing = f"{len(groups)} group(s) — {names}{'…' if len(groups) > 5 else ''}."

        # Reading the groups and resolving the configured one are separate facts. An
        # installation with no group set yet should still be told its groups are readable,
        # rather than seeing this step fail as though the API were broken.
        if not (group_id or group_name):
            return listing + " No access group is configured, so none was resolved."

        target = client.resolve_group_id(group_id=group_id, group_name=group_name)
        resolved["group"] = target
        return listing + f" The configured group resolves to {target}."

    step("Read the access groups", read_groups)

    if skip_writes:
        result.tokens_used = client.token_count
        result.requests_used = client.request_count
        return result

    # ---- writes ----------------------------------------------------------------
    identity = test_identity(email, phone)
    body = dict(identity)
    body["localeISO2"] = str(get_value(config, "vendor_source.locale_iso2", "en") or "en")

    def create() -> str:
        user_id = client.create_user(body)
        result.created_user_id = user_id
        return f"created {identity['email']} — id {user_id}"

    created = step("Create a user", create)

    if created and result.created_user_id:
        target_group = resolved.get("group") or group_id
        if target_group:
            step(
                "Associate the user with the access group",
                lambda: (
                    client.associate_users_with_group(target_group, [result.created_user_id])
                    or f"added to group {target_group}"
                ),
            )

        step(
            "Create a selfie invitation (face enrollment)",
            lambda: (
                client.create_selfie_invitation(
                    result.created_user_id,
                    valid_days=int(get_value(
                        config, "enrollment_timing.selfie_invitation_valid_days", 7) or 7),
                    send_by_email=True,
                    send_by_text=False,
                )
                or f"invitation sent to {identity['email']}"
            ),
        )

        step(
            "Create a mobile credential",
            lambda: (
                client.create_mobile_credential(result.created_user_id)
                or "credential issued"
            ),
        )

    # ---- the token rule --------------------------------------------------------
    def token_rule() -> str:
        if client.token_count != 1:
            raise ApiError(
                f"{client.token_count} tokens were taken for {client.request_count} "
                f"requests. One should have covered the whole check — something else is "
                f"authenticating against this account."
            )
        return f"{client.request_count} request(s) on a single token"

    step("One token covered every call", token_rule)

    # ---- cleanup ---------------------------------------------------------------
    # Runs whatever happened above: a failed check must not leave a resident behind.
    if result.created_user_id:
        def delete() -> str:
            client.delete_user(result.created_user_id)
            result.cleaned_up = True
            return f"deleted {result.created_user_id} — the account is as it was found"

        step("Delete the test user", delete)

    result.tokens_used = client.token_count
    result.requests_used = client.request_count
    return result
