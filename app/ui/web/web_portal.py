from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import streamlit as st

from app.bootstrap.dependency_container import build_dependency_container
from app.config.settings_runtime import load_runtime_settings
from app.ui.web.auth import logout, require_login
from app.ui.web.components import inject_styles, page_icon_path, render_logo
from app.ui.web.views import active_incidents, global_chat, home, hotlist, incidents


NAV_KEY = "av_current_page"


@st.cache_resource(show_spinner=False)
def get_context() -> dict:
    config = load_runtime_settings()
    container = build_dependency_container(config=config)
    return {"config": config, "container": container}


def available_pages(config: dict) -> list[tuple[str, str, callable]]:
    web_cfg = (config.get("web", {}) or {})
    nav_cfg = (web_cfg.get("navigation", {}) or {})
    enabled_map = (nav_cfg.get("enabled", {}) or {})
    order = nav_cfg.get(
        "order",
        ["home", "incidents", "hotlist", "active_incidents", "global_chat"],
    )
    chat_cfg = (web_cfg.get("chat", {}) or {})

    page_map: dict[str, tuple[str, callable]] = {
        "home": ("Home / Head Count", home.render),
        "incidents": ("Incidents / Inquiries", incidents.render),
        "hotlist": ("Hotlist", hotlist.render),
        "active_incidents": ("Active Incidents", active_incidents.render),
        "global_chat": ("Global Chat", global_chat.render),
    }

    pages: list[tuple[str, str, callable]] = []
    for key in order:
        if key not in page_map:
            continue
        if not enabled_map.get(key, True):
            continue
        if key == "global_chat" and not chat_cfg.get("enabled", False):
            continue
        label, render_fn = page_map[key]
        pages.append((key, label, render_fn))
    return pages


def render_sidebar_nav(pages: list[tuple[str, str, callable]]) -> tuple[str, callable]:
    if NAV_KEY not in st.session_state:
        st.session_state[NAV_KEY] = pages[0][0]

    st.sidebar.markdown("### Navigation")

    selected_key = st.session_state[NAV_KEY]

    for key, label, _render_fn in pages:
        button_type = "primary" if key == selected_key else "secondary"
        if st.sidebar.button(label, use_container_width=True, type=button_type):
            st.session_state[NAV_KEY] = key
            selected_key = key
            st.rerun()

    for key, _label, render_fn in pages:
        if key == selected_key:
            return key, render_fn

    st.session_state[NAV_KEY] = pages[0][0]
    return pages[0][0], pages[0][2]


def main() -> None:
    st.set_page_config(
        page_title="Analytical Vision Web Portal",
        page_icon=page_icon_path(),
        layout="wide",
    )

    inject_styles()
    context = get_context()
    config = context["config"]
    user = require_login(context)

    render_logo()

    st.sidebar.title("Analytical Vision")
    st.sidebar.caption(
        f"{user.get('full_name', 'Unknown User')} • {user.get('role', 'Unknown Role')}"
    )

    pages = available_pages(config)
    if not pages:
        st.error("No web pages are enabled in config.yaml.")
        st.stop()

    _selected_key, render_fn = render_sidebar_nav(pages)

    st.sidebar.divider()

    if st.sidebar.button("Refresh Config", use_container_width=True):
        get_context.clear()
        st.rerun()

    if st.sidebar.button("Logout", use_container_width=True):
        logout(context)

    render_fn(context, user)


if __name__ == "__main__":
    main()