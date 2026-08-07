"""Loading, validating and saving ``config.json``.

Fails fast, with a specific and actionable message when something required is missing or
obviously wrong — including the two configuration mistakes that were actually made during
the proof of concept: pasting the token endpoint into the base-URL field, and leaving the
access key as a placeholder.

Validation returns *issues* rather than raising immediately, so the desktop application
can show every problem at once while the command line still refuses to start on the first
error. It also means a running service can check a file that changed underneath it and
refuse a bad one without stopping.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from . import paths
from .errors import ConfigError
from .logging_setup import get_logger
from .schema import (
    INTERNAL_FIELDS,
    TIME_PATTERN,
    default_config,
    get_value,
    iter_fields,
    secret_paths,
    set_value,
)

logger = get_logger("config")

PLACEHOLDERS = {"", "REPLACE_ME", "CHANGE_ME", "TODO", "<your access key>"}

#: Timezones already complained about, so a per-cycle lookup does not fill the log.
_WARNED_TIMEZONES: set[str] = set()

ERROR = "error"
WARNING = "warning"


@dataclass(frozen=True)
class Issue:
    """One validation finding."""

    severity: str
    path: str
    message: str

    @property
    def is_error(self) -> bool:
        return self.severity == ERROR

    def __str__(self) -> str:  # pragma: no cover - formatting only
        return f"[{self.severity.upper()}] {self.path}: {self.message}"


# --------------------------------------------------------------------------------------
# Load / save
# --------------------------------------------------------------------------------------

def merge_defaults(user_config: dict[str, Any]) -> dict[str, Any]:
    """Fill in every key the user's file does not mention.

    A configuration written for an older build keeps working: new settings simply take
    their shipped default.
    """
    merged = default_config()
    _deep_update(merged, user_config)
    return merged


def _deep_update(target: dict[str, Any], source: dict[str, Any]) -> None:
    for key, value in source.items():
        if isinstance(value, dict) and isinstance(target.get(key), dict):
            _deep_update(target[key], value)
        else:
            target[key] = value


def load_config(path: str | os.PathLike[str] | None = None, *, validate_now: bool = True) -> dict[str, Any]:
    """Read config.json, merge it over the defaults, and optionally validate it."""
    config_file = Path(path) if path else paths.config_path()

    if not config_file.exists():
        example = paths.config_example_path()
        raise ConfigError(
            f"No configuration found at {config_file}. "
            + (
                f"Copy {example.name} to config.json and edit it."
                if example.exists()
                else "Run the desktop application once to create one."
            )
        )

    try:
        raw = json.loads(config_file.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise ConfigError(
            f"{config_file} is not valid JSON: line {exc.lineno}, column {exc.colno} — {exc.msg}"
        ) from exc

    if not isinstance(raw, dict):
        raise ConfigError(f"{config_file} must contain a JSON object at the top level.")

    config = merge_defaults(raw)
    config["_config_path"] = str(config_file)

    if validate_now:
        raise_on_errors(validate(config))

    return config


def save_config(
    config: dict[str, Any],
    path: str | os.PathLike[str] | None = None,
    *,
    backup: bool = True,
) -> Path:
    """Write config.json atomically, keeping a timestamped backup of the previous file."""
    config_file = Path(path) if path else paths.config_path()
    config_file.parent.mkdir(parents=True, exist_ok=True)

    if backup and config_file.exists():
        backup_dir = paths.config_backup_dir()
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        shutil.copy2(config_file, backup_dir / f"config-{stamp}.json")
        _prune_backups(backup_dir, keep=40)

    payload = {key: value for key, value in config.items() if not key.startswith("_")}
    tmp = config_file.with_suffix(config_file.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, config_file)
    return config_file


def _prune_backups(backup_dir: Path, keep: int) -> None:
    backups = sorted(backup_dir.glob("config-*.json"), reverse=True)
    for stale in backups[keep:]:
        try:
            stale.unlink()
        except OSError:  # pragma: no cover - best effort
            pass


def write_example_config(path: str | os.PathLike[str] | None = None) -> Path:
    """Write the annotated template alongside the application."""
    target = Path(path) if path else paths.config_example_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    example = default_config()
    set_value(example, "alocity_api.access_key", "REPLACE_ME")
    target.write_text(json.dumps(example, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return target


# --------------------------------------------------------------------------------------
# Validation
# --------------------------------------------------------------------------------------

def validate(config: dict[str, Any]) -> list[Issue]:
    """Check the configuration and return every problem found, worst first."""
    issues: list[Issue] = []
    add = issues.append

    _validate_types(config, add)
    _validate_api(config, add)
    _validate_schedule(config, add)
    _validate_vendor_source(config, add)
    _validate_group(config, add)
    _validate_enrollment(config, add)
    _validate_lifecycle(config, add)
    _validate_member_number(config, add)
    _validate_notifications(config, add)

    issues.sort(key=lambda issue: (0 if issue.is_error else 1, issue.path))
    return issues


def raise_on_errors(issues: Iterable[Issue]) -> None:
    """Raise :class:`ConfigError` listing every error-severity issue."""
    errors = [issue for issue in issues if issue.is_error]
    if not errors:
        return
    lines = "\n".join(f"  - {issue.path}: {issue.message}" for issue in errors)
    raise ConfigError(f"Configuration is not usable:\n{lines}")


def _validate_types(config: dict[str, Any], add) -> None:
    from .schema import BOOLEAN, INTEGER

    for field in iter_fields():
        value = get_value(config, field.path, None)
        if value is None:
            continue
        if field.kind == INTEGER:
            if isinstance(value, bool) or not isinstance(value, int):
                add(Issue(ERROR, field.path, f"must be a whole number (found {value!r})."))
                continue
            if field.minimum is not None and value < field.minimum:
                add(Issue(ERROR, field.path, f"must be at least {field.minimum} (found {value})."))
            if field.maximum is not None and value > field.maximum:
                add(Issue(ERROR, field.path, f"must be at most {field.maximum} (found {value})."))
        elif field.kind == BOOLEAN and not isinstance(value, bool):
            add(Issue(ERROR, field.path, f"must be true or false (found {value!r})."))
        elif field.choices and isinstance(value, str):
            allowed = [choice for choice, _ in field.choices]
            if value not in allowed:
                add(Issue(ERROR, field.path, f"must be one of {', '.join(allowed)} (found {value!r})."))


def _validate_api(config: dict[str, Any], add) -> None:
    base_url = str(get_value(config, "alocity_api.base_url", "") or "").strip()
    if not base_url:
        add(Issue(ERROR, "alocity_api.base_url", "is not set."))
    else:
        if base_url.rstrip("/").endswith("/accesstoken"):
            add(
                Issue(
                    ERROR,
                    "alocity_api.base_url",
                    "ends in '/accesstoken'. Use the base URL only — the application appends "
                    "endpoint paths itself.",
                )
            )
        if not base_url.startswith(("http://", "https://")):
            add(Issue(ERROR, "alocity_api.base_url", "must start with https://."))
        elif base_url.startswith("http://"):
            add(Issue(WARNING, "alocity_api.base_url", "is plain HTTP. Alocity is reached over HTTPS."))

    access_key = str(get_value(config, "alocity_api.access_key", "") or "").strip()
    if access_key in PLACEHOLDERS:
        add(
            Issue(
                ERROR,
                "alocity_api.access_key",
                "is not set. Take it from the Alocity portal under Settings -> Integration.",
            )
        )

    if not get_value(config, "alocity_api.verify_tls", True):
        add(
            Issue(
                WARNING,
                "alocity_api.verify_tls",
                "is off. Certificate verification is disabled — only acceptable against a test endpoint.",
            )
        )

    rpm = get_value(config, "alocity_api.max_requests_per_minute", 100)
    if isinstance(rpm, int) and rpm > 100:
        add(
            Issue(
                WARNING,
                "alocity_api.max_requests_per_minute",
                f"is set to {rpm}. Alocity's documented default is 100 per account — raise this "
                "only if Alocity has confirmed a higher limit.",
            )
        )


def _tz_database_missing() -> bool:
    """True when zoneinfo cannot resolve even UTC, which means there is no database."""
    try:
        ZoneInfo("UTC")
    except Exception:
        return True
    return False


def _validate_schedule(config: dict[str, Any], add) -> None:
    tz_name = str(get_value(config, "timezone", "") or "")
    if not tz_name:
        add(Issue(ERROR, "timezone", "is not set."))
    else:
        try:
            ZoneInfo(tz_name)
        except (ZoneInfoNotFoundError, ValueError, KeyError):
            # A missing database looks exactly like a mistyped zone name, and sends whoever
            # reads this hunting for a spelling error that is not there.
            if _tz_database_missing():
                add(Issue(
                    ERROR, "timezone",
                    f"'{tz_name}' cannot be resolved because this machine has no IANA "
                    f"timezone database. Windows ships none — install the 'tzdata' package "
                    f"(it is in requirements.txt).",
                ))
            else:
                add(Issue(ERROR, "timezone", f"'{tz_name}' is not a known IANA timezone name."))

    for path in (
        "scheduled_time",
        "enrollment_timing.selfie_invitation_time",
        "enrollment_timing.mobile_credential_time",
        "enrollment_timing.quiet_hours_start",
        "enrollment_timing.quiet_hours_end",
        "notifications.daily_digest_time",
        "vendor_source.expected_daily_by",
    ):
        value = get_value(config, path, None)
        if value in (None, ""):
            continue
        if not TIME_PATTERN.match(str(value)):
            add(Issue(ERROR, path, f"must be 24-hour HH:MM (found {value!r})."))


def _validate_vendor_source(config: dict[str, Any], add) -> None:
    mode = get_value(config, "vendor_source.mode", "local_folder")

    if mode == "local_folder":
        folder = get_value(config, "vendor_source.local_folder", "")
        if not folder:
            add(Issue(ERROR, "vendor_source.local_folder", "is not set."))
        elif not paths.resolve_under_root(folder).exists():
            add(
                Issue(
                    WARNING,
                    "vendor_source.local_folder",
                    f"does not exist yet ({paths.resolve_under_root(folder)}). It will be created on first use.",
                )
            )
    else:
        for key, label in (("host", "host"), ("username", "username")):
            if not str(get_value(config, f"vendor_source.ftp.{key}", "") or "").strip():
                add(Issue(ERROR, f"vendor_source.ftp.{key}", f"is required for {mode} mode."))
        password = str(get_value(config, "vendor_source.ftp.password", "") or "")
        key_path = str(get_value(config, "vendor_source.ftp.private_key_path", "") or "")
        if not password and not (mode == "sftp" and key_path):
            add(Issue(ERROR, "vendor_source.ftp.password", f"is required for {mode} mode."))
        if mode == "ftp":
            add(
                Issue(
                    WARNING,
                    "vendor_source.mode",
                    "is plain FTP — credentials and resident data cross the network unencrypted. "
                    "Prefer FTPS or SFTP if the vendor offers either.",
                )
            )

    column_map = get_value(config, "vendor_source.column_map", {})
    if not isinstance(column_map, dict) or not column_map:
        add(Issue(ERROR, "vendor_source.column_map", "is empty — no vendor column can be read."))
        return

    mapped = {str(value).strip().lower() for value in column_map.values()}
    for required in INTERNAL_FIELDS:
        if required not in mapped:
            add(
                Issue(
                    ERROR,
                    "vendor_source.column_map",
                    f"has no vendor column mapped to '{required}'. Every resident needs a "
                    f"first name, last name, email address and phone number.",
                )
            )

    known = set(INTERNAL_FIELDS) | {"member_number"}
    for header, internal in column_map.items():
        if str(internal).strip().lower() not in known:
            add(
                Issue(
                    WARNING,
                    "vendor_source.column_map",
                    f"column '{header}' maps to unknown internal field '{internal}' — it will be ignored.",
                )
            )


def _validate_group(config: dict[str, Any], add) -> None:
    group_id = get_value(config, "group_assignment.default_group_id", "")
    group_name = get_value(config, "group_assignment.default_group_name", "")
    if not str(group_id or "").strip() and not str(group_name or "").strip():
        add(
            Issue(
                ERROR,
                "group_assignment",
                "needs either a group ID or a group name. Residents created without a group "
                "have no access at all.",
            )
        )


def _validate_enrollment(config: dict[str, Any], add) -> None:
    by_email = bool(get_value(config, "enrollment_timing.send_selfie_by_email", True))
    by_text = bool(get_value(config, "enrollment_timing.send_selfie_by_text", True))
    if not by_email and not by_text:
        add(
            Issue(
                ERROR,
                "enrollment_timing",
                "has both delivery channels off. Alocity rejects a selfie invitation with neither.",
            )
        )


def _validate_lifecycle(config: dict[str, Any], add) -> None:
    if not get_value(config, "user_lifecycle.enable_delete_user", False):
        return

    add(
        Issue(
            WARNING,
            "user_lifecycle.enable_delete_user",
            "is ON — residents missing from an export will be deleted in live mode. "
            "A truncated export is the realistic risk, not a genuine move-out.",
        )
    )
    if not get_value(config, "user_lifecycle.only_delete_managed_users", True):
        add(
            Issue(
                WARNING,
                "user_lifecycle.only_delete_managed_users",
                "is OFF while deletion is enabled — staff and administrator accounts missing "
                "from the export become deletion candidates.",
            )
        )


def _validate_member_number(config: dict[str, Any], add) -> None:
    if not get_value(config, "member_number.enabled", False):
        return

    column_map = get_value(config, "vendor_source.column_map", {}) or {}
    mapped = {str(value).strip().lower() for value in column_map.values()}
    # Not an error, and deliberately so. The setting means "read the member number if the
    # export carries one", and it is on by default because a number not captured today
    # cannot be backfilled later without re-processing every export. Treating it as an
    # error would make the shipped configuration refuse to start on a fresh installation,
    # which has no column mapping at all yet.
    #
    # Silent in that fresh case, too: an unmapped export is already reported on its own,
    # and repeating it here would just be noise on a first run.
    if column_map and "member_number" not in mapped:
        add(
            Issue(
                WARNING,
                "member_number.enabled",
                "is on, but no vendor column maps to 'member_number', so no member numbers "
                "are being captured. Map one in the column mapping to start recording them "
                "— they cannot be recovered for residents already created.",
            )
        )

    pattern = str(get_value(config, "member_number.pattern", "") or "")
    if pattern:
        try:
            re.compile(pattern)
        except re.error as exc:
            add(Issue(ERROR, "member_number.pattern", f"is not a valid regular expression: {exc}."))


def _validate_notifications(config: dict[str, Any], add) -> None:
    if not get_value(config, "notifications.enabled", False):
        return

    webhook = str(get_value(config, "notifications.webhook_url", "") or "").strip()
    smtp_host = str(get_value(config, "notifications.smtp.host", "") or "").strip()
    recipients = get_value(config, "notifications.smtp.recipients", []) or []

    if not webhook and not smtp_host:
        add(
            Issue(
                ERROR,
                "notifications.enabled",
                "is on but neither a webhook URL nor an SMTP host is configured.",
            )
        )
    if smtp_host and not recipients:
        add(Issue(ERROR, "notifications.smtp.recipients", "is empty, so no email can be delivered."))
    if smtp_host and not str(get_value(config, "notifications.smtp.from_address", "") or "").strip():
        add(Issue(ERROR, "notifications.smtp.from_address", "is required when SMTP is configured."))


# --------------------------------------------------------------------------------------
# Presentation helpers
# --------------------------------------------------------------------------------------

def flatten(config: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    """Every leaf value by dotted path — used to say exactly what changed on a reload."""
    flat: dict[str, Any] = {}
    for key, value in config.items():
        if key.startswith("_"):
            continue
        path = f"{prefix}{key}"
        if isinstance(value, dict) and value and all(isinstance(k, str) for k in value):
            # Column maps are edited as a unit; report them as one change, not many.
            if path.endswith("column_map"):
                flat[path] = json.dumps(value, sort_keys=True)
            else:
                flat.update(flatten(value, f"{path}."))
        else:
            flat[path] = json.dumps(value, sort_keys=True) if isinstance(value, (list, dict)) else value
    return flat


def diff(before: dict[str, Any], after: dict[str, Any]) -> list[tuple[str, Any, Any]]:
    """``(path, old, new)`` for every setting that changed, secrets masked."""
    old_flat = flatten(before)
    new_flat = flatten(after)
    secrets = set(secret_paths())

    changes: list[tuple[str, Any, Any]] = []
    for path in sorted(set(old_flat) | set(new_flat)):
        old_value = old_flat.get(path)
        new_value = new_flat.get(path)
        if old_value == new_value:
            continue
        if path in secrets:
            changes.append((path, "•••", "••• (changed)"))
        else:
            changes.append((path, old_value, new_value))
    return changes


def describe_changes(changes: list[tuple[str, Any, Any]], limit: int = 8) -> str:
    """A one-line summary suitable for the log and the activity feed."""
    if not changes:
        return "no settings changed"
    shown = ", ".join(f"{path}: {old!r} -> {new!r}" for path, old, new in changes[:limit])
    if len(changes) > limit:
        shown += f", and {len(changes) - limit} more"
    return shown


def config_mtime(path: str | os.PathLike[str] | None = None) -> float:
    """The configuration file's modification time, or 0 when it is not there."""
    target = Path(path) if path else paths.config_path()
    try:
        return target.stat().st_mtime
    except OSError:
        return 0.0


def redacted(config: dict[str, Any]) -> dict[str, Any]:
    """A copy safe to log, display in a screenshot, or attach to a support ticket."""
    clone = json.loads(json.dumps({k: v for k, v in config.items() if not k.startswith("_")}))
    for path in secret_paths():
        value = get_value(clone, path, None)
        if value:
            set_value(clone, path, mask_secret(str(value)))
    return clone


def mask_secret(value: str) -> str:
    if not value:
        return ""
    if len(value) <= 8:
        return "•" * len(value)
    return f"{value[:3]}{'•' * 8}{value[-3:]}"


def is_live(config: dict[str, Any]) -> bool:
    return str(get_value(config, "execution_mode.mode", "dry_run")).lower() == "live"


def tz(config: dict[str, Any]) -> Any:
    """The configured timezone, falling back to UTC rather than crashing a running service.

    The fallback says so, loudly and once. Every schedule in the product is evaluated in
    this zone, so a silent drop to UTC does not look like a fault — it looks like the
    08:10 selfie sweep going out at 04:10 in Florida, every day, until somebody notices.
    """
    name = str(get_value(config, "timezone", "UTC") or "UTC")
    try:
        return ZoneInfo(name)
    except Exception as exc:
        if name not in _WARNED_TIMEZONES:
            _WARNED_TIMEZONES.add(name)
            logger.error(
                "Timezone '%s' could not be resolved (%s). Falling back to UTC, so every "
                "schedule will fire at the wrong local time. On Windows this means the "
                "'tzdata' package is missing — reinstall from requirements.txt.",
                name, exc,
            )
        return timezone.utc


def customer_name(config: dict[str, Any]) -> str:
    return str(get_value(config, "customer", "") or "Alocity")
