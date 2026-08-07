"""Configuration: defaults, merging, validation and the round trip through disk."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest

from alocity_link.config import (
    ERROR,
    WARNING,
    load_config,
    merge_defaults,
    redacted,
    save_config,
    validate,
    write_example_config,
)
from alocity_link.errors import ConfigError
from alocity_link.schema import default_config, get_value, iter_fields, set_value


def errors(config) -> list[str]:
    return [issue.path for issue in validate(config) if issue.severity == ERROR]


def warnings(config) -> list[str]:
    return [issue.path for issue in validate(config) if issue.severity == WARNING]


def test_defaults_cover_every_schema_field():
    config = default_config()
    for field in iter_fields():
        assert get_value(config, field.path, "__missing__") != "__missing__", field.path


def test_shipped_defaults_are_safe():
    config = default_config()
    assert get_value(config, "execution_mode.mode") == "dry_run"
    assert get_value(config, "user_lifecycle.enable_delete_user") is False
    assert get_value(config, "user_lifecycle.only_delete_managed_users") is True


def test_merge_keeps_user_values_and_fills_new_keys():
    merged = merge_defaults({"customer": "Somewhere Else", "logging": {"level": "DEBUG"}})
    assert merged["customer"] == "Somewhere Else"
    assert merged["logging"]["level"] == "DEBUG"
    assert merged["logging"]["backup_count"] == 5
    assert get_value(merged, "enrollment_timing.selfie_invitation_time") == "08:10"


def test_valid_config_has_no_errors(config):
    assert errors(config) == []


def test_missing_access_key_is_an_error(config):
    set_value(config, "alocity_api.access_key", "REPLACE_ME")
    assert "alocity_api.access_key" in errors(config)


def test_base_url_with_token_path_is_rejected(config):
    """The one configuration mistake that was actually made during the POC."""
    set_value(config, "alocity_api.base_url",
              "https://api.alocity.com/v1/integration-management/accesstoken")
    issues = [issue for issue in validate(config) if issue.path == "alocity_api.base_url"]
    assert issues and "accesstoken" in issues[0].message


def test_group_must_be_configured_somehow(config):
    set_value(config, "group_assignment.default_group_id", "")
    set_value(config, "group_assignment.default_group_name", "")
    assert "group_assignment" in errors(config)


def test_at_least_one_selfie_channel(config):
    set_value(config, "enrollment_timing.send_selfie_by_email", False)
    set_value(config, "enrollment_timing.send_selfie_by_text", False)
    assert "enrollment_timing" in errors(config)


def test_column_map_must_cover_the_four_fields(config):
    set_value(config, "vendor_source.column_map", {"email addr": "email"})
    problems = [issue for issue in validate(config) if issue.path == "vendor_source.column_map"]
    joined = " ".join(issue.message for issue in problems)
    for missing in ("first_name", "last_name", "phone"):
        assert missing in joined


def test_bad_timezone_is_an_error(config):
    set_value(config, "timezone", "Mars/Olympus_Mons")
    assert "timezone" in errors(config)


def test_bad_time_format_is_an_error(config):
    set_value(config, "enrollment_timing.selfie_invitation_time", "8am")
    assert "enrollment_timing.selfie_invitation_time" in errors(config)


def test_ftp_mode_requires_connection_details(config):
    set_value(config, "vendor_source.mode", "ftp")
    reported = errors(config)
    assert "vendor_source.ftp.host" in reported
    assert "vendor_source.ftp.username" in reported


def test_plain_ftp_warns_about_encryption(config):
    set_value(config, "vendor_source.mode", "ftp")
    set_value(config, "vendor_source.ftp.host", "ftp.vendor.test")
    set_value(config, "vendor_source.ftp.username", "wi")
    set_value(config, "vendor_source.ftp.password", "secret")
    assert "vendor_source.mode" in warnings(config)


def test_enabling_deletion_warns(config):
    set_value(config, "user_lifecycle.enable_delete_user", True)
    assert "user_lifecycle.enable_delete_user" in warnings(config)


def test_an_unmapped_member_number_is_a_warning_not_an_error(config):
    """Reading the member number is on by default, so this must never block a fresh install.

    The setting means "capture it if the export carries one". Treating an unmapped column
    as an error would make the shipped configuration refuse to start.
    """
    set_value(config, "member_number.enabled", True)
    set_value(config, "vendor_source.column_map", {"email addr": "email"})

    assert "member_number.enabled" not in errors(config)
    warnings = [issue for issue in validate(config) if not issue.is_error]
    assert any(issue.path == "member_number.enabled" for issue in warnings)


def test_nothing_is_said_when_there_is_no_column_mapping_at_all(config):
    """A fresh install reports the missing mapping once, not once per dependent setting."""
    set_value(config, "member_number.enabled", True)
    set_value(config, "vendor_source.column_map", {})

    assert not [
        issue for issue in validate(config) if issue.path == "member_number.enabled"
    ]


def test_notifications_need_a_channel(config):
    set_value(config, "notifications.enabled", True)
    assert "notifications.enabled" in errors(config)


def test_save_and_load_round_trip(config, home):
    set_value(config, "customer", "Round Trip Towers")
    save_config(config, home / "config.json", backup=False)
    loaded = load_config(home / "config.json")
    assert loaded["customer"] == "Round Trip Towers"
    assert get_value(loaded, "alocity_api.access_key") == "test-access-key"


def test_save_keeps_a_backup(config, home):
    save_config(config, home / "config.json", backup=False)
    set_value(config, "customer", "Second Save")
    save_config(config, home / "config.json", backup=True)
    from alocity_link import paths

    assert list(paths.config_backup_dir().glob("config-*.json"))


def test_load_reports_bad_json(home):
    (home / "config.json").write_text("{ not json", encoding="utf-8")
    with pytest.raises(ConfigError) as excinfo:
        load_config(home / "config.json")
    assert "not valid JSON" in str(excinfo.value)


def test_load_reports_a_missing_file(home):
    with pytest.raises(ConfigError):
        load_config(home / "nowhere.json")


def test_example_config_is_written_with_a_placeholder(home):
    target = write_example_config()
    payload = json.loads(target.read_text(encoding="utf-8"))
    assert payload["alocity_api"]["access_key"] == "REPLACE_ME"


def test_redaction_masks_every_secret(config):
    set_value(config, "vendor_source.ftp.password", "hunter2hunter2")
    masked = redacted(config)
    assert "test-access-key" not in json.dumps(masked)
    assert "hunter2hunter2" not in json.dumps(masked)


# ------------------------------------------------------------------- the timezone database

def test_an_unresolvable_timezone_falls_back_to_utc_and_says_so(config, home, caplog):
    """Windows ships no IANA database. Falling back silently means every sweep fires at
    the wrong local time, every day, with nothing in the log to explain it."""
    import logging

    from alocity_link import config as config_module

    config_module._WARNED_TIMEZONES.clear()
    set_value(config, "timezone", "Nowhere/Atlantis")

    with caplog.at_level(logging.ERROR):
        zone = config_module.tz(config)

    assert zone.utcoffset(None) == timedelta(0)
    assert "Falling back to UTC" in caplog.text
    assert "tzdata" in caplog.text


def test_it_complains_about_the_timezone_only_once(config, home, caplog):
    import logging

    from alocity_link import config as config_module

    config_module._WARNED_TIMEZONES.clear()
    set_value(config, "timezone", "Nowhere/Atlantis")

    with caplog.at_level(logging.ERROR):
        for _ in range(5):
            config_module.tz(config)

    assert caplog.text.count("Falling back to UTC") == 1


def test_a_real_timezone_is_returned_unchanged(config, home):
    from alocity_link.config import tz

    set_value(config, "timezone", "America/New_York")
    assert str(tz(config)) == "America/New_York"
