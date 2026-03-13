from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Tripwire(Base):
    __tablename__ = "tripwires"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    camera_id: Mapped[int] = mapped_column(ForeignKey("cameras.id"), nullable=False)

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    start_x: Mapped[float] = mapped_column(Float, nullable=False)
    start_y: Mapped[float] = mapped_column(Float, nullable=False)
    end_x: Mapped[float] = mapped_column(Float, nullable=False)
    end_y: Mapped[float] = mapped_column(Float, nullable=False)

    direction_axis: Mapped[str] = mapped_column(String(50), nullable=False, default="vertical")
    side_rule: Mapped[str] = mapped_column(String(50), nullable=False, default="right_to_left")

    min_cross_interval_sec: Mapped[float] = mapped_column(Float, default=0.5, nullable=False)
    min_displacement_px: Mapped[int] = mapped_column(Integer, default=6, nullable=False)

    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )