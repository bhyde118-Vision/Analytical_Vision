from __future__ import annotations

import os

from PySide6.QtCore import Qt, Signal, QPoint, QTimer
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap, QPolygon, QFont
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QLabel,
    QPushButton,
    QComboBox,
    QHBoxLayout,
    QFrame,
    QSizePolicy,
    QCheckBox,
    QInputDialog,
    QMessageBox,
)


class MapCanvas(QLabel):
    clicked = Signal(int, int)
    moved = Signal(int, int)
    released = Signal()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.clicked.emit(int(event.position().x()), int(event.position().y()))
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        self.moved.emit(int(event.position().x()), int(event.position().y()))
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.released.emit()
        super().mouseReleaseEvent(event)


class MapBuilderPage(QWidget):
    CANVAS_WIDTH = 1000
    CANVAS_HEIGHT = 620

    OBJECT_TYPES = [
        "camera",
        "door",
        "tripwire",
        "stairs",
        "exit",
    ]

    MODE_VIEW = "View"
    MODE_POLYGON = "Polygon Edit"
    MODE_OBJECT = "Object Place"

    def __init__(self, container: dict) -> None:
        super().__init__()
        self.container = container

        self.settings_service = self.container.get("settings_service")
        self.map_service = self.container.get("map_service")
        self.occupancy_service = self.container.get("occupancy_service")

        config = self.settings_service.get_all() if self.settings_service else {}
        manager_cfg = config.get("manager_station", {})
        self.map_editor_enabled = bool(manager_cfg.get("map_editor_enabled", True))

        self._current_floor_code: str | None = None
        self._current_area_code: str | None = None
        self._floor_image_path: str | None = None

        self._base_pixmap: QPixmap | None = None
        self._saved_area_points: list[tuple[int, int]] = []
        self._draft_points: list[tuple[int, int]] = []
        self._floor_areas: list = []

        self._display_scale: float = 1.0
        self._display_offset_x: int = 0
        self._display_offset_y: int = 0
        self._image_width: int = 0
        self._image_height: int = 0

        self._map_objects: list = []
        self._selected_object_id: int | None = None
        self._dragging_object_id: int | None = None

        self._selected_vertex_index: int | None = None
        self._dragging_vertex_index: int | None = None

        self._area_count_by_id: dict[int, int] = {}
        self._last_seen_event_id: int | None = None
        self._flash_area_id: int | None = None
        self._flash_camera_area_id: int | None = None
        self._flash_ticks_remaining: int = 0

        self.root_layout = QVBoxLayout(self)
        self.root_layout.setSpacing(14)

        self._build_header()
        self._build_controls()
        self._build_canvas()
        self._build_footer()
        self._apply_editor_permissions()

        self.refresh_timer = QTimer(self)
        self.refresh_timer.timeout.connect(self.refresh_live_state)
        self.refresh_timer.start(1000)

        self.load_floors()

    def _build_header(self) -> None:
        title = QLabel("Map Builder")
        title.setObjectName("titleLabel")
        self.root_layout.addWidget(title)

        subtitle = QLabel(
            "View live area counts, edit polygons, place map objects, and watch recent crossing flashes."
        )
        subtitle.setObjectName("mutedLabel")
        self.root_layout.addWidget(subtitle)

    def _build_controls(self) -> None:
        row1 = QHBoxLayout()

        self.floor_selector = QComboBox()
        self.floor_selector.currentIndexChanged.connect(self._on_floor_changed)
        row1.addWidget(self.floor_selector, 1)

        self.area_selector = QComboBox()
        self.area_selector.currentIndexChanged.connect(self._on_area_changed)
        row1.addWidget(self.area_selector, 1)

        self.mode_selector = QComboBox()
        self.mode_selector.addItems([self.MODE_VIEW, self.MODE_POLYGON, self.MODE_OBJECT])
        self.mode_selector.currentIndexChanged.connect(self._on_mode_changed)
        row1.addWidget(self.mode_selector)

        self.object_type_selector = QComboBox()
        self.object_type_selector.addItems(self.OBJECT_TYPES)
        row1.addWidget(self.object_type_selector)

        self.refresh_button = QPushButton("Refresh")
        self.refresh_button.clicked.connect(self.refresh_all)
        row1.addWidget(self.refresh_button)

        self.root_layout.addLayout(row1)

        row2 = QHBoxLayout()

        self.save_button = QPushButton("Save Area")
        self.save_button.clicked.connect(self.save_polygon)
        row2.addWidget(self.save_button)

        self.undo_button = QPushButton("Undo Point")
        self.undo_button.clicked.connect(self.undo_point)
        row2.addWidget(self.undo_button)

        self.clear_button = QPushButton("Clear Draft")
        self.clear_button.clicked.connect(self.clear_draft)
        row2.addWidget(self.clear_button)

        self.rename_object_button = QPushButton("Rename Object")
        self.rename_object_button.clicked.connect(self.rename_selected_object)
        row2.addWidget(self.rename_object_button)

        self.delete_object_button = QPushButton("Delete Object")
        self.delete_object_button.clicked.connect(self.delete_selected_object)
        row2.addWidget(self.delete_object_button)

        self.root_layout.addLayout(row2)

        row3 = QHBoxLayout()

        self.show_polygons_checkbox = QCheckBox("Areas")
        self.show_polygons_checkbox.setChecked(True)
        self.show_polygons_checkbox.stateChanged.connect(self._render_canvas)
        row3.addWidget(self.show_polygons_checkbox)

        self.show_cameras_checkbox = QCheckBox("Cameras")
        self.show_cameras_checkbox.setChecked(True)
        self.show_cameras_checkbox.stateChanged.connect(self._render_canvas)
        row3.addWidget(self.show_cameras_checkbox)

        self.show_doors_checkbox = QCheckBox("Doors")
        self.show_doors_checkbox.setChecked(True)
        self.show_doors_checkbox.stateChanged.connect(self._render_canvas)
        row3.addWidget(self.show_doors_checkbox)

        self.show_tripwires_checkbox = QCheckBox("Tripwires")
        self.show_tripwires_checkbox.setChecked(True)
        self.show_tripwires_checkbox.stateChanged.connect(self._render_canvas)
        row3.addWidget(self.show_tripwires_checkbox)

        self.show_misc_checkbox = QCheckBox("Stairs/Exits")
        self.show_misc_checkbox.setChecked(True)
        self.show_misc_checkbox.stateChanged.connect(self._render_canvas)
        row3.addWidget(self.show_misc_checkbox)

        self.show_labels_checkbox = QCheckBox("Labels")
        self.show_labels_checkbox.setChecked(True)
        self.show_labels_checkbox.stateChanged.connect(self._render_canvas)
        row3.addWidget(self.show_labels_checkbox)

        row3.addStretch()
        self.root_layout.addLayout(row3)

    def _build_canvas(self) -> None:
        self.canvas_frame = QFrame()
        self.canvas_frame.setFixedSize(self.CANVAS_WIDTH + 20, self.CANVAS_HEIGHT + 20)
        self.canvas_frame.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)

        canvas_layout = QVBoxLayout(self.canvas_frame)
        canvas_layout.setContentsMargins(10, 10, 10, 10)

        self.canvas = MapCanvas("No map loaded")
        self.canvas.setAlignment(Qt.AlignCenter)
        self.canvas.setFixedSize(self.CANVAS_WIDTH, self.CANVAS_HEIGHT)
        self.canvas.setMouseTracking(True)
        self.canvas.clicked.connect(self.handle_canvas_click)
        self.canvas.moved.connect(self.handle_canvas_move)
        self.canvas.released.connect(self.handle_canvas_release)
        self.canvas.setStyleSheet(
            """
            background-color: #0D1117;
            border: 1px solid #2A3138;
            border-radius: 10px;
            color: #8B949E;
            font-size: 14px;
            """
        )

        canvas_layout.addWidget(self.canvas, 0, Qt.AlignCenter)
        self.root_layout.addWidget(self.canvas_frame, 0, Qt.AlignHCenter)

    def _build_footer(self) -> None:
        self.coord_label = QLabel("Mouse: -, -")
        self.coord_label.setObjectName("mutedLabel")
        self.root_layout.addWidget(self.coord_label)

        self.info_label = QLabel("Map Builder: Ready")
        self.info_label.setObjectName("mutedLabel")
        self.root_layout.addWidget(self.info_label)

        self.last_event_label = QLabel("Last Event Flash: None")
        self.last_event_label.setObjectName("mutedLabel")
        self.root_layout.addWidget(self.last_event_label)

        self.root_layout.addStretch()

    def _apply_editor_permissions(self) -> None:
        if self.map_editor_enabled:
            return

        self.mode_selector.setCurrentText(self.MODE_VIEW)
        self.mode_selector.setEnabled(False)
        self.object_type_selector.setEnabled(False)
        self.save_button.setEnabled(False)
        self.undo_button.setEnabled(False)
        self.clear_button.setEnabled(False)
        self.rename_object_button.setEnabled(False)
        self.delete_object_button.setEnabled(False)
        self.info_label.setText("Map Builder: View only mode (map_editor_enabled = false)")

    def refresh_all(self) -> None:
        self.load_floors()

    def refresh_live_state(self) -> None:
        self._load_area_counts()
        self._check_last_event_flash()
        if self._flash_ticks_remaining > 0:
            self._flash_ticks_remaining -= 1
        self._render_canvas()

    def _load_area_counts(self) -> None:
        self._area_count_by_id = {}

        if not self.occupancy_service:
            return

        try:
            area_counts = self.occupancy_service.get_area_counts()
            for row in area_counts:
                area_id = getattr(row, "area_id", None)
                current_count = int(getattr(row, "current_count", 0) or 0)
                if area_id is not None:
                    self._area_count_by_id[int(area_id)] = current_count
        except Exception:
            pass

    def _check_last_event_flash(self) -> None:
        if not self.occupancy_service:
            return

        try:
            event = self.occupancy_service.get_last_event()
        except Exception:
            return

        if event is None:
            return

        event_id = getattr(event, "id", None)
        if event_id is None:
            return

        if self._last_seen_event_id != event_id:
            self._last_seen_event_id = event_id
            self._flash_area_id = getattr(event, "area_id", None)
            self._flash_camera_area_id = getattr(event, "area_id", None)
            self._flash_ticks_remaining = 5

            event_type = str(getattr(event, "event_type", "event")).replace("_", " ").title()
            direction = str(getattr(event, "direction_label", "") or "").title()
            timestamp = f"{getattr(event, 'event_date', '')} {getattr(event, 'event_time', '')}".strip()

            if direction:
                self.last_event_label.setText(f"Last Event Flash: {event_type} • {direction} • {timestamp}")
            else:
                self.last_event_label.setText(f"Last Event Flash: {event_type} • {timestamp}")

    def load_floors(self) -> None:
        self.floor_selector.blockSignals(True)
        self.floor_selector.clear()

        floors = self.map_service.get_all_floors() if self.map_service else []

        for floor in floors:
            label = f"{floor.name} ({floor.floor_code})"
            self.floor_selector.addItem(label, floor.floor_code)

        self.floor_selector.blockSignals(False)

        if floors:
            self._current_floor_code = floors[0].floor_code
            self.floor_selector.setCurrentIndex(0)
            self.load_areas_for_floor(self._current_floor_code)
            self.load_floor_map()
            self.load_map_objects()
            self.refresh_live_state()
        else:
            self._current_floor_code = None
            self.canvas.clear()
            self.canvas.setText("No floors found")
            self.info_label.setText("Map Builder: No floors available")

    def load_areas_for_floor(self, floor_code: str) -> None:
        self._floor_areas = []
        self.area_selector.blockSignals(True)
        self.area_selector.clear()

        areas = self.map_service.get_areas_for_floor_code(floor_code) if self.map_service else []
        self._floor_areas = areas

        for area in areas:
            label = f"{area.name} ({area.area_code})"
            self.area_selector.addItem(label, area.area_code)

        self.area_selector.blockSignals(False)

        if areas:
            self._current_area_code = areas[0].area_code
            self.area_selector.setCurrentIndex(0)
            self.load_saved_polygon()
        else:
            self._current_area_code = None
            self._saved_area_points = []
            self._draft_points = []
            self._render_canvas()

    def load_floor_map(self) -> None:
        if not self.map_service or not self._current_floor_code:
            self.canvas.clear()
            self.canvas.setText("No map selected")
            return

        floor = self.map_service.get_floor_by_code(self._current_floor_code)
        if floor is None:
            self.canvas.clear()
            self.canvas.setText("Floor not found")
            return

        map_image = floor.map_image_path or ""
        base_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../.."))
        map_path = os.path.join(base_dir, map_image) if map_image else ""

        self._floor_image_path = map_path

        if not map_path or not os.path.exists(map_path):
            self._base_pixmap = None
            self.canvas.clear()
            self.canvas.setText(f"Map image not found:\n{map_image}")
            return

        pixmap = QPixmap(map_path)
        if pixmap.isNull():
            self._base_pixmap = None
            self.canvas.clear()
            self.canvas.setText("Unable to load map image")
            return

        self._image_width = pixmap.width()
        self._image_height = pixmap.height()

        scaled = pixmap.scaled(
            self.CANVAS_WIDTH,
            self.CANVAS_HEIGHT,
            Qt.KeepAspectRatio,
            Qt.SmoothTransformation,
        )

        self._display_scale = min(
            self.CANVAS_WIDTH / self._image_width,
            self.CANVAS_HEIGHT / self._image_height,
        )
        self._display_offset_x = int((self.CANVAS_WIDTH - scaled.width()) / 2)
        self._display_offset_y = int((self.CANVAS_HEIGHT - scaled.height()) / 2)

        self._base_pixmap = scaled
        self._render_canvas()

    def load_saved_polygon(self) -> None:
        self._saved_area_points = []
        self._draft_points = []
        self._selected_vertex_index = None
        self._dragging_vertex_index = None

        if not self.map_service or not self._current_area_code:
            self._render_canvas()
            return

        area = self.map_service.get_area_by_code(self._current_area_code)
        if area is None:
            self._render_canvas()
            return

        self._saved_area_points = self.map_service.parse_polygon_points(area.polygon_json)
        self._render_canvas()

    def load_map_objects(self) -> None:
        if not self.map_service or not self._current_floor_code:
            self._map_objects = []
            self._selected_object_id = None
            self._render_canvas()
            return

        self._map_objects = self.map_service.get_map_objects_for_floor_code(self._current_floor_code)

        if self._selected_object_id is not None:
            exists = any(obj.id == self._selected_object_id for obj in self._map_objects)
            if not exists:
                self._selected_object_id = None

        self._render_canvas()

    def _on_floor_changed(self, index: int) -> None:
        floor_code = self.floor_selector.itemData(index)
        self._current_floor_code = floor_code
        if floor_code:
            self.load_areas_for_floor(floor_code)
            self.load_floor_map()
            self.load_map_objects()
            self.refresh_live_state()

    def _on_area_changed(self, index: int) -> None:
        area_code = self.area_selector.itemData(index)
        self._current_area_code = area_code
        self.load_saved_polygon()

    def _on_mode_changed(self, _index: int) -> None:
        self._selected_vertex_index = None
        self._dragging_vertex_index = None
        self._dragging_object_id = None
        self._update_info_label()
        self._render_canvas()

    def _current_mode(self) -> str:
        return self.mode_selector.currentText().strip()

    def _polygon_mode_active(self) -> bool:
        return self.map_editor_enabled and self._current_mode() == self.MODE_POLYGON

    def _object_mode_active(self) -> bool:
        return self.map_editor_enabled and self._current_mode() == self.MODE_OBJECT

    def _view_mode_active(self) -> bool:
        return self._current_mode() == self.MODE_VIEW or not self.map_editor_enabled

    def handle_canvas_move(self, x: int, y: int) -> None:
        mapped = self._map_display_to_image_coords(x, y)
        if mapped is None:
            self.coord_label.setText("Mouse: -, -")
            return

        mx, my = mapped
        self.coord_label.setText(f"Mouse: {mx}, {my}")

        if self._dragging_object_id is not None and self.map_service:
            self.map_service.update_map_object_position(self._dragging_object_id, mx, my)
            for obj in self._map_objects:
                if obj.id == self._dragging_object_id:
                    obj.pos_x = float(mx)
                    obj.pos_y = float(my)
                    break
            self._render_canvas()
            return

        if self._dragging_vertex_index is not None and self._polygon_mode_active():
            if 0 <= self._dragging_vertex_index < len(self._draft_points):
                self._draft_points[self._dragging_vertex_index] = (mx, my)
                self._render_canvas()

    def handle_canvas_release(self) -> None:
        self._dragging_object_id = None
        self._dragging_vertex_index = None

    def handle_canvas_click(self, x: int, y: int) -> None:
        mapped = self._map_display_to_image_coords(x, y)
        if mapped is None:
            return

        mx, my = mapped

        clicked_object = self._find_object_at_image_coords(mx, my)
        clicked_area = self._find_area_at_image_coords(mx, my)

        if clicked_area is not None:
            self._select_area_by_code(clicked_area.area_code)

        if self._view_mode_active():
            if clicked_object is not None:
                self._selected_object_id = clicked_object.id
                self._dragging_object_id = clicked_object.id if self.map_editor_enabled else None
                self.info_label.setText(f"Selected Object: {clicked_object.name}")
            elif clicked_area is not None:
                self.info_label.setText(f"Selected Area: {clicked_area.name}")
            else:
                self._selected_object_id = None
                self._update_info_label()
            self._render_canvas()
            return

        if self._polygon_mode_active():
            if not self._draft_points and self._saved_area_points:
                self._draft_points = list(self._saved_area_points)

            vertex_index = self._find_vertex_at_image_coords(mx, my)
            if vertex_index is not None:
                self._selected_vertex_index = vertex_index
                self._dragging_vertex_index = vertex_index
                self.info_label.setText(f"Polygon Mode: selected point {vertex_index + 1}")
            else:
                self._draft_points.append((mx, my))
                self._selected_vertex_index = len(self._draft_points) - 1
                self.info_label.setText(f"Polygon Mode: added point {len(self._draft_points)}")

            self._render_canvas()
            return

        if self._object_mode_active():
            if clicked_object is not None:
                self._selected_object_id = clicked_object.id
                self._dragging_object_id = clicked_object.id
                self.info_label.setText(f"Selected Object: {clicked_object.name}")
                self._render_canvas()
                return

            if not self.map_service or not self._current_floor_code:
                return

            object_type = self.object_type_selector.currentText().strip().lower()
            obj_name = f"{object_type.title()} {len(self._map_objects) + 1}"

            ok = self.map_service.create_map_object(
                floor_code=self._current_floor_code,
                object_type=object_type,
                name=obj_name,
                pos_x=mx,
                pos_y=my,
                area_code=self._current_area_code,
                icon_name=object_type,
                notes=None,
            )

            if ok:
                self.info_label.setText(f"Object Mode: placed {obj_name}")
                self.load_map_objects()
            else:
                self.info_label.setText("Object Mode: failed to place object")
            return

    def _select_area_by_code(self, area_code: str) -> None:
        if not area_code:
            return

        self._current_area_code = area_code

        index = self.area_selector.findData(area_code)
        if index >= 0:
            self.area_selector.blockSignals(True)
            self.area_selector.setCurrentIndex(index)
            self.area_selector.blockSignals(False)

        self.load_saved_polygon()

    def rename_selected_object(self) -> None:
        if not self.map_editor_enabled:
            return

        if self._selected_object_id is None or not self.map_service:
            QMessageBox.information(self, "Rename Object", "Select an object first.")
            return

        selected = self._get_selected_object()
        if selected is None:
            QMessageBox.information(self, "Rename Object", "Selected object no longer exists.")
            return

        new_name, ok = QInputDialog.getText(
            self,
            "Rename Object",
            "Enter a new object name:",
            text=selected.name,
        )

        if not ok:
            return

        new_name = str(new_name).strip()
        if not new_name:
            QMessageBox.warning(self, "Rename Object", "Name cannot be empty.")
            return

        if self.map_service.rename_map_object(selected.id, new_name):
            self.info_label.setText(f"Renamed object to {new_name}")
            self.load_map_objects()
        else:
            QMessageBox.warning(self, "Rename Object", "Failed to rename object.")

    def delete_selected_object(self) -> None:
        if not self.map_editor_enabled:
            return

        if self._selected_object_id is None or not self.map_service:
            QMessageBox.information(self, "Delete Object", "Select an object first.")
            return

        selected = self._get_selected_object()
        if selected is None:
            QMessageBox.information(self, "Delete Object", "Selected object no longer exists.")
            return

        reply = QMessageBox.question(
            self,
            "Delete Object",
            f"Delete '{selected.name}'?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )

        if reply != QMessageBox.Yes:
            return

        if self.map_service.delete_map_object(selected.id):
            self.info_label.setText(f"Deleted object {selected.name}")
            self._selected_object_id = None
            self.load_map_objects()
        else:
            QMessageBox.warning(self, "Delete Object", "Failed to delete object.")

    def undo_point(self) -> None:
        if not self.map_editor_enabled:
            return

        if self._polygon_mode_active() and self._draft_points:
            self._draft_points.pop()
            self._selected_vertex_index = None

        self._update_info_label()
        self._render_canvas()

    def clear_draft(self) -> None:
        if not self.map_editor_enabled:
            return

        self._draft_points = []
        self._selected_vertex_index = None
        self._dragging_vertex_index = None
        self._update_info_label()
        self._render_canvas()

    def save_polygon(self) -> None:
        if not self.map_editor_enabled:
            return

        if not self.map_service or not self._current_area_code:
            self.info_label.setText("Area Polygon: Cannot save — no area selected")
            return

        if len(self._draft_points) < 3:
            self.info_label.setText("Area Polygon: Need at least 3 points")
            return

        ok = self.map_service.save_area_polygon(self._current_area_code, self._draft_points)
        if ok:
            self._saved_area_points = list(self._draft_points)
            self.info_label.setText(
                f"Area Polygon: Saved {len(self._saved_area_points)} points for {self._current_area_code}"
            )
            self._refresh_floor_areas_from_db()
        else:
            self.info_label.setText("Area Polygon: Save failed")

        self._render_canvas()

    def _refresh_floor_areas_from_db(self) -> None:
        if not self.map_service or not self._current_floor_code:
            return
        self._floor_areas = self.map_service.get_areas_for_floor_code(self._current_floor_code)

    def _update_info_label(self) -> None:
        if not self.map_editor_enabled:
            self.info_label.setText("Map Builder: View only mode")
            return

        mode = self._current_mode()

        if mode == self.MODE_POLYGON:
            if self._draft_points:
                self.info_label.setText(f"Polygon Mode: {len(self._draft_points)} point(s) in draft")
            else:
                self.info_label.setText("Polygon Mode: click to add points or drag existing vertices")
            return

        if mode == self.MODE_OBJECT:
            self.info_label.setText(
                f"Object Mode: place or drag {self.object_type_selector.currentText()} objects"
            )
            return

        selected = self._get_selected_object()
        if selected is not None:
            self.info_label.setText(f"Selected Object: {selected.name} ({selected.object_type})")
            return

        current_area = self._get_current_area()
        if current_area is not None:
            self.info_label.setText(f"Selected Area: {current_area.name}")
            return

        self.info_label.setText("Map Builder: Ready")

    def _get_current_area(self):
        if not self._current_area_code:
            return None
        for area in self._floor_areas:
            if area.area_code == self._current_area_code:
                return area
        return None

    def _get_selected_object(self):
        if self._selected_object_id is None:
            return None

        for obj in self._map_objects:
            if obj.id == self._selected_object_id:
                return obj
        return None

    def _find_object_at_image_coords(self, img_x: int, img_y: int):
        hit_radius = 16

        for obj in reversed(self._map_objects):
            ox = int(obj.pos_x)
            oy = int(obj.pos_y)

            if abs(img_x - ox) <= hit_radius and abs(img_y - oy) <= hit_radius:
                return obj

        return None

    def _find_area_at_image_coords(self, img_x: int, img_y: int):
        if not self.map_service:
            return None

        point = QPoint(img_x, img_y)

        for area in reversed(self._floor_areas):
            points = self.map_service.parse_polygon_points(area.polygon_json)
            if len(points) < 3:
                continue

            polygon = QPolygon([QPoint(int(x), int(y)) for x, y in points])
            if polygon.containsPoint(point, Qt.OddEvenFill):
                return area

        return None

    def _find_vertex_at_image_coords(self, img_x: int, img_y: int) -> int | None:
        points = self._draft_points if self._draft_points else self._saved_area_points
        if not points:
            return None

        hit_radius = 14
        for idx, (px, py) in enumerate(points):
            if abs(img_x - int(px)) <= hit_radius and abs(img_y - int(py)) <= hit_radius:
                return idx

        return None

    def _map_display_to_image_coords(self, x: int, y: int) -> tuple[int, int] | None:
        if self._image_width <= 0 or self._image_height <= 0:
            return None

        rel_x = x - self._display_offset_x
        rel_y = y - self._display_offset_y

        displayed_w = int(self._image_width * self._display_scale)
        displayed_h = int(self._image_height * self._display_scale)

        if rel_x < 0 or rel_y < 0 or rel_x > displayed_w or rel_y > displayed_h:
            return None

        img_x = int(rel_x / self._display_scale)
        img_y = int(rel_y / self._display_scale)

        img_x = max(0, min(self._image_width - 1, img_x))
        img_y = max(0, min(self._image_height - 1, img_y))

        return img_x, img_y

    def _map_image_to_display_coords(self, x: int, y: int) -> tuple[int, int]:
        dx = int(x * self._display_scale) + self._display_offset_x
        dy = int(y * self._display_scale) + self._display_offset_y
        return dx, dy

    def _polygon_flash_active(self, area_id: int | None) -> bool:
        if self._flash_ticks_remaining <= 0:
            return False
        if area_id is None:
            return False
        return self._flash_area_id == area_id

    def _draw_polygon(
        self,
        painter: QPainter,
        points: list[tuple[int, int]],
        color: QColor,
        width: int,
        fill_alpha: int = 40,
        flash: bool = False,
        selected: bool = False,
    ) -> None:
        if not points:
            return

        draw_color = QColor(255, 255, 255) if flash else QColor(color)
        display_points = [QPoint(*self._map_image_to_display_coords(x, y)) for x, y in points]

        pen = QPen(draw_color)
        pen.setWidth(5 if flash else (4 if selected else width))
        painter.setPen(pen)

        if len(display_points) == 1:
            painter.drawEllipse(display_points[0], 4, 4)
            return

        polygon = QPolygon(display_points)
        fill = QColor(draw_color)
        fill.setAlpha(80 if flash else (55 if selected else fill_alpha))
        painter.setBrush(fill)

        if len(display_points) >= 3:
            painter.drawPolygon(polygon)
        else:
            painter.drawPolyline(polygon)

        for pt in display_points:
            painter.drawEllipse(pt, 4, 4)

    def _draw_vertex_handles(self, painter: QPainter) -> None:
        if not self._polygon_mode_active():
            return

        points = self._draft_points if self._draft_points else self._saved_area_points
        if not points:
            return

        for idx, (x, y) in enumerate(points):
            dx, dy = self._map_image_to_display_coords(x, y)

            is_selected = idx == self._selected_vertex_index
            pen = QPen(QColor(255, 255, 255) if is_selected else QColor(255, 170, 0))
            pen.setWidth(2)
            painter.setPen(pen)
            painter.setBrush(QColor(255, 255, 255) if is_selected else QColor(255, 170, 0))
            painter.drawEllipse(QPoint(dx, dy), 6, 6)

    def _should_draw_object_type(self, object_type: str) -> bool:
        object_type = str(object_type or "").strip().lower()

        if object_type == "camera":
            return self.show_cameras_checkbox.isChecked()
        if object_type == "door":
            return self.show_doors_checkbox.isChecked()
        if object_type == "tripwire":
            return self.show_tripwires_checkbox.isChecked()
        if object_type in ("stairs", "exit"):
            return self.show_misc_checkbox.isChecked()

        return True

    def _object_color(self, object_type: str) -> QColor:
        object_type = str(object_type or "").strip().lower()

        if object_type == "camera":
            return QColor(120, 190, 255)
        if object_type == "door":
            return QColor(255, 196, 64)
        if object_type == "tripwire":
            return QColor(255, 120, 120)
        if object_type == "stairs":
            return QColor(170, 120, 255)
        if object_type == "exit":
            return QColor(120, 220, 120)

        return QColor(220, 220, 220)

    def _object_symbol(self, object_type: str) -> str:
        object_type = str(object_type or "").strip().lower()

        if object_type == "camera":
            return "C"
        if object_type == "door":
            return "D"
        if object_type == "tripwire":
            return "T"
        if object_type == "stairs":
            return "S"
        if object_type == "exit":
            return "E"

        return "?"

    def _draw_map_object(self, painter: QPainter, obj) -> None:
        if not self._should_draw_object_type(obj.object_type):
            return

        x, y = self._map_image_to_display_coords(int(obj.pos_x), int(obj.pos_y))

        flash = False
        if self._flash_ticks_remaining > 0:
            if getattr(obj, "area_id", None) is not None and getattr(obj, "object_type", "") in ("camera", "tripwire"):
                flash = int(obj.area_id) == int(self._flash_camera_area_id or -1)

        color = QColor(255, 255, 255) if flash else self._object_color(obj.object_type)

        pen = QPen(color)
        pen.setWidth(2)
        painter.setPen(pen)
        painter.setBrush(color)

        radius = 10
        painter.drawEllipse(QPoint(x, y), radius, radius)

        if obj.id == self._selected_object_id:
            highlight_pen = QPen(QColor(255, 255, 255))
            highlight_pen.setWidth(2)
            painter.setPen(highlight_pen)
            painter.setBrush(Qt.NoBrush)
            painter.drawEllipse(QPoint(x, y), radius + 6, radius + 6)
            painter.setPen(pen)
            painter.setBrush(color)

        painter.setPen(QColor(255, 255, 255))
        font = QFont()
        font.setPointSize(8)
        font.setBold(True)
        painter.setFont(font)

        symbol = self._object_symbol(obj.object_type)
        painter.drawText(x - 4, y + 4, symbol)

        if self.show_labels_checkbox.isChecked():
            painter.setPen(color)
            painter.drawText(x + 14, y - 6, obj.name)

    def _draw_area_count_badge(self, painter: QPainter, area, points: list[tuple[int, int]]) -> None:
        if not points:
            return

        count = int(self._area_count_by_id.get(area.id, 0))

        avg_x = int(sum(p[0] for p in points) / len(points))
        avg_y = int(sum(p[1] for p in points) / len(points))
        dx, dy = self._map_image_to_display_coords(avg_x, avg_y)

        label = f"{area.name}: {count}"

        font = QFont()
        font.setPointSize(9)
        font.setBold(True)
        painter.setFont(font)

        metrics = painter.fontMetrics()
        w = metrics.horizontalAdvance(label) + 16
        h = metrics.height() + 8

        x = dx - (w // 2)
        y = dy - (h // 2)

        painter.setPen(QColor(255, 255, 255))
        painter.fillRect(x, y, w, h, QColor(18, 24, 31, 220))
        painter.drawRect(x, y, w, h)
        painter.drawText(x + 8, y + h - 6, label)

    def _render_all_floor_polygons(self, painter: QPainter) -> None:
        if not self.map_service:
            return

        for area in self._floor_areas:
            points = self.map_service.parse_polygon_points(area.polygon_json)
            if not points:
                continue

            flash = self._polygon_flash_active(area.id)
            selected = area.area_code == self._current_area_code

            if selected and self._draft_points:
                points = self._draft_points

            self._draw_polygon(
                painter,
                points,
                QColor(0, 200, 255) if not selected else QColor(255, 170, 0),
                2 if not selected else 3,
                28 if not selected else 45,
                flash=flash,
                selected=selected,
            )

            self._draw_area_count_badge(painter, area, points)

    def _render_canvas(self, *_args) -> None:
        canvas = QPixmap(self.CANVAS_WIDTH, self.CANVAS_HEIGHT)
        canvas.fill(QColor("#0D1117"))

        painter = QPainter(canvas)

        if self._base_pixmap is not None:
            painter.drawPixmap(self._display_offset_x, self._display_offset_y, self._base_pixmap)

        if self.show_polygons_checkbox.isChecked():
            self._render_all_floor_polygons(painter)
            self._draw_vertex_handles(painter)

        for obj in self._map_objects:
            if getattr(obj, "is_visible", True):
                self._draw_map_object(painter, obj)

        painter.end()
        self.canvas.setPixmap(canvas)