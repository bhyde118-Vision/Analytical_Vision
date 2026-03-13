import ast
import json
import uuid

from app.db.models import Area, Floor, MapObject
from app.db.session import get_db_session


class MapService:
    def get_all_floors(self) -> list[Floor]:
        session = get_db_session()
        try:
            return session.query(Floor).order_by(Floor.sort_order.asc(), Floor.id.asc()).all()
        finally:
            session.close()

    def get_floor_by_code(self, floor_code: str) -> Floor | None:
        session = get_db_session()
        try:
            return session.query(Floor).filter(Floor.floor_code == floor_code).first()
        finally:
            session.close()

    def get_areas_for_floor_code(self, floor_code: str) -> list[Area]:
        session = get_db_session()
        try:
            floor = session.query(Floor).filter(Floor.floor_code == floor_code).first()
            if floor is None:
                return []

            return (
                session.query(Area)
                .filter(Area.floor_id == floor.id)
                .order_by(Area.id.asc())
                .all()
            )
        finally:
            session.close()

    def get_area_by_code(self, area_code: str) -> Area | None:
        session = get_db_session()
        try:
            return session.query(Area).filter(Area.area_code == area_code).first()
        finally:
            session.close()

    def parse_polygon_points(self, polygon_json_value) -> list[tuple[int, int]]:
        if not polygon_json_value:
            return []

        if isinstance(polygon_json_value, list):
            parsed = polygon_json_value
        else:
            text = str(polygon_json_value).strip()
            if not text:
                return []

            try:
                parsed = json.loads(text)
            except Exception:
                try:
                    parsed = ast.literal_eval(text)
                except Exception:
                    return []

        points: list[tuple[int, int]] = []
        for item in parsed:
            if isinstance(item, (list, tuple)) and len(item) >= 2:
                try:
                    x = int(item[0])
                    y = int(item[1])
                    points.append((x, y))
                except Exception:
                    continue

        return points

    def save_area_polygon(self, area_code: str, polygon_points: list[tuple[int, int]]) -> bool:
        session = get_db_session()
        try:
            area = session.query(Area).filter(Area.area_code == area_code).first()
            if area is None:
                return False

            area.polygon_json = json.dumps([[int(x), int(y)] for x, y in polygon_points])
            session.commit()
            return True
        finally:
            session.close()

    def get_map_objects_for_floor_code(self, floor_code: str) -> list[MapObject]:
        session = get_db_session()
        try:
            floor = session.query(Floor).filter(Floor.floor_code == floor_code).first()
            if floor is None:
                return []

            return (
                session.query(MapObject)
                .filter(MapObject.floor_id == floor.id)
                .order_by(MapObject.id.asc())
                .all()
            )
        finally:
            session.close()

    def create_map_object(
        self,
        floor_code: str,
        object_type: str,
        name: str,
        pos_x: int,
        pos_y: int,
        area_code: str | None = None,
        icon_name: str | None = None,
        notes: str | None = None,
    ) -> bool:
        session = get_db_session()
        try:
            floor = session.query(Floor).filter(Floor.floor_code == floor_code).first()
            if floor is None:
                return False

            area_id = None
            if area_code:
                area = session.query(Area).filter(Area.area_code == area_code).first()
                if area is not None:
                    area_id = area.id

            code = f"{object_type}_{uuid.uuid4().hex[:8]}"

            obj = MapObject(
                floor_id=floor.id,
                area_id=area_id,
                object_code=code,
                object_type=str(object_type),
                name=str(name),
                pos_x=float(pos_x),
                pos_y=float(pos_y),
                icon_name=icon_name or str(object_type),
                is_visible=True,
                notes=notes,
            )

            session.add(obj)
            session.commit()
            return True
        finally:
            session.close()

    def update_map_object_position(self, object_id: int, pos_x: int, pos_y: int) -> bool:
        session = get_db_session()
        try:
            obj = session.query(MapObject).filter(MapObject.id == object_id).first()
            if obj is None:
                return False

            obj.pos_x = float(pos_x)
            obj.pos_y = float(pos_y)
            session.commit()
            return True
        finally:
            session.close()

    def rename_map_object(self, object_id: int, new_name: str) -> bool:
        session = get_db_session()
        try:
            obj = session.query(MapObject).filter(MapObject.id == object_id).first()
            if obj is None:
                return False

            obj.name = str(new_name).strip()
            session.commit()
            return True
        finally:
            session.close()

    def delete_map_object(self, object_id: int) -> bool:
        session = get_db_session()
        try:
            obj = session.query(MapObject).filter(MapObject.id == object_id).first()
            if obj is None:
                return False

            session.delete(obj)
            session.commit()
            return True
        finally:
            session.close()