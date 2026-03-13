from __future__ import annotations

import json
from datetime import datetime

import streamlit as st

from app.core.paths import DATA_DIR
from app.ui.web.permissions import can_post_chat, can_view_chat


CHAT_DIR = DATA_DIR / "chat"
CHAT_FILE = CHAT_DIR / "global_chat.jsonl"


def _ensure_chat_file() -> None:
    CHAT_DIR.mkdir(parents=True, exist_ok=True)
    if not CHAT_FILE.exists():
        CHAT_FILE.write_text("", encoding="utf-8")


def _read_messages(limit: int = 100) -> list[dict]:
    _ensure_chat_file()
    rows: list[dict] = []

    try:
        for line in CHAT_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except Exception:
                continue
    except Exception:
        return []

    return rows[-limit:]


def _append_message(user: dict, message: str) -> None:
    _ensure_chat_file()

    payload = {
        "ts": datetime.utcnow().isoformat(),
        "employee_id": user.get("id"),
        "full_name": user.get("full_name", "Unknown User"),
        "role": user.get("role", "ReadOnly"),
        "message": message.strip(),
    }

    with CHAT_FILE.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload) + "\n")


def _refresh_cfg(context: dict) -> dict:
    config = context.get("config", {}) or {}
    web_cfg = config.get("web", {}) or {}
    refresh_cfg = web_cfg.get("refresh", {}) or {}
    return refresh_cfg if isinstance(refresh_cfg, dict) else {}


def _chat_refresh_seconds(context: dict) -> int:
    refresh_cfg = _refresh_cfg(context)
    try:
        return int(refresh_cfg.get("global_chat_seconds", 5))
    except Exception:
        return 5


def _render_chat_feed(context: dict) -> None:
    web_cfg = (context.get("config", {}).get("web", {}) or {})
    chat_cfg = (web_cfg.get("chat", {}) or {})
    max_messages = int(chat_cfg.get("max_messages_default", 100))

    messages = list(reversed(_read_messages(limit=max_messages)))

    if not messages:
        st.info("No messages yet.")
        return

    for msg in messages:
        name = msg.get("full_name", "Unknown User")
        role = msg.get("role", "Unknown")
        timestamp = msg.get("ts") or msg.get("timestamp") or ""
        text = msg.get("message", "")

        st.markdown(
            f"""
            <div class="av-chat-card">
                <div><strong>{name}</strong> • {role}</div>
                <div style="font-size:0.85rem; opacity:0.7; margin: 4px 0 8px 0;">{timestamp}</div>
                <div>{text}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )


def render(context: dict, user: dict) -> None:
    st.title("Global Chat")
    st.caption("Internal team communication for operations and shift handoff.")

    if not can_view_chat(user, context):
        st.error("You do not have permission to view chat.")
        return

    top_left, top_mid, top_right = st.columns([1, 1, 3])

    with top_left:
        if st.button("Refresh Now", use_container_width=True):
            st.rerun()

    with top_mid:
        pause_key = "av_pause_chat_refresh"
        if pause_key not in st.session_state:
            st.session_state[pause_key] = False
        st.checkbox("Pause Auto Refresh", key=pause_key)

    with top_right:
        st.caption(f"Auto-refresh: every {_chat_refresh_seconds(context)} seconds")

    if can_post_chat(user, context):
        with st.form("global_chat_form", clear_on_submit=True):
            message = st.text_area(
                "Message",
                placeholder="Post a venue-wide note, shift handoff, or alert",
            )
            submitted = st.form_submit_button("Send Message", use_container_width=True)

        if submitted:
            if not message.strip():
                st.error("Enter a message first.")
            else:
                try:
                    _append_message(user, message)
                    st.success("Message posted.")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Failed to post message: {exc}")

    st.divider()

    interval = _chat_refresh_seconds(context)
    paused = st.session_state.get("av_pause_chat_refresh", False)

    if hasattr(st, "fragment") and interval > 0 and not paused:

        @st.fragment(run_every=f"{interval}s")
        def _live_chat():
            _render_chat_feed(context)

        _live_chat()
    else:
        _render_chat_feed(context)