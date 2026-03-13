from __future__ import annotations

import streamlit as st

from app.ui.web.data_access import (
    create_incident,
    get_area_lookup,
    get_incident_category_lookup,
)
from app.ui.web.permissions import can_create_incident


SEVERITY_OPTIONS = ["info", "low", "medium", "high", "critical"]


def render(context: dict, user: dict) -> None:
    st.title("Incidents / Inquiries")
    st.caption("Create a new incident or inquiry from the field portal.")

    if not can_create_incident(user, context):
        st.warning("Your role does not have permission to create incidents.")
        return

    areas = get_area_lookup()
    categories = get_incident_category_lookup()

    if not areas:
        st.error("No enabled areas found.")
        return

    if not categories:
        st.error("No enabled incident categories found.")
        return

    area_map = {f"{row['name']} (#{row['id']})": row["id"] for row in areas}
    category_map = {f"{row['name']} (#{row['id']})": row["id"] for row in categories}

    with st.form("incident_form", clear_on_submit=True):
        area_label = st.selectbox("Area", options=list(area_map.keys()))
        category_label = st.selectbox("Category", options=list(category_map.keys()))
        title = st.text_input("Title")
        severity = st.selectbox("Severity", options=SEVERITY_OPTIONS, index=1)
        offender_name = st.text_input("Offender Name / Subject")
        printable = st.checkbox("Printable", value=False)
        notes = st.text_area("Notes", height=140)
        submitted = st.form_submit_button("Create Incident", use_container_width=True)

    if submitted:
        if not title.strip():
            st.error("Title is required.")
            return

        try:
            incident_id = create_incident(
                area_id=area_map[area_label],
                category_id=category_map[category_label],
                title=title.strip(),
                severity=severity,
                notes=notes.strip(),
                offender_name=offender_name.strip(),
                printable=bool(printable),
                employee_id=user.get("id"),
            )
        except Exception as exc:
            st.error(f"Could not create incident: {exc}")
            return

        if incident_id:
            st.success(f"Incident #{incident_id} created successfully.")
        else:
            st.error("Could not create incident.")