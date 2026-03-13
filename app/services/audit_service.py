from app.db.models import AuditLog
from app.db.session import get_db_session


class AuditService:
    def get_recent_audit_logs(self, limit: int = 100) -> list[AuditLog]:
        session = get_db_session()
        try:
            return session.query(AuditLog).order_by(AuditLog.id.desc()).limit(limit).all()
        finally:
            session.close()