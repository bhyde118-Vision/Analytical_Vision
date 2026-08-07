"""Shared fixtures.

Every test runs against a throwaway installation root, so nothing here can touch a real
config.json, state file or log.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from alocity_link import paths  # noqa: E402
from alocity_link.errors import ApiError  # noqa: E402
from alocity_link.models import VendorRecord  # noqa: E402
from alocity_link.schema import default_config, set_value  # noqa: E402

SAMPLE_CSV = """member#,surname,given name,phone,alt.phone,email addr
052634,Doe,Jane,954-893-2884,305-555-0110,jane.doe@example.com
052634A,Doe,Michael,(954) 893-2885,,michael.doe@example.com
075235,Alvarez,Sofia,9545550143,954-555-0199,SOFIA.ALVAREZ@example.com
075241,Silva,Mateus,954-555-0122,,
075242,,Priya,954-555-0111,,priya@example.com
075243,Weber,Hans,555-0100,,hans.weber@example.com
"""


@pytest.fixture(scope="session")
def app():
    """The one QApplication the whole session shares.

    Qt allows exactly one per process, so this is session-scoped. Modules that had their
    own copy of this fixture still work — theirs shadows this one, and both return the same
    instance.
    """
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication

    yield QApplication.instance() or QApplication([])


@pytest.fixture
def home(tmp_path: Path, monkeypatch) -> Path:
    """A clean installation root for one test."""
    paths.set_app_root(tmp_path)
    paths.ensure_runtime_dirs()
    (tmp_path / "sample_data").mkdir(exist_ok=True)
    yield tmp_path
    paths.set_app_root(None)


@pytest.fixture
def config(home: Path) -> dict:
    """A valid configuration pointed at the throwaway root."""
    cfg = default_config()
    set_value(cfg, "alocity_api.access_key", "test-access-key")
    set_value(cfg, "alocity_api.base_url", "https://api.example.test/v1/integration-management")
    set_value(cfg, "vendor_source.local_folder", "./sample_data")
    set_value(cfg, "group_assignment.default_group_id", "765")
    set_value(cfg, "state_file", "./state/state.json")
    return cfg


@pytest.fixture
def sample_csv() -> str:
    """The sample export as text, so tests never import each other's modules."""
    return SAMPLE_CSV


@pytest.fixture
def export_file(home: Path) -> Path:
    target = home / "sample_data" / "WI_EXPORT_20260806.csv"
    target.write_bytes(SAMPLE_CSV.encode("utf-8"))
    return target


# --------------------------------------------------------------------------------------
# Shared test doubles
# --------------------------------------------------------------------------------------
#
# These live here rather than in a test module because pytest guarantees conftest is
# importable however the suite is invoked. A test module importing another one
# (``from tests.test_provisioning import ...``) works under ``python -m pytest``, which
# puts the working directory on the path, and fails under a bare ``pytest`` — which is
# what CI runs.

class FakeClient:
    """Records what would have been sent, and can be told to fail for one resident."""

    def __init__(self) -> None:
        self.created: list[dict[str, Any]] = []
        self.associations: list[tuple[str, list[str]]] = []
        self.invitations: list[str] = []
        self.credentials: list[str] = []
        self.deleted: list[str] = []
        self.next_ids: list[str] = []
        self.fail_create_for: set[str] = set()
        self.fail_invite_for: set[str] = set()
        self.credential_failures: dict[str, ApiError] = {}

    def create_user(self, body: dict[str, Any]) -> str:
        email = body["email"]
        if email in self.fail_create_for:
            raise ApiError("rejected", status_code=200, event_codes=["error_email_already_used"])
        self.created.append(body)
        return self.next_ids.pop(0) if self.next_ids else f"id-{len(self.created)}"

    def associate_users_with_group(self, group_id: str, user_ids: list[str]) -> None:
        self.associations.append((group_id, list(user_ids)))

    def create_selfie_invitation(self, user_id: str, **_kwargs: Any) -> None:
        if user_id in self.fail_invite_for:
            raise ApiError("invitation failed", status_code=200, event_codes=["error_generic"])
        self.invitations.append(user_id)

    def create_mobile_credential(self, user_id: str) -> None:
        failure = self.credential_failures.get(user_id)
        if failure is not None:
            raise failure
        self.credentials.append(user_id)

    def delete_user(self, user_id: str) -> None:
        self.deleted.append(user_id)

    def resolve_group_id(self, *, group_id: str | None, group_name: str | None) -> str:
        return group_id or "765"


def record(email: str, first: str = "Test", last: str = "Resident") -> VendorRecord:
    return VendorRecord(first_name=first, last_name=last, email=email, phone="+19545550100")


# --------------------------------------------------------------------------------------
# HTTP-level doubles, for the tests that exercise the client itself
# --------------------------------------------------------------------------------------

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
    """Alocity wraps every response, successful or not, in this shape."""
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


def make_client(responses: list[FakeResponse], **kwargs):
    from alocity_link.alocity_client import AlocityClient

    session = FakeSession(responses)
    client = AlocityClient(
        "https://api.example.test/v1/integration-management",
        "test-key",
        session=session,
        **kwargs,
    )
    return client, session
