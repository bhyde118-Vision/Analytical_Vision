"""FTP and FTPS ingestion, against a real FTP server.

The proof of concept shipped this path written and unit-tested but never pointed at an
actual server — "implemented, not yet tested" was open item #2. These tests run a real FTP
server in-process, so the transport is exercised for real: login, directory change,
listing, MLSD and its fallback, binary retrieval, and a full cycle that provisions
residents from a file that only ever existed on the server.

Skipped automatically if pyftpdlib is not installed, so they never block a build.
"""

from __future__ import annotations

import threading

import pytest

pyftpdlib = pytest.importorskip("pyftpdlib", reason="the FTP tests need pyftpdlib")

from pyftpdlib.authorizers import DummyAuthorizer  # noqa: E402
from pyftpdlib.handlers import FTPHandler  # noqa: E402
from pyftpdlib.servers import FTPServer  # noqa: E402

from alocity_link.errors import VendorSourceError  # noqa: E402
from alocity_link.schema import set_value  # noqa: E402
from alocity_link.scheduler import Engine  # noqa: E402
from alocity_link.tools import mock_alocity  # noqa: E402
from alocity_link.vendor_source import FtpSource, source_from_config  # noqa: E402

USERNAME = "jonas"
PASSWORD = "export-password"


@pytest.fixture
def ftp_server(home, tmp_path):
    """A real FTP server serving a folder, the way the vendor's would."""
    root = tmp_path / "ftp_root"
    incoming = root / "incoming"
    incoming.mkdir(parents=True)

    authorizer = DummyAuthorizer()
    authorizer.add_user(USERNAME, PASSWORD, str(root), perm="elradfmw")

    handler = FTPHandler
    handler.authorizer = authorizer
    handler.banner = "alocity-link test server"

    server = FTPServer(("127.0.0.1", 0), handler)
    port = server.address[1]
    thread = threading.Thread(target=server.serve_forever, kwargs={"timeout": 0.2}, daemon=True)
    thread.start()

    yield {"port": port, "root": root, "incoming": incoming}

    server.close_all()
    thread.join(timeout=5)


@pytest.fixture
def ftp_config(config, ftp_server, sample_csv):
    # write_bytes, not write_text: on Windows text mode turns every \n into \r\n, so the
    # file on the server would not be the string this test then compares against.
    (ftp_server["incoming"] / "WI_EXPORT_20260806.csv").write_bytes(sample_csv.encode("utf-8"))

    set_value(config, "vendor_source.mode", "ftp")
    set_value(config, "vendor_source.ftp.host", "127.0.0.1")
    set_value(config, "vendor_source.ftp.port", ftp_server["port"])
    set_value(config, "vendor_source.ftp.username", USERNAME)
    set_value(config, "vendor_source.ftp.password", PASSWORD)
    set_value(config, "vendor_source.ftp.watch_folder", "/incoming")
    return config


# ------------------------------------------------------------------- transport

def test_it_connects_and_lists_the_vendor_folder(ftp_config):
    source = source_from_config(ftp_config)
    files = source.list_files("*.csv")

    assert [file.name for file in files] == ["WI_EXPORT_20260806.csv"]
    assert files[0].size > 0
    assert files[0].modified is not None


def test_the_pattern_filters_what_counts_as_an_export(ftp_config, ftp_server):
    (ftp_server["incoming"] / "readme.txt").write_text("not an export", encoding="utf-8")
    (ftp_server["incoming"] / "WI_EXPORT_20260807.csv").write_text("a,b\n1,2\n", encoding="utf-8")

    names = [file.name for file in source_from_config(ftp_config).list_files("*.csv")]
    assert "readme.txt" not in names
    assert len(names) == 2


def test_the_newest_file_comes_first(ftp_config, ftp_server):
    import os
    import time

    older = ftp_server["incoming"] / "WI_EXPORT_20260801.csv"
    older.write_text("a,b\n1,2\n", encoding="utf-8")
    os.utime(older, (time.time() - 86400, time.time() - 86400))

    files = source_from_config(ftp_config).list_files("*.csv")
    assert files[0].name == "WI_EXPORT_20260806.csv"


def test_it_retrieves_the_file_intact(ftp_config, sample_csv):
    """Byte for byte — an ASCII-mode transfer would rewrite the line endings."""
    data = source_from_config(ftp_config).read_file("WI_EXPORT_20260806.csv")
    assert data == sample_csv.encode("utf-8")
    assert b"\r\n" not in data


def test_a_file_with_a_byte_order_mark_survives_the_transfer(ftp_config, ftp_server):
    """Excel-exported CSVs carry a BOM, and FTP must not mangle it."""
    name = "WI_EXPORT_BOM.csv"
    (ftp_server["incoming"] / name).write_bytes(
        "given name,surname,email addr,phone\nJane,Doe,jane@example.com,9545550143\n".encode("utf-8-sig")
    )

    from alocity_link.vendor_source import parse_export

    data = source_from_config(ftp_config).read_file(name)
    assert data.startswith(b"\xef\xbb\xbf")
    assert len(parse_export(data, ftp_config, filename=name).records) == 1


def test_a_wrong_password_fails_with_a_useful_message(ftp_config):
    set_value(ftp_config, "vendor_source.ftp.password", "wrong")
    with pytest.raises(VendorSourceError) as excinfo:
        source_from_config(ftp_config).list_files("*.csv")

    message = str(excinfo.value)
    assert "Could not connect" in message
    assert "127.0.0.1" in message


def test_an_unreachable_host_fails_with_a_useful_message(config):
    source = FtpSource("127.0.0.1", 1, "u", "p", "/incoming", timeout=3)
    with pytest.raises(VendorSourceError) as excinfo:
        source.list_files("*.csv")
    assert "127.0.0.1:1" in str(excinfo.value)


def test_a_missing_remote_folder_is_reported(ftp_config):
    set_value(ftp_config, "vendor_source.ftp.watch_folder", "/nowhere")
    with pytest.raises(VendorSourceError):
        source_from_config(ftp_config).list_files("*.csv")


def test_the_listing_falls_back_when_mlsd_is_unavailable(ftp_config, monkeypatch):
    """Older servers do not support MLSD; the client must still find the file."""
    from ftplib import FTP

    def no_mlsd(self, *args, **kwargs):
        raise Exception("500 Unknown command")

    monkeypatch.setattr(FTP, "mlsd", no_mlsd)

    files = source_from_config(ftp_config).list_files("*.csv")
    assert [file.name for file in files] == ["WI_EXPORT_20260806.csv"]


def test_the_connection_test_reports_what_it_found(ftp_config):
    message = source_from_config(ftp_config).test_connection()
    assert "Connected to FTP 127.0.0.1" in message


def test_nothing_on_the_vendor_server_is_modified(ftp_config, ftp_server):
    """The connection is read-only in every mode — this is what proves it."""
    before = {path.name: path.read_bytes() for path in ftp_server["incoming"].iterdir()}

    source = source_from_config(ftp_config)
    source.list_files("*.csv")
    source.read_file("WI_EXPORT_20260806.csv")
    source.after_processed("WI_EXPORT_20260806.csv")   # archiving must never touch the server

    after = {path.name: path.read_bytes() for path in ftp_server["incoming"].iterdir()}
    assert before == after


# ---------------------------------------------------------------- full cycle

def test_a_full_cycle_provisions_residents_from_a_file_on_the_ftp_server(ftp_config):
    """End to end over FTP: the file only ever exists on the server."""
    server = mock_alocity.serve(0, seed=2)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    set_value(ftp_config, "alocity_api.base_url",
              f"http://127.0.0.1:{port}/v1/integration-management")

    try:
        engine = Engine(ftp_config, dry_run=False, runner="test", publish_status=False)
        with engine:
            summary = engine.run_cycle(trigger="test")
            invited = engine.run_selfie_sweep()

        assert summary is not None
        assert summary.filename == "WI_EXPORT_20260806.csv"
        assert summary.new_users_created == 3
        assert invited == 3
        assert len(server.mock_state.users) == 5
    finally:
        server.shutdown()
        server.server_close()


def test_the_same_export_is_not_processed_twice_over_ftp(ftp_config):
    server = mock_alocity.serve(0, seed=2)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    set_value(ftp_config, "alocity_api.base_url",
              f"http://127.0.0.1:{port}/v1/integration-management")

    try:
        engine = Engine(ftp_config, dry_run=False, runner="test", publish_status=False)
        with engine:
            engine.run_cycle(trigger="test")
            assert engine.run_cycle(trigger="test") is None
    finally:
        server.shutdown()
        server.server_close()


def test_a_second_days_file_is_picked_up(ftp_config, ftp_server):
    """The steady state: one new file a day, each processed once."""
    server = mock_alocity.serve(0, seed=0)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    set_value(ftp_config, "alocity_api.base_url",
              f"http://127.0.0.1:{port}/v1/integration-management")

    try:
        engine = Engine(ftp_config, dry_run=False, runner="test", publish_status=False)
        with engine:
            first = engine.run_cycle(trigger="test")
            assert first.new_users_created == 3

            (ftp_server["incoming"] / "WI_EXPORT_20260807.csv").write_text(
                "member#,surname,given name,phone,alt.phone,email addr\n"
                "052634,Doe,Jane,954-893-2884,,jane.doe@example.com\n"
                "099999,Newcomer,Nina,954-555-0190,,nina.newcomer@example.com\n",
                encoding="utf-8",
            )

            second = engine.run_cycle(trigger="test")
            assert second is not None
            assert second.filename == "WI_EXPORT_20260807.csv"
            assert second.new_users_created == 1        # only Nina is new
            assert second.already_provisioned == 1
    finally:
        server.shutdown()
        server.server_close()
