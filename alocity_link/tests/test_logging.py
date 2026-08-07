"""The log is the product's only voice when nobody is watching, so it gets tests.

Two things are checked here that used to be wrong: filters applied to every line rather
than a handful, and no two lines saying the same thing about the same event.
"""

from __future__ import annotations

import logging
import threading

import pytest

from alocity_link.logging_setup import get_logger, log_path, reset, setup_logging
from alocity_link.models import CycleSummary
from alocity_link.schema import set_value
from alocity_link.scheduler import Engine
from alocity_link.tools import mock_alocity


@pytest.fixture(autouse=True)
def fresh_logging():
    reset()
    yield
    reset()


def read_log(config) -> list[str]:
    return log_path(config).read_text(encoding="utf-8").splitlines()


# ------------------------------------------------------------------- formatting

def test_every_line_carries_a_short_component_name(config, home):
    """A filter on the logger would only reach lines logged directly on it."""
    setup_logging(config, console=False, force=True)
    get_logger("provisioning").info("from a child logger")
    get_logger().info("from the root logger")
    logging.shutdown()

    lines = read_log(config)
    assert any("provisioning   from a child logger" in line for line in lines)
    assert all("alocity_link." not in line for line in lines)


def test_the_line_shape_is_stable(config, home):
    setup_logging(config, console=False, force=True)
    get_logger("scheduler").warning("something happened")
    logging.shutdown()

    line = read_log(config)[-1]
    date, time, level, component, *rest = line.split()
    assert date.count("-") == 2 and time.count(":") == 2
    assert level == "WARNING"
    assert component == "scheduler"
    assert " ".join(rest) == "something happened"


def test_redaction_covers_child_loggers_too(config, home):
    """The setting existed before this and silently did nothing for module loggers."""
    set_value(config, "logging.redact_emails", True)
    setup_logging(config, console=False, force=True)

    get_logger("provisioning").info("Created Jane Doe <jane.doe@example.com>")
    logging.shutdown()

    body = "\n".join(read_log(config))
    assert "jane.doe@example.com" not in body
    assert "j***@example.com" in body


def test_redaction_is_off_by_default(config, home):
    setup_logging(config, console=False, force=True)
    get_logger("provisioning").info("Created Jane Doe <jane.doe@example.com>")
    logging.shutdown()

    assert "jane.doe@example.com" in "\n".join(read_log(config))


def test_the_level_setting_is_honoured(config, home):
    set_value(config, "logging.level", "WARNING")
    setup_logging(config, console=False, force=True)

    get_logger("scheduler").info("routine")
    get_logger("scheduler").warning("notable")
    logging.shutdown()

    body = "\n".join(read_log(config))
    assert "routine" not in body
    assert "notable" in body


# --------------------------------------------------------------- cycle summaries

def test_a_dry_run_summary_does_not_claim_to_have_created_anyone():
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    summary = CycleSummary(started_at=now, finished_at=now, filename="export.csv",
                           mode="dry_run", new_users_created=9)
    assert "would create 9" in summary.log_line()
    assert "created 9" not in summary.log_line().replace("would create 9", "")


def test_a_live_summary_says_created():
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    summary = CycleSummary(started_at=now, finished_at=now, filename="export.csv",
                           mode="live", new_users_created=9)
    assert "created 9" in summary.log_line()


def test_the_summary_is_prose_not_a_dictionary_dump():
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    line = CycleSummary(started_at=now, finished_at=now, filename="export.csv").log_line()
    assert "{" not in line and "'" not in line
    assert line.startswith("Cycle complete for export.csv")


def test_a_clean_cycle_does_not_mention_things_that_did_not_happen():
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    line = CycleSummary(started_at=now, finished_at=now, filename="export.csv",
                        mode="live", new_users_created=2, already_provisioned=40).log_line()
    for absent in ("removal candidate", "deleted", "set aside", "error"):
        assert absent not in line


# ------------------------------------------------------------- no duplicate lines

@pytest.fixture
def wired(config, export_file):
    server = mock_alocity.serve(0, seed=2)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    set_value(config, "alocity_api.base_url", f"http://127.0.0.1:{port}/v1/integration-management")
    yield config
    server.shutdown()
    server.server_close()


def test_one_cycle_reports_each_fact_once(wired, home):
    engine = Engine(wired, dry_run=False, runner="test", publish_status=False)
    with engine:
        engine.run_cycle(trigger="test")
    logging.shutdown()

    lines = read_log(wired)
    # date, time, level, component, then the message itself
    messages = [line.split(maxsplit=4)[-1] for line in lines if len(line.split()) > 4]

    assert sum(1 for message in messages if message.startswith("Reconciliation:")) == 1
    assert sum(1 for message in messages if message.startswith("Parsed ")) == 1
    assert sum(1 for message in messages if message.startswith("Cycle complete")) == 1
    # The count appears twice on purpose — once with the row numbers, once in the closing
    # summary someone greps for. What must not repeat is the detailed listing.
    assert sum(1 for message in messages if "(no email address)" in message) == 1


def test_one_line_per_resident_not_two(wired, home):
    """Creation and group assignment are one act; a backfill should not log both."""
    engine = Engine(wired, dry_run=False, runner="test", publish_status=False)
    with engine:
        engine.run_cycle(trigger="test")
    logging.shutdown()

    body = "\n".join(read_log(wired))
    assert body.count("Created ") == 3
    assert "Associated" not in body
    assert "group 765" in body


def test_a_preview_does_not_repeat_the_cycle_in_the_log(wired, home):
    engine = Engine(wired, dry_run=True, runner="test", publish_status=False)
    with engine:
        engine.preview_cycle()
    logging.shutdown()

    body = "\n".join(read_log(wired))
    assert "Cycle complete" not in body
    assert "Parsed " not in body           # the detail belongs to a real cycle


def test_an_idle_poll_logs_nothing(wired, home):
    """A healthy service that has nothing to do should be silent, not chatty."""
    engine = Engine(wired, dry_run=False, runner="test", publish_status=False)
    with engine:
        engine.run_cycle(trigger="test")          # consumes the only export
        before = len(read_log(wired))
        for _ in range(5):
            engine.run_cycle(trigger="poll")      # nothing waiting
        after = len(read_log(wired))

    assert after == before


# ------------------------------------------------- expected conditions are not crashes

def test_a_known_problem_reaches_the_screen_without_a_stack_trace(config, home):
    """A fresh install has no export yet. That is an ordinary state, not a defect."""
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")

    from PySide6.QtWidgets import QApplication

    from alocity_link.errors import VendorSourceError
    from alocity_link.gui.engine_bridge import Task

    app = QApplication.instance() or QApplication([])
    setup_logging(config, console=False, force=True)

    seen: list[str] = []
    task = Task(lambda: (_ for _ in ()).throw(VendorSourceError("Nothing matches *.csv")))
    task.signals.failed.connect(seen.append)
    task.run()
    app.processEvents()
    logging.shutdown()

    assert seen == ["Nothing matches *.csv"]
    assert "Traceback" not in "\n".join(read_log(config))


def test_an_unexpected_failure_still_gets_its_stack_trace(config, home):
    """The point is not to swallow bugs — only to stop ordinary states looking like them."""
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")

    from PySide6.QtWidgets import QApplication

    from alocity_link.gui.engine_bridge import Task

    app = QApplication.instance() or QApplication([])
    setup_logging(config, console=False, force=True)

    seen: list[str] = []
    task = Task(lambda: 1 / 0)
    task.signals.failed.connect(seen.append)
    task.run()
    app.processEvents()
    logging.shutdown()

    assert seen and "ZeroDivisionError" in seen[0]
    assert "Traceback" in "\n".join(read_log(config))


def test_the_pages_raise_handled_errors_for_missing_files():
    """Both screens that read the export must report, not crash, when there is none."""
    import inspect

    from alocity_link.gui.pages import mapping, tools

    for module in (mapping, tools):
        source = inspect.getsource(module)
        assert "raise RuntimeError" not in source, module.__name__
