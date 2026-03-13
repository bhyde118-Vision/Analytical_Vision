from app.runtime.camera_worker import CameraWorker


class WorkerRegistry:
    def __init__(self) -> None:
        self._camera_workers: dict[str, CameraWorker] = {}

    def register_camera_worker(self, worker: CameraWorker) -> None:
        self._camera_workers[worker.camera_code] = worker

    def get_camera_worker(self, camera_code: str) -> CameraWorker | None:
        return self._camera_workers.get(camera_code)

    def get_all_camera_workers(self) -> list[CameraWorker]:
        return list(self._camera_workers.values())

    def start_all(self) -> None:
        for worker in self._camera_workers.values():
            worker.start()

    def stop_all(self) -> None:
        for worker in self._camera_workers.values():
            worker.stop()

    def get_health_snapshots(self) -> list[dict]:
        return [worker.get_health_snapshot() for worker in self._camera_workers.values()]