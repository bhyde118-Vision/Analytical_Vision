from app.db.models import BackupRecord
from app.db.session import get_db_session


class BackupService:
    def get_recent_backups(self, limit: int = 20) -> list[BackupRecord]:
        session = get_db_session()
        try:
            return session.query(BackupRecord).order_by(BackupRecord.id.desc()).limit(limit).all()
        finally:
            session.close()

    def get_last_backup(self) -> BackupRecord | None:
        session = get_db_session()
        try:
            return (
                session.query(BackupRecord)
                .order_by(BackupRecord.id.desc())
                .first()
            )
        finally:
            session.close()