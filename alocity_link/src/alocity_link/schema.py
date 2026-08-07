"""The settings schema — one source of truth for every configurable value.

Everything downstream is generated from this file:

* the shipped defaults and ``config.example.json``
* validation, with messages that name the key at fault
* the Settings screen in the desktop application, field by field
* the configuration reference in the docs

Adding a setting means adding one :class:`Field` here. Nothing else needs to change for
it to appear in the GUI, be validated, be documented and round-trip through the file.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field as dataclass_field
from typing import Any, Iterator, Sequence

# --------------------------------------------------------------------------------------
# Field kinds understood by the settings editor
# --------------------------------------------------------------------------------------
TEXT = "text"
PASSWORD = "password"
INTEGER = "integer"
BOOLEAN = "boolean"
CHOICE = "choice"
TIME = "time"
OPTIONAL_TIME = "optional_time"
FOLDER = "folder"
TIMEZONE = "timezone"
COLUMN_MAP = "column_map"
STRING_LIST = "string_list"
MULTILINE = "multiline"
#: The resident-export layout: which columns, in what order, under what headings.
EXPORT_COLUMNS = "export_columns"

#: The four internal field names the pipeline works in, regardless of vendor headers.
INTERNAL_FIELDS = ("first_name", "last_name", "email", "phone")

#: Optional fifth field, used by the member-number / QR feature.
OPTIONAL_INTERNAL_FIELDS = ("member_number",)

TIME_PATTERN = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def _export_default_columns() -> tuple[str, ...]:
    """Imported lazily so the schema does not depend on the export module at import time."""
    from .export import DEFAULT_COLUMNS

    return DEFAULT_COLUMNS


@dataclass(frozen=True)
class Field:
    """One configurable value."""

    path: str
    label: str
    kind: str
    default: Any
    help: str = ""
    choices: Sequence[tuple[str, str]] = ()
    minimum: int | None = None
    maximum: int | None = None
    unit: str = ""
    secret: bool = False
    advanced: bool = False
    danger: bool = False
    restart_required: bool = True
    placeholder: str = ""
    #: ``(path, (allowed values...))`` — the field is only meaningful when the other
    #: setting has one of those values. The GUI greys it out otherwise.
    enabled_when: tuple[str, tuple[Any, ...]] | None = None

    @property
    def section_key(self) -> str:
        return self.path.split(".")[0]

    @property
    def leaf(self) -> str:
        return self.path.split(".")[-1]


@dataclass(frozen=True)
class Section:
    """A group of related settings, rendered as one page in the Settings screen."""

    key: str
    title: str
    description: str
    fields: tuple[Field, ...] = dataclass_field(default_factory=tuple)
    advanced: bool = False


# --------------------------------------------------------------------------------------
# The schema
# --------------------------------------------------------------------------------------

SECTIONS: tuple[Section, ...] = (
    Section(
        key="identity",
        title="Deployment",
        description=(
            "Who this installation belongs to. The customer name appears in the window "
            "title, in log headers and on exported reports."
        ),
        fields=(
            Field(
                path="customer",
                label="Customer / site name",
                kind=TEXT,
                default="Williams Island",
                placeholder="Williams Island",
                help="Free text. Shown throughout the application and in the daily digest.",
                restart_required=False,
            ),
            Field(
                path="site_reference",
                label="Site reference",
                kind=TEXT,
                default="",
                help="Optional internal reference or ticket number for this deployment.",
                restart_required=False,
                advanced=True,
            ),
        ),
    ),
    Section(
        key="execution_mode",
        title="Execution mode",
        description=(
            "Dry-run is the shipped default and the single most important safety feature. "
            "In dry-run the application authenticates for real and reads the real Alocity "
            "user list — so its numbers are genuine — but no write is ever sent. No user is "
            "created, no invitation is emailed or texted, no credential is issued and "
            "nothing is deleted."
        ),
        fields=(
            Field(
                path="execution_mode.mode",
                label="Mode",
                kind=CHOICE,
                default="dry_run",
                choices=(
                    ("dry_run", "Dry run — read for real, write nothing"),
                    ("live", "Live — real users, real invitations, real credentials"),
                ),
                help=(
                    "Going live is this one setting. A running service notices the change on "
                    "its next poll and switches over — no restart, and no gap in coverage."
                ),
                danger=True,
            ),
            Field(
                path="execution_mode.run_once",
                label="Run a single cycle then exit",
                kind=BOOLEAN,
                default=False,
                help=(
                    "For manual testing from the command line. Ignored by the Windows "
                    "Service, which always loops."
                ),
            ),
            Field(
                path="execution_mode.max_new_users_per_cycle",
                label="Cap net-new residents per cycle",
                kind=INTEGER,
                default=0,
                minimum=0,
                maximum=100000,
                unit="residents",
                help=(
                    "0 means no cap. A non-zero value stops a cycle after that many new "
                    "residents — the same protection as the --limit flag, made permanent."
                ),
            ),
            Field(
                path="run_mode",
                label="When to process",
                kind=CHOICE,
                default="automatic",
                choices=(
                    ("automatic", "Automatic — process as soon as a new file appears"),
                    ("scheduled", "Scheduled — wait for the daily time below"),
                ),
            ),
            Field(
                path="scheduled_time",
                label="Scheduled processing time",
                kind=TIME,
                default="02:00",
                help="24-hour HH:MM, local to the timezone below. Only used in scheduled mode.",
                enabled_when=("run_mode", ("scheduled",)),
            ),
            Field(
                path="timezone",
                label="Timezone",
                kind=TIMEZONE,
                default="America/New_York",
                help=(
                    "IANA name. Governs the scheduled time and both enrollment windows. "
                    "Must match where the service actually runs."
                ),
            ),
        ),
    ),
    Section(
        key="vendor_source",
        title="Vendor feed",
        description=(
            "Where the resident export comes from. Local folder and FTP behave identically "
            "from the moment the file has been read — only the transport differs."
        ),
        fields=(
            Field(
                path="vendor_source.mode",
                label="Source",
                kind=CHOICE,
                default="local_folder",
                choices=(
                    ("local_folder", "Local folder on this machine"),
                    ("ftp", "FTP — the vendor's server"),
                    ("ftps", "FTPS — FTP over explicit TLS"),
                    ("sftp", "SFTP — FTP over SSH"),
                ),
            ),
            Field(
                path="vendor_source.local_folder",
                label="Watched folder",
                kind=FOLDER,
                default="./sample_data",
                help="Folder on this machine, used in local-folder mode.",
                enabled_when=("vendor_source.mode", ("local_folder",)),
            ),
            Field(
                path="vendor_source.ftp.host",
                label="Host",
                kind=TEXT,
                default="",
                placeholder="ftp.vendor.example.com",
                help="The vendor's server — not this machine and not Alocity's.",
                enabled_when=("vendor_source.mode", ("ftp", "ftps", "sftp")),
            ),
            Field(
                path="vendor_source.ftp.port",
                label="Port",
                kind=INTEGER,
                default=21,
                minimum=1,
                maximum=65535,
                help="21 for FTP/FTPS, 22 for SFTP.",
                enabled_when=("vendor_source.mode", ("ftp", "ftps", "sftp")),
            ),
            Field(
                path="vendor_source.ftp.username",
                label="Username",
                kind=TEXT,
                default="",
                enabled_when=("vendor_source.mode", ("ftp", "ftps", "sftp")),
            ),
            Field(
                path="vendor_source.ftp.password",
                label="Password",
                kind=PASSWORD,
                default="",
                secret=True,
                enabled_when=("vendor_source.mode", ("ftp", "ftps", "sftp")),
            ),
            Field(
                path="vendor_source.ftp.watch_folder",
                label="Remote folder",
                kind=TEXT,
                default="/incoming",
                help=(
                    "A path on the vendor's server where the export is dropped. Nothing "
                    "needs to exist locally for this."
                ),
                enabled_when=("vendor_source.mode", ("ftp", "ftps", "sftp")),
            ),
            Field(
                path="vendor_source.ftp.passive",
                label="Passive mode",
                kind=BOOLEAN,
                default=True,
                help="Passive suits most firewalls. Ignored for SFTP.",
                advanced=True,
                enabled_when=("vendor_source.mode", ("ftp", "ftps")),
            ),
            Field(
                path="vendor_source.ftp.private_key_path",
                label="SSH private key",
                kind=TEXT,
                default="",
                help="Optional key-based authentication for SFTP. Leave blank to use the password.",
                advanced=True,
                enabled_when=("vendor_source.mode", ("sftp",)),
            ),
            Field(
                path="vendor_source.file_pattern",
                label="Filename pattern",
                kind=TEXT,
                default="*.csv",
                help="Which filenames count as an export, in either mode. Glob syntax.",
            ),
            Field(
                path="vendor_source.expected_daily_by",
                label="Today's file should be here by",
                kind=OPTIONAL_TIME,
                default="",
                help=(
                    "For a feed that delivers once a day. If nothing has arrived by this time, "
                    "the cycle raises an anomaly and — with alerting on — says so, once. Leave "
                    "blank for a feed with no fixed delivery time."
                ),
            ),
            Field(
                path="vendor_source.poll_interval_seconds",
                label="Poll interval",
                kind=INTEGER,
                default=60,
                minimum=5,
                maximum=86400,
                unit="seconds",
                help="How often the loop checks for a new file and re-evaluates the enrollment windows.",
            ),
            Field(
                path="vendor_source.encoding",
                label="File encoding",
                kind=CHOICE,
                default="utf-8-sig",
                choices=(
                    ("utf-8-sig", "utf-8-sig — tolerates the Excel byte-order mark"),
                    ("utf-8", "utf-8"),
                    ("cp1252", "cp1252 — Windows Western"),
                    ("latin-1", "latin-1"),
                ),
                help=(
                    "utf-8-sig tolerates the byte-order mark Excel-exported CSVs carry. "
                    "Plain utf-8 would silently break the first column header."
                ),
                advanced=True,
            ),
            Field(
                path="vendor_source.delimiter",
                label="Delimiter",
                kind=CHOICE,
                default="auto",
                choices=(
                    ("auto", "Detect automatically"),
                    (",", "Comma"),
                    (";", "Semicolon"),
                    ("\t", "Tab"),
                    ("|", "Pipe"),
                ),
                advanced=True,
            ),
            Field(
                path="vendor_source.default_country_code",
                label="Default country code",
                kind=TEXT,
                default="1",
                help=(
                    "Prefixed when a phone number has no country code. Alocity's validator "
                    "accepts E.164 only, so every number is normalized on the way in."
                ),
                advanced=True,
            ),
            Field(
                path="vendor_source.require_phone",
                label="Require a usable phone number",
                kind=BOOLEAN,
                default=True,
                help=(
                    "On by default: a row whose phone number cannot be normalized to E.164 is "
                    "set aside and reported, rather than failing later at the API. Turn off "
                    "only if residents without a phone number should still be created."
                ),
                advanced=True,
            ),
            Field(
                path="vendor_source.locale_iso2",
                label="Locale sent to Alocity",
                kind=TEXT,
                default="en",
                help="The localeISO2 value on Create User.",
                advanced=True,
            ),
            Field(
                path="vendor_source.archive_processed_files",
                label="Archive files after processing",
                kind=BOOLEAN,
                default=False,
                help=(
                    "Local-folder mode only. Moves a processed export into ./archive so the "
                    "watched folder stays clean. The vendor's server is never modified."
                ),
                advanced=True,
                enabled_when=("vendor_source.mode", ("local_folder",)),
            ),
            Field(
                path="vendor_source.column_map",
                label="Column mapping",
                kind=COLUMN_MAP,
                default={
                    "given name": "first_name",
                    "surname": "last_name",
                    "email addr": "email",
                    "phone": "phone",
                },
                help=(
                    "Maps the vendor's actual column headers (left, case-insensitive) onto "
                    "the internal field names (right). These are not names Alocity expects — "
                    "they are internal. A different export means one edit here, no code change."
                ),
            ),
        ),
    ),
    Section(
        key="alocity_api",
        title="Alocity API",
        description=(
            "The connection to the Alocity Integration Management API. The access key is "
            "exchanged for a short-lived bearer token at startup; the token is reused for "
            "the whole run and refreshed automatically on a 401."
        ),
        fields=(
            Field(
                path="alocity_api.base_url",
                label="Base URL",
                kind=TEXT,
                default="https://api.alocity.com/v1/integration-management",
                help=(
                    "The base only. Do not include /accesstoken or any other endpoint path — "
                    "the application appends those itself and refuses to start otherwise."
                ),
            ),
            Field(
                path="alocity_api.access_key",
                label="Access key",
                kind=PASSWORD,
                default="",
                secret=True,
                help=(
                    "From the Alocity portal, Settings -> Integration. Note that reissuing "
                    "the key in the portal deactivates every other active key on the account."
                ),
            ),
            Field(
                path="alocity_api.max_requests_per_minute",
                label="Rate limit",
                kind=INTEGER,
                default=100,
                minimum=1,
                maximum=10000,
                unit="requests/min",
                help=(
                    "Alocity's documented default is 100 per account. The client throttles "
                    "itself to this number. Raise it only if Alocity has confirmed a higher "
                    "limit for this account."
                ),
            ),
            Field(
                path="alocity_api.timeout_seconds",
                label="Request timeout",
                kind=INTEGER,
                default=30,
                minimum=5,
                maximum=600,
                unit="seconds",
                advanced=True,
            ),
            Field(
                path="alocity_api.max_retries",
                label="Retry attempts",
                kind=INTEGER,
                default=3,
                minimum=1,
                maximum=10,
                help="Applies to 401 re-authentication and 429 back-off. Business rejections are never retried.",
                advanced=True,
            ),
            Field(
                path="alocity_api.page_size",
                label="User page size",
                kind=INTEGER,
                default=200,
                minimum=1,
                maximum=1000,
                help="Page size used when reading the full Alocity user directory.",
                advanced=True,
            ),
            Field(
                path="alocity_api.verify_tls",
                label="Verify TLS certificates",
                kind=BOOLEAN,
                default=True,
                help="Leave on. Only turn this off against a test endpoint behind a corporate proxy.",
                advanced=True,
                danger=True,
            ),
            Field(
                path="alocity_api.reconnect_on_startup",
                label="Authenticate on startup",
                kind=BOOLEAN,
                default=True,
                help="Informational — authentication always runs at startup regardless.",
                advanced=True,
            ),
        ),
    ),
    Section(
        key="group_assignment",
        title="Access group",
        description=(
            "Which group new residents are placed into. The user record alone grants no "
            "access; group membership is what actually opens a door."
        ),
        fields=(
            Field(
                path="group_assignment.default_group_id",
                label="Group ID",
                kind=TEXT,
                default="",
                placeholder="765",
                help=(
                    "Preferred for production: skips the lookup entirely and is the more "
                    "predictable option. Leave blank to resolve by name instead."
                ),
            ),
            Field(
                path="group_assignment.default_group_name",
                label="Group name",
                kind=TEXT,
                default="WI MEMBERS",
                help=(
                    "Must match a group in the Alocity portal, case-insensitively. Resolved "
                    "to an ID once at runtime and cached. Ignored when a group ID is set."
                ),
            ),
            Field(
                path="group_assignment.fail_cycle_if_group_missing",
                label="Stop the cycle if the group cannot be resolved",
                kind=BOOLEAN,
                default=True,
                help=(
                    "On by default: creating residents who land in no group is worse than "
                    "creating none at all."
                ),
                advanced=True,
            ),
        ),
    ),
    Section(
        key="enrollment_timing",
        title="Enrollment windows",
        description=(
            "When residents are contacted. Both sweeps run once per day over everyone still "
            "pending — not just residents created in the current cycle — and the state file "
            "records the date each one last fired, so nobody is ever invited twice."
        ),
        fields=(
            Field(
                path="enrollment_timing.selfie_invitation_time",
                label="Selfie invitation time",
                kind=TIME,
                default="08:10",
                help="24-hour HH:MM in the configured timezone.",
            ),
            Field(
                path="enrollment_timing.mobile_credential_time",
                label="Mobile credential time",
                kind=TIME,
                default="08:15",
                help=(
                    "Alocity defines no required ordering between the two calls, so the times "
                    "are independent and may even be identical."
                ),
            ),
            Field(
                path="enrollment_timing.selfie_invitation_valid_days",
                label="Invitation validity",
                kind=INTEGER,
                default=7,
                minimum=1,
                maximum=365,
                unit="days",
                help="How long the enrollment link stays valid, counted from the day it is sent.",
            ),
            Field(
                path="enrollment_timing.send_selfie_by_email",
                label="Send invitation by email",
                kind=BOOLEAN,
                default=True,
            ),
            Field(
                path="enrollment_timing.send_selfie_by_text",
                label="Send invitation by text",
                kind=BOOLEAN,
                default=True,
                help="At least one channel must be on — Alocity rejects an invitation with neither.",
            ),
            Field(
                path="enrollment_timing.enroll_immediately",
                label="Enroll immediately instead of waiting for the window",
                kind=BOOLEAN,
                default=False,
                help=(
                    "Off by default, which is what keeps invitations from arriving in the "
                    "middle of the night: a resident created after hours waits for the next "
                    "morning's window. Turn on only if same-minute enrollment is wanted "
                    "(spec v5 open item #1)."
                ),
            ),
            Field(
                path="enrollment_timing.quiet_hours_start",
                label="Quiet hours start",
                kind=TIME,
                default="21:00",
                help=(
                    "With immediate enrollment on, no resident is contacted between these "
                    "two times; they wait for the next window instead."
                ),
                advanced=True,
                enabled_when=("enrollment_timing.enroll_immediately", (True,)),
            ),
            Field(
                path="enrollment_timing.quiet_hours_end",
                label="Quiet hours end",
                kind=TIME,
                default="07:30",
                advanced=True,
                enabled_when=("enrollment_timing.enroll_immediately", (True,)),
            ),
            Field(
                path="enrollment_timing.max_sweep_failures_before_alert",
                label="Alert after consecutive sweep failures",
                kind=INTEGER,
                default=3,
                minimum=1,
                maximum=100,
                advanced=True,
            ),
        ),
    ),
    Section(
        key="user_lifecycle",
        title="Departures and deletion",
        description=(
            "The only destructive action this integration can take. Two independent switches "
            "must both be open before a single resident is deleted, and both are closed in "
            "the shipped configuration.\n\n"
            "The realistic risk is not a resident who genuinely moved out — it is a truncated "
            "export, where every missing resident looks like a departure."
        ),
        fields=(
            Field(
                path="user_lifecycle.enable_delete_user",
                label="Delete residents who leave the export",
                kind=BOOLEAN,
                default=False,
                danger=True,
                help=(
                    "Gate one. With this closed the service logs how many candidates it saw "
                    "and takes no action. Read the known-issue note on soft deletes before "
                    "opening it."
                ),
            ),
            Field(
                path="user_lifecycle.only_delete_managed_users",
                label="Only delete residents this integration created",
                kind=BOOLEAN,
                default=True,
                danger=True,
                help=(
                    "Gate two. Leave on unless the Alocity account is dedicated solely to "
                    "residents — with it off, any Alocity user missing from the export "
                    "becomes a candidate, including staff and administrator accounts."
                ),
            ),
            Field(
                path="user_lifecycle.max_deletions_per_cycle",
                label="Maximum deletions per cycle",
                kind=INTEGER,
                default=25,
                minimum=0,
                maximum=100000,
                unit="residents",
                help="A hard ceiling regardless of what reconciliation produced. 0 disables deletion entirely.",
            ),
            Field(
                path="user_lifecycle.abort_deletion_above_percent",
                label="Abort deletion if candidates exceed",
                kind=INTEGER,
                default=10,
                minimum=1,
                maximum=100,
                unit="% of directory",
                help=(
                    "The truncated-export guard. If an export suddenly makes this share of "
                    "the directory look departed, the cycle deletes nobody and raises an "
                    "anomaly instead."
                ),
            ),
            Field(
                path="user_lifecycle.minimum_vendor_rows",
                label="Minimum plausible export size",
                kind=INTEGER,
                default=1,
                minimum=1,
                maximum=1000000,
                unit="rows",
                help=(
                    "An export smaller than this is treated as truncated: it is logged as an "
                    "anomaly and no deletion is considered from it."
                ),
            ),
        ),
    ),
    Section(
        key="member_number",
        title="Member number & QR",
        description=(
            "Williams Island's six-digit member number, always left-padded with zeros — "
            "075235 — with a single uppercase letter appended for a dependent: 075235A. The "
            "QR encodes that string as plain text, with no URL wrapper and no prefix.\n\n"
            "The number is READ AND KEPT, but NOT YET SENT TO ALOCITY. Which Alocity field "
            "carries it is still open (spec v5 item #7), so it is recorded against every "
            "resident this integration creates and held in the state file. Name the field "
            "below once Alocity confirms it and it starts shipping — no code change, and no "
            "re-import, because the numbers are already there.\n\n"
            "That is why reading it is on by default: a number not captured today cannot be "
            "backfilled later without re-processing every export."
        ),
        fields=(
            Field(
                path="member_number.enabled",
                label="Read the member number from the export",
                kind=BOOLEAN,
                default=True,
                help=(
                    "Requires a column mapped to member_number in the column mapping. Leave "
                    "this on: the number is stored against each resident so it can be sent to "
                    "Alocity later without re-importing anything."
                ),
            ),
            Field(
                path="member_number.pattern",
                label="Expected format",
                kind=TEXT,
                default=r"^\d{6}[A-Z]?$",
                help="Regular expression. Values that do not match are logged and skipped, never sent.",
                advanced=True,
            ),
            Field(
                path="member_number.pad_to_length",
                label="Left-pad with zeros to",
                kind=INTEGER,
                default=6,
                minimum=0,
                maximum=32,
                unit="digits",
                advanced=True,
            ),
            Field(
                path="member_number.send_to_alocity_field",
                label="Alocity field that carries the number",
                kind=TEXT,
                default="",
                placeholder="e.g. externalId — blank until Alocity confirms",
                help=(
                    "Blank means the number is read and available for QR generation but never "
                    "transmitted. Set it once Alocity confirms the field and it is added to "
                    "the Create User body — no code change."
                ),
            ),
            Field(
                path="member_number.credential_bits",
                label="Credential width",
                kind=INTEGER,
                default=36,
                minimum=8,
                maximum=128,
                unit="bits",
                help=(
                    "Alocity's QR credentials use a 36-bit card number. The member number is "
                    "folded into that width using the layout below; a number that will not fit "
                    "is reported rather than silently truncated."
                ),
            ),
            Field(
                path="member_number.card_number_mode",
                label="Card-number layout",
                kind=CHOICE,
                default="digits_with_suffix",
                choices=(
                    ("digits_with_suffix", "Member digits, dependent letter in the last two places"),
                    ("digits_only", "Member digits alone (dependents share the primary's number)"),
                    ("facility_shift", "Facility code shifted above the member digits"),
                ),
                help=(
                    "The default keeps the printed number readable: 075235A becomes 7523501. "
                    "Confirm the layout with Alocity before issuing credentials at scale."
                ),
            ),
            Field(
                path="member_number.facility_code",
                label="Facility code",
                kind=TEXT,
                default="",
                placeholder="leave blank unless Alocity specifies one",
                help="Only used by the facility-shift layout.",
                enabled_when=("member_number.card_number_mode", ("facility_shift",)),
            ),
            Field(
                path="member_number.facility_bits",
                label="Facility code width",
                kind=INTEGER,
                default=8,
                minimum=1,
                maximum=64,
                unit="bits",
                advanced=True,
                enabled_when=("member_number.card_number_mode", ("facility_shift",)),
            ),
            Field(
                path="member_number.qr_payload",
                label="What the QR encodes",
                kind=CHOICE,
                default="member_number",
                choices=(
                    ("member_number", "The member number as plain text — 075235A"),
                    ("card_number", "The decimal card number — 7523501"),
                    ("hex", "The card number in hex, padded to the credential width"),
                    ("template", "A custom template"),
                ),
                help=(
                    "A scan returns exactly this, with no URL wrapper and no prefix. Change it "
                    "to match what the readers are configured to expect."
                ),
            ),
            Field(
                path="member_number.qr_payload_template",
                label="Custom payload template",
                kind=TEXT,
                default="{member}",
                help="Placeholders: {member} {card} {hex} {facility} {digits} {suffix}.",
                advanced=True,
                enabled_when=("member_number.qr_payload", ("template",)),
            ),
            Field(
                path="member_number.qr_output_folder",
                label="QR output folder",
                kind=FOLDER,
                default="./exports/qr",
                help="Where batch-generated QR images are written.",
                advanced=True,
            ),
        ),
    ),
    Section(
        key="notifications",
        title="Alerts & digest",
        description=(
            "The service is silent when healthy. These are the ways it speaks up when it is "
            "not — and the daily summary that proves it is still working when it is."
        ),
        fields=(
            Field(
                path="notifications.enabled",
                label="Enable alerting",
                kind=BOOLEAN,
                default=False,
            ),
            Field(
                path="notifications.alert_on_cycle_failure",
                label="Alert when a cycle fails",
                kind=BOOLEAN,
                default=True,
            ),
            Field(
                path="notifications.alert_on_auth_failure",
                label="Alert when authentication fails",
                kind=BOOLEAN,
                default=True,
            ),
            Field(
                path="notifications.alert_on_no_file_hours",
                label="Alert if no export arrives within",
                kind=INTEGER,
                default=36,
                minimum=0,
                maximum=720,
                unit="hours",
                help="0 disables the stale-feed alert. A missing daily export is the most common real fault.",
            ),
            Field(
                path="notifications.daily_digest_time",
                label="Daily digest time",
                kind=TIME,
                default="09:00",
                help="A one-message summary of the last 24 hours. Blank-equivalent: disable alerting above.",
            ),
            Field(
                path="notifications.send_daily_digest",
                label="Send the daily digest",
                kind=BOOLEAN,
                default=False,
            ),
            Field(
                path="notifications.webhook_url",
                label="Webhook URL",
                kind=TEXT,
                default="",
                placeholder="https://outlook.office.com/webhook/... or a Slack incoming webhook",
                help="Posts a JSON payload. Microsoft Teams and Slack incoming webhooks are both understood.",
            ),
            Field(
                path="notifications.smtp.host",
                label="SMTP host",
                kind=TEXT,
                default="",
            ),
            Field(
                path="notifications.smtp.port",
                label="SMTP port",
                kind=INTEGER,
                default=587,
                minimum=1,
                maximum=65535,
            ),
            Field(
                path="notifications.smtp.use_tls",
                label="Use STARTTLS",
                kind=BOOLEAN,
                default=True,
            ),
            Field(
                path="notifications.smtp.username",
                label="SMTP username",
                kind=TEXT,
                default="",
            ),
            Field(
                path="notifications.smtp.password",
                label="SMTP password",
                kind=PASSWORD,
                default="",
                secret=True,
            ),
            Field(
                path="notifications.smtp.from_address",
                label="From address",
                kind=TEXT,
                default="",
                placeholder="alocity-link@example.com",
            ),
            Field(
                path="notifications.smtp.recipients",
                label="Recipients",
                kind=STRING_LIST,
                default=[],
                help="One address per line.",
            ),
        ),
    ),
    Section(
        key="status_server",
        title="Status endpoint",
        description=(
            "An optional read-only HTTP endpoint on this machine, for whatever monitoring "
            "already watches the site. It binds to localhost by default and exposes no "
            "resident data — only counts, timings and health."
        ),
        fields=(
            Field(
                path="status_server.enabled",
                label="Enable the status endpoint",
                kind=BOOLEAN,
                default=False,
            ),
            Field(
                path="status_server.host",
                label="Bind address",
                kind=TEXT,
                default="127.0.0.1",
                help="Leave as 127.0.0.1 unless a monitoring system needs to reach it from another machine.",
                danger=True,
            ),
            Field(
                path="status_server.port",
                label="Port",
                kind=INTEGER,
                default=8787,
                minimum=1,
                maximum=65535,
            ),
            Field(
                path="status_server.token",
                label="Access token",
                kind=PASSWORD,
                default="",
                secret=True,
                help="Optional. When set, requests must carry it as ?token= or an Authorization header.",
                advanced=True,
            ),
        ),
    ),
    Section(
        key="logging",
        title="Logging & history",
        description=(
            "A single rotating log records every cycle. In dry-run, intended actions are "
            "written with a [DRY RUN] prefix, which makes a dry-run log a precise preview of "
            "what a live run would do."
        ),
        fields=(
            Field(
                path="logging.level",
                label="Log level",
                kind=CHOICE,
                default="INFO",
                choices=(
                    ("DEBUG", "DEBUG — every request and response"),
                    ("INFO", "INFO — normal operating level"),
                    ("WARNING", "WARNING"),
                    ("ERROR", "ERROR"),
                ),
            ),
            Field(
                path="logging.log_folder",
                label="Log folder",
                kind=FOLDER,
                default="./logs",
            ),
            Field(
                path="logging.max_bytes",
                label="Rotate at",
                kind=INTEGER,
                default=5 * 1024 * 1024,
                minimum=65536,
                maximum=1024 * 1024 * 1024,
                unit="bytes",
                advanced=True,
            ),
            Field(
                path="logging.backup_count",
                label="Generations kept",
                kind=INTEGER,
                default=5,
                minimum=1,
                maximum=100,
                advanced=True,
            ),
            Field(
                path="logging.redact_emails",
                label="Redact email addresses in the log",
                kind=BOOLEAN,
                default=False,
                help=(
                    "Off by default because an auditable cycle needs to name who was created. "
                    "Turn on where log retention policy requires it."
                ),
                advanced=True,
            ),
            Field(
                path="history.retention_days",
                label="Keep run history for",
                kind=INTEGER,
                default=365,
                minimum=7,
                maximum=3650,
                unit="days",
                help="The local run-history database behind the dashboard charts and reports.",
                advanced=True,
            ),
            Field(
                path="state_file",
                label="State file",
                kind=TEXT,
                default="./state/state.json",
                help=(
                    "The service's memory. Only one process may hold it at a time; a second "
                    "instance fails immediately with a clear message rather than corrupting it."
                ),
                advanced=True,
            ),
        ),
    ),
    Section(
        key="ui",
        title="Application",
        description="How the desktop application itself behaves. These never affect the service.",
        advanced=False,
        fields=(
            Field(
                path="ui.theme",
                label="Theme",
                kind=CHOICE,
                default="dark",
                choices=(("dark", "Dark"), ("light", "Light")),
                restart_required=False,
            ),
            Field(
                path="ui.minimize_to_tray",
                label="Minimize to the system tray",
                kind=BOOLEAN,
                default=True,
                restart_required=False,
            ),
            Field(
                path="ui.start_minimized",
                label="Start minimized",
                kind=BOOLEAN,
                default=False,
                restart_required=False,
            ),
            Field(
                path="ui.confirm_live_writes",
                label="Confirm before any live write from the application",
                kind=BOOLEAN,
                default=True,
                help="Applies to manual actions: re-sending an invitation, issuing a credential, deleting.",
                restart_required=False,
                danger=True,
            ),
            Field(
                path="ui.connection_check_seconds",
                label="Check the connections every",
                kind=INTEGER,
                default=300,
                minimum=0,
                maximum=86400,
                unit="seconds",
                help=(
                    "How often the vendor feed and Alocity lights are tested when nothing is "
                    "running. While the service or the in-application engine is running, both "
                    "lights come from its heartbeat instead and no test is made — Alocity "
                    "invalidates the previous token whenever a new one is issued, so checking "
                    "on a timer would break a running backfill. 0 turns automatic checking "
                    "off; the Check now button still works. The service light is local and is "
                    "always refreshed every few seconds."
                ),
                restart_required=False,
            ),
            Field(
                path="ui.refresh_interval_ms",
                label="Screen refresh interval",
                kind=INTEGER,
                default=1000,
                minimum=250,
                maximum=60000,
                unit="ms",
                restart_required=False,
                advanced=True,
            ),
        ),
    ),
    Section(
        key="export",
        title="Resident export",
        description=(
            "The CSV written by Residents → Export. Choose which columns appear, in what "
            "order, and what each one is called — so the file drops straight into whatever "
            "reads it next without anyone renaming headings by hand.\n\n"
            "The member number is included by default. It is captured for every resident "
            "even though Alocity does not yet receive it, so this export is currently the "
            "way to get those numbers out."
        ),
        fields=(
            Field(
                path="export.columns",
                label="Columns, order and headings",
                kind=EXPORT_COLUMNS,
                default=list(_export_default_columns()),
                help=(
                    "Tick a column to include it, drag to reorder, and type over a heading to "
                    "rename it. Clearing a heading restores the standard name."
                ),
                restart_required=False,
            ),
            Field(
                path="export.headings",
                label="Heading overrides",
                kind=MULTILINE,
                default={},
                help=(
                    "Set from the editor above. Shown here only so the raw JSON tab tells the "
                    "whole truth about the file."
                ),
                advanced=True,
                restart_required=False,
            ),
        ),
    ),
)


# --------------------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------------------

def iter_fields(include_advanced: bool = True) -> Iterator[Field]:
    for section in SECTIONS:
        for field in section.fields:
            if field.advanced and not include_advanced:
                continue
            yield field


def field_by_path(path: str) -> Field | None:
    for field in iter_fields():
        if field.path == path:
            return field
    return None


def section_by_key(key: str) -> Section | None:
    for section in SECTIONS:
        if section.key == key:
            return section
    return None


def get_value(config: dict[str, Any], path: str, default: Any = None) -> Any:
    """Read a dotted path out of a nested config dict."""
    node: Any = config
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            return default
        node = node[part]
    return node


def set_value(config: dict[str, Any], path: str, value: Any) -> None:
    """Write a dotted path into a nested config dict, creating parents as needed."""
    parts = path.split(".")
    node = config
    for part in parts[:-1]:
        existing = node.get(part)
        if not isinstance(existing, dict):
            existing = {}
            node[part] = existing
        node = existing
    node[parts[-1]] = value


def default_config() -> dict[str, Any]:
    """The shipped configuration, built from the schema so the two can never drift."""
    config: dict[str, Any] = {}
    for field in iter_fields():
        default = field.default
        if isinstance(default, dict):
            default = dict(default)
        elif isinstance(default, list):
            default = list(default)
        set_value(config, field.path, default)
    return config


def secret_paths() -> tuple[str, ...]:
    return tuple(field.path for field in iter_fields() if field.secret)
