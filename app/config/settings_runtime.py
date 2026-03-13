from app.config.loader import load_main_config
from app.config.schema import validate_main_config


def load_runtime_settings() -> dict:
    config = load_main_config()
    validate_main_config(config)
    return config