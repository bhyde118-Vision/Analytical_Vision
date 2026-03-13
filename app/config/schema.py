from app.config.loader import load_schema_config
from app.core.validators import require_keys


def validate_main_config(config: dict) -> None:
    schema = load_schema_config()
    required_keys = schema.get("required_top_level_keys", [])
    require_keys(config, required_keys)