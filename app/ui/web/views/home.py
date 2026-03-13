from __future__ import annotations

import streamlit as st

from app.ui.web.components import kpi_card, percent_color
from app.ui.web.permissions import can_adjust_headcount


def _safe_int(value, default: int = 0) -> int:
    try:
        return int(value)
    except Exception:
        return default


def _pct(count: int, capacity: int) -> float:
    if capacity <= 0:
        return 0.0
    return round((count / capacity) * 100.0, 1)


def _refresh_cfg(context: dict) -> dict:
    config = context.get("config", {}) or {}
    web_cfg = config.get("web", {}) or {}
    refresh_cfg = web_cfg.get("refresh", {}) or {}
    return refresh_cfg if isinstance(refresh_cfg, dict) else {}


def _home_refresh_seconds(context: dict) -> int:
    refresh_cfg = _refresh_cfg(context)
    try:
        return int(refresh_cfg.get("home_seconds", 1))
    except Exception:
        return 1


def _render_adjustments(context: dict, user: dict, dashboard: dict) -> None:
    container = context.get("container", {}) or {}
    occupancy_service = container.get("occupancy_service")
    if occupancy_service is None:
        return

    st.divider()
    st.subheader("Manual Headcount Adjustments")
    st.caption("Authorized roles can adjust counts from the web portal.")

    area_rows = dashboard.get("areas", []) or []
    if not area_rows:
        st.info("No enabled areas available for adjustment.")
        return

    for area in area_rows:
        area_id = area.get("area_id")
        area_name = area.get("name", f"Area {area_id}")
        current_count = _safe_int(area.get("current_count"), 0)
        max_capacity = _safe_int(area.get("max_capacity"), 0)

        st.markdown(f"### {area_name}")
        st.caption(f"Current: {current_count} • Max: {max_capacity}")

        c1, c2, c3, c4, c5 = st.columns([1, 1, 2, 2, 3])

        with c1:
            if st.button("-1", key=f"minus_{area_id}", use_container_width=True):
                try:
                    occupancy_service.adjust_area_count(
                        area_id=area_id,
                        delta=-1,
                        employee_id=user.get("id"),
                        reason="Web decrement",
                    )
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc))

        with c2:
            if st.button("+1", key=f"plus_{area_id}", use_container_width=True):
                try:
                    occupancy_service.adjust_area_count(
                        area_id=area_id,
                        delta=1,
                        employee_id=user.get("id"),
                        reason="Web increment",
                    )
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc))

        with c3:
            new_value = st.number_input(
                f"Set {area_name}",
                min_value=0,
                value=current_count,
                step=1,
                key=f"set_value_{area_id}",
            )

        with c4:
            if st.button("Apply Set", key=f"apply_set_{area_id}", use_container_width=True):
                try:
                    occupancy_service.set_area_count(
                        area_id=area_id,
                        new_count=int(new_value),
                        employee_id=user.get("id"),
                        reason="Web set count",
                    )
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc))

        with c5:
            st.caption("Use + / - for quick changes or set an exact value.")

        st.divider()


def _render_home_content(context: dict, user: dict) -> None:
    container = context.get("container", {}) or {}
    config = context.get("config", {}) or {}
    occupancy_service = container.get("occupancy_service")

    if occupancy_service is None:
        st.error("Occupancy service is not available.")
        return

    dashboard = occupancy_service.get_live_dashboard_rows()
    venue = dashboard.get("venue", {}) or {}
    area_rows = dashboard.get("areas", []) or []

    venue_count = _safe_int(venue.get("current_count"), 0)
    venue_capacity = _safe_int(venue.get("max_capacity"), 0)
    venue_percent = _pct(venue_count, venue_capacity)
    venue_color = percent_color(venue_percent, config)
    crowd_state = str(venue.get("crowd_state", "slow")).replace("_", " ").title()

    top_left, top_mid, top_right, top_far = st.columns(4)
    with top_left:
        kpi_card("Venue Count", str(venue_count), "Current total occupancy", venue_color)
    with top_mid:
        kpi_card("Venue Capacity", str(venue_capacity), "Sum of enabled area capacities")
    with top_right:
        kpi_card("Venue Utilization", f"{venue_percent}%", crowd_state, venue_color)
    with top_far:
        enabled_areas = len(area_rows)
        kpi_card("Active Areas", str(enabled_areas), "Enabled tracked sections")

    st.divider()
    st.subheader("Areas")

    if not area_rows:
        st.info("No enabled area counts available yet.")
        return

    cols = st.columns(3)
    for idx, row in enumerate(area_rows):
        area_name = row.get("name") or f"Area {row.get('area_id', idx + 1)}"
        current_count = _safe_int(row.get("current_count"), 0)
        max_capacity = _safe_int(row.get("max_capacity"), 0)
        area_percent = _pct(current_count, max_capacity)
        color = percent_color(area_percent, config)
        crowd_state = str(row.get("crowd_state", "slow")).replace("_", " ").title()

        subtext = (
            f"Max: {max_capacity} • Utilization: {area_percent}% • {crowd_state}"
            if max_capacity > 0
            else f"No max capacity set • {crowd_state}"
        )

        with cols[idx % 3]:
            kpi_card(area_name, f"{current_count} / {max_capacity}" if max_capacity > 0 else str(current_count), subtext, color)

    if can_adjust_headcount(user, context):
        _render_adjustments(context, user, dashboard)


def render(context: dict, user: dict) -> None:
    st.title("Home / Head Count")
    st.caption("Live venue and area occupancy overview.")

    interval = _home_refresh_seconds(context)

    if hasattr(st, "fragment") and interval > 0:
        @st.fragment(run_every=f"{interval}s")
        def _live_fragment():
            _render_home_content(context, user)

        _live_fragment()
    else:
        _render_home_content(context, user)