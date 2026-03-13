from app.db.models import Venue
from app.db.session import get_db_session


class VenueService:
    def get_primary_venue(self) -> Venue | None:
        session = get_db_session()
        try:
            return session.query(Venue).order_by(Venue.id.asc()).first()
        finally:
            session.close()