from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class CameraHealth:
    camera_code: str
    camera_name: str

    is_online: bool = False
    is_running: bool = False
    reconnect_attempts: int = 0
    frames_read: int = 0
    last_frame_time: datetime | None = None
    last_error: str | None = None
    fps_estimate: float = 0.0
    last_started_at: datetime | None = None
    last_stopped_at: datetime | None = None

    def mark_started(self) -> None:
        self.is_running = True
        self.last_started_at = datetime.utcnow()

    def mark_stopped(self) -> None:
        self.is_running = False
        self.is_online = False
        self.last_stopped_at = datetime.utcnow()

    def mark_online(self) -> None:
        self.is_online = True

    def mark_offline(self, error: str | None = None) -> None:
        self.is_online = False
        self.last_error = error

    def mark_frame_read(self) -> None:
        self.frames_read += 1
        self.last_frame_time = datetime.utcnow()