from app.config.loader import load_feature_defaults


def get_default_feature_settings() -> dict:
    return load_feature_defaults().get("feature_defaults", {})