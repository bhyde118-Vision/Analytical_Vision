from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import or_

from app.db.models import Area, Incident, IncidentCategory, IncidentNote
from app.db.session import get_db_session


class IncidentService:
    ACTIVE_STATUSES = ("open", "monitoring")

    def get_all_incidents(
        self,
        *,
        status: str | None = None,
        area_id: int | None = None,
        category_id: int | None = None,
        search_text: str | None = None,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        session = get_db_session()
        try:
            query = session.query(Incident)

            if status and status.lower() != "all":
                query = query.filter(Incident.status == status.lower())

            if area_id:
                query = query.filter(Incident.area_id == area_id)

            if category_id:
                query = query.filter(Incident.category_id == category_id)

            if search_text:
                text = f"%{search_text.strip()}%"
                query = query.filter(
                    or_(
                        Incident.title.ilike(text),
                        Incident.offender_name.ilike(text),
                        Incident.notes.ilike(text),
                    )
                )

            if hasattr(Incident, "created_at"):
                query = query.order_by(Incident.created_at.desc(), Incident.id.desc())
            else:
                query = query.order_by(Incident.id.desc())

            if limit:
                query = query.limit(limit)

            incidents = query.all()
            return self._build_incident_summaries(session, incidents)
        finally:
            session.close()

    def search_incidents(
        self,
        *,
        search_text: str | None = None,
        status: str | None = None,
        area_id: int | None = None,
        category_id: int | None = None,
        limit: int | None = 250,
    ) -> list[dict[str, Any]]:
        return self.get_all_incidents(
            status=status,
            area_id=area_id,
            category_id=category_id,
            search_text=search_text,
            limit=limit,
        )

    def get_incident_by_id(self, incident_id: int) -> dict[str, Any] | None:
        session = get_db_session()
        try:
            incident = session.query(Incident).filter(Incident.id == incident_id).first()
            if incident is None:
                return None
            rows = self._build_incident_summaries(session, [incident])
            return rows[0] if rows else None
        finally:
            session.close()

    def get_incident_notes(self, incident_id: int) -> list[IncidentNote]:
        session = get_db_session()
        try:
            query = session.query(IncidentNote).filter(IncidentNote.incident_id == incident_id)

            if hasattr(IncidentNote, "created_at"):
                query = query.order_by(IncidentNote.created_at.asc(), IncidentNote.id.asc())
            else:
                query = query.order_by(IncidentNote.id.asc())

            return query.all()
        finally:
            session.close()

    def get_categories(self, include_disabled: bool = False) -> list[IncidentCategory]:
        session = get_db_session()
        try:
            query = session.query(IncidentCategory)

            if not include_disabled and hasattr(IncidentCategory, "is_enabled"):
                query = query.filter(IncidentCategory.is_enabled.is_(True))

            if hasattr(IncidentCategory, "sort_order"):
                query = query.order_by(IncidentCategory.sort_order.asc(), IncidentCategory.name.asc())
            else:
                query = query.order_by(IncidentCategory.name.asc())

            return query.all()
        finally:
            session.close()

    def get_category_rows(self, include_disabled: bool = True) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for category in self.get_categories(include_disabled=include_disabled):
            rows.append(
                {
                    "id": category.id,
                    "name": getattr(category, "name", "") or "",
                    "is_enabled": bool(getattr(category, "is_enabled", True)),
                    "sort_order": getattr(category, "sort_order", 0) if hasattr(category, "sort_order") else 0,
                    "default_severity": getattr(category, "default_severity", "") if hasattr(category, "default_severity") else "",
                    "description": getattr(category, "description", "") if hasattr(category, "description") else "",
                }
            )
        return rows

    def update_category(
        self,
        category_id: int,
        *,
        name: str | None = None,
        is_enabled: bool | None = None,
        sort_order: int | None = None,
        default_severity: str | None = None,
        description: str | None = None,
    ) -> bool:
        session = get_db_session()
        try:
            category = session.query(IncidentCategory).filter(IncidentCategory.id == category_id).first()
            if category is None:
                return False

            if name is not None and hasattr(category, "name"):
                clean_name = name.strip()
                if not clean_name:
                    raise ValueError("Category name cannot be empty.")
                category.name = clean_name

            if is_enabled is not None and hasattr(category, "is_enabled"):
                category.is_enabled = bool(is_enabled)

            if sort_order is not None and hasattr(category, "sort_order"):
                category.sort_order = int(sort_order)

            if default_severity is not None and hasattr(category, "default_severity"):
                category.default_severity = default_severity.strip().lower()

            if description is not None and hasattr(category, "description"):
                category.description = description.strip()

            if hasattr(category, "updated_at"):
                category.updated_at = datetime.utcnow()

            session.commit()
            return True
        finally:
            session.close()

    def create_category(
        self,
        *,
        name: str,
        is_enabled: bool = True,
        sort_order: int = 0,
        default_severity: str = "",
        description: str = "",
    ) -> IncidentCategory:
        clean_name = (name or "").strip()
        if not clean_name:
            raise ValueError("Category name is required.")

        session = get_db_session()
        try:
            existing = session.query(IncidentCategory).filter(IncidentCategory.name == clean_name).first()
            if existing is not None:
                raise ValueError(f"Category '{clean_name}' already exists.")

            payload: dict[str, Any] = {"name": clean_name}

            if hasattr(IncidentCategory, "is_enabled"):
                payload["is_enabled"] = bool(is_enabled)

            if hasattr(IncidentCategory, "sort_order"):
                payload["sort_order"] = int(sort_order)

            if hasattr(IncidentCategory, "default_severity"):
                payload["default_severity"] = (default_severity or "").strip().lower()

            if hasattr(IncidentCategory, "description"):
                payload["description"] = (description or "").strip()

            category = IncidentCategory(**payload)
            session.add(category)
            session.commit()
            session.refresh(category)
            return category
        finally:
            session.close()

    def get_areas(self) -> list[Area]:
        session = get_db_session()
        try:
            query = session.query(Area)

            if hasattr(Area, "is_enabled"):
                query = query.filter(Area.is_enabled.is_(True))
            elif hasattr(Area, "enabled"):
                query = query.filter(Area.enabled.is_(True))

            return query.order_by(Area.name.asc()).all()
        finally:
            session.close()

    def get_active_incident_count(self) -> int:
        session = get_db_session()
        try:
            return (
                session.query(Incident)
                .filter(Incident.status.in_(self.ACTIVE_STATUSES))
                .count()
            )
        finally:
            session.close()

    def get_active_incident_counts_by_area(self) -> dict[int, int]:
        session = get_db_session()
        try:
            incidents = session.query(Incident).filter(Incident.status.in_(self.ACTIVE_STATUSES)).all()

            counts: dict[int, int] = {}
            for incident in incidents:
                area_id = getattr(incident, "area_id", None)
                if area_id is None:
                    continue
                counts[area_id] = counts.get(area_id, 0) + 1
            return counts
        finally:
            session.close()

    def add_incident_note(
        self,
        incident_id: int,
        note_text: str,
        *,
        note_type: str = "manager_note",
        employee_id: int | None = None,
    ) -> bool:
        clean_note = (note_text or "").strip()
        if not clean_note:
            raise ValueError("Note cannot be empty.")

        session = get_db_session()
        try:
            incident = session.query(Incident).filter(Incident.id == incident_id).first()
            if incident is None:
                return False

            note_kwargs: dict[str, Any] = {"incident_id": incident_id}

            if hasattr(IncidentNote, "note"):
                note_kwargs["note"] = clean_note
            if hasattr(IncidentNote, "note_type"):
                note_kwargs["note_type"] = note_type
            if hasattr(IncidentNote, "employee_id"):
                note_kwargs["employee_id"] = employee_id

            session.add(IncidentNote(**note_kwargs))

            if hasattr(incident, "updated_at"):
                incident.updated_at = datetime.utcnow()

            session.commit()
            return True
        finally:
            session.close()

    def update_incident_status(
        self,
        incident_id: int,
        new_status: str,
        *,
        employee_id: int | None = None,
        audit_note: str | None = None,
    ) -> bool:
        normalized = (new_status or "").strip().lower()
        if not normalized:
            raise ValueError("Status is required.")

        session = get_db_session()
        try:
            incident = session.query(Incident).filter(Incident.id == incident_id).first()
            if incident is None:
                return False

            old_status = getattr(incident, "status", None)
            incident.status = normalized

            if hasattr(incident, "updated_at"):
                incident.updated_at = datetime.utcnow()

            if hasattr(incident, "resolved_at"):
                if normalized in ("resolved", "closed"):
                    incident.resolved_at = datetime.utcnow()
                elif normalized in ("open", "monitoring"):
                    incident.resolved_at = None

            note_lines = [f"Status changed: {old_status or '--'} -> {normalized}"]
            if audit_note and audit_note.strip():
                note_lines.append(audit_note.strip())

            note_kwargs: dict[str, Any] = {"incident_id": incident_id}
            if hasattr(IncidentNote, "note"):
                note_kwargs["note"] = "\n".join(note_lines)
            if hasattr(IncidentNote, "note_type"):
                note_kwargs["note_type"] = "status_change"
            if hasattr(IncidentNote, "employee_id"):
                note_kwargs["employee_id"] = employee_id

            session.add(IncidentNote(**note_kwargs))
            session.commit()
            return True
        finally:
            session.close()

    def _build_incident_summaries(self, session, incidents: list[Incident]) -> list[dict[str, Any]]:
        if not incidents:
            return []

        area_ids = {incident.area_id for incident in incidents if getattr(incident, "area_id", None) is not None}
        category_ids = {incident.category_id for incident in incidents if getattr(incident, "category_id", None) is not None}
        incident_ids = [incident.id for incident in incidents]

        area_name_by_id: dict[int, str] = {}
        if area_ids:
            area_name_by_id = {
                area.id: area.name
                for area in session.query(Area).filter(Area.id.in_(area_ids)).all()
            }

        category_name_by_id: dict[int, str] = {}
        if category_ids:
            category_name_by_id = {
                category.id: category.name
                for category in session.query(IncidentCategory).filter(IncidentCategory.id.in_(category_ids)).all()
            }

        note_counts: dict[int, int] = {}
        if incident_ids:
            for note in session.query(IncidentNote).filter(IncidentNote.incident_id.in_(incident_ids)).all():
                note_counts[note.incident_id] = note_counts.get(note.incident_id, 0) + 1

        rows: list[dict[str, Any]] = []
        for incident in incidents:
            rows.append(
                {
                    "id": incident.id,
                    "venue_id": getattr(incident, "venue_id", None),
                    "area_id": getattr(incident, "area_id", None),
                    "area_name": area_name_by_id.get(getattr(incident, "area_id", None), "--"),
                    "category_id": getattr(incident, "category_id", None),
                    "category_name": category_name_by_id.get(getattr(incident, "category_id", None), "--"),
                    "title": getattr(incident, "title", "") or "",
                    "severity": getattr(incident, "severity", "") or "",
                    "status": getattr(incident, "status", "") or "",
                    "offender_name": getattr(incident, "offender_name", "") or "",
                    "notes": getattr(incident, "notes", "") or "",
                    "printable": getattr(incident, "printable", False),
                    "created_by_employee_id": getattr(incident, "created_by_employee_id", None),
                    "created_at": getattr(incident, "created_at", None),
                    "updated_at": getattr(incident, "updated_at", None),
                    "resolved_at": getattr(incident, "resolved_at", None),
                    "note_count": note_counts.get(incident.id, 0),
                }
            )

        return rows