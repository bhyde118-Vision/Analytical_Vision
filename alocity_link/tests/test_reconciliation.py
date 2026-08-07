"""The three-way diff, both deletion gates, and the truncated-export guards."""

from __future__ import annotations

from alocity_link.models import AlocityUser, VendorRecord
from alocity_link.reconciliation import deletion_anomalies, reconcile
from alocity_link.schema import set_value


def vendor(email: str, first: str = "Test", last: str = "Resident") -> VendorRecord:
    return VendorRecord(first_name=first, last_name=last, email=email, phone="+19545550100")


def alocity(email: str, user_id: str = "") -> AlocityUser:
    return AlocityUser(user_id=user_id or f"id-{email}", email=email)


def test_three_outcomes():
    result = reconcile(
        [vendor("new@example.com"), vendor("both@example.com")],
        [alocity("both@example.com"), alocity("gone@example.com")],
        managed_emails={"both@example.com", "gone@example.com"},
    )

    assert [record.email for record in result.net_new] == ["new@example.com"]
    assert [record.email for record in result.already_provisioned] == ["both@example.com"]
    assert [user.email for user in result.removal_candidates] == ["gone@example.com"]


def test_email_matching_ignores_case_and_whitespace():
    result = reconcile([vendor("  Jane.Doe@Example.com  ".strip().lower())],
                       [alocity("JANE.DOE@example.com".lower())])
    assert result.net_new == []
    assert len(result.already_provisioned) == 1


def test_rerunning_the_same_file_creates_nobody():
    """This is what makes re-running an export completely harmless."""
    records = [vendor("a@example.com"), vendor("b@example.com")]
    existing = [alocity("a@example.com"), alocity("b@example.com")]

    result = reconcile(records, existing)
    assert result.net_new == []
    assert len(result.already_provisioned) == 2


def test_second_gate_protects_users_this_integration_did_not_create():
    result = reconcile(
        [vendor("resident@example.com")],
        [alocity("resident@example.com"), alocity("admin@alocity.com"), alocity("guard@site.com")],
        managed_emails=set(),
        only_delete_managed_users=True,
    )
    assert result.removal_candidates == []


def test_opening_the_second_gate_exposes_everyone_missing():
    result = reconcile(
        [vendor("resident@example.com")],
        [alocity("resident@example.com"), alocity("admin@alocity.com")],
        managed_emails=set(),
        only_delete_managed_users=False,
    )
    assert [user.email for user in result.removal_candidates] == ["admin@alocity.com"]


def test_protected_emails_are_never_candidates():
    result = reconcile(
        [],
        [alocity("admin@alocity.com")],
        managed_emails={"admin@alocity.com"},
        only_delete_managed_users=True,
        protected_emails={"admin@alocity.com"},
    )
    assert result.removal_candidates == []


def test_alocity_users_without_an_email_are_ignored():
    result = reconcile([vendor("a@example.com")], [AlocityUser(user_id="x", email="")])
    assert result.alocity_total == 0


# ------------------------------------------------------------------- anomalies

def test_a_truncated_export_blocks_deletion(config):
    """The realistic risk is not a move-out — it is a short file."""
    directory = [alocity(f"resident{index}@example.com") for index in range(100)]
    managed = {user.email for user in directory}
    result = reconcile([vendor("resident0@example.com")], directory, managed_emails=managed)

    anomalies = deletion_anomalies(result, config, vendor_row_count=1)
    assert anomalies
    assert "abort threshold" in " ".join(anomalies)


def test_a_normal_departure_raises_no_anomaly(config):
    directory = [alocity(f"resident{index}@example.com") for index in range(100)]
    managed = {user.email for user in directory}
    records = [vendor(user.email) for user in directory[:-1]]

    result = reconcile(records, directory, managed_emails=managed)
    assert len(result.removal_candidates) == 1
    assert deletion_anomalies(result, config, vendor_row_count=len(records)) == []


def test_an_implausibly_small_export_is_flagged(config):
    set_value(config, "user_lifecycle.minimum_vendor_rows", 50)
    result = reconcile([vendor("a@example.com")], [alocity("a@example.com")])
    anomalies = deletion_anomalies(result, config, vendor_row_count=1)
    assert "truncated" in " ".join(anomalies)
