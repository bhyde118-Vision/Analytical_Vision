from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]

CONFIG_DIR = PROJECT_ROOT / "config"
ASSETS_DIR = PROJECT_ROOT / "assets"
DATA_DIR = PROJECT_ROOT / "data"
LOGS_DIR = PROJECT_ROOT / "logs"

DB_PATH = DATA_DIR / "app.db"
BACKUPS_DIR = DATA_DIR / "backups"
EXPORTS_DIR = DATA_DIR / "exports"
UPLOADS_DIR = DATA_DIR / "uploads"
INCIDENTS_DIR = DATA_DIR / "incidents"
HOTLIST_DIR = DATA_DIR / "hotlist"
CACHE_DIR = DATA_DIR / "cache"

MODELS_DIR = ASSETS_DIR / "models"
CREDS_DIR = ASSETS_DIR / "creds"
ICONS_DIR = ASSETS_DIR / "icons"
MAPS_DIR = ASSETS_DIR / "maps"
DEMO_DIR = ASSETS_DIR / "demo"