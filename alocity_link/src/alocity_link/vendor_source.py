"""Getting the resident export, and turning it into clean records.

Four transports are supported — a watched local folder, FTP, FTPS and SFTP — and they
behave identically from the moment the file has been read. Every connection is outbound;
the vendor's server is only ever listed and read from, never written to.

Parsing is strict about what it needs and forgiving about everything else. Only the
mapped columns survive; everything else, including any alternate phone number, is
discarded here and goes no further. Email is lower-cased and phone numbers are converted
to E.164, which is the only format Alocity's validator accepts.
"""

from __future__ import annotations

import csv
import fnmatch
import io
import os
import re
import shutil
import stat
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timezone
from ftplib import FTP, FTP_TLS, all_errors as FTP_ERRORS
from typing import Any, Iterable

from . import paths
from .errors import VendorSourceError
from .logging_setup import get_logger
from .models import ParseResult, SkippedRow, VendorRecord
from .schema import OPTIONAL_INTERNAL_FIELDS, get_value

logger = get_logger("vendor_source")

_DIGITS = re.compile(r"\d+")
_EXTENSION = re.compile(r"(?:\s*(?:x|ext\.?|extension)\s*\d+)$", re.IGNORECASE)


# --------------------------------------------------------------------------------------
# Transports
# --------------------------------------------------------------------------------------

@dataclass(frozen=True)
class VendorFile:
    """One candidate export sitting at the source."""

    name: str
    size: int = 0
    modified: datetime | None = None

    @property
    def modified_display(self) -> str:
        return self.modified.strftime("%Y-%m-%d %H:%M") if self.modified else "unknown"


class VendorSource(ABC):
    """A place export files come from."""

    description: str = "vendor source"

    @abstractmethod
    def list_files(self, pattern: str) -> list[VendorFile]:
        """Every file at the source matching the pattern, newest first."""

    @abstractmethod
    def read_file(self, name: str) -> bytes:
        """Retrieve one file's bytes. Read-only — nothing at the source is modified."""

    def test_connection(self) -> str:
        """Prove the source is reachable. Returns a human-readable confirmation."""
        files = self.list_files("*")
        return f"Connected to {self.description}. {len(files)} file(s) visible."

    def after_processed(self, name: str) -> None:
        """Hook for local archiving. Remote sources never modify the vendor's server."""


class LocalFolderSource(VendorSource):
    """Watches a folder on this machine. Used throughout the proof of concept."""

    def __init__(self, folder: str | os.PathLike[str], *, archive: bool = False) -> None:
        self.folder = paths.resolve_under_root(folder)
        self.archive = archive
        self.description = f"local folder {self.folder}"

    def list_files(self, pattern: str) -> list[VendorFile]:
        if not self.folder.exists():
            raise VendorSourceError(
                f"The watched folder does not exist: {self.folder}. Create it, or point "
                f"vendor_source.local_folder somewhere else."
            )
        files: list[VendorFile] = []
        for path in self.folder.iterdir():
            if not path.is_file() or not fnmatch.fnmatch(path.name.lower(), pattern.lower()):
                continue
            info = path.stat()
            files.append(
                VendorFile(
                    name=path.name,
                    size=info.st_size,
                    modified=datetime.fromtimestamp(info.st_mtime, tz=timezone.utc),
                )
            )
        return _newest_first(files)

    def read_file(self, name: str) -> bytes:
        target = self.folder / name
        if not target.exists():
            raise VendorSourceError(f"{target} disappeared before it could be read.")
        return target.read_bytes()

    def after_processed(self, name: str) -> None:
        if not self.archive:
            return
        archive_dir = self.folder / "archive"
        archive_dir.mkdir(parents=True, exist_ok=True)
        source = self.folder / name
        if source.exists():
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
            shutil.move(str(source), str(archive_dir / f"{stamp}-{name}"))
            logger.info("Archived processed export to %s.", archive_dir / f"{stamp}-{name}")


class FtpSource(VendorSource):
    """The vendor's FTP or FTPS service. Lists and retrieves only."""

    def __init__(
        self,
        host: str,
        port: int,
        username: str,
        password: str,
        watch_folder: str,
        *,
        passive: bool = True,
        use_tls: bool = False,
        timeout: int = 60,
    ) -> None:
        self.host = host
        self.port = port or 21
        self.username = username
        self.password = password
        self.watch_folder = watch_folder or "/"
        self.passive = passive
        self.use_tls = use_tls
        self.timeout = timeout
        self.description = f"{'FTPS' if use_tls else 'FTP'} {host}:{self.port}{self.watch_folder}"

    def _connect(self) -> FTP:
        try:
            client: FTP = FTP_TLS(timeout=self.timeout) if self.use_tls else FTP(timeout=self.timeout)
            client.connect(self.host, self.port)
            client.login(self.username, self.password)
            if self.use_tls and isinstance(client, FTP_TLS):
                client.prot_p()
            client.set_pasv(self.passive)
            if self.watch_folder and self.watch_folder != "/":
                client.cwd(self.watch_folder)
            return client
        except FTP_ERRORS as exc:
            raise VendorSourceError(f"Could not connect to {self.description}: {exc}") from exc
        except OSError as exc:
            raise VendorSourceError(f"Could not reach {self.description}: {exc}") from exc

    def list_files(self, pattern: str) -> list[VendorFile]:
        client = self._connect()
        try:
            files: list[VendorFile] = []
            try:
                for name, facts in client.mlsd():
                    if facts.get("type") not in (None, "file"):
                        continue
                    if not fnmatch.fnmatch(name.lower(), pattern.lower()):
                        continue
                    files.append(
                        VendorFile(
                            name=name,
                            size=int(facts.get("size") or 0),
                            modified=_parse_mlsd_time(facts.get("modify")),
                        )
                    )
            except Exception:
                # Older servers do not support MLSD; fall back to a plain listing.
                for name in client.nlst():
                    short = name.rsplit("/", 1)[-1]
                    if not fnmatch.fnmatch(short.lower(), pattern.lower()):
                        continue
                    files.append(VendorFile(name=short, modified=_ftp_mdtm(client, short)))
            return _newest_first(files)
        finally:
            _quietly_close(client)

    def read_file(self, name: str) -> bytes:
        client = self._connect()
        buffer = io.BytesIO()
        try:
            client.retrbinary(f"RETR {name}", buffer.write)
        except FTP_ERRORS as exc:
            raise VendorSourceError(f"Could not retrieve {name} from {self.description}: {exc}") from exc
        finally:
            _quietly_close(client)
        return buffer.getvalue()


class SftpSource(VendorSource):
    """The vendor's SFTP service (FTP over SSH). Lists and retrieves only."""

    def __init__(
        self,
        host: str,
        port: int,
        username: str,
        password: str,
        watch_folder: str,
        *,
        private_key_path: str = "",
        timeout: int = 60,
    ) -> None:
        self.host = host
        self.port = port or 22
        self.username = username
        self.password = password
        self.watch_folder = watch_folder or "."
        self.private_key_path = private_key_path
        self.timeout = timeout
        self.description = f"SFTP {host}:{self.port}{self.watch_folder}"

    def _client(self):
        try:
            import paramiko
        except ImportError as exc:  # pragma: no cover - packaging guard
            raise VendorSourceError(
                "SFTP support needs the 'paramiko' package, which is not installed in this build."
            ) from exc

        try:
            transport = paramiko.Transport((self.host, self.port))
            if self.private_key_path:
                key = paramiko.RSAKey.from_private_key_file(
                    paths.resolve_under_root(self.private_key_path).as_posix(),
                    password=self.password or None,
                )
                transport.connect(username=self.username, pkey=key)
            else:
                transport.connect(username=self.username, password=self.password)
            return paramiko.SFTPClient.from_transport(transport), transport
        except Exception as exc:
            raise VendorSourceError(f"Could not connect to {self.description}: {exc}") from exc

    def list_files(self, pattern: str) -> list[VendorFile]:
        client, transport = self._client()
        try:
            files: list[VendorFile] = []
            for entry in client.listdir_attr(self.watch_folder):
                if entry.st_mode is not None and stat.S_ISDIR(entry.st_mode):
                    continue
                if not fnmatch.fnmatch(entry.filename.lower(), pattern.lower()):
                    continue
                files.append(
                    VendorFile(
                        name=entry.filename,
                        size=int(entry.st_size or 0),
                        modified=datetime.fromtimestamp(entry.st_mtime, tz=timezone.utc)
                        if entry.st_mtime
                        else None,
                    )
                )
            return _newest_first(files)
        finally:
            _quietly_close(client)
            _quietly_close(transport)

    def read_file(self, name: str) -> bytes:
        client, transport = self._client()
        try:
            remote = f"{self.watch_folder.rstrip('/')}/{name}" if self.watch_folder else name
            with client.open(remote, "rb") as handle:
                return handle.read()
        except Exception as exc:
            raise VendorSourceError(f"Could not retrieve {name} from {self.description}: {exc}") from exc
        finally:
            _quietly_close(client)
            _quietly_close(transport)


def source_from_config(config: dict[str, Any]) -> VendorSource:
    """Build the configured transport."""
    mode = str(get_value(config, "vendor_source.mode", "local_folder"))

    if mode == "local_folder":
        return LocalFolderSource(
            get_value(config, "vendor_source.local_folder", "./sample_data"),
            archive=bool(get_value(config, "vendor_source.archive_processed_files", False)),
        )

    host = str(get_value(config, "vendor_source.ftp.host", ""))
    port = int(get_value(config, "vendor_source.ftp.port", 21) or 21)
    username = str(get_value(config, "vendor_source.ftp.username", ""))
    password = str(get_value(config, "vendor_source.ftp.password", ""))
    watch_folder = str(get_value(config, "vendor_source.ftp.watch_folder", "/incoming"))

    if mode == "sftp":
        return SftpSource(
            host, port or 22, username, password, watch_folder,
            private_key_path=str(get_value(config, "vendor_source.ftp.private_key_path", "")),
        )

    return FtpSource(
        host, port, username, password, watch_folder,
        passive=bool(get_value(config, "vendor_source.ftp.passive", True)),
        use_tls=(mode == "ftps"),
    )


# --------------------------------------------------------------------------------------
# Normalization
# --------------------------------------------------------------------------------------

def normalize_email(raw: str | None) -> str:
    """Trimmed and lower-cased, so matching against Alocity is reliable."""
    return str(raw or "").strip().lower()


def normalize_phone(raw: str | None, default_country_code: str = "1") -> str | None:
    """Convert to E.164, or return None when it cannot be recognised.

    Alocity's validator accepts ``+19548932884`` and rejects ``954-893-2884`` with
    ``error_phonenumber_invalid_format`` — even though one page of Alocity's own
    documentation shows the dashed form. Established empirically against the live API,
    which is why every number is normalized here rather than at the point of use.
    """
    text = str(raw or "").strip()
    if not text:
        return None

    text = _EXTENSION.sub("", text)
    had_plus = text.lstrip().startswith("+")
    digits = "".join(_DIGITS.findall(text))
    if not digits:
        return None

    country = "".join(_DIGITS.findall(str(default_country_code or "1"))) or "1"

    if had_plus:
        return f"+{digits}" if len(digits) >= 8 else None

    if country == "1":
        if len(digits) == 10:
            return f"+1{digits}"
        if len(digits) == 11 and digits.startswith("1"):
            return f"+{digits}"
        # 7-digit local numbers and anything shorter cannot be dialled internationally.
        if len(digits) < 10:
            return None
        return f"+{digits}"

    if digits.startswith(country):
        return f"+{digits}"
    return f"+{country}{digits}"


#: How a header is recognised, most specific first. Order matters: "alt phone" must not
#: win the phone slot, and "email" must not be claimed by a generic "name" rule.
_HEADER_HINTS: tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...] = (
    ("email", ("email", "e-mail", "mail addr", "emailaddress"), ()),
    ("first_name", ("given name", "first name", "firstname", "given", "forename"), ()),
    ("last_name", ("surname", "last name", "lastname", "family name"), ()),
    ("member_number", ("member#", "member no", "member number", "membernumber", "member id"), ()),
    ("phone", ("phone", "mobile", "cell", "telephone", "tel"), ("alt", "alternate", "secondary",
                                                                "work", "office", "fax", "2")),
)


def suggest_column_map(headers: Iterable[str]) -> dict[str, str]:
    """Guess a column map from an export's real headers.

    Getting the mapping wrong is the single most common reason a cycle silently creates
    nobody, and the headers a vendor actually sends are rarely the ones in the sample. This
    reads the file and proposes the mapping, so the setup is a confirmation rather than a
    guess.
    """
    remaining = [str(header).strip() for header in headers if str(header).strip()]
    mapping: dict[str, str] = {}

    for internal, wanted, avoid in _HEADER_HINTS:
        best: str | None = None
        best_score = 0
        for header in remaining:
            lowered = header.lower()
            if any(token in lowered for token in avoid):
                continue
            for rank, token in enumerate(wanted):
                if token in lowered:
                    # An exact header beats a substring, and an earlier hint beats a later one.
                    score = 100 - rank + (50 if lowered == token else 0)
                    if score > best_score:
                        best, best_score = header, score
                    break
        if best is not None:
            mapping[best] = internal
            remaining.remove(best)

    return mapping


def normalize_member_number(raw: str | None, *, pad_to: int = 6, pattern: str = r"^\d{6}[A-Z]?$") -> str | None:
    """Six digits, zero-padded, with an optional single uppercase suffix for a dependent."""
    text = str(raw or "").strip().upper()
    if not text:
        return None

    suffix = ""
    if text and text[-1].isalpha():
        suffix = text[-1]
        text = text[:-1]

    digits = "".join(_DIGITS.findall(text))
    if not digits:
        return None
    if pad_to:
        digits = digits.rjust(pad_to, "0")

    candidate = f"{digits}{suffix}"
    if pattern:
        try:
            if not re.match(pattern, candidate):
                return None
        except re.error:
            return None
    return candidate


# --------------------------------------------------------------------------------------
# Parsing
# --------------------------------------------------------------------------------------

def parse_export(
    data: bytes | str,
    config: dict[str, Any],
    *,
    filename: str = "",
) -> ParseResult:
    """Parse one export into usable records plus the rows that were set aside."""
    encoding = str(get_value(config, "vendor_source.encoding", "utf-8-sig") or "utf-8-sig")
    delimiter_setting = str(get_value(config, "vendor_source.delimiter", "auto") or "auto")
    column_map = get_value(config, "vendor_source.column_map", {}) or {}
    default_cc = str(get_value(config, "vendor_source.default_country_code", "1") or "1")
    require_phone = bool(get_value(config, "vendor_source.require_phone", True))
    member_enabled = bool(get_value(config, "member_number.enabled", False))
    member_pattern = str(get_value(config, "member_number.pattern", r"^\d{6}[A-Z]?$") or "")
    member_pad = int(get_value(config, "member_number.pad_to_length", 6) or 0)

    if isinstance(data, bytes):
        try:
            text = data.decode(encoding)
        except UnicodeDecodeError:
            logger.warning("Export is not valid %s; falling back to latin-1.", encoding)
            text = data.decode("latin-1", errors="replace")
    else:
        text = data

    text = text.lstrip("﻿")
    if not text.strip():
        raise VendorSourceError(f"The export {filename or '(unnamed)'} is empty.")

    delimiter = _resolve_delimiter(text, delimiter_setting)
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    headers = [str(name or "").strip() for name in (reader.fieldnames or [])]
    if not headers:
        raise VendorSourceError(f"The export {filename or '(unnamed)'} has no header row.")

    lookup = _build_header_lookup(headers, column_map, filename)

    records: list[VendorRecord] = []
    skipped: list[SkippedRow] = []
    seen_emails: set[str] = set()

    for index, row in enumerate(reader, start=2):  # row 1 is the header
        cleaned = {str(key or "").strip(): str(value or "").strip() for key, value in row.items() if key}

        first_name = cleaned.get(lookup.get("first_name", ""), "")
        last_name = cleaned.get(lookup.get("last_name", ""), "")
        email = normalize_email(cleaned.get(lookup.get("email", ""), ""))
        phone_raw = cleaned.get(lookup.get("phone", ""), "")

        if not email:
            skipped.append(SkippedRow(index, "no email address", cleaned))
            continue
        if "@" not in email or email.startswith("@") or email.endswith("@"):
            skipped.append(SkippedRow(index, f"email address is not usable ({email})", cleaned))
            continue
        if not first_name or not last_name:
            missing = "first name" if not first_name else "last name"
            skipped.append(SkippedRow(index, f"no {missing}", cleaned))
            continue
        if email in seen_emails:
            skipped.append(SkippedRow(index, f"duplicate email address in this file ({email})", cleaned))
            continue

        phone = normalize_phone(phone_raw, default_cc)
        if phone is None and require_phone:
            reason = "no phone number" if not phone_raw else f"phone number is not usable ({phone_raw})"
            skipped.append(SkippedRow(index, reason, cleaned))
            continue

        member_number = None
        if member_enabled and "member_number" in lookup:
            member_number = normalize_member_number(
                cleaned.get(lookup["member_number"], ""),
                pad_to=member_pad,
                pattern=member_pattern,
            )
            if member_number is None and cleaned.get(lookup["member_number"], ""):
                logger.warning(
                    "Row %d: member number %r does not match the expected format; it will not be sent.",
                    index, cleaned.get(lookup["member_number"], ""),
                )

        seen_emails.add(email)
        records.append(
            VendorRecord(
                first_name=first_name,
                last_name=last_name,
                email=email,
                phone=phone or "",
                member_number=member_number,
                source_row=index,
            )
        )

    return ParseResult(filename=filename, records=records, skipped=skipped, headers=headers)


def _build_header_lookup(
    headers: Iterable[str],
    column_map: dict[str, str],
    filename: str,
) -> dict[str, str]:
    """Map internal field names onto the export's actual header spellings.

    Matching is case-insensitive and whitespace-tolerant. A missing mapped column stops
    the run immediately with a message naming the missing field and listing every header
    that was actually found — so the problem is obvious rather than silent.
    """
    header_list = [str(header).strip() for header in headers]
    by_normal = {header.strip().lower(): header for header in header_list}

    lookup: dict[str, str] = {}
    missing: list[str] = []

    for vendor_header, internal in column_map.items():
        internal_name = str(internal).strip().lower()
        actual = by_normal.get(str(vendor_header).strip().lower())
        if actual is None:
            # The member number is optional in the strongest sense: an export that does
            # not carry one is perfectly normal, and must still process. Reading it is on
            # by default precisely so that any export which *does* carry one is captured
            # from day one — that must never turn an export which does not into a failure.
            if internal_name in OPTIONAL_INTERNAL_FIELDS:
                continue
            missing.append(f"{internal_name} (expected column '{vendor_header}')")
            continue
        lookup[internal_name] = actual

    required = ["first_name", "last_name", "email", "phone"]
    for name in required:
        if name not in lookup and not any(entry.startswith(name) for entry in missing):
            missing.append(f"{name} (no column mapped)")

    if missing:
        raise VendorSourceError(
            f"The export {filename or '(unnamed)'} is missing a mapped column for "
            f"{'; '.join(missing)}. Headers found: {', '.join(header_list) or '(none)'}. "
            f"Fix vendor_source.column_map — no code change is needed."
        )

    return lookup


def detect_delimiter(text: str, setting: str = "auto") -> str:
    """The delimiter an export uses — honouring the configured override when there is one."""
    return _resolve_delimiter(text, setting)


def _resolve_delimiter(text: str, setting: str) -> str:
    if setting and setting != "auto":
        return setting
    sample = "\n".join(text.splitlines()[:5])
    try:
        return csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
    except Exception:
        return ","


# --------------------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------------------

def _newest_first(files: list[VendorFile]) -> list[VendorFile]:
    epoch = datetime.fromtimestamp(0, tz=timezone.utc)
    return sorted(files, key=lambda item: (item.modified or epoch, item.name), reverse=True)


def _parse_mlsd_time(value: str | None) -> datetime | None:
    if not value:
        return None
    for fmt in ("%Y%m%d%H%M%S.%f", "%Y%m%d%H%M%S"):
        try:
            return datetime.strptime(value, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def _ftp_mdtm(client: FTP, name: str) -> datetime | None:
    try:
        response = client.sendcmd(f"MDTM {name}")
        return _parse_mlsd_time(response.split(maxsplit=1)[-1].strip())
    except Exception:
        return None


def _quietly_close(resource: Any) -> None:
    for method in ("quit", "close"):
        closer = getattr(resource, method, None)
        if closer is None:
            continue
        try:
            closer()
            return
        except Exception:
            continue
