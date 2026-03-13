from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Camera(Base):
    __tablename__ = "cameras"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    venue_id: Mapped[int] = mapped_column(ForeignKey("venues.id"), nullable=False)
    floor_id: Mapped[int] = mapped_column(ForeignKey("floors.id"), nullable=False)
    area_id: Mapped[int] = mapped_column(ForeignKey("areas.id"), nullable=False)

    camera_code: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    stream_url: Mapped[str] = mapped_column(String(1000), nullable=False)

    resolution_width: Mapped[int] = mapped_column(Integer, default=640, nullable=False)
    resolution_height: Mapped[int] = mapped_column(Integer, default=480, nullable=False)
    fps: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    buffer_size: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    drop_frame_threshold_ms: Mapped[int] = mapped_column(Integer, default=1000, nullable=False)

    device_override: Mapped[str | None] = mapped_column(String(50), nullable=True)
    imgsz_override: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_fps_override: Mapped[int | None] = mapped_column(Integer, nullable=True)

    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )