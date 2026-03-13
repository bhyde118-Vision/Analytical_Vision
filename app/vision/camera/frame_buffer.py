import threading
from typing import Any


class FrameBuffer:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._frame: Any = None
        self._frame_index: int = 0

    def set_frame(self, frame: Any) -> None:
        with self._lock:
            self._frame = frame
            self._frame_index += 1

    def get_latest_frame(self) -> tuple[Any, int]:
        with self._lock:
            return self._frame, self._frame_index