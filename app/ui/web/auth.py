from __future__ import annotations

from datetime import datetime, timedelta

import streamlit as st
from sqlalchemy import func

from app.core.security import hash_pin
from app.db.models import Employee, EmployeePin, EmployeeUsername
from app.db.session import get_db_session


SESSION_KEY = "av_web_user"
SESSION_TIME_KEY = "av_web_last_seen"


def _web_cfg(context: dict) -> dict:
    config = context.get("config", {}) or {}
    return (config.get("web", {}) or {})


def _auth_cfg(context: dict) -> dict:
    return (_web_cfg(context).get("auth", {}) or {})


def _session_timeout_minutes(context: dict) -> int:
    try:
        return int(_auth_cfg(context).get("session_timeout_minutes", 120))
    except Exception:
        return 120


def _touch_session() -> None:
    st.session_state[SESSION_TIME_KEY] = datetime.now().isoformat()


def _session_expired(context: dict) -> bool:
    last_seen_raw = st.session_state.get(SESSION_TIME_KEY)
    if not last_seen_raw:
        return False

    try:
        last_seen = datetime.fromisoformat(last_seen_raw)
    except Exception:
        return True

    timeout_minutes = _session_timeout_minutes(context)
    return datetime.now() > (last_seen + timedelta(minutes=timeout_minutes))


def _normalize_user_payload(user: dict | None) -> dict:
    if not user:
        return {}

    return {
        "id": user.get("id"),
        "username": user.get("username", ""),
        "full_name": user.get("full_name", "") or user.get("username", ""),
        "role": user.get("role", "ReadOnly"),
        "is_active": bool(user.get("is_active", True)),
    }


def _authenticate_employee_username_pin(username: str, pin: str) -> dict | None:
    clean_username = (username or "").strip()
    clean_pin = (pin or "").strip()

    if not clean_username or not clean_pin:
        return None

    session = get_db_session()
    try:
        username_row = (
            session.query(EmployeeUsername)
            .filter(func.lower(EmployeeUsername.username) == clean_username.lower())
            .first()
        )
        if username_row is None:
            return None

        employee = (
            session.query(Employee)
            .filter(Employee.id == username_row.employee_id)
            .first()
        )
        if employee is None:
            return None

        pin_row = (
            session.query(EmployeePin)
            .filter(EmployeePin.employee_id == employee.id)
            .first()
        )
        if pin_row is None:
            return None

        if not bool(getattr(pin_row, "pin_enabled", False)):
            return None

        expected_hash = getattr(pin_row, "pin_hash", "") or ""
        provided_hash = hash_pin(clean_pin)

        if not expected_hash or provided_hash != expected_hash:
            return None

        return {
            "id": employee.id,
            "username": getattr(username_row, "username", "") or "",
            "full_name": getattr(employee, "full_name", "") or "",
            "role": getattr(employee, "role", "ReadOnly") or "ReadOnly",
            "is_active": bool(getattr(employee, "is_active", True)),
        }
    finally:
        session.close()


def logout(context: dict | None = None) -> None:
    st.session_state.pop(SESSION_KEY, None)
    st.session_state.pop(SESSION_TIME_KEY, None)
    st.rerun()


def require_login(context: dict) -> dict:
    if SESSION_KEY in st.session_state and not _session_expired(context):
        _touch_session()
        return st.session_state[SESSION_KEY]

    if SESSION_KEY in st.session_state and _session_expired(context):
        st.session_state.pop(SESSION_KEY, None)
        st.session_state.pop(SESSION_TIME_KEY, None)
        st.warning("Your session has expired. Please sign in again.")

    st.title("Analytical Vision")
    st.subheader("Employee Sign In")

    with st.form("login_form", clear_on_submit=False):
        username = st.text_input("Username").strip()
        pin = st.text_input("PIN", type="password")
        submitted = st.form_submit_button("Sign In", use_container_width=True)

    if submitted:
        if not username:
            st.error("Enter your username.")
            st.stop()

        if not pin:
            st.error("Enter your PIN.")
            st.stop()

        try:
            user_payload = _normalize_user_payload(
                _authenticate_employee_username_pin(username=username, pin=pin)
            )

            if not user_payload:
                st.error("Invalid username or PIN.")
                st.stop()

            if not user_payload.get("is_active", True):
                st.error("This employee is inactive.")
                st.stop()

            st.session_state[SESSION_KEY] = user_payload
            _touch_session()
            st.success(
                f"Welcome, {user_payload.get('full_name') or user_payload.get('username')}."
            )
            st.rerun()

        except Exception as exc:
            st.error(f"Login failed: {exc}")
            st.stop()

    st.stop()