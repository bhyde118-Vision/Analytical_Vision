from app.db.models import VenueCount
from app.db.session import get_db_session


class PublicStatusService:
    def get_public_status_payload(self) -> dict:
        session = get_db_session()
        try:
            venue_count = session.query(VenueCount).order_by(VenueCount.id.asc()).first()
            if venue_count is None:
                return {
                    "current_headcount": 0,
                    "crowd_state": "slow",
                }

            return {
                "current_headcount": venue_count.current_count,
                "crowd_state": venue_count.crowd_state,
            }
        finally:
            session.close()