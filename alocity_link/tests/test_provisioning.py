"""Provisioning: the dry-run guard, per-resident isolation and the resurrected-record trap."""

from __future__ import annotations

from typing import Any

import pytest

from alocity_link.alocity_client import EVENT_USER_NOT_UPDATED
from alocity_link.errors import ApiError, UserNotFoundError
from alocity_link.models import AlocityUser, VendorRecord
from alocity_link.provisioning import Provisioner
from alocity_link.schema import set_value
from alocity_link.state_store import StateStore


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


@pytest.fixture
def store(home):
    store = StateStore(home / "state/state.json")
    store.load()
    return store


# --------------------------------------------------------------------- dry run

def test_dry_run_sends_nothing(config, store):
    client = FakeClient()
    provisioner = Provisioner(client, store, config, dry_run=True)

    created, errors = provisioner.provision_new_users([record("a@example.com"), record("b@example.com")])

    assert created == 2
    assert errors == []
    assert client.created == []
    assert client.associations == []
    assert store.managed_emails() == set()


def test_dry_run_reports_intended_writes(config, store, caplog):
    import logging

    caplog.set_level(logging.INFO, logger="alocity_link")
    provisioner = Provisioner(FakeClient(), store, config, dry_run=True)
    provisioner.provision_new_users([record("a@example.com", "Jane", "Doe")])

    messages = " ".join(entry.getMessage() for entry in caplog.records)
    assert "[DRY RUN]" in messages
    assert "Would create Jane Doe <a@example.com>" in messages


# ----------------------------------------------------------------- live create

def test_live_creates_then_associates_then_records(config, store):
    client = FakeClient()
    provisioner = Provisioner(client, store, config, dry_run=False)

    created, errors = provisioner.provision_new_users([record("jane@example.com", "Jane", "Doe")])

    assert (created, errors) == (1, [])
    assert client.created[0]["email"] == "jane@example.com"
    assert client.created[0]["phoneNumber"] == "+19545550100"
    assert client.associations == [("765", ["id-1"])]

    entry = store.get_managed("jane@example.com")
    assert entry.user_id == "id-1"
    assert entry.selfie_pending and entry.credential_pending


def test_one_failure_does_not_stop_the_rest(config, store):
    client = FakeClient()
    client.fail_create_for = {"bad@example.com"}
    provisioner = Provisioner(client, store, config, dry_run=False)

    created, errors = provisioner.provision_new_users([
        record("a@example.com"), record("bad@example.com"), record("c@example.com"),
    ])

    assert created == 2
    assert len(errors) == 1 and "bad@example.com" in errors[0]
    assert store.managed_emails() == {"a@example.com", "c@example.com"}


def test_limit_caps_the_cycle(config, store):
    client = FakeClient()
    provisioner = Provisioner(client, store, config, dry_run=False)

    created, _errors = provisioner.provision_new_users(
        [record(f"r{index}@example.com") for index in range(10)], limit=3
    )
    assert created == 3
    assert len(client.created) == 3


def test_a_stop_request_is_honoured_mid_cycle(config, store):
    client = FakeClient()
    provisioner = Provisioner(client, store, config, dry_run=False)
    calls = {"count": 0}

    def should_continue() -> bool:
        calls["count"] += 1
        return calls["count"] <= 2

    created, _errors = provisioner.provision_new_users(
        [record(f"r{index}@example.com") for index in range(10)], should_continue=should_continue
    )
    assert created < 10


def test_member_number_is_sent_only_when_a_field_is_configured(config, store):
    set_value(config, "member_number.send_to_alocity_field", "externalId")
    client = FakeClient()
    provisioner = Provisioner(client, store, config, dry_run=False)

    provisioner.provision_new_users([
        VendorRecord("Jane", "Doe", "jane@example.com", "+19545550100", member_number="075235")
    ])
    assert client.created[0]["externalId"] == "075235"


# --------------------------------------------------------------------- sweeps

def test_selfie_sweep_clears_the_pending_flag(config, store):
    client = FakeClient()
    provisioner = Provisioner(client, store, config, dry_run=False)
    store.record_provisioned("jane@example.com", "id-1")

    result = provisioner.sweep_selfie_invitations()

    assert (result.sent, result.errors) == (1, [])
    assert client.invitations == ["id-1"]
    assert store.get_managed("jane@example.com").selfie_pending is False
    assert provisioner.sweep_selfie_invitations().sent == 0  # nobody is pending the second time


def test_a_failed_invitation_stays_pending_for_the_next_sweep(config, store):
    client = FakeClient()
    client.fail_invite_for = {"id-1"}
    provisioner = Provisioner(client, store, config, dry_run=False)
    store.record_provisioned("jane@example.com", "id-1")
    store.record_provisioned("john@example.com", "id-2")

    result = provisioner.sweep_selfie_invitations()

    assert result.sent == 1
    assert len(result.errors) == 1
    assert store.get_managed("jane@example.com").selfie_pending is True
    assert store.get_managed("john@example.com").selfie_pending is False


def test_a_deleted_resident_is_dropped_rather_than_retried_forever(config, store):
    class Gone(FakeClient):
        def create_selfie_invitation(self, user_id: str, **_kwargs: Any) -> None:
            raise UserNotFoundError("gone", event_codes=["error_user_not_found"])

    provisioner = Provisioner(Gone(), store, config, dry_run=False)
    store.record_provisioned("jane@example.com", "id-1")

    provisioner.sweep_selfie_invitations()
    assert store.get_managed("jane@example.com") is None


def test_the_resurrected_record_defect_is_detected_and_remembered(config, store, caplog):
    import logging

    caplog.set_level(logging.INFO, logger="alocity_link")
    client = FakeClient()
    client.credential_failures["id-1"] = ApiError(
        "not updated", status_code=200, event_codes=[EVENT_USER_NOT_UPDATED]
    )
    provisioner = Provisioner(client, store, config, dry_run=False)
    store.record_provisioned("jane@example.com", "id-1")

    result = provisioner.sweep_mobile_credentials()

    assert result.sent == 0 and len(result.errors) == 1
    assert store.is_known_bad("id-1")

    # A later resident landing on that same id is warned about at creation time.
    caplog.clear()
    client.next_ids = ["id-1"]
    provisioner.provision_new_users([record("someone.else@example.com")])
    messages = " ".join(entry.getMessage() for entry in caplog.records)
    assert "resurrected record" in messages


# ------------------------------------------------------------------- deletion

def test_deletion_respects_the_per_cycle_ceiling(config, store):
    set_value(config, "user_lifecycle.max_deletions_per_cycle", 2)
    client = FakeClient()
    provisioner = Provisioner(client, store, config, dry_run=False)

    candidates = [AlocityUser(user_id=f"id-{index}", email=f"r{index}@example.com")
                  for index in range(5)]
    deleted, _errors = provisioner.delete_users(candidates)

    assert deleted == 2
    assert len(client.deleted) == 2


def test_a_zero_ceiling_deletes_nobody(config, store):
    set_value(config, "user_lifecycle.max_deletions_per_cycle", 0)
    client = FakeClient()
    provisioner = Provisioner(client, store, config, dry_run=False)

    deleted, _errors = provisioner.delete_users(
        [AlocityUser(user_id="id-1", email="r@example.com")]
    )
    assert deleted == 0 and client.deleted == []


def test_dry_run_never_deletes(config, store):
    client = FakeClient()
    provisioner = Provisioner(client, store, config, dry_run=True)
    deleted, _errors = provisioner.delete_users(
        [AlocityUser(user_id="id-1", email="r@example.com")]
    )
    assert deleted == 1
    assert client.deleted == []


def test_deletion_forgets_the_resident_locally(config, store):
    client = FakeClient()
    provisioner = Provisioner(client, store, config, dry_run=False)
    store.record_provisioned("gone@example.com", "id-1")

    provisioner.delete_users([AlocityUser(user_id="id-1", email="gone@example.com")])
    assert store.get_managed("gone@example.com") is None
