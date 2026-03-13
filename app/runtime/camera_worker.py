import threading
import time

from app.vision.camera.camera_health import CameraHealth
from app.vision.camera.frame_buffer import FrameBuffer
from app.vision.camera.reconnect_manager import ReconnectManager
from app.vision.camera.stream_capture import StreamCapture
from app.vision.detection.yolo_detector import YoloDetector
from app.vision.tracking.bytetrack_wrapper import ByteTrackWrapper
from app.vision.analytics.tripwire_engine import TripwireEngine
from app.vision.analytics.transition_engine import TransitionEngine


class CameraWorker:
    def __init__(
        self,
        camera_config: dict,
        global_config: dict | None = None,
        camera_service=None,
        occupancy_service=None,
    ) -> None:
        self.camera_config = camera_config
        self.global_config = global_config or {}
        self.camera_service = camera_service
        self.occupancy_service = occupancy_service

        self.camera_code = camera_config["camera_id"]
        self.camera_name = camera_config["name"]
        self.stream_url = str(camera_config.get("stream_url", ""))
        self.buffer_size = int(camera_config.get("buffer_size", 1))
        self.target_fps = int(camera_config.get("fps", 0))
        self.drop_frame_threshold_ms = int(camera_config.get("drop_frame_threshold_ms", 250))

        self.features_cfg = self.global_config.get("features", {})
        self.vision_cfg = self.global_config.get("vision", {})
        self.transitions_cfg = self.global_config.get("transitions", [])

        self.detect_person_enabled = bool(
            self.features_cfg.get("detect_person_enabled", True)
        )

        self.model_path = self.vision_cfg.get("model_path", "assets/models/yolov8n.pt")
        self.confidence_threshold = float(self.vision_cfg.get("confidence_threshold", 0.15))
        self.device = str(self.vision_cfg.get("device", "cpu"))
        self.imgsz = int(self.vision_cfg.get("imgsz", 416))
        self.target = str(self.vision_cfg.get("target", "human"))
        self.min_area = int(self.vision_cfg.get("min_area", 1000))
        self.max_area = int(self.vision_cfg.get("max_area", 800000))
        self.frame_skip = int(self.vision_cfg.get("frame_skip", 1))
        self.max_fps = int(self.vision_cfg.get("max_fps", 10))
        self.tracker_config_path = self.vision_cfg.get("tracker_config_path", "assets/models/bytetrack.yaml")

        self.detector: YoloDetector | None = None
        self.tracker: ByteTrackWrapper | None = None
        self.tripwire_engine: TripwireEngine | None = None
        self.transition_engine: TransitionEngine | None = None

        self._detector_failed = False
        self._tracker_failed = False
        self._tripwire_loaded = False
        self._transition_loaded = False

        self.latest_detections: list[dict] = []
        self.latest_tracks: list[dict] = []
        self._last_detection_frame_index: int = -1

        self.track_history: dict[int, list[tuple[int, int]]] = {}

        self.health = CameraHealth(
            camera_code=self.camera_code,
            camera_name=self.camera_name,
        )

        self.frame_buffer = FrameBuffer()
        self.reconnect_manager = ReconnectManager(max_attempts=10, delay_seconds=2.0)

        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return

        self._stop_event.clear()

        self._thread = threading.Thread(
            target=self._run,
            daemon=True,
            name=f"CameraWorker-{self.camera_code}",
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()

        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)

        self.health.mark_stopped()

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def get_latest_frame(self):
        return self.frame_buffer.get_latest_frame()

    def get_latest_detections(self) -> tuple[list[dict], int]:
        if self.latest_tracks:
            return self.latest_tracks, self._last_detection_frame_index
        return self.latest_detections, self._last_detection_frame_index

    def get_latest_tracks(self) -> tuple[list[dict], int]:
        return self.latest_tracks, self._last_detection_frame_index

    def get_track_history(self) -> dict[int, list[tuple[int, int]]]:
        return self.track_history

    def get_health_snapshot(self) -> dict:
        return {
            "camera_code": self.health.camera_code,
            "camera_name": self.health.camera_name,
            "is_online": self.health.is_online,
            "is_running": self.health.is_running,
            "reconnect_attempts": self.health.reconnect_attempts,
            "frames_read": self.health.frames_read,
            "last_frame_time": self.health.last_frame_time,
            "last_error": self.health.last_error,
            "fps_estimate": self.health.fps_estimate,
            "last_started_at": self.health.last_started_at,
            "last_stopped_at": self.health.last_stopped_at,
            "detections_count": len(self.latest_detections),
            "tracks_count": len(self.latest_tracks),
            "detector_enabled": self.detect_person_enabled and not self._detector_failed,
            "tracker_enabled": not self._tracker_failed,
            "stream_url": self.stream_url,
        }

    def _ensure_detector(self) -> None:
        if not self.detect_person_enabled or self._detector_failed:
            return

        if self.detector is None:
            try:
                self.detector = YoloDetector(
                    model_path=self.model_path,
                    confidence_threshold=self.confidence_threshold,
                    device=self.device,
                    imgsz=self.imgsz,
                    target=self.target,
                    min_area=self.min_area,
                    max_area=self.max_area,
                )
            except Exception as exc:
                self._detector_failed = True
                self.health.last_error = f"Detector init failed: {exc}"
                self.detector = None

    def _ensure_tracker(self) -> None:
        if self._tracker_failed:
            return

        if self.tracker is None:
            try:
                self.tracker = ByteTrackWrapper(self.tracker_config_path)
            except Exception as exc:
                self._tracker_failed = True
                self.health.last_error = f"Tracker init failed: {exc}"
                self.tracker = None

    def _ensure_tripwire_engine(self) -> None:
        if self._tripwire_loaded:
            return

        self._tripwire_loaded = True

        tripwire_cfg = self.camera_config.get("tripwire", {})
        start_point = tripwire_cfg.get("start_point", [0, 0])
        end_point = tripwire_cfg.get("end_point", [0, 0])
        direction_axis = tripwire_cfg.get("direction", "vertical")
        side_rule = tripwire_cfg.get("side", "right_to_left")
        min_cross_interval_sec = tripwire_cfg.get("min_cross_interval_sec", 0.5)
        min_displacement_px = tripwire_cfg.get("min_displacement_px", 6)

        if self.camera_service is not None:
            try:
                tripwire = self.camera_service.get_tripwire_for_camera_code(self.camera_code)
                if tripwire is not None:
                    start_point = [tripwire.start_x, tripwire.start_y]
                    end_point = [tripwire.end_x, tripwire.end_y]
                    direction_axis = tripwire.direction_axis
                    side_rule = tripwire.side_rule
                    min_cross_interval_sec = tripwire.min_cross_interval_sec
                    min_displacement_px = tripwire.min_displacement_px
            except Exception as exc:
                self.health.last_error = f"Tripwire load fallback: {exc}"

        self.tripwire_engine = TripwireEngine(
            start_x=float(start_point[0]),
            start_y=float(start_point[1]),
            end_x=float(end_point[0]),
            end_y=float(end_point[1]),
            direction_axis=str(direction_axis),
            side_rule=str(side_rule),
            min_cross_interval_sec=float(min_cross_interval_sec),
            min_displacement_px=int(min_displacement_px),
        )

    def _ensure_transition_engine(self) -> None:
        if self._transition_loaded:
            return

        self._transition_loaded = True

        for transition_cfg in self.transitions_cfg:
            if str(transition_cfg.get("camera_id", "")) == self.camera_code and bool(transition_cfg.get("enabled", True)):
                self.transition_engine = TransitionEngine(transition_cfg)
                return

    def _run(self) -> None:
        self.health.mark_started()

        fps_window_start = time.time()
        fps_frame_counter = 0
        detect_counter = 0
        last_detect_time = time.time()

        self._ensure_tripwire_engine()
        self._ensure_transition_engine()

        while not self._stop_event.is_set():
            capture = StreamCapture(self.stream_url, buffer_size=self.buffer_size)

            try:
                opened = capture.open()
                if not opened:
                    self.health.reconnect_attempts += 1
                    self.health.mark_offline(f"Unable to open stream: {self.stream_url}")
                    self.reconnect_manager.wait_before_retry()
                    continue

                self.health.mark_online()
                self.health.last_error = None

                while not self._stop_event.is_set():
                    loop_start = time.time()

                    ok, frame = capture.read_latest(max_grabs=3)

                    if not ok or frame is None:
                        self.health.reconnect_attempts += 1
                        self.health.mark_offline("Frame read failed")
                        break

                    self.frame_buffer.set_frame(frame)
                    _, frame_index = self.frame_buffer.get_latest_frame()

                    self.health.mark_frame_read()
                    fps_frame_counter += 1
                    detect_counter += 1

                    now = time.time()
                    elapsed = now - fps_window_start
                    if elapsed >= 1.0:
                        self.health.fps_estimate = fps_frame_counter / elapsed
                        fps_frame_counter = 0
                        fps_window_start = now

                    should_run_detection = False

                    if self.detect_person_enabled and not self._detector_failed:
                        if self.frame_skip <= 1:
                            should_run_detection = True
                        elif (detect_counter % self.frame_skip) == 0:
                            should_run_detection = True

                        det_elapsed = now - last_detect_time
                        if self.max_fps > 0 and det_elapsed < (1.0 / self.max_fps):
                            should_run_detection = False

                    if should_run_detection:
                        try:
                            self._ensure_detector()

                            detections: list[dict] = []
                            tracks: list[dict] = []

                            if self.detector is not None:
                                detections = self.detector.detect(frame)

                            self.latest_detections = detections

                            if detections:
                                self._ensure_tracker()

                                if self.tracker is not None:
                                    try:
                                        tracks = self.tracker.update(detections, frame.shape)
                                    except Exception as exc:
                                        self._tracker_failed = True
                                        self.health.last_error = f"Tracker update failed: {exc}"
                                        tracks = []

                            self.latest_tracks = tracks
                            self._last_detection_frame_index = frame_index
                            last_detect_time = now

                            for t in tracks:
                                tid = int(t["track_id"])
                                center_x = int((t["x1"] + t["x2"]) / 2)
                                center_y = int((t["y1"] + t["y2"]) / 2)

                                if tid not in self.track_history:
                                    self.track_history[tid] = []

                                self.track_history[tid].append((center_x, center_y))
                                if len(self.track_history[tid]) > 30:
                                    self.track_history[tid].pop(0)

                                if self.tripwire_engine is not None and self.occupancy_service is not None:
                                    direction_label = self.tripwire_engine.process_track(
                                        track_id=tid,
                                        center_x=center_x,
                                        center_y=center_y,
                                        timestamp=now,
                                    )

                                    if direction_label is not None:
                                        try:
                                            if self.transition_engine is not None:
                                                resolved = self.transition_engine.resolve(direction_label)
                                                if resolved is not None:
                                                    source_area_code, destination_area_code = resolved
                                                    self.occupancy_service.record_area_transition_by_camera_code(
                                                        camera_code=self.camera_code,
                                                        track_id=tid,
                                                        source_area_code=source_area_code,
                                                        destination_area_code=destination_area_code,
                                                        direction_label=direction_label,
                                                        notes=f"{self.camera_name} track {tid}",
                                                    )
                                                else:
                                                    self.occupancy_service.record_tripwire_crossing_by_camera_code(
                                                        camera_code=self.camera_code,
                                                        track_id=tid,
                                                        direction_label=direction_label,
                                                        notes=f"{self.camera_name} track {tid}",
                                                    )
                                            else:
                                                self.occupancy_service.record_tripwire_crossing_by_camera_code(
                                                    camera_code=self.camera_code,
                                                    track_id=tid,
                                                    direction_label=direction_label,
                                                    notes=f"{self.camera_name} track {tid}",
                                                )
                                        except Exception as exc:
                                            self.health.last_error = f"Event write failed: {exc}"

                        except Exception as exc:
                            self.latest_detections = []
                            self.latest_tracks = []
                            self.health.last_error = f"Tracking/detection error: {exc}"

                    if self.target_fps > 0 and not self.stream_url.lower().startswith("rtsp://"):
                        elapsed_loop = time.time() - loop_start
                        sleep_time = max(0.0, (1.0 / self.target_fps) - elapsed_loop)
                        if sleep_time > 0:
                            time.sleep(sleep_time)

            except Exception as exc:
                self.health.mark_offline(f"Worker loop error: {exc}")

            finally:
                capture.release()

            if not self._stop_event.is_set():
                self.reconnect_manager.wait_before_retry()

        self.health.mark_stopped()