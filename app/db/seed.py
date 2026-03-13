from app.config.settings_runtime import load_runtime_settings
from app.core.security import hash_password, hash_pin
from app.db.models import VenueCount
from datetime import datetime
from app.db.session import get_db_session
from app.db.models import (
    Area,
    AreaGroup,
    AreaGroupMember,
    Camera,
    Employee,
    EmployeePin,
    EmployeeUsername,
    Floor,
    IncidentCategory,
    Tripwire,
    Venue,
)


DEFAULT_INCIDENT_CATEGORIES = [
    "fight",
    "intoxication",
    "ejection",
    "medical",
    "theft",
    "trespass",
]


def seed_initial_data() -> None:
    config = load_runtime_settings()
    session = get_db_session()

    try:
        venue_cfg = config["venue"]
        existing_venue = session.query(Venue).filter_by(venue_code=venue_cfg["venue_id"]).first()

        if existing_venue is None:
            venue = Venue(
                venue_code=venue_cfg["venue_id"],
                display_name=venue_cfg["display_name"],
                company_name=venue_cfg["company_name"],
                timezone=config["app"]["timezone"],
                is_active=True,
            )
            session.add(venue)
            session.commit()
            session.refresh(venue)
        else:
            venue = existing_venue
            venue.display_name = venue_cfg["display_name"]
            venue.company_name = venue_cfg["company_name"]
            venue.timezone = config["app"]["timezone"]
            venue.is_active = True
            session.commit()

        venue_count = session.query(VenueCount).filter_by(venue_id=venue.id).first()
        if venue_count is None:
            session.add(
                VenueCount(
                    venue_id=venue.id,
                    current_count=0,
                    crowd_state="slow",
                    last_event_id=None,
                )
            )
            session.commit()

        floor_id_map = {}
        for floor_cfg in config.get("floors", []):
            floor = session.query(Floor).filter_by(floor_code=floor_cfg["floor_id"]).first()
            if floor is None:
                floor = Floor(
                    venue_id=venue.id,
                    floor_code=floor_cfg["floor_id"],
                    name=floor_cfg["name"],
                    sort_order=floor_cfg.get("sort_order", 1),
                    map_image_path=floor_cfg.get("map_image"),
                    is_active=True,
                )
                session.add(floor)
                session.commit()
                session.refresh(floor)
            else:
                floor.venue_id = venue.id
                floor.name = floor_cfg["name"]
                floor.sort_order = floor_cfg.get("sort_order", 1)
                floor.map_image_path = floor_cfg.get("map_image")
                floor.is_active = True
                session.commit()

            floor_id_map[floor_cfg["floor_id"]] = floor.id

        area_id_map = {}
        for area_cfg in config.get("areas", []):
            area = session.query(Area).filter_by(area_code=area_cfg["area_id"]).first()
            if area is None:
                area = Area(
                    venue_id=venue.id,
                    floor_id=floor_id_map[area_cfg["floor_id"]],
                    area_code=area_cfg["area_id"],
                    name=area_cfg["name"],
                    area_type=area_cfg.get("area_type", "general"),
                    max_capacity=area_cfg.get("max_capacity", 0),
                    polygon_json=str(area_cfg.get("polygon_points", [])),
                    is_enabled=area_cfg.get("enabled", True),
                )
                session.add(area)
                session.commit()
                session.refresh(area)
            else:
                area.venue_id = venue.id
                area.floor_id = floor_id_map[area_cfg["floor_id"]]
                area.name = area_cfg["name"]
                area.area_type = area_cfg.get("area_type", "general")
                area.max_capacity = area_cfg.get("max_capacity", 0)
                area.is_enabled = area_cfg.get("enabled", True)
                session.commit()

            area_id_map[area_cfg["area_id"]] = area.id

        for cam_cfg in config.get("cameras", []):
            camera = session.query(Camera).filter_by(camera_code=cam_cfg["camera_id"]).first()
            resolution = cam_cfg.get("resolution", [640, 480])
            detector_override = cam_cfg.get("detector_override", {})

            if camera is None:
                camera = Camera(
                    venue_id=venue.id,
                    floor_id=floor_id_map[cam_cfg["floor_id"]],
                    area_id=area_id_map[cam_cfg["assigned_area_id"]],
                    camera_code=cam_cfg["camera_id"],
                    name=cam_cfg["name"],
                    stream_url=cam_cfg.get("stream_url", ""),
                    resolution_width=resolution[0],
                    resolution_height=resolution[1],
                    fps=cam_cfg.get("fps", 10),
                    buffer_size=cam_cfg.get("buffer_size", 1),
                    drop_frame_threshold_ms=cam_cfg.get("drop_frame_threshold_ms", 1000),
                    device_override=detector_override.get("device"),
                    imgsz_override=detector_override.get("imgsz"),
                    max_fps_override=detector_override.get("max_fps"),
                    is_enabled=cam_cfg.get("enabled", False),
                )
                session.add(camera)
                session.commit()
                session.refresh(camera)
            else:
                camera.venue_id = venue.id
                camera.floor_id = floor_id_map[cam_cfg["floor_id"]]
                camera.area_id = area_id_map[cam_cfg["assigned_area_id"]]
                camera.name = cam_cfg["name"]
                camera.stream_url = cam_cfg.get("stream_url", "")
                camera.resolution_width = resolution[0]
                camera.resolution_height = resolution[1]
                camera.fps = cam_cfg.get("fps", 10)
                camera.buffer_size = cam_cfg.get("buffer_size", 1)
                camera.drop_frame_threshold_ms = cam_cfg.get("drop_frame_threshold_ms", 1000)
                camera.device_override = detector_override.get("device")
                camera.imgsz_override = detector_override.get("imgsz")
                camera.max_fps_override = detector_override.get("max_fps")
                camera.is_enabled = cam_cfg.get("enabled", False)
                session.commit()

            tripwire_cfg = cam_cfg.get("tripwire", {})
            start_point = tripwire_cfg.get("start_point", [0, 0])
            end_point = tripwire_cfg.get("end_point", [0, 0])

            tripwire = session.query(Tripwire).filter_by(camera_id=camera.id).first()
            if tripwire is None:
                tripwire = Tripwire(
                    camera_id=camera.id,
                    name=f"{camera.name} Tripwire",
                    start_x=float(start_point[0]),
                    start_y=float(start_point[1]),
                    end_x=float(end_point[0]),
                    end_y=float(end_point[1]),
                    direction_axis=tripwire_cfg.get("direction", "vertical"),
                    side_rule=tripwire_cfg.get("side", "right_to_left"),
                    min_cross_interval_sec=float(tripwire_cfg.get("min_cross_interval_sec", 0.5)),
                    min_displacement_px=int(tripwire_cfg.get("min_displacement_px", 6)),
                    is_enabled=True,
                )
                session.add(tripwire)
            else:
                tripwire.name = f"{camera.name} Tripwire"
                tripwire.start_x = float(start_point[0])
                tripwire.start_y = float(start_point[1])
                tripwire.end_x = float(end_point[0])
                tripwire.end_y = float(end_point[1])
                tripwire.direction_axis = tripwire_cfg.get("direction", "vertical")
                tripwire.side_rule = tripwire_cfg.get("side", "right_to_left")
                tripwire.min_cross_interval_sec = float(tripwire_cfg.get("min_cross_interval_sec", 0.5))
                tripwire.min_displacement_px = int(tripwire_cfg.get("min_displacement_px", 6))
                tripwire.is_enabled = True

            session.commit()

        for group_cfg in config.get("area_groups", []):
            group = session.query(AreaGroup).filter_by(group_code=group_cfg["group_id"]).first()
            if group is None:
                group = AreaGroup(
                    venue_id=venue.id,
                    group_code=group_cfg["group_id"],
                    name=group_cfg["name"],
                    group_mode=group_cfg.get("mode", "shared_area"),
                    is_enabled=True,
                )
                session.add(group)
                session.commit()
                session.refresh(group)
            else:
                group.venue_id = venue.id
                group.name = group_cfg["name"]
                group.group_mode = group_cfg.get("mode", "shared_area")
                group.is_enabled = True
                session.commit()

        for employee_cfg in config.get("employees_seed", []):
            full_name = str(employee_cfg.get("full_name", "")).strip()
            username_value = str(employee_cfg.get("username", "")).strip() or None
            pin_value = employee_cfg.get("pin")
            role_value = str(employee_cfg.get("role", "ReadOnly")).strip() or "ReadOnly"
            active_value = bool(employee_cfg.get("active", True))

            employee = None

            if username_value:
                existing_username = (
                    session.query(EmployeeUsername)
                    .filter_by(username=username_value)
                    .first()
                )
                if existing_username is not None:
                    employee = (
                        session.query(Employee)
                        .filter_by(id=existing_username.employee_id)
                        .first()
                    )

            if employee is None and full_name:
                employee = session.query(Employee).filter_by(full_name=full_name).first()

            if employee is None:
                employee = Employee(
                    venue_id=venue.id,
                    full_name=full_name,
                    role=role_value,
                    is_active=active_value,
                )
                session.add(employee)
                session.commit()
                session.refresh(employee)
            else:
                employee.venue_id = venue.id
                employee.full_name = full_name
                employee.role = role_value
                employee.is_active = active_value
                if hasattr(employee, "updated_at"):
                    employee.updated_at = datetime.utcnow()
                session.commit()

            pin_row = session.query(EmployeePin).filter_by(employee_id=employee.id).first()
            if pin_value:
                hashed_pin = hash_pin(str(pin_value))
                if pin_row is None:
                    session.add(
                        EmployeePin(
                            employee_id=employee.id,
                            pin_hash=hashed_pin,
                            pin_enabled=True,
                        )
                    )
                else:
                    pin_row.pin_hash = hashed_pin
                    pin_row.pin_enabled = True
                    if hasattr(pin_row, "updated_at"):
                        pin_row.updated_at = datetime.utcnow()
            elif pin_row is not None:
                pin_row.pin_enabled = False
                if hasattr(pin_row, "updated_at"):
                    pin_row.updated_at = datetime.utcnow()

            username_row = session.query(EmployeeUsername).filter_by(employee_id=employee.id).first()
            if username_value:
                existing_username_for_other = (
                    session.query(EmployeeUsername)
                    .filter(
                        EmployeeUsername.username == username_value,
                        EmployeeUsername.employee_id != employee.id,
                    )
                    .first()
                )
                if existing_username_for_other is not None:
                    raise ValueError(f"Username '{username_value}' is already assigned to another employee.")

                if username_row is None:
                    session.add(
                        EmployeeUsername(
                            employee_id=employee.id,
                            username=username_value,
                            password_hash=hash_password("CHANGE_ME"),
                        )
                    )
                else:
                    username_row.username = username_value
            else:
                if username_row is not None:
                    session.delete(username_row)

            session.commit()

        existing_categories = session.query(IncidentCategory).filter_by(venue_id=venue.id).count()
        if existing_categories == 0:
            for idx, category_name in enumerate(DEFAULT_INCIDENT_CATEGORIES, start=1):
                session.add(
                    IncidentCategory(
                        venue_id=venue.id,
                        name=category_name,
                        is_enabled=True,
                        sort_order=idx,
                    )
                )
            session.commit()

    finally:
        session.close()