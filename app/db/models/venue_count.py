from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class VenueCount(Base):
    __tablename__ = "venue_counts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    venue_id: Mapped[int] = mapped_column(ForeignKey("venues.id"), nullable=False, unique=True)

    current_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    crowd_state: Mapped[str] = mapped_column(String(50), nullable=False, default="slow")
    last_event_id: Mapped[int | None] = mapped_column(ForeignKey("occupancy_events.id"), nullable=True)

    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)