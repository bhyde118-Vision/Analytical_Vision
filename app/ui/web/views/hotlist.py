from __future__ import annotations

from datetime import datetime

import streamlit as st

from app.db.models import HotlistPerson, Venue
from app.db.session import get_db_session
from app.ui.web.permissions import can_edit_hotlist, can_view_hotlist


def _get_active_hotlist():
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


def _archive_hotlist_person(person_id: int) -> None:
    session = get_db_session()
    try:
        row = session.query(HotlistPerson).filter(HotlistPerson.id == person_id).first()
        if row is None:
            return
        row.is_archived = True
        row.archived_at = datetime.utcnow()
        session.commit()
    finally:
        session.close()


def _create_hotlist_person(
    *,
    full_name: str,
    nickname: str,
    risk_color: str,
    status_label: str,
    notes: str,
    created_by_employee_id: int | None,
) -> None:
    session = get_db_session()
    try:
        venue = session.query(Venue).order_by(Venue.id.asc()).first()
        if venue is None:
            raise ValueError("No venue found. Seed the venue first.")

        row = HotlistPerson(
            venue_id=venue.id,
            full_name=full_name.strip(),
            nickname=nickname.strip() or None,
            risk_color=risk_color.strip() or "red",
            status_label=status_label.strip() or "banned",
            notes=notes.strip() or None,
            created_by_employee_id=created_by_employee_id,
        )
        session.add(row)
        session.commit()
    finally:
        session.close()


def render(context: dict, user: dict) -> None:
    st.title("Hotlist")
    st.caption("Search, add, and archive hotlist people.")

    if not can_view_hotlist(user, context):
        st.error("You do not have permission to view the hotlist.")
        return

    can_edit = can_edit_hotlist(user, context)

    if can_edit:
        with st.expander("Add Hotlist Person", expanded=False):
            with st.form("hotlist_create_form", clear_on_submit=True):
                full_name = st.text_input("Full Name")
                nickname = st.text_input("Nickname")
                risk_color = st.selectbox("Risk Color", ["red", "yellow", "green"], index=0)
                status_label = st.text_input("Status Label", value="banned")
                notes = st.text_area("Notes")
                submitted = st.form_submit_button("Add to Hotlist", use_container_width=True)

            if submitted:
                if not full_name.strip():
                    st.error("Full name is required.")
                else:
                    try:
                        _create_hotlist_person(
                            full_name=full_name,
                            nickname=nickname,
                            risk_color=risk_color,
                            status_label=status_label,
                            notes=notes,
                            created_by_employee_id=user.get("id"),
                        )
                        st.success("Hotlist person added.")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Failed to add hotlist person: {exc}")

    st.divider()

    search_text = st.text_input("Search Hotlist", placeholder="Search by full name, nickname, or notes").strip().lower()
    rows = _get_active_hotlist()

    if search_text:
        rows = [
            row for row in rows
            if search_text in (getattr(row, "full_name", "") or "").lower()
            or search_text in (getattr(row, "nickname", "") or "").lower()
            or search_text in (getattr(row, "notes", "") or "").lower()
        ]

    if not rows:
        st.info("No active hotlist records found.")
        return

    for row in rows:
        title_cols = st.columns([5, 2, 2])
        with title_cols[0]:
            st.markdown(f"### {getattr(row, 'full_name', 'Unknown')}")
            if getattr(row, "nickname", None):
                st.caption(f"Nickname: {row.nickname}")
        with title_cols[1]:
            st.markdown(f"**Status:** {getattr(row, 'status_label', 'watch')}")
        with title_cols[2]:
            st.markdown(f"**Risk:** {getattr(row, 'risk_color', 'yellow')}")

        if getattr(row, "notes", None):
            st.write(row.notes)

        meta = []
        created_at = getattr(row, "created_at", None)
        if created_at:
            meta.append(f"Created: {created_at}")
        created_by = getattr(row, "created_by_employee_id", None)
        if created_by:
            meta.append(f"Employee ID: {created_by}")
        if meta:
            st.caption(" • ".join(meta))

        if can_edit:
            if st.button(f"Archive #{row.id}", key=f"archive_hotlist_{row.id}"):
                try:
                    _archive_hotlist_person(row.id)
                    st.success("Archived.")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Failed to archive: {exc}")

        st.divider()