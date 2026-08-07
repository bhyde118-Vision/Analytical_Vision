"""Durable state: atomic writes, the single-instance lock, and migration from v1."""

from __future__ import annotations

import json

import pytest

from alocity_link.errors import StateLockError
from alocity_link.state_store import StateStore, managed_summary, read_snapshot


def test_records_a_provisioned_resident(home):
    with StateStore(home / "state/state.json") as state:
        state.record_provisioned("jane@example.com", "id-1")

    reloaded = read_snapshot(home / "state/state.json")
    entry = reloaded["managed_users"]["jane@example.com"]
    assert entry["user_id"] == "id-1"
    assert entry["selfie_pending"] is True
    assert entry["credential_pending"] is True


def test_names_and_phone_numbers_are_never_written(home):
    with StateStore(home / "state/state.json") as state:
        state.record_provisioned("jane@example.com", "id-1")

    text = (home / "state/state.json").read_text(encoding="utf-8")
    assert "jane@example.com" in text
    assert "Jane" not in text
    assert "+1954" not in text


def test_pending_lists_track_what_is_outstanding(home):
    store = StateStore(home / "state/state.json")
    store.load()
    entry = store.record_provisioned("jane@example.com", "id-1")
    assert len(store.pending_selfie()) == 1

    entry.selfie_pending = False
    store.update_managed(entry)
    assert store.pending_selfie() == []
    assert len(store.pending_credential()) == 1


def test_processed_files_are_remembered(home):
    store = StateStore(home / "state/state.json")
    store.load()
    assert not store.is_file_processed("export.csv")

    store.mark_file_processed("export.csv", rows=42)
    assert store.is_file_processed("export.csv")

    store.forget_processed_file("export.csv")
    assert not store.is_file_processed("export.csv")


def test_sweeps_run_at_most_once_per_day(home):
    store = StateStore(home / "state/state.json")
    store.load()
    assert not store.sweep_ran_today("selfie", "2026-08-06")

    store.mark_sweep_ran("selfie", "2026-08-06")
    assert store.sweep_ran_today("selfie", "2026-08-06")
    assert not store.sweep_ran_today("selfie", "2026-08-07")


def test_known_bad_ids_are_recorded(home):
    store = StateStore(home / "state/state.json")
    store.load()
    store.record_bad_user_id("id-1", "error_user_not_updated on mobile credential")

    assert store.is_known_bad("id-1")
    assert "error_user_not_updated" in store.known_bad_user_ids()["id-1"]["reason"]


def test_writes_are_atomic(home):
    """An interrupted write must not leave a half-written state file behind."""
    store = StateStore(home / "state/state.json")
    store.load()
    store.record_provisioned("a@example.com", "id-a")
    store.save()

    for _ in range(20):
        store.record_provisioned("b@example.com", "id-b")
        store.save()
        json.loads((home / "state/state.json").read_text(encoding="utf-8"))

    assert not list((home / "state").glob(".state-*.tmp"))


def test_second_instance_is_refused(home):
    first = StateStore(home / "state/state.json")
    first.acquire_lock()
    try:
        second = StateStore(home / "state/state.json")
        with pytest.raises(StateLockError) as excinfo:
            second.acquire_lock()
        assert "already has" in str(excinfo.value)
    finally:
        first.release_lock()


def test_lock_is_reusable_after_release(home):
    first = StateStore(home / "state/state.json")
    first.acquire_lock()
    first.release_lock()

    second = StateStore(home / "state/state.json")
    second.acquire_lock()
    second.release_lock()


def test_corrupt_state_is_set_aside_rather_than_crashing(home):
    (home / "state").mkdir(exist_ok=True)
    (home / "state/state.json").write_text("{ broken", encoding="utf-8")

    store = StateStore(home / "state/state.json")
    store.load()
    assert store.managed_users() == {}
    assert list((home / "state").glob("state.corrupt-*.json"))


def test_v1_state_is_migrated(home):
    (home / "state").mkdir(exist_ok=True)
    (home / "state/state.json").write_text(json.dumps({
        "version": 1,
        "managed_users": [
            {"email": "Jane@Example.com", "user_id": "id-1", "provisioned_at": "2026-08-01",
             "selfie_pending": False, "credential_pending": True},
        ],
        "processed_files": ["old_export.csv"],
        "known_bad_user_ids": ["id-9"],
    }), encoding="utf-8")

    store = StateStore(home / "state/state.json")
    store.load()

    assert "jane@example.com" in store.managed_emails()
    assert store.is_file_processed("old_export.csv")
    assert store.is_known_bad("id-9")
    assert store.data["version"] == 2


def test_relative_state_path_resolves_inside_the_installation(home):
    """A service started by the SCM must not write state into C:\\Windows\\System32."""
    store = StateStore("./state/state.json")
    assert store.path.is_absolute()
    assert str(home) in str(store.path)


def test_managed_summary_counts_what_is_pending(home):
    store = StateStore(home / "state/state.json")
    store.load()
    store.record_provisioned("a@example.com", "id-a")
    entry = store.record_provisioned("b@example.com", "id-b")
    entry.selfie_pending = False
    store.update_managed(entry)

    summary = managed_summary(store.data)
    assert summary == {"managed_total": 2, "selfie_pending": 1, "credential_pending": 2}


def test_snapshot_reads_without_taking_the_lock(home):
    store = StateStore(home / "state/state.json")
    store.acquire_lock()
    try:
        store.load()
        store.record_provisioned("a@example.com", "id-a")
        store.save()
        snapshot = read_snapshot(home / "state/state.json")
        assert "a@example.com" in snapshot["managed_users"]
    finally:
        store.release_lock()
