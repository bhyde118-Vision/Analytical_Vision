from app.db.models import ExportRecord
from app.db.session import get_db_session


class ExportService:
    def get_recent_exports(self, limit: int = 20) -> list[ExportRecord]:
        session = get_db_session()
        try:
            return session.query(ExportRecord).order_by(ExportRecord.id.desc()).limit(limit).all()
        finally:
            session.close()