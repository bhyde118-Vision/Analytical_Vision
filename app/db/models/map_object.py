from sqlalchemy import Boolean, Column, Float, ForeignKey, Integer, String, Text

from app.db.base import Base


class MapObject(Base):
    __tablename__ = "map_objects"

    id = Column(Integer, primary_key=True, autoincrement=True)

    floor_id = Column(Integer, ForeignKey("floors.id"), nullable=False)
    area_id = Column(Integer, ForeignKey("areas.id"), nullable=True)

    object_code = Column(String(100), unique=True, nullable=False)
    object_type = Column(String(50), nullable=False)
    name = Column(String(150), nullable=False)

    pos_x = Column(Float, nullable=False, default=0.0)
    pos_y = Column(Float, nullable=False, default=0.0)

    icon_name = Column(String(100), nullable=True)
    is_visible = Column(Boolean, nullable=False, default=True)
    notes = Column(Text, nullable=True)