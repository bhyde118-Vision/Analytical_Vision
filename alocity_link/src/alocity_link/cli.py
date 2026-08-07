"""The command line.

``run.bat`` and the packaged ``alocity-link.exe`` both land here. Command-line flags
override the configuration for one invocation only, without editing the file:

    alocity-link --once --dry-run              safe single cycle, no writes
    alocity-link --once --dry-run --limit 5    same, first 5 net-new residents only
    alocity-link --once --live --limit 5       LIVE: creates up to 5 real users
    alocity-link --live                        LIVE: persistent loop, unbounded
    alocity-link                               whatever config.json says
"""

from __future__ import annotations

import argparse
import json
import signal
import sys
import threading
from typing import Any, Sequence

from . import APP_NAME, __version__, paths
from .config import Issue, load_config, redacted, save_config, validate, write_example_config
from .errors import AlocityLinkError, ConfigError
from .logging_setup import get_logger, setup_logging
from .schema import default_config, get_value

logger = get_logger("cli")

GREEN = "\033[92m"
RED = "\033[91m"
YELLOW = "\033[93m"
CYAN = "\033[96m"
DIM = "\033[2m"
RESET = "\033[0m"


def _colour(text: str, colour: str) -> str:
    if not sys.stdout.isatty():
        return text
    return f"{colour}{text}{RESET}"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="alocity-link",
        description=f"{APP_NAME} — resident sync and credential automation for Alocity.",
    )
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    parser.add_argument("--config", metavar="PATH", help="Use a specific config.json.")
    parser.add_argument("--home", metavar="PATH", help="Treat this folder as the installation root.")

    subparsers = parser.add_subparsers(dest="command")

    run = subparsers.add_parser("run", help="Run the sync engine (default).")
    _add_run_flags(run)

    check = subparsers.add_parser("check", help="Validate the configuration and prove connectivity.")
    check.add_argument("--offline", action="store_true", help="Skip the connectivity checks.")

    preview = subparsers.add_parser(
        "preview", help="Reconcile the waiting export and print what a live run would do. Never writes."
    )
    preview.add_argument("--limit", type=int, default=25, help="How many residents to list.")

    subparsers.add_parser("api", help="Interactive Alocity endpoint tester.")
    subparsers.add_parser(
        "verify",
        help="Self-test the whole pipeline against a built-in mock. Touches nothing real.",
    )

    livecheck = subparsers.add_parser(
        "livecheck",
        help="Prove every endpoint against the REAL Alocity account. Creates and deletes one user.",
    )
    livecheck.add_argument(
        "--email", required=True,
        help="Your own address. The test user is created at <you>+alocity-link-livecheck-<stamp>@…",
    )
    livecheck.add_argument(
        "--phone", default="",
        help="An E.164 number for the test user, e.g. +19545550100. Optional.",
    )
    livecheck.add_argument("--group-id", default=None, help="Override the configured access group.")
    livecheck.add_argument("--group-name", default=None, help="Resolve the access group by name.")
    livecheck.add_argument(
        "--read-only", action="store_true",
        help="Stop after authentication, the directory and the groups. Writes nothing.",
    )
    livecheck.add_argument(
        "--yes", action="store_true",
        help="Skip the confirmation prompt. For scripted runs.",
    )

    qr_parser = subparsers.add_parser("qr", help="Generate member-number QR credentials.")
    qr_parser.add_argument("numbers", nargs="*", help="Member numbers. Omit to read the waiting export.")
    qr_parser.add_argument("--out", help="Output folder.")

    subparsers.add_parser("gui", help="Open the desktop application.")
    subparsers.add_parser("init", help="Write config.example.json and a starter config.json.")
    subparsers.add_parser("status", help="Print the current runtime status as JSON.")
    subparsers.add_parser("config", help="Print the effective configuration with secrets masked.")

    service = subparsers.add_parser("service", help="Install and control the Windows Service.")
    service.add_argument(
        "action",
        choices=["install", "uninstall", "start", "stop", "restart", "status"],
    )

    _add_run_flags(parser)
    return parser


def _add_run_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--once", action="store_true", help="Process a single cycle, then exit.")
    parser.add_argument("--dry-run", action="store_true", help="Force dry-run for this invocation.")
    parser.add_argument("--live", action="store_true", help="Force live mode for this invocation.")
    parser.add_argument(
        "--limit", type=int, default=0, metavar="N",
        help="Cap how many net-new residents this run will create.",
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if getattr(args, "home", None):
        paths.set_app_root(args.home)
    paths.ensure_runtime_dirs()

    command = args.command or "run"

    try:
        if command == "init":
            return _command_init()
        if command == "gui":
            return _command_gui()
        if command == "status":
            return _command_status()
        if command == "service":
            return _command_service(args.action)
        if command == "verify":
            return _command_verify()

        config = load_config(getattr(args, "config", None), validate_now=False)
        issues = validate(config)
        _print_issues(issues)
        if any(issue.is_error for issue in issues):
            return 2

        setup_logging(config, console=True)

        if command == "check":
            return _command_check(config, offline=args.offline)
        if command == "livecheck":
            return _command_livecheck(config, args)
        if command == "preview":
            return _command_preview(config, limit=args.limit)
        if command == "api":
            return _command_api(config)
        if command == "qr":
            return _command_qr(config, args.numbers, args.out)
        if command == "config":
            print(json.dumps(redacted(config), indent=2))
            return 0
        return _command_run(config, args)

    except ConfigError as exc:
        print(_colour(f"Config error: {exc}", RED), file=sys.stderr)
        return 2
    except AlocityLinkError as exc:
        print(_colour(f"FAILED to start: {exc}", RED), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nInterrupted.")
        return 130


# --------------------------------------------------------------------------------------
# Commands
# --------------------------------------------------------------------------------------

def _command_livecheck(config: dict[str, Any], args: argparse.Namespace) -> int:
    """Prove every endpoint against the real account, and clean up after itself."""
    from . import connectivity, livecheck
    from .errors import TokenHeldElsewhere

    # Same rule as everywhere else: taking a token while the service holds one would break
    # whatever it is doing.
    try:
        connectivity.interactive_client(config)
    except TokenHeldElsewhere as exc:
        print(_colour(f"\n  {exc}\n", YELLOW), file=sys.stderr)
        return 1

    writes = not args.read_only
    print(f"\n{APP_NAME} {__version__} — live check against the real Alocity account\n")
    print(f"  Base URL   {get_value(config, 'alocity_api.base_url', '?')}")
    print(f"  Customer   {get_value(config, 'customer', '?')}")
    print()

    if writes:
        print(_colour("  This writes to the live account.", YELLOW))
        print("  It creates one clearly-marked test user, puts them in the access group,")
        print("  sends them a selfie invitation, issues a mobile credential, then deletes")
        print(f"  them again. The invitation really arrives at {args.email}.")
        print()
        if not args.yes:
            reply = input("  Type 'yes' to continue: ").strip().lower()
            if reply != "yes":
                print("\n  Cancelled. Nothing was sent.\n")
                return 1
            print()
    else:
        print("  Read-only: authentication, the directory and the groups. Nothing is written.\n")

    def show(step: "livecheck.Step") -> None:
        mark = _colour("OK  ", GREEN) if step.ok else _colour("FAIL", RED)
        print(f"  {mark}  {step.name:<46} {step.detail} ({step.elapsed_ms:.0f}ms)")

    result = livecheck.run(
        config,
        email=args.email,
        phone=args.phone,
        group_id=args.group_id,
        group_name=args.group_name,
        skip_writes=args.read_only,
        emit=show,
    )

    print()
    passed = sum(1 for step in result.steps if step.ok)
    summary = f"  {passed}/{len(result.steps)} steps passed — {result.requests_used} request(s) on {result.tokens_used} token(s)"
    print(_colour(summary, GREEN if result.ok else RED))

    if result.created_user_id and not result.cleaned_up:
        print()
        print(_colour(
            f"  A test user was created and NOT deleted: {result.created_user_id}\n"
            f"  Remove it from the Alocity portal, or with:\n"
            f"    AlocityLink.exe api   →  Delete user  →  {result.created_user_id}",
            YELLOW,
        ))

    print()
    if result.ok:
        print("  Every endpoint this product uses works on this account.\n")
        return 0

    for step in result.failures:
        print(_colour(f"  {step.name}: {step.detail}", RED))
    print()
    return 1


def _command_run(config: dict[str, Any], args: argparse.Namespace) -> int:
    from .scheduler import Engine
    from .status_server import start_if_enabled

    dry_run: bool | None = None
    if args.dry_run:
        dry_run = True
    if args.live:
        dry_run = False
    if args.dry_run and args.live:
        print(_colour("--dry-run and --live cannot both be given.", RED), file=sys.stderr)
        return 2

    run_once = args.once or bool(get_value(config, "execution_mode.run_once", False))

    engine = Engine(config, dry_run=dry_run, limit=args.limit, runner="console")
    status_server = start_if_enabled(config)

    stop_event = threading.Event()

    def _handle_signal(signum: int, _frame: Any) -> None:
        print("\nStopping…")
        stop_event.set()
        engine.stop()

    for name in ("SIGINT", "SIGTERM"):
        if hasattr(signal, name):
            try:
                signal.signal(getattr(signal, name), _handle_signal)
            except (ValueError, OSError):  # pragma: no cover - not always available
                pass

    try:
        with engine:
            if run_once:
                summary = engine.run_cycle(trigger="manual")
                if summary is None:
                    print("No unprocessed export was waiting; nothing to do.")
                else:
                    _print_summary(summary)
                return 0 if (summary is None or summary.ok) else 1
            engine.run_forever(stop_event)
        return 0
    finally:
        if status_server:
            status_server.stop()


def _command_check(config: dict[str, Any], *, offline: bool = False) -> int:
    from . import connectivity
    from .errors import ApiError, TokenHeldElsewhere
    from .vendor_source import source_from_config

    print(f"\n{APP_NAME} {__version__} — configuration check\n")
    print(f"  Customer       {get_value(config, 'customer', '?')}")
    print(f"  Mode           {'LIVE' if get_value(config, 'execution_mode.mode') == 'live' else 'DRY RUN'}")
    print(f"  Vendor source  {get_value(config, 'vendor_source.mode')}")
    print(f"  Timezone       {get_value(config, 'timezone')}")
    print(f"  Installation   {paths.app_root()}")
    print()

    if offline:
        print(_colour("  Configuration is valid. Connectivity checks skipped (--offline).", GREEN))
        return 0

    failures = 0

    try:
        source = source_from_config(config)
        message = source.test_connection()
        print(f"  {_colour('OK', GREEN)}    vendor source — {message}")
    except Exception as exc:
        failures += 1
        print(f"  {_colour('FAIL', RED)}  vendor source — {exc}")

    # Proving the API works must not break whatever is already using it. Alocity keeps one
    # token valid per account, so if the service is mid-cycle this stops rather than
    # quietly cutting its token away.
    try:
        client = connectivity.interactive_client(config)
    except TokenHeldElsewhere as exc:
        print(f"  {_colour('SKIP', YELLOW)}  Alocity — {exc}")
        print()
        print(_colour("  The vendor source was checked. Alocity was not.", YELLOW))
        return 1 if failures else 0

    try:
        client.ensure_authenticated()
        expiry = client.token_expires_at.isoformat() if client.token_expires_at else "unknown"
        print(f"  {_colour('OK', GREEN)}    Alocity authentication — token acquired, expires {expiry}")
    except ApiError as exc:
        failures += 1
        print(f"  {_colour('FAIL', RED)}  Alocity authentication — {exc}")
        return 1

    try:
        users = client.get_users()
        print(f"  {_colour('OK', GREEN)}    Alocity directory — {len(users)} user(s) readable")
    except ApiError as exc:
        failures += 1
        print(f"  {_colour('FAIL', RED)}  Alocity directory — {exc}")

    group_id = str(get_value(config, "group_assignment.default_group_id", "") or "")
    group_name = str(get_value(config, "group_assignment.default_group_name", "") or "")
    try:
        resolved = client.resolve_group_id(group_id=group_id or None, group_name=group_name or None)
        print(f"  {_colour('OK', GREEN)}    access group — resolved to id {resolved}")
    except ApiError as exc:
        failures += 1
        print(f"  {_colour('FAIL', RED)}  access group — {exc}")

    print()
    if failures:
        print(_colour(f"  {failures} check(s) failed.", RED))
        return 1
    print(_colour("  Everything checks out.", GREEN))
    return 0


def _command_preview(config: dict[str, Any], *, limit: int = 25) -> int:
    from .scheduler import Engine

    engine = Engine(config, dry_run=True, runner="console", publish_status=False)
    with engine:
        preview = engine.preview_cycle()

    if not preview.get("file"):
        print(preview.get("message", "Nothing to preview."))
        return 0

    result = preview["result"]
    print(f"\nPreview of {preview['file']} — nothing below has been written.\n")
    print(f"  Usable rows            {len(preview['records'])}")
    print(f"  Rows set aside         {len(preview['skipped'])}")
    print(f"  Net-new residents      {len(result.net_new)}")
    print(f"  Already provisioned    {len(result.already_provisioned)}")
    print(f"  Removal candidates     {len(result.removal_candidates)}")
    print()

    if result.net_new:
        print("  Would create:")
        for record in result.net_new[:limit]:
            print(f"    · {record.display_name:<28} {record.email:<38} {record.phone}")
        if len(result.net_new) > limit:
            print(f"    … and {len(result.net_new) - limit} more")
        print()

    if preview["skipped"]:
        print("  Set aside:")
        for row in preview["skipped"][:limit]:
            print(f"    · row {row.row_number}: {row.reason}")
        print()

    for anomaly in preview.get("anomalies", []):
        print(_colour(f"  ANOMALY  {anomaly}", YELLOW))

    return 0


def _command_api(config: dict[str, Any]) -> int:
    from .tools.api_tester import run_interactive

    return run_interactive(config)


def _command_qr(config: dict[str, Any], numbers: Sequence[str], out: str | None) -> int:
    from . import qr

    folder = out or qr.output_folder(config)

    from .credentials import describe_layout

    print(f"\n  Credential layout: {describe_layout(config)}\n")

    if numbers:
        entries = qr.entries_for(numbers, config)
        for number in numbers:
            _print_credential(number, config)
    else:
        from .scheduler import Engine
        from .vendor_source import parse_export

        engine = Engine(config, dry_run=True, runner="console", publish_status=False)
        engine.state.load()
        target = engine.find_next_file()
        if target is None:
            print("No unprocessed export is waiting, and no member numbers were given.")
            return 1
        source = engine.source
        parsed = parse_export(source.read_file(target.name), config, filename=target.name)  # type: ignore[union-attr]
        entries = qr.entries_from_records(parsed.records, config)
        if not entries:
            print(
                "No member numbers were found. Enable member_number.enabled and map a column "
                "to member_number first."
            )
            return 1

    results = qr.batch_generate(entries, folder)
    manifest = qr.export_csv(results, f"{folder}/manifest.csv")
    print(f"Wrote {len(results)} QR credential(s) to {folder}")
    print(f"Manifest: {manifest}")
    return 0


def _print_credential(member_number: str, config: dict[str, Any]) -> None:
    """Show every representation, so the right one can be checked against a reader."""
    from .credentials import CredentialError, credential_from_config

    try:
        credential = credential_from_config(member_number, config)
    except CredentialError as exc:
        print(_colour(f"    {member_number}: {exc}", RED))
        return

    print(f"    {credential.member_number}")
    print(f"      card number   {credential.card_number}")
    print(f"      hex           {credential.as_hex()}")
    print(f"      binary        {credential.as_binary()}")
    print(f"      bits used     {credential.bits_used} of {credential.bits}")
    print(f"      QR encodes    {qr_payload_preview(credential, config)}")
    print()


def qr_payload_preview(credential: Any, config: dict[str, Any]) -> str:
    return credential.payload(
        mode=str(get_value(config, "member_number.qr_payload", "member_number")),
        template=str(get_value(config, "member_number.qr_payload_template", "{member}") or "{member}"),
    )


def _command_status() -> int:
    from . import runtime

    print(json.dumps(runtime.read_status(), indent=2, default=str))
    return 0


def _command_verify() -> int:
    """Prove the installation itself works, before any real credentials exist."""
    from .selftest import Check, run_self_test, summary_line

    print(f"\n{APP_NAME} {__version__} — self-test")
    print("  A throwaway installation, a built-in mock Alocity API, and a full run through")
    print("  the pipeline. Nothing real is read or written.\n")

    def show(check: Check) -> None:
        mark = _colour("PASS", GREEN) if check.ok else _colour("FAIL", RED)
        print(f"  {mark}  {check.name:<40}{check.detail}")

    result = run_self_test(on_step=show)

    print()
    if result.ok:
        print(_colour(f"  {summary_line(result)}", GREEN))
        print("\n  Everything except your own credentials and connectivity is known good.")
        print("  Next: alocity-link check   — proves the Alocity account and the vendor feed.\n")
        return 0

    print(_colour(f"  {summary_line(result)}", RED))
    for check in result.failures:
        print(f"    · {check.name}: {check.detail}")
    print()
    return 1


def _command_init() -> int:
    example = write_example_config()
    print(f"Wrote {example}")

    target = paths.config_path()
    if target.exists():
        print(f"{target} already exists and was left alone.")
    else:
        save_config(default_config(), target, backup=False)
        print(f"Wrote a starter {target} — set alocity_api.access_key before running.")

    sample = paths.sample_data_dir()
    sample.mkdir(parents=True, exist_ok=True)
    return 0


def _command_gui() -> int:
    try:
        from .gui.main import launch
    except ImportError as exc:
        print(
            _colour(
                f"The desktop application needs PySide6, which is not available: {exc}", RED
            ),
            file=sys.stderr,
        )
        return 1
    return launch()


def _command_service(action: str) -> int:
    from .service import service_control

    result = getattr(service_control, action)()
    print(result.message)
    return 0 if result.ok else 1


# --------------------------------------------------------------------------------------
# Output helpers
# --------------------------------------------------------------------------------------

def _print_issues(issues: Sequence[Issue]) -> None:
    for issue in issues:
        colour = RED if issue.is_error else YELLOW
        label = "ERROR  " if issue.is_error else "WARNING"
        print(_colour(f"{label} {issue.path}: {issue.message}", colour), file=sys.stderr)
    if issues:
        print(file=sys.stderr)


def _print_summary(summary: Any) -> None:
    print()
    print(f"  File                   {summary.filename}")
    print(f"  Mode                   {summary.mode}")
    print(f"  Usable rows            {summary.vendor_rows - summary.skipped_rows}")
    print(f"  Rows set aside         {summary.skipped_rows}")
    print(f"  Created                {summary.new_users_created}")
    print(f"  Already provisioned    {summary.already_provisioned}")
    print(f"  Removal candidates     {summary.removal_candidates}")
    print(f"  Deleted                {summary.users_deleted}")
    print(f"  Duration               {summary.duration_seconds:.1f}s")
    if summary.errors:
        print(_colour(f"  Errors                 {len(summary.errors)}", RED))
        for error in summary.errors[:10]:
            print(f"    · {error}")
    print()


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
