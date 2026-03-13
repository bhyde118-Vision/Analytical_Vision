from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
from typing import Any

from app.core.paths import DATA_DIR
from app.db.models import Area, Incident, IncidentCategory, Venue
from app.db.session import get_db_session
from app.services.occupancy_service import OccupancyService


CHAT_DIR = DATA_DIR / "chat"
CHAT_FILE = CHAT_DIR / "global_chat.jsonl"


def get_venue_capacity_total() -> int:
    session = get_db_session()
    try:
        areas = session.query(Area).filter(Area.is_enabled.is_(True)).all()
        return sum(int(a.max_capacity or 0) for a in areas)
    finally:
        session.close()


def set_venue_count(new_count: int, employee_id: int | None = None, note: str | None = None) -> bool:
    """
    Route venue changes through OccupancyService so events are recorded.
    """
    try:
        service = OccupancyService()

        areas = service.get_area_counts()
        if not areas:
            return False

        # apply change to first enabled area for now
        area_id = areas[0].area_id

        service.set_area_count(
            area_id=area_id,
            new_count=new_count,
            employee_id=employee_id,
            reason=note,
        )

        return True
    except Exception:
        return False


def set_area_count(area_id: int, new_count: int, employee_id: int | None = None) -> bool:
    """
    Use OccupancyService so manual events are recorded.
    """
    try:
        service = OccupancyService()

        service.set_area_count(
            area_id=area_id,
            new_count=new_count,
            employee_id=employee_id,
        )

        return True

    except Exception:
        return False


def get_area_lookup() -> list[dict[str, Any]]:
    session = get_db_session()
    try:
        rows = session.query(Area).filter(Area.is_enabled.is_(True)).order_by(Area.name.asc()).all()

        return [
            {
                "id": row.id,
                "name": row.name,
                "max_capacity": int(row.max_capacity or 0),
            }
            for row in rows
        ]

    finally:
        session.close()


def create_incident(
    *,
    area_id: int,
    category_id: int,
    title: str,
    severity: str,
    notes: str | None,
    offender_name: str | None,
    printable: bool,
    employee_id: int | None,
) -> int | None:
    session = get_db_session()

    try:
        venue = session.query(Venue).order_by(Venue.id.asc()).first()

        if venue is None:
            return None

        row = Incident(
            venue_id=venue.id,
            area_id=area_id,
            category_id=category_id,
            title=title.strip(),
            severity=(severity or "info").strip().lower(),
            status="open",
            offender_name=(offender_name or "").strip() or None,
            notes=(notes or "").strip() or None,
            printable=bool(printable),
            created_by_employee_id=employee_id,
        )

        session.add(row)
        session.commit()
        session.refresh(row)

        return row.id

    finally:
        session.close()


def get_incident_category_lookup() -> list[dict[str, Any]]:
    session = get_db_session()

    try:
        rows = (
            session.query(IncidentCategory)
            .filter(IncidentCategory.is_enabled.is_(True))
            .order_by(IncidentCategory.sort_order.asc(), IncidentCategory.name.asc())
            .all()
        )

        return [{"id": row.id, "name": row.name} for row in rows]

    finally:
        session.close()


def append_chat_message(message: dict[str, Any]) -> None:
    CHAT_DIR.mkdir(parents=True, exist_ok=True)

    with CHAT_FILE.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(message) + "\n")


def read_chat_messages(limit: int = 100) -> list[dict[str, Any]]:
    if not CHAT_FILE.exists():
        return []

    lines = CHAT_FILE.read_text(encoding="utf-8").splitlines()[-limit:]

    messages: list[dict[str, Any]] = []

    for line in lines:
        try:
            messages.append(json.loads(line))
        except Exception:
            continue

    return messages
