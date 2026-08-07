"""A self-test that exercises the whole pipeline without touching anything real.

``alocity-link verify`` runs this. It builds a throwaway installation in a temporary
folder, starts the mock Alocity API in-process, and drives a complete dry run and a
complete live run against it — ingestion, parsing, normalization, reconciliation, user
creation, group assignment, both enrollment sweeps, idempotency, state persistence and QR
generation.

The point is a ten-second answer to "is this installation working?" on a machine where
nothing else can be tried yet: no access key, no vendor feed, no network. If this passes,
everything except the customer's own credentials and connectivity is known good.
"""

from __future__ import annotations

import shutil
import tempfile
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from . import __version__, paths
from .schema import default_config, get_value, set_value

SAMPLE_EXPORT = """member#,surname,given name,phone,alt.phone,email addr
052634,Doe,Jane,954-893-2884,305-555-0110,jane.doe@selftest.invalid
052634A,Doe,Michael,(954) 893-2885,,michael.doe@selftest.invalid
075235,Alvarez,Sofia,9545550143,954-555-0199,SOFIA.ALVAREZ@selftest.invalid
075241,Silva,Mateus,954-555-0122,,
075242,,Priya,954-555-0111,,priya@selftest.invalid
"""


def _format_offset(offset: timedelta | None) -> str:
    """"-05:00" from a UTC offset, for the timezone check's detail line."""
    if offset is None:  # pragma: no cover - a resolved zone always has one
        return "?"
    total = int(offset.total_seconds())
    sign = "-" if total < 0 else "+"
    hours, minutes = divmod(abs(total) // 60, 60)
    return f"{sign}{hours:02d}:{minutes:02d}"


@dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""


@dataclass
class SelfTestResult:
    checks: list[Check] = field(default_factory=list)
    duration_seconds: float = 0.0

    @property
    def ok(self) -> bool:
        return all(check.ok for check in self.checks)

    @property
    def failures(self) -> list[Check]:
        return [check for check in self.checks if not check.ok]


def run_self_test(*, on_step: Callable[[Check], None] | None = None) -> SelfTestResult:
    """Drive a complete pipeline against the in-process mock. Never touches real state."""
    from .config import load_config, save_config, validate
    from .qr import batch_generate
    from .scheduler import Engine
    from .tools import mock_alocity

    from .logging_setup import reset as reset_logging, setup_logging

    result = SelfTestResult()
    started = time.monotonic()
    workspace = Path(tempfile.mkdtemp(prefix="alocity-link-selftest-"))
    relocate = paths.temporary_app_root(workspace)
    server = None

    def record(name: str, ok: bool, detail: str = "") -> Check:
        check = Check(name, ok, detail)
        result.checks.append(check)
        if on_step:
            on_step(check)
        return check

    try:
        # ---- 1. workspace ---------------------------------------------------------
        relocate.__enter__()
        reset_logging()
        paths.ensure_runtime_dirs()
        (workspace / "sample_data").mkdir(exist_ok=True)
        (workspace / "sample_data" / "SELFTEST_EXPORT.csv").write_text(SAMPLE_EXPORT, encoding="utf-8")
        record("Workspace", True, str(workspace))

        # ---- 2. mock API ----------------------------------------------------------
        server = mock_alocity.serve(0, seed=4)
        port = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        record("Mock Alocity API", True, f"listening on 127.0.0.1:{port} with 4 seeded users")

        # ---- 3. configuration -----------------------------------------------------
        config = default_config()
        set_value(config, "customer", "Self test")
        set_value(config, "alocity_api.base_url", f"http://127.0.0.1:{port}/v1/integration-management")
        set_value(config, "alocity_api.access_key", "selftest-key")
        set_value(config, "vendor_source.local_folder", "./sample_data")
        set_value(config, "group_assignment.default_group_id", "")
        set_value(config, "group_assignment.default_group_name", "WI MEMBERS")
        set_value(config, "member_number.enabled", True)
        config["vendor_source"]["column_map"]["member#"] = "member_number"
        save_config(config, workspace / "config.json", backup=False)

        config = load_config(workspace / "config.json", validate_now=False)
        setup_logging(config, console=False, force=True)
        errors = [issue for issue in validate(config) if issue.is_error]
        record("Configuration", not errors,
               "valid" if not errors else "; ".join(f"{i.path}: {i.message}" for i in errors))

        # ---- 3b. the timezone database --------------------------------------------
        # Windows ships no IANA database, so a packaged build that forgot to carry one
        # resolves every zone to UTC and fires the 08:10 sweep at 04:10 local. That is
        # silent by nature: nothing errors, the times are simply wrong every day.
        from zoneinfo import ZoneInfo

        wanted = str(get_value(config, "timezone", "UTC") or "UTC")
        try:
            resolved = ZoneInfo(wanted)
            offset = datetime.now(resolved).utcoffset()
            record("Timezone database", True,
                   f"{wanted} resolved, currently UTC{_format_offset(offset)}")
        except Exception as exc:
            record("Timezone database", False,
                   f"{wanted} could not be resolved ({exc}). On Windows install the "
                   f"'tzdata' package — every schedule would otherwise run on UTC.")
        if errors:
            return result

        # ---- 4. dry run -----------------------------------------------------------
        engine = Engine(config, dry_run=True, runner="selftest", publish_status=False)
        with engine:
            record("Authentication", engine.client.is_authenticated, "bearer token acquired")

            summary = engine.run_cycle(trigger="selftest")
            record(
                "Ingestion and parsing",
                summary is not None and summary.vendor_rows == 5 and summary.skipped_rows == 2,
                f"{summary.vendor_rows - summary.skipped_rows} usable, {summary.skipped_rows} set "
                f"aside (missing email, missing surname)",
            )
            record(
                "Reconciliation",
                summary.new_users_created == 3 and summary.already_provisioned == 0,
                f"{summary.new_users_created} net-new against a directory of 4",
            )
            record(
                "Dry run wrote nothing",
                len(server.mock_state.users) == 4 and not server.mock_state.invitations,
                "the Alocity directory is untouched",
            )
            record(
                "Dry run left the export unprocessed",
                engine.find_next_file() is not None,
                "switching to live will pick the same file up",
            )

        # ---- 5. live run ----------------------------------------------------------
        config = load_config(workspace / "config.json", validate_now=False)
        engine = Engine(config, dry_run=False, runner="selftest", publish_status=False)
        with engine:
            summary = engine.run_cycle(trigger="selftest")
            record(
                "User creation",
                summary.new_users_created == 3 and len(server.mock_state.users) == 7,
                "3 residents created in Alocity",
            )
            record(
                "Access group assignment",
                len(server.mock_state.group_members.get("765", [])) == 3,
                "resolved 'WI MEMBERS' to 765 and added all 3",
            )
            record(
                "Phone normalization",
                all(str(user.get("phoneNumber", "")).startswith("+1")
                    for user in server.mock_state.users.values()
                    if "selftest.invalid" in str(user.get("email", ""))),
                "every number sent as E.164",
            )
            record("Selfie invitations", engine.run_selfie_sweep() == 3, "3 invitations requested")
            record("Mobile credentials", engine.run_credential_sweep() == 3, "3 credentials issued")
            record(
                "Sweeps run once a day",
                engine.run_selfie_sweep() == 0,
                "a second sweep the same day sends nothing",
            )

            repeat = engine.run_cycle(trigger="selftest", force=True)
            record(
                "Idempotency",
                repeat.new_users_created == 0 and repeat.already_provisioned == 3,
                "re-running the same export created nobody",
            )

            # Alocity keeps one token valid per account, so a run that takes a second one
            # has invalidated its own first. Everything above — two full cycles, both
            # sweeps, ~20 calls — must have travelled on a single token.
            record(
                "One token for the whole run",
                engine.client.token_count == 1,
                f"{engine.client.request_count} request(s) on 1 token, "
                f"reused rather than re-fetched",
            )

        # ---- 6. state -------------------------------------------------------------
        from .state_store import read_snapshot

        state = read_snapshot(workspace / "state" / "state.json")
        managed = state.get("managed_users", {})
        record(
            "State persistence",
            len(managed) == 3 and all(not entry.get("selfie_pending") for entry in managed.values()),
            "3 residents recorded, nothing left pending",
        )
        record(
            "State holds no names or phone numbers",
            "Jane" not in (workspace / "state" / "state.json").read_text(encoding="utf-8"),
            "only email, id, timestamps and flags are written",
        )

        # ---- 7. QR ----------------------------------------------------------------
        codes = batch_generate([("075235", "075235"), ("075235A", "075235A")], workspace / "exports/qr")
        record("QR generation", len(codes) == 2 and all(code.path.exists() for code in codes),
               "2 member-number codes rendered")

        # ---- 8. logging -----------------------------------------------------------
        from .logging_setup import log_path

        log = log_path(config)
        record("Logging", log.exists() and log.stat().st_size > 0,
               f"{log.stat().st_size if log.exists() else 0} bytes written")

    except Exception as exc:  # pragma: no cover - reported rather than raised
        record("Unexpected failure", False, f"{type(exc).__name__}: {exc}")
    finally:
        if server is not None:
            server.shutdown()
            server.server_close()
        # Close the log handler before the folder it points at is deleted, and put the
        # installation root back exactly as it was.
        reset_logging()
        relocate.__exit__(None, None, None)
        shutil.rmtree(workspace, ignore_errors=True)
        result.duration_seconds = time.monotonic() - started

    return result


def summary_line(result: SelfTestResult) -> str:
    passed = sum(1 for check in result.checks if check.ok)
    return (
        f"Alocity Link {__version__} self-test: {passed}/{len(result.checks)} checks passed "
        f"in {result.duration_seconds:.1f}s"
    )
