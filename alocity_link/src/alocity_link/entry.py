"""One executable, three jobs.

``AlocityLink.exe`` is the only binary the product ships. What it does depends on how it
was started:

===========================  =================================================
``AlocityLink.exe``          opens the desktop application
``AlocityLink.exe --service``  runs the Windows Service body for the SCM
``AlocityLink.exe check``    …and every other subcommand, on the command line
===========================  =================================================

The alternative — a separate .exe per job — meant three binaries to copy, three things to
explain, and three chances to run the wrong one. It also meant the folder could be
half-updated. One binary cannot be.

**The console problem.** A Windows executable is built either windowed or console, and the
choice is baked into the file. Windowed is right for a desktop application: double-clicking
it must not flash up a black box. But a windowed process starts detached from the terminal
that launched it, so ``AlocityLink.exe check`` would print into nowhere.

So the binary is windowed, and reattaches to the parent console when it is being used as a
command line. That gives both: no console when double-clicked, real output when run from
PowerShell.
"""

from __future__ import annotations

import sys

#: Started by the Service Control Manager rather than by a person.
SERVICE_FLAG = "--service"


def attach_parent_console() -> bool:
    """Reconnect stdout/stderr to the terminal that launched us, on Windows.

    A windowed build has no console of its own. ``AttachConsole(ATTACH_PARENT_PROCESS)``
    borrows the one it was launched from, which is what makes the command line usable from
    the same binary that opens the window.

    Returns True when a console was attached. False everywhere it is neither possible nor
    needed — a non-Windows platform, a build that already has a console, or a launch with
    no parent terminal (double-clicked). In every one of those cases the standard streams
    are already correct and nothing needs doing.
    """
    if sys.platform != "win32":
        return False

    try:
        import ctypes

        attach_parent = -1
        if not ctypes.windll.kernel32.AttachConsole(attach_parent):
            return False

        # Re-open the standard streams onto the console we just borrowed. Without this the
        # handles still point at the void the windowed process started with.
        for name, stream, mode in (
            ("stdin", sys.stdin, "r"),
            ("stdout", sys.stdout, "w"),
            ("stderr", sys.stderr, "w"),
        ):
            device = "CONIN$" if name == "stdin" else "CONOUT$"
            try:
                setattr(sys, name, open(device, mode, encoding="utf-8", errors="replace"))
            except OSError:
                # One stream failing is not worth losing the other two over.
                if stream is None:  # pragma: no cover - defensive
                    pass
        return True
    except Exception:  # pragma: no cover - any failure here just means no console
        return False


def classify(argv: list[str]) -> str:
    """What this invocation is: ``"service"``, ``"gui"`` or ``"cli"``.

    Kept separate from :func:`main` so the routing can be tested without starting a Qt
    application or a service dispatcher.
    """
    arguments = argv[1:]

    if SERVICE_FLAG in arguments:
        return "service"

    # pywin32 hands the service body its own verbs when the SCM or an installer drives it.
    if arguments and arguments[0] in ("start", "stop", "install", "remove", "update", "debug"):
        # ...but only when they are not our own subcommands. ``service`` is ours; these are
        # pywin32's, and only reach us from an SCM-driven launch.
        return "service"

    if not arguments:
        return "gui"

    return "cli"


def main(argv: list[str] | None = None) -> int:
    """Route one invocation to the window, the service, or the command line."""
    argv = list(sys.argv if argv is None else argv)
    kind = classify(argv)

    if kind == "service":
        from .service.windows_service import main as service_main

        # Drop our own flag; pywin32 parses what is left.
        return service_main([argv[0], *[a for a in argv[1:] if a != SERVICE_FLAG]])

    if kind == "gui":
        from .gui.main import launch

        return launch()

    attach_parent_console()
    from .cli import main as cli_main

    return cli_main(argv[1:])
