from pathlib import Path
import yaml

from app.core.paths import CONFIG_DIR


def load_yaml_file(path: Path) -> dict:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


def load_main_config() -> dict:
    return load_yaml_file(CONFIG_DIR / "config.yaml")


def load_schema_config() -> dict:
    return load_yaml_file(CONFIG_DIR / "schema.yaml")


def load_feature_defaults() -> dict:
    return load_yaml_file(CONFIG_DIR / "feature_defaults.yaml")