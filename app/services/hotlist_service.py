from __future__ import annotations

from datetime import datetime
from sqlalchemy import or_

from app.db.models import HotlistHistory, HotlistPerson, Venue
from app.db.session import get_db_session


class HotlistService:

    def get_active_hotlist(self) -> list[HotlistPerson]:
        session = get_db_session()
        try:
            return (
                session.query(HotlistPerson)
                .filter(HotlistPerson.is_archived.is_(False))
                .order_by(HotlistPerson.id.desc())
                .all()
            )
        finally:
            session.close()

    def search_hotlist(self, search_text: str | None = None, include_archived: bool = False) -> list[HotlistPerson]:
        session = get_db_session()
        try:
            query = session.query(HotlistPerson)

            if not include_archived:
                query = query.filter(HotlistPerson.is_archived.is_(False))

            if search_text and search_text.strip():
                text = f"%{search_text.strip()}%"
                query = query.filter(
                    or_(
                        HotlistPerson.full_name.ilike(text),
                        HotlistPerson.nickname.ilike(text),
                        HotlistPerson.notes.ilike(text),
                        HotlistPerson.status_label.ilike(text),
                    )
                )

            return query.order_by(HotlistPerson.id.desc()).all()
        finally:
            session.close()

    def create_person(
        self,
        *,
        full_name: str,
        alias: str | None = None,
        risk_level: str = "yellow",
        status_label: str = "banned",
        notes: str | None = None,
        created_by_employee_id: int | None = None,
    ) -> HotlistPerson:

        clean_name = (full_name or "").strip()
        clean_alias = (alias or "").strip()
        clean_risk = (risk_level or "yellow").strip().lower()
        clean_status = (status_label or "banned").strip()
        clean_notes = (notes or "").strip()

        if not clean_name:
            raise ValueError("Full name is required.")

        session = get_db_session()

        try:
            venue = session.query(Venue).first()
            if venue is None:
                raise ValueError("No venue found in database.")

            row = HotlistPerson(
                venue_id=venue.id,
                full_name=clean_name,
                nickname=clean_alias or None,
                risk_color=clean_risk,
                status_label=clean_status,
                notes=clean_notes or None,
                created_by_employee_id=created_by_employee_id,
                is_archived=False,
            )

            session.add(row)
            session.commit()
            session.refresh(row)

            session.add(
                HotlistHistory(
                    hotlist_person_id=row.id,
                    employee_id=created_by_employee_id,
                    event_type="created",
                    notes=f"Created: {row.status_label}",
                )
            )

            session.commit()
            return row

        finally:
            session.close()

    def archive_person(self, person_id: int, employee_id: int | None = None) -> bool:

        session = get_db_session()

        try:
            row = session.query(HotlistPerson).filter(HotlistPerson.id == person_id).first()

            if row is None:
                return False

            row.is_archived = True
            row.archived_at = datetime.utcnow()
            row.updated_at = datetime.utcnow()

            session.add(
                HotlistHistory(
                    hotlist_person_id=row.id,
                    employee_id=employee_id,
                    event_type="archived",
                    notes="Archived",
                )
            )

            session.commit()
            return True

        finally:
            session.close()