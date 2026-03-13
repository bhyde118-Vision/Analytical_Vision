from app.core.exceptions import ConfigValidationError


def require_keys(data: dict, keys: list[str]) -> None:
    for key in keys:
        if key not in data:
            raise ConfigValidationError(f"Missing required config key: {key}")