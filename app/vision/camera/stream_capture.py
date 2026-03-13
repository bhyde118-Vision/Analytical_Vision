import cv2


class StreamCapture:
    def __init__(self, stream_url: str, buffer_size: int = 1) -> None:
        self.stream_url = str(stream_url or "")
        self.buffer_size = max(1, int(buffer_size))
        self.cap: cv2.VideoCapture | None = None

    def _is_rtsp(self) -> bool:
        return self.stream_url.lower().startswith("rtsp://")

    def open(self) -> bool:
        self.release()

        # RTSP: prefer FFMPEG when possible
        if self._is_rtsp():
            self.cap = cv2.VideoCapture(self.stream_url, cv2.CAP_FFMPEG)
            if self.cap is None or not self.cap.isOpened():
                self.cap = cv2.VideoCapture(self.stream_url)
        else:
            # Local files / demo video: use default backend
            self.cap = cv2.VideoCapture(self.stream_url)

        if self.cap is None or not self.cap.isOpened():
            return False

        try:
            self.cap.set(cv2.CAP_PROP_BUFFERSIZE, self.buffer_size)
        except Exception:
            pass

        return True

    def read(self):
        if self.cap is None:
            return False, None
        return self.cap.read()

    def grab(self) -> bool:
        if self.cap is None:
            return False
        return self.cap.grab()

    def retrieve(self):
        if self.cap is None:
            return False, None
        return self.cap.retrieve()

    def read_latest(self, max_grabs: int = 3):
        """
        RTSP: try to flush stale buffered frames and get the freshest one.
        Local files: just read normally.
        """
        if self.cap is None:
            return False, None

        if not self._is_rtsp():
            return self.read()

        last_ok = False
        last_frame = None

        for _ in range(max(1, int(max_grabs))):
            ok = self.cap.grab()
            if not ok:
                break

        ok, frame = self.cap.retrieve()
        if ok and frame is not None:
            last_ok = True
            last_frame = frame

        if not last_ok:
            ok, frame = self.cap.read()
            if ok and frame is not None:
                return True, frame

        return last_ok, last_frame

    def release(self) -> None:
        if self.cap is not None:
            try:
                self.cap.release()
            except Exception:
                pass
            self.cap = None

    def is_opened(self) -> bool:
        return self.cap is not None and self.cap.isOpened()