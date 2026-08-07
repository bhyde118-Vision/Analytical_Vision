"""Shared fixtures.

Every test runs against a throwaway installation root, so nothing here can touch a real
config.json, state file or log.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from alocity_link import paths  # noqa: E402
from alocity_link.schema import default_config, set_value  # noqa: E402

SAMPLE_CSV = """member#,surname,given name,phone,alt.phone,email addr
052634,Doe,Jane,954-893-2884,305-555-0110,jane.doe@example.com
052634A,Doe,Michael,(954) 893-2885,,michael.doe@example.com
075235,Alvarez,Sofia,9545550143,954-555-0199,SOFIA.ALVAREZ@example.com
075241,Silva,Mateus,954-555-0122,,
075242,,Priya,954-555-0111,,priya@example.com
075243,Weber,Hans,555-0100,,hans.weber@example.com
"""


@pytest.fixture
def home(tmp_path: Path, monkeypatch) -> Path:
    """A clean installation root for one test."""
    paths.set_app_root(tmp_path)
    paths.ensure_runtime_dirs()
    (tmp_path / "sample_data").mkdir(exist_ok=True)
    yield tmp_path
    paths.set_app_root(None)


@pytest.fixture
def config(home: Path) -> dict:
    """A valid configuration pointed at the throwaway root."""
    cfg = default_config()
    set_value(cfg, "alocity_api.access_key", "test-access-key")
    set_value(cfg, "alocity_api.base_url", "https://api.example.test/v1/integration-management")
    set_value(cfg, "vendor_source.local_folder", "./sample_data")
    set_value(cfg, "group_assignment.default_group_id", "765")
    set_value(cfg, "state_file", "./state/state.json")
    return cfg


@pytest.fixture
def sample_csv() -> str:
    """The sample export as text, so tests never import each other's modules."""
    return SAMPLE_CSV


@pytest.fixture
def export_file(home: Path) -> Path:
    target = home / "sample_data" / "WI_EXPORT_20260806.csv"
    target.write_text(SAMPLE_CSV, encoding="utf-8")
    return target
