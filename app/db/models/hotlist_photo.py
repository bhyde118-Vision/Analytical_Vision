from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class HotlistPhoto(Base):
    __tablename__ = "hotlist_photos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    hotlist_person_id: Mapped[int] = mapped_column(ForeignKey("hotlist_people.id"), nullable=False)

    file_path: Mapped[str] = mapped_column(String(500), nullable=False)
    uploaded_by_employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)