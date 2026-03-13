import os
from functools import lru_cache
from pathlib import Path


# Force Ultralytics to use a local writable config directory
_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_ULTRA_DIR = _PROJECT_ROOT / "data" / "cache" / "ultralytics"
_ULTRA_DIR.mkdir(parents=True, exist_ok=True)

os.environ.setdefault("YOLO_CONFIG_DIR", str(_ULTRA_DIR))


@lru_cache(maxsize=4)
def load_yolo_model(model_path: str):
    # Lazy import so Ultralytics is only loaded when actually needed
    from ultralytics import YOLO
    return YOLO(model_path)