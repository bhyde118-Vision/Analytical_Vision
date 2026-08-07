"""Render every screen of the desktop application into ``docs/screenshots``.

Documentation that shows the wrong version of a screen is worse than none, so the
screenshots are generated rather than taken by hand. Run this after changing anything the
interface displays and commit whatever changed:

    python docs/capture_screenshots.py

Everything is seeded into a throwaway installation root that is deleted at the end — no
real ``config.json``, state file, log or history is touched, and nothing reaches the real
Alocity API. The Alocity side is the in-process mock, so the API console screenshot shows
a genuine request and response rather than a mock-up.

On Linux this needs the offscreen Qt platform, which the script sets for itself.
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
SHOTS = ROOT / "docs" / "screenshots"
sys.path.insert(0, str(ROOT / "src"))

#: Taller than a laptop screen on purpose — a documentation screenshot should show a
#: whole page rather than the top of one.
WINDOW = (1400, 1180)

#: The export the screenshots are taken against. Deliberately imperfect, one row per skip
#: rule — no surname, no email address, an unusable phone number — so the screens whose job
#: is to report set-aside rows have something real to report.
EXPORT = """member#,surname,given name,phone,alt.phone,email addr
052634,Doe,Jane,954-893-2884,305-555-0110,jane.doe@example.com
052634A,Doe,Michael,(954) 893-2885,,michael.doe@example.com
075235,Alvarez,Sofia,9545550143,954-555-0199,SOFIA.ALVAREZ@example.com
075241,Silva,Mateus,954-555-0122,,mateus.silva@example.com
075242,,Priya,954-555-0111,,priya.raman@example.com
075243,Weber,Hans,954-555-0100,,hans.weber@example.com
075244,Kovac,Anna,954-555-0166,,anna.kovac@example.com
075245,Marchetti,Leo,954-555-0177,,leo.marchetti@example.com
075246,Tanaka,Yuki,954-555-0188,,yuki.tanaka@example.com
075247,Okonkwo,Daniel,954-555-0144,,d.okonkwo@example.com
075248,Castillo,Rosa,954-555-0155,,
075249,Nguyen,Bao,555-0100,,bao.nguyen@example.com
"""

#: ``(local part, display name, state)`` — the residents the real cycle creates, and how
#: each one is left afterwards. Priya, Rosa and Bao are absent on purpose: their rows are
#: the ones the parser sets aside.
RESIDENTS = [
    ("jane.doe", "Jane Doe", "done"),
    ("michael.doe", "Michael Doe", "done"),
    ("sofia.alvarez", "Sofia Alvarez", "done"),
    ("mateus.silva", "Mateus Silva", "done"),
    ("hans.weber", "Hans Weber", "done"),
    ("anna.kovac", "Anna Kovac", "partial"),
    ("leo.marchetti", "Leo Marchetti", "partial"),
    ("yuki.tanaka", "Yuki Tanaka", "partial"),
    ("d.okonkwo", "Daniel Okonkwo", "failed"),
]


# --------------------------------------------------------------------------------------
# Seeding
# --------------------------------------------------------------------------------------

def seed_config(home: Path) -> dict:
    from alocity_link.config import save_config
    from alocity_link.schema import default_config, set_value

    config = default_config()
    for path, value in (
        ("customer", "Williams Island"),
        ("site_reference", "WI-TOWER-1"),
        ("alocity_api.access_key", "wi-live-access-key-0f7a2c"),
        ("vendor_source.mode", "ftp"),
        ("vendor_source.ftp.host", "ftp.jonas-club.example.com"),
        ("vendor_source.ftp.username", "williamsisland"),
        ("vendor_source.ftp.password", "not-a-real-password"),
        ("vendor_source.ftp.watch_folder", "/exports/daily"),
        ("vendor_source.local_folder", "./sample_data"),
        ("vendor_source.file_pattern", "WI_EXPORT_*.csv"),
        ("vendor_source.expected_daily_by", "03:00"),
        ("vendor_source.column_map", {
            "given name": "first_name",
            "surname": "last_name",
            "email addr": "email",
            "phone": "phone",
            "member#": "member_number",
        }),
        ("group_assignment.default_group_id", "765"),
        ("group_assignment.default_group_name", "WI MEMBERS"),
        ("state_file", "./state/state.json"),
        ("notifications.enabled", True),
        ("notifications.webhook_url", "https://example.webhook.office.com/webhookb2/…"),
    ):
        set_value(config, path, value)

    save_config(config, home / "config.json", backup=False)
    # A second save leaves a backup behind, so the Backups panel is not empty.
    save_config(config, home / "config.json")
    return config


def seed_export(home: Path) -> None:
    folder = home / "sample_data"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "WI_EXPORT_20260807.csv").write_text(EXPORT, encoding="utf-8")


def run_a_real_cycle(config: dict) -> dict:
    """Do the work for real against the mock, and keep the resulting status.

    Hand-written fixtures drift away from what the product actually produces. Running a
    genuine cycle means the state file, the run history, the log and every number on the
    dashboard are whatever this build really writes — so a screenshot cannot quietly
    describe a version of the software that no longer exists.
    """
    from alocity_link.scheduler import Engine

    engine = Engine(config, dry_run=False, runner="service", publish_status=True)
    with engine:
        engine.run_cycle(trigger="new_file")
        engine.run_selfie_sweep(force=True)
        engine.run_credential_sweep(force=True)
        status = engine.status()
    return status


def vary_the_states(home: Path) -> None:
    """Leave three residents mid-enrollment and one failed.

    A real installation is never uniformly green, and the screens whose whole job is to
    surface the exceptions have nothing to show if it is.
    """
    from alocity_link.state_store import StateStore

    store = StateStore(home / "state" / "state.json")
    store.load()
    for stem, name, state in RESIDENTS:
        entry = store.get_managed(f"{stem}@example.com")
        if entry is None:
            continue
        if state == "partial":
            entry.credential_pending = True
            entry.credential_issued_at = None
        elif state == "failed":
            entry.credential_pending = True
            entry.last_error = "error_user_not_updated — Create Mobile Credential was refused"
            store.record_bad_user_id(
                entry.user_id,
                f"{name}'s record was resurrected by a delete; credentials always refuse",
            )
        store.update_managed(entry)
    store.save()


def seed_history(home: Path) -> None:
    """Thirty days of cycles, so the chart and the timeline are not empty."""
    import random

    from alocity_link.history import History
    from alocity_link.models import CycleSummary

    random.seed(7)
    history = History()
    now = datetime.now(timezone.utc)

    for day in range(29, -1, -1):
        started = now - timedelta(days=day, hours=1)
        created = random.choice([0, 0, 1, 2, 3, 4, 6, 9])
        history.record_cycle(CycleSummary(
            started_at=started,
            finished_at=started + timedelta(seconds=random.randint(4, 40)),
            filename=f"WI_EXPORT_{(now - timedelta(days=day)):%Y%m%d}.csv",
            mode="live",
            trigger="new_file",
            vendor_rows=random.randint(430, 452),
            skipped_rows=random.choice([0, 1, 2]),
            new_users_created=created,
            already_provisioned=random.randint(400, 440),
            invitations_sent=created,
            credentials_issued=created,
        ))


def publish_heartbeat(status: dict) -> None:
    """Leave a fresh heartbeat behind, showing a backfill part-way through.

    The engine is closed by the time the screenshots are taken, but every screen that
    reports on it reads the heartbeat file rather than the engine object — so writing one
    is enough to photograph the application exactly as it looks while the Windows Service
    is working, with no service installed on this machine.
    """
    from alocity_link import runtime

    status = dict(status)
    status["state"] = runtime.STATE_WORKING
    status["activity"] = "provisioning 21 resident(s)"
    status["progress"] = {
        "phase": "creating", "done": 11, "total": 21,
        "observed_calls_per_minute": 94.0, "eta_seconds": 780.0,
    }
    api = dict(status.get("api") or {})
    api.update(requests_this_run=22, rate_used_last_minute=94, rate_limit=100)
    status["api"] = api

    # Recount from the state file rather than trusting the snapshot: the residents left
    # mid-enrollment were set that way after the engine had already reported.
    from alocity_link.state_store import managed_summary, read_snapshot

    status["counters"] = {**status.get("counters", {}), **managed_summary(read_snapshot())}
    runtime.write_status(status)


def _ago(**kwargs) -> str:
    return (datetime.now(timezone.utc) - timedelta(**kwargs)).isoformat(timespec="seconds")


# --------------------------------------------------------------------------------------
# Capture
# --------------------------------------------------------------------------------------

def settle(app, rounds: int = 25) -> None:
    for _ in range(rounds):
        app.processEvents()
        time.sleep(0.01)


def grab(app, widget, name: str) -> None:
    settle(app)
    target = SHOTS / f"{name}.png"
    widget.grab().save(str(target))
    print(f"  {target.relative_to(ROOT)}")


def capture_pages(app, window, context) -> None:
    from alocity_link.gui.main import PAGES, page_index

    names = {
        "Dashboard": "01-dashboard",
        "Live transfer": "02-live-transfer",
        "Service": "03-service",
        "Residents": "04-residents",
        "Vendor feed": "05-vendor-feed",
        "Column mapping": "07-column-mapping",
        "Settings": "08-settings",
        "Logs": "11-logs",
        "API console": "12-api-console",
        "Tools": "13-tools-qr-credentials",
        "About": "15-about",
    }

    for _group, title, _cls in PAGES:
        index = page_index(title)
        window._select_page(index)
        page = window._pages[index]
        prepare(app, title, page, context)
        grab(app, window, names[title])

        if title == "Settings":
            page.tabs.setCurrentIndex(1)
            grab(app, window, "09-settings-raw-json")
            page.tabs.setCurrentIndex(2)
            grab(app, window, "10-settings-backups-and-tests")
            page.tabs.setCurrentIndex(0)
        elif title == "Tools":
            page.tabs.setCurrentIndex(1)
            grab(app, window, "14-tools-maintenance")
            page.tabs.setCurrentIndex(0)
        elif title == "Vendor feed":
            # The same screen in FTP mode: the connection fields the local-folder view
            # hides are the ones a real deployment actually fills in.
            from alocity_link.schema import set_value

            set_value(context.config, "vendor_source.mode", "ftp")
            page.load()
            settle(app, 30)
            grab(app, window, "06-vendor-feed-ftp")
            set_value(context.config, "vendor_source.mode", "local_folder")
            page.load()


def prepare(app, title: str, page, context) -> None:
    """Put a screen into the state worth photographing before it is grabbed."""
    if title == "Live transfer":
        page._export_emails = [
            (f"{stem}@example.com", name) for stem, name in (
                ("rosa.castillo", "Rosa Castillo"), ("carla.mendes", "Carla Mendes"),
                ("peter.novak", "Peter Novak"), ("aisha.rahman", "Aisha Rahman"),
                ("tom.lindqvist", "Tom Lindqvist"), ("grace.oyelaran", "Grace Oyelaran"),
                ("ines.duarte", "Ines Duarte"), ("victor.hsu", "Victor Hsu"),
                ("nadia.petrova", "Nadia Petrova"), ("sam.whitaker", "Sam Whitaker"),
            )
        ]
        page.reload()
        page.on_status({
            "state": "working",
            "progress": {"phase": "creating", "done": 11, "total": 21,
                         "observed_calls_per_minute": 94.0, "eta_seconds": 780.0},
            "api": {"rate_limit": 100, "requests_this_run": 22, "rate_used_last_minute": 94},
        })
    elif title == "Column mapping":
        page.read_export()
        settle(app, 120)
    elif title == "Vendor feed":
        page.list_files()
        settle(app, 120)
    elif title == "Residents":
        page.reload()
        page._load_directory()           # fills in the names from Alocity
        settle(app, 150)
        page.table.selectRow(1)          # the resident whose credential was refused
    elif title == "Logs":
        page.reload_files()
        page.reload_current()
    elif title == "Tools":
        page.number_input.setText("075235A")
        settle(app, 40)
    elif title == "Settings":
        # Enrollment windows rather than the one-field first section: it shows a time
        # picker, a switch and a dependent field all at once.
        page.section_list.setCurrentRow(5)
    elif title == "API console":
        page.endpoint.setCurrentIndex(3)          # Get groups — read-only, so it just runs
        page._send()
        settle(app, 200)


def capture_wizard(app, context) -> None:
    from alocity_link.gui.pages.setup_wizard import SetupWizard

    names = (
        "16-setup-wizard-welcome",
        "17-setup-wizard-alocity",
        "18-setup-wizard-access-group",
        "19-setup-wizard-vendor-feed",
        "20-setup-wizard-schedule",
        "21-setup-wizard-review",
    )
    #: Each step tests its own connection, so the shots show the result rather than an
    #: empty panel and "Not tested yet."
    actions = {1: "_test_alocity", 2: "_load_groups", 3: "_test_vendor"}

    wizard = SetupWizard(context)
    wizard.resize(960, 760)
    wizard.show()
    for index, name in enumerate(names):
        wizard._go_to(index)
        action = actions.get(index)
        if action:
            getattr(wizard, action)()
            settle(app, 150)
        grab(app, wizard, name)
    wizard.close()


def main() -> int:
    home = Path(tempfile.mkdtemp(prefix="alocity-shots-"))

    from alocity_link import paths

    paths.set_app_root(home)
    paths.ensure_runtime_dirs()

    server = None
    try:
        from alocity_link.schema import set_value
        from alocity_link.tools import mock_alocity

        server = mock_alocity.serve(0, seed=3)
        port = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()

        from alocity_link.config import save_config
        from alocity_link.logging_setup import setup_logging

        seed_export(home)
        config = seed_config(home)
        set_value(config, "alocity_api.base_url",
                  f"http://127.0.0.1:{port}/v1/integration-management")
        # The feed screens list real files, so the transport points at the seeded folder
        # while the FTP details stay on screen where they belong.
        set_value(config, "vendor_source.mode", "local_folder")
        set_value(config, "execution_mode.mode", "live")
        save_config(config, home / "config.json", backup=False)
        setup_logging(config, console=False, force=True)

        print("Running a real cycle against the mock Alocity API…")
        status = run_a_real_cycle(config)
        vary_the_states(home)
        seed_history(home)
        publish_heartbeat(status)

        from PySide6.QtWidgets import QApplication

        from alocity_link.gui.context import AppContext
        from alocity_link.gui.main import MainWindow, page_index
        from alocity_link.gui.theme import base_font, stylesheet

        app = QApplication.instance() or QApplication([])
        app.setFont(base_font(10))
        app.setStyleSheet(stylesheet("dark"))

        SHOTS.mkdir(parents=True, exist_ok=True)
        context = AppContext(config, home / "config.json")
        window = MainWindow(context)
        window.resize(*WINDOW)
        window.show()
        context.monitor.start()          # the heartbeat and the event journal
        context.connections.start()      # the three connection lights
        settle(app, 400)                 # long enough for the journal's slower poll

        print("Screens:")
        capture_pages(app, window, context)

        print("Setup wizard:")
        capture_wizard(app, context)

        print("Light theme:")
        # Switched through the application's own path rather than by setting the
        # stylesheet here, so the shot shows what a user's theme change produces.
        set_value(context.config, "ui.theme", "light")
        window._apply_theme("light")
        window._select_page(page_index("Dashboard"))
        grab(app, window, "22-dashboard-light")

        window.close()
        return 0
    finally:
        if server is not None:
            server.shutdown()
            server.server_close()
        from alocity_link.logging_setup import reset

        reset()
        paths.set_app_root(None)
        shutil.rmtree(home, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
