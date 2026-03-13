from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class OccupancySnapshot(Base):
    __tablename__ = "occupancy_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    venue_id: Mapped[int] = mapped_column(ForeignKey("venues.id"), nullable=False)
    area_id: Mapped[int | None] = mapped_column(ForeignKey("areas.id"), nullable=True)

    snapshot_time: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    count_value: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    crowd_state: Mapped[str] = mapped_column(String(50), nullable=False, default="slow")

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)