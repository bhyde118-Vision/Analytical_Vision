from app.db.models import RestoreRecord
from app.db.session import get_db_session


class RestoreService:
    def get_recent_restores(self, limit: int = 20) -> list[RestoreRecord]:
        session = get_db_session()
        try:
            return session.query(RestoreRecord).order_by(RestoreRecord.id.desc()).limit(limit).all()
        finally:
            session.close()