from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class OccupancyEvent(Base):
    __tablename__ = "occupancy_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    venue_id: Mapped[int] = mapped_column(ForeignKey("venues.id"), nullable=False)
    business_day: Mapped[str] = mapped_column(String(50), nullable=False)

    event_date: Mapped[str] = mapped_column(String(20), nullable=False)
    event_hour: Mapped[int] = mapped_column(Integer, nullable=False)
    event_time: Mapped[str] = mapped_column(String(20), nullable=False)

    camera_id: Mapped[int | None] = mapped_column(ForeignKey("cameras.id"), nullable=True)
    area_id: Mapped[int | None] = mapped_column(ForeignKey("areas.id"), nullable=True)
    source_area_id: Mapped[int | None] = mapped_column(ForeignKey("areas.id"), nullable=True)
    destination_area_id: Mapped[int | None] = mapped_column(ForeignKey("areas.id"), nullable=True)

    event_type: Mapped[str] = mapped_column(String(50), nullable=False)
    direction_label: Mapped[str | None] = mapped_column(String(100), nullable=True)
    occupancy_count_after: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    track_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by_employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)