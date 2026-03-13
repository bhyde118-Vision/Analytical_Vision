from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class AreaCount(Base):
    __tablename__ = "area_counts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    area_id: Mapped[int] = mapped_column(ForeignKey("areas.id"), nullable=False, unique=True)

    current_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_event_id: Mapped[int | None] = mapped_column(ForeignKey("occupancy_events.id"), nullable=True)

    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)