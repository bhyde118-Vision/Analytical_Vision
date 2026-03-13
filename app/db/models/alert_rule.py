from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class AlertRule(Base):
    __tablename__ = "alert_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    venue_id: Mapped[int] = mapped_column(ForeignKey("venues.id"), nullable=False)

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    rule_type: Mapped[str] = mapped_column(String(100), nullable=False)
    scope_type: Mapped[str] = mapped_column(String(50), nullable=False, default="venue")
    scope_id: Mapped[int | None] = mapped_column(Integer, nullable=True)

    trigger_value: Mapped[str | None] = mapped_column(String(100), nullable=True)

    channel_email: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    channel_sms: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    recipients_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    quiet_hours_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )