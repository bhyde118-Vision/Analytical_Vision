from app.db.models import Floor
from app.db.session import get_db_session


class FloorService:
    def get_all_floors(self) -> list[Floor]:
        session = get_db_session()
        try:
            return session.query(Floor).order_by(Floor.sort_order.asc()).all()
        finally:
            session.close()