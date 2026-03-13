from app.db.models import AlertRule, AlertEvent
from app.db.session import get_db_session


class AlertService:
    def get_rules(self) -> list[AlertRule]:
        session = get_db_session()
        try:
            return session.query(AlertRule).order_by(AlertRule.id.asc()).all()
        finally:
            session.close()

    def get_recent_alert_events(self, limit: int = 50) -> list[AlertEvent]:
        session = get_db_session()
        try:
            return session.query(AlertEvent).order_by(AlertEvent.id.desc()).limit(limit).all()
        finally:
            session.close()