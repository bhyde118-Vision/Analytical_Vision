"""The self-test that ships with the product.

If these ever fail, `alocity-link verify` is lying to whoever runs it on a customer's
machine — which is worse than not having it.
"""

from __future__ import annotations

from alocity_link import paths
from alocity_link.selftest import run_self_test, summary_line


def test_the_self_test_passes_every_check():
    result = run_self_test()
    assert result.ok, "\n".join(f"{check.name}: {check.detail}" for check in result.failures)
    assert len(result.checks) >= 15


def test_it_covers_the_behaviours_that_matter():
    names = {check.name for check in run_self_test().checks}
    for expected in (
        "Authentication",
        "Ingestion and parsing",
        "Reconciliation",
        "Dry run wrote nothing",
        "User creation",
        "Access group assignment",
        "Phone normalization",
        "Timezone database",
        "Selfie invitations",
        "Mobile credentials",
        "Idempotency",
        "State persistence",
    ):
        assert expected in names


def test_it_leaves_no_trace(tmp_path):
    """It must not disturb the installation it is run from."""
    paths.set_app_root(tmp_path)
    try:
        before = sorted(item.name for item in tmp_path.iterdir())
        result = run_self_test()
        after = sorted(item.name for item in tmp_path.iterdir())

        assert result.ok
        assert before == after
        assert paths.app_root() == tmp_path
    finally:
        paths.set_app_root(None)


def test_the_summary_line_reads_sensibly():
    result = run_self_test()
    line = summary_line(result)
    assert "self-test" in line
    assert f"{len(result.checks)}/{len(result.checks)}" in line


def test_the_cli_reports_success(capsys):
    from alocity_link.cli import main

    assert main(["verify"]) == 0
    output = capsys.readouterr().out
    assert "PASS" in output
    assert "FAIL" not in output
