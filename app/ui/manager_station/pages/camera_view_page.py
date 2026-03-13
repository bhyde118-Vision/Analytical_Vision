from __future__ import annotations

import cv2
import math

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QImage, QPixmap, QPainter, QPen, QColor, QFont
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QLabel,
    QPushButton,
    QComboBox,
    QHBoxLayout,
    QFrame,
    QSizePolicy,
)


class ClickablePreviewLabel(QLabel):
    clicked_position = Signal(int, int)
    mouse_moved_position = Signal(int, int)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.clicked_position.emit(int(event.position().x()), int(event.position().y()))
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        self.mouse_moved_position.emit(int(event.position().x()), int(event.position().y()))
        super().mouseMoveEvent(event)


class CameraViewPage(QWidget):

    PREVIEW_WIDTH = 800
    PREVIEW_HEIGHT = 450
    REFRESH_MS = 67

    def __init__(self, container: dict) -> None:
        super().__init__()

        self.container = container
        self.camera_service = container.get("camera_service")
        self.worker_registry = container.get("worker_registry")
        self.settings_service = container.get("settings_service")

        config = self.settings_service.get_all() if self.settings_service else {}

        self.manager_cfg = config.get("manager_station", {})
        self.display_cfg = config.get("display", {})
        self.colors_cfg = config.get("colors", {})
        self.features_cfg = config.get("features", {})

        self.coordinate_tool_enabled = self.manager_cfg.get("coordinate_tool_enabled", False)
        self.direction_overlay_enabled = self.manager_cfg.get("direction_overlay_enabled", True)

        self.show_tripwire = self.display_cfg.get("show_tripwire", True)
        self.show_detection_boxes = self.display_cfg.get("show_detection_boxes", True)
        self.show_tails = self.display_cfg.get("show_tails", False)
        self.show_id = self.display_cfg.get("show_id", False)
        self.tail_length = int(self.display_cfg.get("tail_length", 20))

        self.detect_person_enabled = self.features_cfg.get("detect_person_enabled", True)

        self.tripwire_color = self._qcolor_from_name(
            self.colors_cfg.get("tripwire", "orange"),
            QColor(255, 165, 0),
        )
        self.arrow_color = self._qcolor_from_name(
            self.colors_cfg.get("arrow", "cyan"),
            QColor(0, 255, 255),
        )
        self.tail_color = self._qcolor_from_name(
            self.colors_cfg.get("tail", "green"),
            QColor(0, 255, 127),
        )
        self.box_color = self._qcolor_from_name(
            self.colors_cfg.get("box", "purple"),
            QColor(170, 0, 255),
        )
        self.id_box_color = self._qcolor_from_name(
            self.colors_cfg.get("ID.box", "blue"),
            QColor(80, 160, 255),
        )

        self._current_camera_code: str | None = None
        self._last_rendered_frame_index: int = -1

        self._displayed_frame_shape: tuple[int, int] | None = None
        self._display_scale: float = 1.0
        self._display_offset_x: int = 0
        self._display_offset_y: int = 0
        self._last_base_pixmap: QPixmap | None = None

        self._draft_start: tuple[int, int] | None = None
        self._draft_end: tuple[int, int] | None = None
        self._edit_mode = False

        self._saved_direction_axis: str = "vertical"
        self._saved_side_rule: str = "right_to_left"
        self._latest_detections: list[dict] = []
        self._latest_tracks: list[dict] = []
        self._track_history: dict[int, list[tuple[int, int]]] = {}

        layout = QVBoxLayout(self)

        title = QLabel("Camera View")
        title.setObjectName("titleLabel")
        layout.addWidget(title)

        subtitle = QLabel(
            "Live camera preview, YOLO detections, tracking IDs, tails, tripwire overlay, and setup tools."
        )
        subtitle.setObjectName("mutedLabel")
        layout.addWidget(subtitle)

        controls_layout = QHBoxLayout()

        self.camera_selector = QComboBox()
        self.camera_selector.currentIndexChanged.connect(self._on_camera_changed)
        controls_layout.addWidget(self.camera_selector, 1)

        self.refresh_button = QPushButton("Refresh Cameras")
        self.refresh_button.clicked.connect(self.load_cameras)
        controls_layout.addWidget(self.refresh_button)

        layout.addLayout(controls_layout)

        if self.coordinate_tool_enabled:
            setup_layout = QHBoxLayout()

            self.edit_mode_button = QPushButton("Enable Tripwire Edit Mode")
            self.edit_mode_button.setCheckable(True)
            self.edit_mode_button.clicked.connect(self.toggle_edit_mode)
            setup_layout.addWidget(self.edit_mode_button)

            self.reset_points_button = QPushButton("Reset Draft Points")
            self.reset_points_button.clicked.connect(self.reset_draft_points)
            setup_layout.addWidget(self.reset_points_button)

            self.save_tripwire_button = QPushButton("Save Tripwire")
            self.save_tripwire_button.clicked.connect(self.save_tripwire)
            setup_layout.addWidget(self.save_tripwire_button)

            layout.addLayout(setup_layout)

        self.preview_frame = QFrame()
        self.preview_frame.setFixedSize(
            self.PREVIEW_WIDTH + 20,
            self.PREVIEW_HEIGHT + 20
        )
        self.preview_frame.setSizePolicy(
            QSizePolicy.Fixed,
            QSizePolicy.Fixed
        )

        preview_layout = QVBoxLayout(self.preview_frame)
        preview_layout.setContentsMargins(10, 10, 10, 10)

        self.preview_label = ClickablePreviewLabel("No camera selected")
        self.preview_label.setAlignment(Qt.AlignCenter)
        self.preview_label.setFixedSize(
            self.PREVIEW_WIDTH,
            self.PREVIEW_HEIGHT
        )
        self.preview_label.setScaledContents(False)
        self.preview_label.setMouseTracking(True)
        self.preview_label.clicked_position.connect(self.handle_preview_click)
        self.preview_label.mouse_moved_position.connect(self.handle_preview_mouse_move)
        self.preview_label.setStyleSheet(
            """
            background-color: #0D1117;
            border: 1px solid #2A3138;
            border-radius: 10px;
            color: #8B949E;
            font-size: 14px;
            """
        )

        preview_layout.addWidget(
            self.preview_label,
            0,
            Qt.AlignCenter
        )

        layout.addWidget(
            self.preview_frame,
            0,
            Qt.AlignHCenter
        )

        self.status_label = QLabel("Status: Unknown")
        self.status_label.setObjectName("mutedLabel")
        layout.addWidget(self.status_label)

        self.details_label = QLabel("Details: Waiting for worker data")
        self.details_label.setObjectName("mutedLabel")
        layout.addWidget(self.details_label)

        self.coord_label = QLabel("" if self.coordinate_tool_enabled else "Coordinate Tool: Disabled in config")
        self.coord_label.setObjectName("mutedLabel")
        layout.addWidget(self.coord_label)

        self.tripwire_label = QLabel(
            "Tripwire: No draft points selected"
            if self.coordinate_tool_enabled
            else "Tripwire: Coordinate tool disabled"
        )
        self.tripwire_label.setObjectName("mutedLabel")
        layout.addWidget(self.tripwire_label)

        self.detection_label = QLabel(
            "Detections: Enabled" if self.detect_person_enabled else "Detections: Disabled in config"
        )
        self.detection_label.setObjectName("mutedLabel")
        layout.addWidget(self.detection_label)

        layout.addStretch()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh_preview)
        self.timer.start(self.REFRESH_MS)

        self.load_cameras()

    def _qcolor_from_name(self, name: str, fallback: QColor) -> QColor:
        mapping = {
            "orange": QColor(255, 165, 0),
            "cyan": QColor(0, 255, 255),
            "green": QColor(0, 255, 127),
            "red": QColor(255, 80, 80),
            "blue": QColor(80, 160, 255),
            "white": QColor(255, 255, 255),
            "yellow": QColor(255, 215, 0),
            "magenta": QColor(255, 0, 255),
            "purple": QColor(170, 0, 255),
        }
        return mapping.get(str(name).strip().lower(), fallback)

    def load_cameras(self) -> None:
        self.camera_selector.blockSignals(True)
        self.camera_selector.clear()

        cameras = self.camera_service.get_all_cameras() if self.camera_service else []

        for cam in cameras:
            label = f"{cam.name} ({cam.camera_code})"
            self.camera_selector.addItem(label, cam.camera_code)

        self.camera_selector.blockSignals(False)

        if cameras:
            self._current_camera_code = cameras[0].camera_code
            self._last_rendered_frame_index = -1
            self.camera_selector.setCurrentIndex(0)
            self.load_saved_tripwire()
            self.refresh_preview()
        else:
            self._current_camera_code = None
            self._last_rendered_frame_index = -1
            self.preview_label.clear()
            self.preview_label.setText("No cameras configured")
            self.status_label.setText("Status: No cameras found")
            self.details_label.setText("Add cameras in config/config.yaml")

    def _on_camera_changed(self, index: int) -> None:
        camera_code = self.camera_selector.itemData(index)
        self._current_camera_code = camera_code
        self._last_rendered_frame_index = -1
        self.load_saved_tripwire()
        self.refresh_preview()

    def toggle_edit_mode(self) -> None:
        if not self.coordinate_tool_enabled:
            return

        self._edit_mode = self.edit_mode_button.isChecked()

        if self._edit_mode:
            self.edit_mode_button.setText("Disable Tripwire Edit Mode")
            self.tripwire_label.setText("Tripwire: EDIT MODE ACTIVE — click two points")
        else:
            self.edit_mode_button.setText("Enable Tripwire Edit Mode")
            self._update_tripwire_label()

    def _get_current_worker(self):
        if not self.worker_registry or not self._current_camera_code:
            return None
        return self.worker_registry.get_camera_worker(self._current_camera_code)

    def refresh_preview(self) -> None:
        worker = self._get_current_worker()

        if worker is None:
            self.preview_label.clear()
            self.preview_label.setText("Worker not available")
            self.status_label.setText("Status: Worker not found")
            self.details_label.setText("Worker registry has no entry for this camera")
            return

        health = worker.get_health_snapshot()

        online = health.get("is_online")
        running = health.get("is_running")

        status_parts = [
            "ONLINE" if online else "OFFLINE",
            "RUNNING" if running else "STOPPED",
        ]

        self.status_label.setText(f"Status: {' | '.join(status_parts)}")

        details = (
            f"Camera: {health.get('camera_name')} | "
            f"Frames: {health.get('frames_read')} | "
            f"FPS: {health.get('fps_estimate', 0.0):.2f} | "
            f"Reconnects: {health.get('reconnect_attempts')} | "
            f"Tracks: {health.get('tracks_count', 0)}"
        )

        if health.get("last_error"):
            details += f" | Error: {health.get('last_error')}"

        self.details_label.setText(details)

        detections, _ = worker.get_latest_detections()
        tracks, _ = worker.get_latest_tracks()
        self._track_history = worker.get_track_history()

        # Keep raw/tracked data separate
        self._latest_tracks = tracks or []
        self._latest_detections = detections or []

        self.detection_label.setText(
            f"Detections: {len(self._latest_detections)} | Tracks: {len(self._latest_tracks)}"
            if self.detect_person_enabled
            else "Detections: Disabled in config"
        )

        frame, frame_index = worker.get_latest_frame()

        if frame is None:
            self.preview_label.clear()
            self.preview_label.setText("Waiting for frames...")
            return

        if frame_index == self._last_rendered_frame_index:
            if self._last_base_pixmap is not None:
                self._update_overlay_preview(self._last_base_pixmap)
            return

        self._last_rendered_frame_index = frame_index

        pixmap = self._frame_to_pixmap(frame)
        if pixmap is None:
            self.preview_label.clear()
            self.preview_label.setText("Frame render error")
            return

        frame_h, frame_w = frame.shape[:2]
        self._displayed_frame_shape = (frame_h, frame_w)

        scaled = pixmap.scaled(
            self.PREVIEW_WIDTH,
            self.PREVIEW_HEIGHT,
            Qt.KeepAspectRatio,
            Qt.FastTransformation,
        )

        self._display_scale = min(
            self.PREVIEW_WIDTH / frame_w,
            self.PREVIEW_HEIGHT / frame_h,
        )
        self._display_offset_x = int((self.PREVIEW_WIDTH - scaled.width()) / 2)
        self._display_offset_y = int((self.PREVIEW_HEIGHT - scaled.height()) / 2)

        self._last_base_pixmap = scaled
        self._update_overlay_preview(scaled)

    def _frame_to_pixmap(self, frame) -> QPixmap | None:
        try:
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            height, width, channels = rgb.shape
            bytes_per_line = channels * width

            qimg = QImage(
                rgb.data,
                width,
                height,
                bytes_per_line,
                QImage.Format_RGB888
            )

            return QPixmap.fromImage(qimg.copy())
        except Exception:
            return None

    def handle_preview_mouse_move(self, x: int, y: int) -> None:
        if not self.coordinate_tool_enabled:
            self.coord_label.setText("Coordinate Tool: Disabled in config")
            return

        if not self._edit_mode:
            self.coord_label.setText("")
            return

        mapped = self._map_display_to_frame_coords(x, y)
        if mapped is None:
            self.coord_label.setText("Mouse: -, -")
            return

        fx, fy = mapped
        self.coord_label.setText(f"Mouse: {fx}, {fy}")

    def handle_preview_click(self, x: int, y: int) -> None:
        if not self.coordinate_tool_enabled or not self._edit_mode:
            return

        mapped = self._map_display_to_frame_coords(x, y)
        if mapped is None:
            return

        if self._draft_start is None:
            self._draft_start = mapped
            self._draft_end = None
        else:
            self._draft_end = mapped

        self._update_tripwire_label()

        if self._last_base_pixmap is not None:
            self._update_overlay_preview(self._last_base_pixmap)

    def reset_draft_points(self) -> None:
        if not self.coordinate_tool_enabled:
            return

        self._draft_start = None
        self._draft_end = None
        self._update_tripwire_label()

        if self._last_base_pixmap is not None:
            self._update_overlay_preview(self._last_base_pixmap)

    def load_saved_tripwire(self) -> None:
        self._draft_start = None
        self._draft_end = None
        self._saved_direction_axis = "vertical"
        self._saved_side_rule = "right_to_left"

        if not self.coordinate_tool_enabled and not self.show_tripwire:
            self._update_tripwire_label()
            return

        if not self.camera_service or not self._current_camera_code:
            self._update_tripwire_label()
            return

        tripwire = self.camera_service.get_tripwire_for_camera_code(self._current_camera_code)
        if tripwire is not None:
            self._draft_start = (int(tripwire.start_x), int(tripwire.start_y))
            self._draft_end = (int(tripwire.end_x), int(tripwire.end_y))
            self._saved_direction_axis = str(tripwire.direction_axis or "vertical")
            self._saved_side_rule = str(tripwire.side_rule or "right_to_left")

        self._update_tripwire_label()

    def save_tripwire(self) -> None:
        if not self.coordinate_tool_enabled:
            return

        if not self.camera_service or not self._current_camera_code:
            self.tripwire_label.setText("Tripwire: Cannot save — no camera selected")
            return

        if self._draft_start is None or self._draft_end is None:
            self.tripwire_label.setText("Tripwire: Select two points before saving")
            return

        ok = self.camera_service.save_tripwire_for_camera_code(
            self._current_camera_code,
            self._draft_start[0],
            self._draft_start[1],
            self._draft_end[0],
            self._draft_end[1],
        )

        if ok:
            self.tripwire_label.setText(
                f"Tripwire: Saved ({self._draft_start[0]}, {self._draft_start[1]}) -> "
                f"({self._draft_end[0]}, {self._draft_end[1]})"
            )
        else:
            self.tripwire_label.setText("Tripwire: Save failed")

    def _update_tripwire_label(self) -> None:
        if not self.coordinate_tool_enabled and not self.show_tripwire:
            self.tripwire_label.setText("Tripwire: Disabled in config")
            return

        if self._draft_start is None and self._draft_end is None:
            self.tripwire_label.setText("Tripwire: No points loaded")
            return

        if self._draft_start is not None and self._draft_end is None:
            self.tripwire_label.setText(f"Tripwire: Start selected at {self._draft_start}")
            return

        self.tripwire_label.setText(
            f"Tripwire: {self._draft_start} -> {self._draft_end} | "
            f"{self._saved_direction_axis} | {self._saved_side_rule}"
        )

    def _map_display_to_frame_coords(self, x: int, y: int) -> tuple[int, int] | None:
        if self._displayed_frame_shape is None:
            return None

        frame_h, frame_w = self._displayed_frame_shape

        rel_x = x - self._display_offset_x
        rel_y = y - self._display_offset_y

        displayed_w = int(frame_w * self._display_scale)
        displayed_h = int(frame_h * self._display_scale)

        if rel_x < 0 or rel_y < 0 or rel_x > displayed_w or rel_y > displayed_h:
            return None

        fx = int(rel_x / self._display_scale)
        fy = int(rel_y / self._display_scale)

        fx = max(0, min(frame_w - 1, fx))
        fy = max(0, min(frame_h - 1, fy))

        return fx, fy

    def _map_frame_to_display_coords(self, fx: int, fy: int) -> tuple[int, int]:
        dx = int(fx * self._display_scale) + self._display_offset_x
        dy = int(fy * self._display_scale) + self._display_offset_y
        return dx, dy

    def _draw_direction_arrow(
        self,
        painter: QPainter,
        line_start: tuple[int, int],
        line_end: tuple[int, int],
    ) -> None:
        if not self.direction_overlay_enabled:
            return

        sx, sy = line_start
        ex, ey = line_end

        mid_x = int((sx + ex) / 2)
        mid_y = int((sy + ey) / 2)

        arrow_length = 70

        if self._saved_side_rule == "left_to_right":
            arrow_start = (mid_x - arrow_length // 2, mid_y)
            arrow_end = (mid_x + arrow_length // 2, mid_y)
        elif self._saved_side_rule == "right_to_left":
            arrow_start = (mid_x + arrow_length // 2, mid_y)
            arrow_end = (mid_x - arrow_length // 2, mid_y)
        elif self._saved_side_rule == "top_to_bottom":
            arrow_start = (mid_x, mid_y - arrow_length // 2)
            arrow_end = (mid_x, mid_y + arrow_length // 2)
        elif self._saved_side_rule == "bottom_to_top":
            arrow_start = (mid_x, mid_y + arrow_length // 2)
            arrow_end = (mid_x, mid_y - arrow_length // 2)
        else:
            return

        ax1, ay1 = arrow_start
        ax2, ay2 = arrow_end

        pen_arrow = QPen(self.arrow_color)
        pen_arrow.setWidth(3)
        painter.setPen(pen_arrow)
        painter.drawLine(ax1, ay1, ax2, ay2)

        angle = math.atan2(ay2 - ay1, ax2 - ax1)
        arrow_head_size = 14

        hx1 = ax2 - arrow_head_size * math.cos(angle - math.pi / 6)
        hy1 = ay2 - arrow_head_size * math.sin(angle - math.pi / 6)

        hx2 = ax2 - arrow_head_size * math.cos(angle + math.pi / 6)
        hy2 = ay2 - arrow_head_size * math.sin(angle + math.pi / 6)

        painter.drawLine(ax2, ay2, int(hx1), int(hy1))
        painter.drawLine(ax2, ay2, int(hx2), int(hy2))

    def _draw_tail(self, painter: QPainter, history: list[tuple[int, int]]) -> None:

        if len(history) < 2:
            return

        # limit tail length from config
        tail_points = history[-self.tail_length:]

        pen_tail = QPen(self.tail_color)
        pen_tail.setWidth(2)
        painter.setPen(pen_tail)

        mapped_points = [
            self._map_frame_to_display_coords(x, y)
            for x, y in tail_points
        ]

        for i in range(1, len(mapped_points)):
            x1, y1 = mapped_points[i - 1]
            x2, y2 = mapped_points[i]
            painter.drawLine(x1, y1, x2, y2)

        for i in range(1, len(mapped_points)):
            x1, y1 = mapped_points[i - 1]
            x2, y2 = mapped_points[i]
            painter.drawLine(x1, y1, x2, y2)

    def _draw_track_id(self, painter: QPainter, track: dict) -> None:
        if "track_id" not in track:
            return

        x1, y1 = self._map_frame_to_display_coords(track["x1"], track["y1"])

        label_text = f"ID {track['track_id']}"
        font = QFont()
        font.setPointSize(9)
        font.setBold(True)
        painter.setFont(font)

        metrics = painter.fontMetrics()
        text_width = metrics.horizontalAdvance(label_text) + 10
        text_height = metrics.height() + 4

        rect_x = x1
        rect_y = max(0, y1 - text_height - 4)

        painter.fillRect(rect_x, rect_y, text_width, text_height, self.id_box_color)
        painter.setPen(QColor(255, 255, 255))
        painter.drawText(rect_x + 5, rect_y + text_height - 6, label_text)

    def _update_overlay_preview(self, scaled_pixmap: QPixmap) -> None:
        canvas = QPixmap(self.PREVIEW_WIDTH, self.PREVIEW_HEIGHT)
        canvas.fill(QColor("#0D1117"))

        painter = QPainter(canvas)
        painter.drawPixmap(self._display_offset_x, self._display_offset_y, scaled_pixmap)

        # Prefer tracked boxes if available, otherwise fallback to detections
        overlay_items = self._latest_tracks if self._latest_tracks else self._latest_detections

        if self.show_detection_boxes and self.detect_person_enabled:
            pen_box = QPen(self.box_color)
            pen_box.setWidth(2)
            painter.setPen(pen_box)

            for det in overlay_items:
                x1, y1 = self._map_frame_to_display_coords(det["x1"], det["y1"])
                x2, y2 = self._map_frame_to_display_coords(det["x2"], det["y2"])
                painter.drawRect(x1, y1, max(1, x2 - x1), max(1, y2 - y1))

        if self.show_tails and self._latest_tracks:
            for track in self._latest_tracks:
                tid = track.get("track_id")
                if tid is None:
                    continue
                history = self._track_history.get(int(tid), [])
                self._draw_tail(painter, history)

        if self.show_id and self._latest_tracks:
            for track in self._latest_tracks:
                self._draw_track_id(painter, track)

        if self.show_tripwire and self._draft_start is not None:
            sx, sy = self._map_frame_to_display_coords(*self._draft_start)

            pen_points = QPen(self.tripwire_color)
            pen_points.setWidth(8)
            painter.setPen(pen_points)
            painter.drawPoint(sx, sy)

            if self._draft_end is not None:
                ex, ey = self._map_frame_to_display_coords(*self._draft_end)
                painter.drawPoint(ex, ey)

                pen_line = QPen(self.tripwire_color)
                pen_line.setWidth(3)
                painter.setPen(pen_line)
                painter.drawLine(sx, sy, ex, ey)

                if self.direction_overlay_enabled:
                    self._draw_direction_arrow(painter, (sx, sy), (ex, ey))

        painter.end()
        self.preview_label.setPixmap(canvas)