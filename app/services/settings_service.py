from app.config.merge import deep_merge
from app.config.settings_runtime import load_runtime_settings


class SettingsService:
    def __init__(self) -> None:
        self._settings = load_runtime_settings()

    def get_all(self) -> dict:
        return self._settings

    def get_section(self, section_name: str) -> dict:
        return self._settings.get(section_name, {})

    def reload(self) -> dict:
        self._settings = load_runtime_settings()
        return self._settings

    def merge_override(self, override_payload: dict) -> dict:
        self._settings = deep_merge(self._settings, override_payload)
        return self._settings