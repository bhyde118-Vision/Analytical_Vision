from __future__ import annotations

from datetime import datetime

import streamlit as st

from app.ui.web.permissions import can_update_incident


def _fmt_dt(value) -> str:
    if value is None:
        return "--"
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    return str(value)


def _refresh_cfg(context: dict) -> dict:
    config = context.get("config", {}) or {}
    web_cfg = config.get("web", {}) or {}
    refresh_cfg = web_cfg.get("refresh", {}) or {}
    return refresh_cfg if isinstance(refresh_cfg, dict) else {}


def _manual_refresh_enabled(context: dict) -> bool:
    refresh_cfg = _refresh_cfg(context)
    return bool(refresh_cfg.get("enable_manual_refresh", True))


def _auto_refresh_seconds(context: dict) -> int:
    refresh_cfg = _refresh_cfg(context)
    try:
        return int(refresh_cfg.get("active_incidents_seconds", 5))
    except Exception:
        return 5


def _status_badge(status: str) -> str:
    normalized = (status or "").strip().lower()
    if normalized == "open":
        return "🔴 Open"
    if normalized == "monitoring":
        return "🟡 Monitoring"
    if normalized == "resolved":
        return "🟢 Resolved"
    if normalized == "closed":
        return "⚫ Closed"
    return normalized.title() or "--"


def _render_active_list(context: dict, user: dict) -> None:
    service = context["container"]["incident_service"]
    incidents = service.get_all_incidents(status="all", limit=200)
    active_rows = [
        row for row in incidents
        if str(row.get("status", "")).strip().lower() in ("open", "monitoring")
    ]

    if not active_rows:
        st.info("No active incidents found.")
        return

    allow_update = can_update_incident(user, context)

    for row in active_rows:
        incident_id = row.get("id")
        current_status = str(row.get("status", "")).strip().lower()

        title = f"#{incident_id} • {row.get('title', 'Untitled')} • {_status_badge(current_status)}"
        with st.expander(title, expanded=False):
            col1, col2 = st.columns(2)

            with col1:
                st.write(f"**Area:** {row.get('area_name', '-')}")
                st.write(f"**Category:** {row.get('category_name', '-')}")
                st.write(f"**Severity:** {row.get('severity', '-')}")
                st.write(f"**Offender:** {row.get('offender_name', '-')}")
            with col2:
                st.write(f"**Created:** {_fmt_dt(row.get('created_at'))}")
                st.write(f"**Updated:** {_fmt_dt(row.get('updated_at'))}")
                st.write(f"**Resolved:** {_fmt_dt(row.get('resolved_at'))}")
                st.write(f"**Notes Count:** {row.get('note_count', 0)}")

            st.write(f"**Primary Notes:** {row.get('notes', '-') or '-'}")

            notes = service.get_incident_notes(incident_id)
            st.markdown("**Timeline / Notes**")
            if notes:
                for note in notes:
                    note_type = getattr(note, "note_type", "note")
                    note_text = getattr(note, "note", "")
                    created_at = getattr(note, "created_at", None)
                    st.write(f"- [{_fmt_dt(created_at)}] ({note_type}) {note_text}")
            else:
                st.caption("No notes available.")

            if allow_update:
                st.divider()
                st.subheader("Incident Actions")

                note_text = st.text_area(
                    "Append Note",
                    key=f"note_{incident_id}",
                    placeholder="Enter a note to append to this incident",
                )

                note_col, mon_col, res_col, close_col, reopen_col = st.columns(5)

                with note_col:
                    if st.button("Add Note", key=f"add_note_{incident_id}", use_container_width=True):
                        try:
                            service.add_incident_note(
                                incident_id,
                                note_text,
                                note_type="web_note",
                                employee_id=user.get("id"),
                            )
                            st.success("Note added.")
                            st.rerun()
                        except Exception as exc:
                            st.error(str(exc))

                with mon_col:
                    if st.button("Monitoring", key=f"monitor_{incident_id}", use_container_width=True):
                        try:
                            ok = service.update_incident_status(
                                incident_id,
                                "monitoring",
                                employee_id=user.get("id"),
                                audit_note="Updated from web portal",
                            )
                            if ok:
                                st.success("Incident set to monitoring.")
                                st.rerun()
                            else:
                                st.error("Status update failed.")
                        except Exception as exc:
                            st.error(str(exc))

                with res_col:
                    if st.button("Resolve", key=f"resolve_{incident_id}", use_container_width=True):
                        try:
                            ok = service.update_incident_status(
                                incident_id,
                                "resolved",
                                employee_id=user.get("id"),
                                audit_note="Resolved from web portal",
                            )
                            if ok:
                                st.success("Incident resolved.")
                                st.rerun()
                            else:
                                st.error("Status update failed.")
                        except Exception as exc:
                            st.error(str(exc))

                with close_col:
                    if st.button("Close", key=f"close_{incident_id}", use_container_width=True):
                        try:
                            ok = service.update_incident_status(
                                incident_id,
                                "closed",
                                employee_id=user.get("id"),
                                audit_note="Closed from web portal",
                            )
                            if ok:
                                st.success("Incident closed.")
                                st.rerun()
                            else:
                                st.error("Status update failed.")
                        except Exception as exc:
                            st.error(str(exc))

                with reopen_col:
                    if st.button("Reopen", key=f"reopen_{incident_id}", use_container_width=True):
                        try:
                            ok = service.update_incident_status(
                                incident_id,
                                "open",
                                employee_id=user.get("id"),
                                audit_note="Reopened from web portal",
                            )
                            if ok:
                                st.success("Incident reopened.")
                                st.rerun()
                            else:
                                st.error("Status update failed.")
                        except Exception as exc:
                            st.error(str(exc))


def render(context: dict, user: dict) -> None:
    st.title("Active Incidents")
    st.caption("Open and monitoring incidents.")

    top_left, top_mid, top_right = st.columns([1, 1, 3])

    with top_left:
        if _manual_refresh_enabled(context):
            if st.button("Refresh Now", use_container_width=True):
                st.rerun()

    with top_mid:
        pause_key = "av_pause_active_incidents_refresh"
        if pause_key not in st.session_state:
            st.session_state[pause_key] = False
        st.checkbox("Pause Auto Refresh", key=pause_key)

    with top_right:
        st.caption(f"Auto-refresh: every {_auto_refresh_seconds(context)} seconds")

    interval = _auto_refresh_seconds(context)
    paused = st.session_state.get("av_pause_active_incidents_refresh", False)

    if hasattr(st, "fragment") and interval > 0 and not paused:
        @st.fragment(run_every=f"{interval}s")
        def _live_fragment():
            _render_active_list(context, user)

        _live_fragment()
    else:
        _render_active_list(context, user)