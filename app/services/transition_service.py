from app.db.models import AreaTransition
from app.db.session import get_db_session


class TransitionService:
    def get_all_transitions(self) -> list[AreaTransition]:
        session = get_db_session()
        try:
            return session.query(AreaTransition).order_by(AreaTransition.id.asc()).all()
        finally:
            session.close()

    def get_enabled_transitions(self) -> list[AreaTransition]:
        session = get_db_session()
        try:
            return (
                session.query(AreaTransition)
                .filter(AreaTransition.is_enabled.is_(True))
                .order_by(AreaTransition.id.asc())
                .all()
            )
        finally:
            session.close()