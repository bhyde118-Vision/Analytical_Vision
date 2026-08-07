"""One executable, three jobs — the routing that decides which.

AlocityLink.exe is the whole product. Getting this wrong is not a subtle bug: a
misclassified launch either opens a window when the Service Control Manager wanted a
service, or runs a service dispatcher when somebody typed a command. Both look like the
application is broken rather than like a routing mistake, so every case is pinned here.
"""

from __future__ import annotations

import pytest

from alocity_link import entry


def classify(*arguments: str) -> str:
    return entry.classify(["AlocityLink.exe", *arguments])


# ------------------------------------------------------------------------ the window

def test_no_arguments_opens_the_window():
    """Double-clicking the executable is the commonest thing anyone does with it."""
    assert classify() == "gui"


# ----------------------------------------------------------------------- the service

def test_the_service_flag_runs_the_service_body():
    assert classify("--service") == "service"


def test_the_service_flag_is_found_wherever_it_sits():
    """The SCM builds the command line, not us, so position is not ours to assume."""
    assert classify("--home", "C:/AlocityLink", "--service") == "service"


@pytest.mark.parametrize("verb", ["start", "stop", "install", "remove", "update", "debug"])
def test_pywin32s_own_verbs_reach_the_service_body(verb):
    assert classify(verb) == "service"


# -------------------------------------------------------------------- the command line

@pytest.mark.parametrize(
    "arguments",
    [
        ("verify",),
        ("check",),
        ("livecheck", "--email", "me@example.com"),
        ("preview",),
        ("init",),
        ("status",),
        ("qr", "075235"),
        ("--once", "--dry-run"),
        ("--live",),
        ("--version",),
    ],
)
def test_subcommands_and_flags_run_the_command_line(arguments):
    assert classify(*arguments) == "cli"


def test_our_own_service_subcommand_is_not_the_service_body():
    """`AlocityLink.exe service install` is ours; bare `install` is pywin32's."""
    assert classify("service", "install") == "cli"
    assert classify("service", "status") == "cli"


def test_the_gui_subcommand_still_goes_through_the_command_line():
    """It ends up opening the window, but by the route that parses arguments first."""
    assert classify("gui") == "cli"


# --------------------------------------------------------------------- the console shim

def test_attaching_a_console_is_a_no_op_off_windows():
    """It must never raise: every command-line run calls it before doing anything."""
    assert entry.attach_parent_console() is False


def test_the_service_flag_is_stripped_before_pywin32_sees_it(monkeypatch):
    """pywin32 parses what is left, and does not know what --service means."""
    seen: list[list[str]] = []

    def fake_service_main(argv):
        seen.append(list(argv))
        return 0

    import alocity_link.service.windows_service as windows_service

    monkeypatch.setattr(windows_service, "main", fake_service_main)
    assert entry.main(["AlocityLink.exe", "--service"]) == 0
    assert seen == [["AlocityLink.exe"]]


def test_the_command_line_receives_its_arguments_without_the_program_name(monkeypatch):
    seen: list[list[str]] = []

    def fake_cli_main(argv):
        seen.append(list(argv))
        return 0

    import alocity_link.cli as cli

    monkeypatch.setattr(cli, "main", fake_cli_main)
    assert entry.main(["AlocityLink.exe", "check", "--offline"]) == 0
    assert seen == [["check", "--offline"]]


def test_the_window_is_launched_with_no_arguments_at_all(monkeypatch):
    called: list[bool] = []

    import alocity_link.gui.main as gui_main

    monkeypatch.setattr(gui_main, "launch", lambda: called.append(True) or 0)
    assert entry.main(["AlocityLink.exe"]) == 0
    assert called == [True]
