"""History, events, runtime status, QR generation, notifications and the CLI."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from alocity_link import runtime
from alocity_link.events import EventBus, read_journal
from alocity_link.history import History
from alocity_link.models import CycleSummary
from alocity_link.notifications import Notifier, _webhook_payload
from alocity_link.schema import set_value


# ------------------------------------------------------------------- history

def summary(**overrides) -> CycleSummary:
    base = CycleSummary(
        started_at=datetime.now(timezone.utc),
        finished_at=datetime.now(timezone.utc),
        filename="export.csv",
        mode="live",
        vendor_rows=10,
        skipped_rows=1,
        new_users_created=3,
        already_provisioned=6,
        invitations_sent=3,
        credentials_issued=3,
    )
    for key, value in overrides.items():
        setattr(base, key, value)
    return base


def test_history_records_and_reads_back_cycles(home):
    history = History(home / "state/history.db")
    history.record_cycle(summary())
    history.record_cycle(summary(new_users_created=5, errors=["boom"]))

    cycles = history.recent_cycles()
    assert len(cycles) == 2
    assert cycles[0]["new_users_created"] == 5
    assert cycles[0]["error_count"] == 1

    totals = history.totals()
    assert totals["created"] == 8
    assert totals["errors"] == 1


def test_history_daily_totals_fill_empty_days(home):
    history = History(home / "state/history.db")
    history.record_cycle(summary())
    rows = history.daily_totals(days=7)
    assert len(rows) == 7
    assert rows[-1]["created"] == 3
    assert rows[0]["created"] == 0


def test_history_records_per_resident_actions(home):
    history = History(home / "state/history.db")
    history.record_action("invited", "Invitation sent", email="jane@example.com", user_id="id-1")
    history.record_action("created", "Created", email="john@example.com")

    assert len(history.recent_actions()) == 2
    assert len(history.actions_for("jane@example.com")) == 1
    assert len(history.recent_actions(kind="created")) == 1
    assert len(history.recent_actions(search="jane")) == 1


def test_history_prunes_old_rows(home):
    history = History(home / "state/history.db")
    old = datetime.now(timezone.utc) - timedelta(days=400)
    history.record_cycle(summary(started_at=old, finished_at=old))
    history.record_cycle(summary())

    assert history.prune(365) >= 1
    assert len(history.recent_cycles()) == 1


def test_history_survives_a_missing_folder(tmp_path):
    history = History(tmp_path / "deep" / "nested" / "history.db")
    history.record_cycle(summary())
    assert history.totals()["cycles"] == 1


# -------------------------------------------------------------------- events

def test_events_reach_subscribers_and_the_journal(home):
    seen = []
    bus = EventBus(home / "state/events.jsonl")
    bus.subscribe(seen.append)

    bus.publish("created", "Created jane@example.com", email="jane@example.com")

    assert len(seen) == 1
    assert seen[0].kind == "created"

    journal = read_journal(journal_path=home / "state/events.jsonl")
    assert journal[-1].message == "Created jane@example.com"
    assert journal[-1].fields["email"] == "jane@example.com"


def test_a_broken_subscriber_never_breaks_publishing(home):
    bus = EventBus(home / "state/events.jsonl")
    bus.subscribe(lambda _event: 1 / 0)
    seen = []
    bus.subscribe(seen.append)

    bus.publish("info", "still fine")
    assert len(seen) == 1


def test_journal_can_be_filtered_by_kind(home):
    bus = EventBus(home / "state/events.jsonl")
    bus.publish("created", "one")
    bus.publish("error", "two")

    assert len(read_journal(journal_path=home / "state/events.jsonl", kinds=["error"])) == 1


# ------------------------------------------------------------ runtime status

def test_status_round_trips(home):
    runtime.write_status({"state": "idle", "mode": "dry_run", "runner": "test"})
    status = runtime.read_status()

    assert status["state"] == "idle"
    assert status["stale"] is False
    assert runtime.is_running(status) is True


def test_a_stale_status_reads_as_stopped(home):
    runtime.write_status({"state": "idle"})
    path = runtime.paths.runtime_status_path()
    payload = json.loads(path.read_text())
    payload["written_at"] = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    path.write_text(json.dumps(payload))

    status = runtime.read_status()
    assert status["stale"] is True
    assert status["state"] == "stopped"
    assert runtime.is_running(status) is False


def test_missing_status_is_not_running(home):
    assert runtime.read_status()["state"] == "stopped"


@pytest.mark.parametrize(
    "seconds,expected",
    [(0, "0s"), (45, "45s"), (90, "1m 30s"), (3661, "1h 01m 01s"), (90000, "1d 01h 00m")],
)
def test_countdowns_are_readable(seconds, expected):
    assert runtime.humanize_seconds(seconds) == expected


def test_countdown_of_nothing():
    assert runtime.humanize_seconds(None) == "—"
    assert runtime.seconds_until(None) is None


# ------------------------------------------------------------------------ QR

def test_qr_renders_and_saves(home):
    from alocity_link import qr

    png = qr.render_qr_png("075235")
    assert png.startswith(b"\x89PNG")

    results = qr.batch_generate([("075235", "075235 Jane"), ("075235A", "075235A Michael")],
                                home / "exports/qr")
    assert len(results) == 2
    assert all(result.path.exists() for result in results)

    manifest = qr.export_csv(results, home / "exports/qr/manifest.csv")
    assert "075235A" in manifest.read_text(encoding="utf-8")

    sheet = qr.contact_sheet(results, home / "exports/qr/sheet.png")
    assert sheet.exists()


def test_qr_output_folder_resolves_under_the_installation(config, home):
    from alocity_link import qr

    assert str(home) in str(qr.output_folder(config))


# --------------------------------------------------------------- notifications

def test_notifications_are_silent_when_disabled(config):
    notifier = Notifier(config)
    assert notifier.enabled is False
    assert notifier.send("subject", "body") is False


def test_teams_and_slack_payloads_differ():
    teams = _webhook_payload("https://outlook.office.com/webhook/abc", "s", "b", "error")
    slack = _webhook_payload("https://hooks.slack.com/services/abc", "s", "b", "error")
    generic = _webhook_payload("https://example.test/hook", "s", "b", "error")

    assert teams["@type"] == "MessageCard"
    assert slack["text"].startswith("*s*")
    assert generic["source"] == "alocity-link"


def test_test_alert_reports_when_nothing_is_configured(config):
    ok, message = Notifier(config).test()
    assert ok is False
    assert "No webhook" in message


# ------------------------------------------------------------------------ CLI

def test_cli_reports_its_version(capsys):
    from alocity_link.cli import main

    with pytest.raises(SystemExit) as excinfo:
        main(["--version"])
    assert excinfo.value.code == 0
    assert "Alocity Link" in capsys.readouterr().out


def test_cli_init_creates_a_starter_installation(home, capsys):
    from alocity_link.cli import main

    assert main(["--home", str(home), "init"]) == 0
    assert (home / "config.json").exists()
    assert (home / "config.example.json").exists()


def test_cli_refuses_to_run_with_a_broken_config(home, capsys):
    from alocity_link.cli import main
    from alocity_link.config import save_config
    from alocity_link.schema import default_config

    broken = default_config()
    set_value(broken, "alocity_api.access_key", "REPLACE_ME")
    save_config(broken, home / "config.json", backup=False)

    assert main(["--home", str(home), "run", "--once"]) == 2
    assert "access_key" in capsys.readouterr().err


def test_cli_status_prints_json(home, capsys):
    from alocity_link.cli import main

    assert main(["--home", str(home), "status"]) == 0
    assert json.loads(capsys.readouterr().out)["state"] == "stopped"


# ------------------------------------------------------------------- the suite itself

def test_no_test_module_imports_another_test_module():
    """``from tests.test_x import ...`` works locally and fails in CI.

    ``python -m pytest`` puts the working directory on ``sys.path``, so a cross-module
    import resolves; a bare ``pytest`` — which is what the workflow runs — does not, and
    the whole collection aborts. Shared helpers belong in ``conftest.py``, which pytest
    guarantees is importable either way.
    """
    from pathlib import Path

    tests_dir = Path(__file__).resolve().parent
    offenders: list[str] = []
    for module in sorted(tests_dir.glob("test_*.py")):
        for number, line in enumerate(module.read_text(encoding="utf-8").splitlines(), start=1):
            stripped = line.strip()
            if stripped.startswith(("from tests.", "import tests.")) or \
                    stripped.startswith(("from test_", "import test_")):
                offenders.append(f"{module.name}:{number}: {stripped}")

    assert not offenders, "import shared helpers from conftest instead:\n" + "\n".join(offenders)
