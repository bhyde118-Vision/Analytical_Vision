from __future__ import annotations

from datetime import datetime

from app.core.enums import CrowdState
from app.db.models import (
    Area,
    AreaCount,
    AuditLog,
    Camera,
    Employee,
    ManualOverride,
    OccupancyEvent,
    VenueCount,
)
from app.db.session import get_db_session


class OccupancyService:
    def _business_day_string(self, when: datetime) -> str:
        return when.strftime("%Y-%m-%d")

    def _employee_label(self, session, employee_id: int | None) -> str:
        if employee_id is None:
            return "Unknown User"

        employee = session.query(Employee).filter(Employee.id == employee_id).first()
        if employee is None:
            return f"Employee #{employee_id}"

        return employee.full_name or f"Employee #{employee_id}"

    def _crowd_state_from_count(self, current_count: int, max_capacity: int) -> str:
        if max_capacity <= 0:
            return CrowdState.SLOW.value

        pct = (current_count / max_capacity) * 100.0
        if pct <= 34:
            return CrowdState.SLOW.value
        if pct <= 74:
            return CrowdState.MODERATE.value
        if pct <= 94:
            return CrowdState.BUSY.value
        return CrowdState.AT_CAPACITY.value

    def _manual_direction_from_change(self, old_value: int, new_value: int) -> str:
        if new_value > old_value:
            return "enter"
        if new_value < old_value:
            return "exit"
        return "set"

    # ---------------------------------------------------
    # BASIC READS
    # ---------------------------------------------------

    def get_recent_events(self, limit: int = 100) -> list[OccupancyEvent]:
        session = get_db_session()
        try:
            return (
                session.query(OccupancyEvent)
                .order_by(OccupancyEvent.id.desc())
                .limit(limit)
                .all()
            )
        finally:
            session.close()

    def get_last_event(self) -> OccupancyEvent | None:
        session = get_db_session()
        try:
            return (
                session.query(OccupancyEvent)
                .order_by(OccupancyEvent.id.desc())
                .first()
            )
        finally:
            session.close()

    def get_current_venue_count(self) -> VenueCount | None:
        session = get_db_session()
        try:
            venue_row = session.query(VenueCount).order_by(VenueCount.id.asc()).first()
            if venue_row is None:
                return None

            # Always reconcile from area totals so venue never drifts
            self._recalculate_venue_count(session, venue_id=venue_row.venue_id)
            session.commit()
            session.refresh(venue_row)
            return venue_row
        finally:
            session.close()

    def get_area_counts(self):
        session = get_db_session()
        try:
            results = (
                session.query(AreaCount, Area)
                .join(Area, Area.id == AreaCount.area_id)
                .order_by(Area.id.asc())
                .all()
            )

            enriched = []
            for area_count, area in results:
                area_count.area_name = area.name
                area_count.max_capacity = int(area.max_capacity or 0)
                area_count.is_enabled = bool(area.is_enabled)
                area_count.area_code = getattr(area, "area_code", "") or ""
                enriched.append(area_count)

            return enriched
        finally:
            session.close()

    # ---------------------------------------------------
    # DASHBOARD DATA
    # ---------------------------------------------------

    def get_live_dashboard_rows(self) -> dict:
        session = get_db_session()
        try:
            venue_row = session.query(VenueCount).order_by(VenueCount.id.asc()).first()

            area_rows = (
                session.query(AreaCount, Area)
                .join(Area, Area.id == AreaCount.area_id)
                .filter(Area.is_enabled.is_(True))
                .order_by(Area.name.asc())
                .all()
            )

            areas: list[dict] = []
            max_capacity_total = 0
            current_total_from_areas = 0

            for area_count, area in area_rows:
                current = max(int(getattr(area_count, "current_count", 0) or 0), 0)
                max_capacity = max(int(getattr(area, "max_capacity", 0) or 0), 0)
                current_total_from_areas += current
                max_capacity_total += max_capacity

                percent = round((current / max_capacity) * 100.0, 1) if max_capacity > 0 else 0.0
                areas.append(
                    {
                        "area_id": area.id,
                        "area_code": getattr(area, "area_code", "") or "",
                        "name": area.name,
                        "current_count": current,
                        "max_capacity": max_capacity,
                        "percent_full": percent,
                        "crowd_state": self._crowd_state_from_count(current, max_capacity),
                        "updated_at": getattr(area_count, "updated_at", None),
                    }
                )

            # Venue total always follows areas
            venue_current = current_total_from_areas
            venue_percent = round((venue_current / max_capacity_total) * 100.0, 1) if max_capacity_total > 0 else 0.0

            return {
                "venue": {
                    "current_count": venue_current,
                    "max_capacity": max_capacity_total,
                    "percent_full": venue_percent,
                    "crowd_state": getattr(
                        venue_row,
                        "crowd_state",
                        self._crowd_state_from_count(venue_current, max_capacity_total),
                    ),
                    "updated_at": getattr(venue_row, "updated_at", None) if venue_row else None,
                },
                "areas": areas,
            }
        finally:
            session.close()

    # ---------------------------------------------------
    # ENRICHED EVENT READS
    # ---------------------------------------------------

    def get_events_for_business_day(self, business_day: str, limit: int = 500) -> list[OccupancyEvent]:
        session = get_db_session()
        try:
            return (
                session.query(OccupancyEvent)
                .filter(OccupancyEvent.business_day == business_day)
                .order_by(OccupancyEvent.id.desc())
                .limit(limit)
                .all()
            )
        finally:
            session.close()

    def get_enriched_recent_events(self, limit: int = 100) -> list[dict]:
        session = get_db_session()
        try:
            events = (
                session.query(OccupancyEvent)
                .order_by(OccupancyEvent.id.desc())
                .limit(limit)
                .all()
            )

            enriched_rows = []
            for event in events:
                area_name = None
                camera_name = None

                if event.area_id:
                    area = session.query(Area).filter(Area.id == event.area_id).first()
                    if area:
                        area_name = area.name

                if event.camera_id:
                    camera = session.query(Camera).filter(Camera.id == event.camera_id).first()
                    if camera:
                        camera_name = camera.name
                elif event.event_type == "override":
                    camera_name = "Manual"

                enriched_rows.append(
                    {
                        "event_id": event.id,
                        "business_day": event.business_day,
                        "event_date": event.event_date,
                        "event_hour": event.event_hour,
                        "event_time": event.event_time,
                        "area_name": area_name or "N/A",
                        "camera_name": camera_name or "N/A",
                        "event_type": event.event_type,
                        "direction": event.direction_label or "N/A",
                        "occupancy_count": event.occupancy_count_after,
                        "notes": event.notes or "",
                    }
                )

            return enriched_rows
        finally:
            session.close()

    def get_enriched_events_for_business_day(self, business_day: str, limit: int = 500) -> list[dict]:
        session = get_db_session()
        try:
            events = (
                session.query(OccupancyEvent)
                .filter(OccupancyEvent.business_day == business_day)
                .order_by(OccupancyEvent.id.desc())
                .limit(limit)
                .all()
            )

            enriched_rows = []
            for event in events:
                area_name = None
                camera_name = None

                if event.area_id:
                    area = session.query(Area).filter(Area.id == event.area_id).first()
                    if area:
                        area_name = area.name

                if event.camera_id:
                    camera = session.query(Camera).filter(Camera.id == event.camera_id).first()
                    if camera:
                        camera_name = camera.name
                elif event.event_type == "override":
                    camera_name = "Manual"

                enriched_rows.append(
                    {
                        "event_id": event.id,
                        "business_day": event.business_day,
                        "event_date": event.event_date,
                        "event_hour": event.event_hour,
                        "event_time": event.event_time,
                        "area_name": area_name or "N/A",
                        "camera_name": camera_name or "N/A",
                        "event_type": event.event_type,
                        "direction": event.direction_label or "N/A",
                        "occupancy_count": event.occupancy_count_after,
                        "notes": event.notes or "",
                    }
                )

            return enriched_rows
        finally:
            session.close()

    # ---------------------------------------------------
    # MANUAL EVENTS / OVERRIDES
    # ---------------------------------------------------

    def record_manual_event(
        self,
        venue_id: int,
        area_id: int | None,
        event_type: str,
        occupancy_count_after: int,
        notes: str | None = None,
        employee_id: int | None = None,
        direction_label: str | None = None,
    ) -> OccupancyEvent:
        now = datetime.utcnow()
        session = get_db_session()
        try:
            event = OccupancyEvent(
                venue_id=venue_id,
                business_day=self._business_day_string(now),
                event_date=now.strftime("%Y-%m-%d"),
                event_hour=now.hour,
                event_time=now.strftime("%H:%M:%S"),
                camera_id=None,
                area_id=area_id,
                source_area_id=None,
                destination_area_id=None,
                event_type=event_type,
                direction_label=direction_label,
                occupancy_count_after=occupancy_count_after,
                track_id=None,
                notes=notes,
                created_by_employee_id=employee_id,
            )
            session.add(event)
            session.commit()
            session.refresh(event)
            return event
        finally:
            session.close()

    def adjust_area_count(
        self,
        *,
        area_id: int,
        delta: int,
        employee_id: int | None = None,
        reason: str | None = None,
    ) -> dict:
        if delta == 0:
            raise ValueError("Delta cannot be zero.")

        session = get_db_session()
        try:
            area = session.query(Area).filter(Area.id == area_id).first()
            if area is None:
                raise ValueError("Area not found.")

            area_count = session.query(AreaCount).filter(AreaCount.area_id == area_id).first()
            if area_count is None:
                area_count = AreaCount(area_id=area_id, current_count=0, last_event_id=None)
                session.add(area_count)
                session.flush()

            old_value = max(int(area_count.current_count or 0), 0)
            new_value = max(old_value + int(delta), 0)
            area_count.current_count = new_value
            area_count.updated_at = datetime.utcnow()

            session.add(
                ManualOverride(
                    venue_id=area.venue_id,
                    area_id=area.id,
                    employee_id=employee_id,
                    override_type="adjust",
                    old_value=old_value,
                    new_value=new_value,
                    delta_value=new_value - old_value,
                    reason=(reason or "").strip() or None,
                )
            )

            venue_row = self._recalculate_venue_count(session, venue_id=area.venue_id)
            employee_name = self._employee_label(session, employee_id)
            direction_label = "enter" if delta > 0 else "exit"

            event = OccupancyEvent(
                venue_id=area.venue_id,
                business_day=self._business_day_string(datetime.utcnow()),
                event_date=datetime.utcnow().strftime("%Y-%m-%d"),
                event_hour=datetime.utcnow().hour,
                event_time=datetime.utcnow().strftime("%H:%M:%S"),
                camera_id=None,
                area_id=area.id,
                source_area_id=None,
                destination_area_id=None,
                event_type="override",
                direction_label=direction_label,
                occupancy_count_after=int(venue_row.current_count or 0),
                track_id=None,
                notes=(
                    f"{employee_name} manually adjusted '{area.name}' from {old_value} to {new_value}"
                    + (f" | reason: {reason.strip()}" if reason and reason.strip() else "")
                ),
                created_by_employee_id=employee_id,
            )
            session.add(event)
            session.flush()

            area_count.last_event_id = event.id
            venue_row.last_event_id = event.id

            session.add(
                AuditLog(
                    venue_id=area.venue_id,
                    employee_id=employee_id,
                    action_type="web_headcount_adjust",
                    target_type="area_count",
                    target_id=area.id,
                    before_json=f'{{"current_count": {old_value}}}',
                    after_json=f'{{"current_count": {new_value}}}',
                    notes=(reason or "").strip() or f"Adjusted area '{area.name}' by {delta}.",
                )
            )
            session.commit()

            return {
                "area_id": area.id,
                "area_name": area.name,
                "old_value": old_value,
                "new_value": new_value,
                "venue_current_count": int(venue_row.current_count or 0),
            }
        finally:
            session.close()

    def set_area_count(
        self,
        *,
        area_id: int,
        new_count: int,
        employee_id: int | None = None,
        reason: str | None = None,
    ) -> dict:
        normalized = max(int(new_count), 0)

        session = get_db_session()
        try:
            area = session.query(Area).filter(Area.id == area_id).first()
            if area is None:
                raise ValueError("Area not found.")

            area_count = session.query(AreaCount).filter(AreaCount.area_id == area_id).first()
            if area_count is None:
                area_count = AreaCount(area_id=area_id, current_count=0, last_event_id=None)
                session.add(area_count)
                session.flush()

            old_value = max(int(area_count.current_count or 0), 0)
            area_count.current_count = normalized
            area_count.updated_at = datetime.utcnow()

            session.add(
                ManualOverride(
                    venue_id=area.venue_id,
                    area_id=area.id,
                    employee_id=employee_id,
                    override_type="set",
                    old_value=old_value,
                    new_value=normalized,
                    delta_value=normalized - old_value,
                    reason=(reason or "").strip() or None,
                )
            )

            venue_row = self._recalculate_venue_count(session, venue_id=area.venue_id)
            employee_name = self._employee_label(session, employee_id)
            direction_label = self._manual_direction_from_change(old_value, normalized)

            event = OccupancyEvent(
                venue_id=area.venue_id,
                business_day=self._business_day_string(datetime.utcnow()),
                event_date=datetime.utcnow().strftime("%Y-%m-%d"),
                event_hour=datetime.utcnow().hour,
                event_time=datetime.utcnow().strftime("%H:%M:%S"),
                camera_id=None,
                area_id=area.id,
                source_area_id=None,
                destination_area_id=None,
                event_type="override",
                direction_label=direction_label,
                occupancy_count_after=int(venue_row.current_count or 0),
                track_id=None,
                notes=(
                    f"{employee_name} manually set '{area.name}' from {old_value} to {normalized}"
                    + (f" | reason: {reason.strip()}" if reason and reason.strip() else "")
                ),
                created_by_employee_id=employee_id,
            )
            session.add(event)
            session.flush()

            area_count.last_event_id = event.id
            venue_row.last_event_id = event.id

            session.add(
                AuditLog(
                    venue_id=area.venue_id,
                    employee_id=employee_id,
                    action_type="web_headcount_set",
                    target_type="area_count",
                    target_id=area.id,
                    before_json=f'{{"current_count": {old_value}}}',
                    after_json=f'{{"current_count": {normalized}}}',
                    notes=(reason or "").strip() or f"Set area '{area.name}' count to {normalized}.",
                )
            )
            session.commit()

            return {
                "area_id": area.id,
                "area_name": area.name,
                "old_value": old_value,
                "new_value": normalized,
                "venue_current_count": int(venue_row.current_count or 0),
            }
        finally:
            session.close()

    # ---------------------------------------------------
    # ENSURE DATABASE ROWS
    # ---------------------------------------------------

    def ensure_venue_count_row(self, venue_id: int) -> None:
        session = get_db_session()
        try:
            existing = session.query(VenueCount).filter_by(venue_id=venue_id).first()
            if existing is None:
                session.add(
                    VenueCount(
                        venue_id=venue_id,
                        current_count=0,
                        crowd_state=CrowdState.SLOW.value,
                        last_event_id=None,
                    )
                )
                session.commit()
        finally:
            session.close()

    def ensure_area_count_row(self, area_id: int) -> None:
        session = get_db_session()
        try:
            existing = session.query(AreaCount).filter_by(area_id=area_id).first()
            if existing is None:
                session.add(
                    AreaCount(
                        area_id=area_id,
                        current_count=0,
                        last_event_id=None,
                    )
                )
                session.commit()
        finally:
            session.close()

    # ---------------------------------------------------
    # VENUE RECALC
    # ---------------------------------------------------

    def _recalculate_venue_count(self, session, *, venue_id: int) -> VenueCount:
        rows = (
            session.query(AreaCount.current_count)
            .join(Area, Area.id == AreaCount.area_id)
            .filter(Area.venue_id == venue_id, Area.is_enabled.is_(True))
            .all()
        )
        total = sum(max(int(r[0] or 0), 0) for r in rows)

        capacity_rows = (
            session.query(Area.max_capacity)
            .filter(Area.venue_id == venue_id, Area.is_enabled.is_(True))
            .all()
        )
        total_capacity = sum(max(int(r[0] or 0), 0) for r in capacity_rows)

        venue_row = (
            session.query(VenueCount)
            .filter(VenueCount.venue_id == venue_id)
            .first()
        )

        if venue_row is None:
            venue_row = VenueCount(
                venue_id=venue_id,
                current_count=0,
                crowd_state=CrowdState.SLOW.value,
                last_event_id=None,
            )
            session.add(venue_row)
            session.flush()

        venue_row.current_count = total
        venue_row.crowd_state = self._crowd_state_from_count(total, total_capacity)
        venue_row.updated_at = datetime.utcnow()

        return venue_row

    # ---------------------------------------------------
    # CAMERA / TRIPWIRE EVENTS
    # ---------------------------------------------------

    def record_tripwire_crossing_by_camera_code(
        self,
        camera_code: str,
        track_id: int,
        direction_label: str,
        notes: str | None = None,
    ) -> OccupancyEvent | None:
        session = get_db_session()
        now = datetime.utcnow()

        try:
            camera = session.query(Camera).filter(Camera.camera_code == camera_code).first()
            if camera is None:
                return None

            venue_count = session.query(VenueCount).filter(VenueCount.venue_id == camera.venue_id).first()
            if venue_count is None:
                venue_count = VenueCount(
                    venue_id=camera.venue_id,
                    current_count=0,
                    crowd_state=CrowdState.SLOW.value,
                    last_event_id=None,
                )
                session.add(venue_count)
                session.flush()

            area_count = None
            if camera.area_id is not None:
                area_count = session.query(AreaCount).filter(AreaCount.area_id == camera.area_id).first()
                if area_count is None:
                    area_count = AreaCount(
                        area_id=camera.area_id,
                        current_count=0,
                        last_event_id=None,
                    )
                    session.add(area_count)
                    session.flush()

            delta = 1 if direction_label == "enter" else -1 if direction_label == "exit" else 0

            new_venue_count = max(0, int(venue_count.current_count) + delta)
            venue_count.current_count = new_venue_count

            if area_count is not None:
                area_count.current_count = max(0, int(area_count.current_count) + delta)

            event = OccupancyEvent(
                venue_id=camera.venue_id,
                business_day=self._business_day_string(now),
                event_date=now.strftime("%Y-%m-%d"),
                event_hour=now.hour,
                event_time=now.strftime("%H:%M:%S"),
                camera_id=camera.id,
                area_id=camera.area_id,
                source_area_id=None,
                destination_area_id=None,
                event_type="tripwire_crossing",
                direction_label=direction_label,
                occupancy_count_after=new_venue_count,
                track_id=track_id,
                notes=notes,
                created_by_employee_id=None,
            )

            session.add(event)
            session.flush()

            venue_count.last_event_id = event.id
            if area_count is not None:
                area_count.last_event_id = event.id

            session.commit()
            session.refresh(event)
            return event

        finally:
            session.close()

    def record_area_transition_by_camera_code(
        self,
        camera_code: str,
        track_id: int,
        source_area_code: str,
        destination_area_code: str,
        direction_label: str,
        notes: str | None = None,
    ) -> OccupancyEvent | None:
        session = get_db_session()
        now = datetime.utcnow()

        try:
            camera = session.query(Camera).filter(Camera.camera_code == camera_code).first()
            if camera is None:
                return None

            source_area = session.query(Area).filter(Area.area_code == source_area_code).first()
            destination_area = session.query(Area).filter(Area.area_code == destination_area_code).first()

            if source_area is None or destination_area is None:
                return None

            source_count = session.query(AreaCount).filter(AreaCount.area_id == source_area.id).first()
            if source_count is None:
                source_count = AreaCount(area_id=source_area.id, current_count=0, last_event_id=None)
                session.add(source_count)
                session.flush()

            destination_count = session.query(AreaCount).filter(AreaCount.area_id == destination_area.id).first()
            if destination_count is None:
                destination_count = AreaCount(area_id=destination_area.id, current_count=0, last_event_id=None)
                session.add(destination_count)
                session.flush()

            venue_count = session.query(VenueCount).filter(VenueCount.venue_id == camera.venue_id).first()
            if venue_count is None:
                venue_count = VenueCount(
                    venue_id=camera.venue_id,
                    current_count=0,
                    crowd_state=CrowdState.SLOW.value,
                    last_event_id=None,
                )
                session.add(venue_count)
                session.flush()

            source_count.current_count = max(0, int(source_count.current_count) - 1)
            destination_count.current_count = max(0, int(destination_count.current_count) + 1)

            event = OccupancyEvent(
                venue_id=camera.venue_id,
                business_day=self._business_day_string(now),
                event_date=now.strftime("%Y-%m-%d"),
                event_hour=now.hour,
                event_time=now.strftime("%H:%M:%S"),
                camera_id=camera.id,
                area_id=destination_area.id,
                source_area_id=source_area.id,
                destination_area_id=destination_area.id,
                event_type="area_transition",
                direction_label=direction_label,
                occupancy_count_after=int(venue_count.current_count or 0),
                track_id=track_id,
                notes=notes or f"{source_area.name} -> {destination_area.name}",
                created_by_employee_id=None,
            )

            session.add(event)
            session.flush()

            source_count.last_event_id = event.id
            destination_count.last_event_id = event.id
            venue_count.last_event_id = event.id

            session.commit()
            session.refresh(event)
            return event

        finally:
            session.close()
