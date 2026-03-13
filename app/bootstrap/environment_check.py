from pathlib import Path

from app.core.paths import (
    DATA_DIR,
    LOGS_DIR,
    BACKUPS_DIR,
    EXPORTS_DIR,
    UPLOADS_DIR,
    INCIDENTS_DIR,
    HOTLIST_DIR,
    CACHE_DIR,
    ASSETS_DIR,
    MODELS_DIR,
    CREDS_DIR,
    ICONS_DIR,
    MAPS_DIR,
    DEMO_DIR,
)


def ensure_runtime_directories() -> None:
    required_dirs = [
        DATA_DIR,
        LOGS_DIR,
        BACKUPS_DIR,
        EXPORTS_DIR,
        UPLOADS_DIR,
        INCIDENTS_DIR,
        HOTLIST_DIR,
        CACHE_DIR,
        ASSETS_DIR,
        MODELS_DIR,
        CREDS_DIR,
        ICONS_DIR,
        MAPS_DIR,
        DEMO_DIR,
    ]
    for directory in required_dirs:
        Path(directory).mkdir(parents=True, exist_ok=True)