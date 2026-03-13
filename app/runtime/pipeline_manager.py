from app.runtime.camera_worker import CameraWorker
from app.runtime.worker_registry import WorkerRegistry


class PipelineManager:
    def __init__(
        self,
        config: dict,
        camera_service=None,
        occupancy_service=None,
    ) -> None:
        self.config = config
        self.camera_service = camera_service
        self.occupancy_service = occupancy_service
        self.registry = WorkerRegistry()

    def build_camera_workers(self) -> None:
        for camera_cfg in self.config.get("cameras", []):
            worker = CameraWorker(
                camera_config=camera_cfg,
                global_config=self.config,
                camera_service=self.camera_service,
                occupancy_service=self.occupancy_service,
            )
            self.registry.register_camera_worker(worker)

    def start_enabled_cameras(self) -> None:
        for worker in self.registry.get_all_camera_workers():
            if worker.camera_config.get("enabled", False):
                worker.start()

    def stop_all(self) -> None:
        self.registry.stop_all()

    def get_registry(self) -> WorkerRegistry:
        return self.registry