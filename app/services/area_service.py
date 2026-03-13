from app.db.models import Area
from app.db.session import get_db_session


class AreaService:
    def get_all_areas(self) -> list[Area]:
        session = get_db_session()
        try:
            return session.query(Area).order_by(Area.id.asc()).all()
        finally:
            session.close()

    def get_enabled_areas(self) -> list[Area]:
        session = get_db_session()
        try:
            return session.query(Area).filter(Area.is_enabled.is_(True)).order_by(Area.id.asc()).all()
        finally:
            session.close()