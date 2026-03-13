from app.bootstrap.environment_check import ensure_runtime_directories
from app.bootstrap.migrations import run_startup_migrations
from app.bootstrap.dependency_container import build_dependency_container
from app.config.settings_runtime import load_runtime_settings
from app.db.engine import get_engine
from app.db.base import Base
from app.db import models  # noqa: F401
from app.db.seed import seed_initial_data


def bootstrap_application() -> dict:
    ensure_runtime_directories()

    config = load_runtime_settings()

    engine = get_engine()
    Base.metadata.create_all(bind=engine)

    run_startup_migrations()
    seed_initial_data()

    container = build_dependency_container(config=config)

    # Auto-start enabled camera workers
    pipeline_manager = container.get("pipeline_manager")
    if pipeline_manager is not None:
        pipeline_manager.start_enabled_cameras()

    return {
        "config": config,
        "engine": engine,
        "container": container,
    }