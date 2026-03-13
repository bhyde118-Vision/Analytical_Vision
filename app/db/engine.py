from sqlalchemy import create_engine

from app.config.settings_runtime import load_runtime_settings

_engine = None


def get_engine():
    global _engine
    if _engine is None:
        config = load_runtime_settings()
        sqlite_path = config["database"]["sqlite_path"]
        _engine = create_engine(f"sqlite:///{sqlite_path}", echo=False, future=True)
    return _engine