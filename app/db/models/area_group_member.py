from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class AreaGroupMember(Base):
    __tablename__ = "area_group_members"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    area_group_id: Mapped[int] = mapped_column(ForeignKey("area_groups.id"), nullable=False)
    area_id: Mapped[int] = mapped_column(ForeignKey("areas.id"), nullable=False)

    sort_order: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)