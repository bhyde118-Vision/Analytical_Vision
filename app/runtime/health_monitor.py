from app.runtime.worker_registry import WorkerRegistry


class HealthMonitor:
    def __init__(self, registry: WorkerRegistry) -> None:
        self.registry = registry

    def get_camera_health_summary(self) -> list[dict]:
        return self.registry.get_health_snapshots()