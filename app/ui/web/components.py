from __future__ import annotations

from pathlib import Path

import streamlit as st


PROJECT_ROOT = Path(__file__).resolve().parents[3]


def _logo_candidates() -> list[Path]:
    return [
        PROJECT_ROOT / "assets" / "icons" / "VisionLogo.png",
        PROJECT_ROOT / "assets" / "VisionLogo.png",
        PROJECT_ROOT / "assets" / "icons" / "logo.png",
        PROJECT_ROOT / "assets" / "logo.png",
    ]


def _icon_candidates() -> list[Path]:
    return [
        PROJECT_ROOT / "assets" / "icons" / "Vision.ico",
        PROJECT_ROOT / "assets" / "icons" / "VisionLogo.png",
        PROJECT_ROOT / "assets" / "Vision.ico",
    ]


def page_icon_path():
    for candidate in _icon_candidates():
        if candidate.exists() and candidate.is_file():
            return str(candidate)
    return "📊"


def render_logo() -> None:
    for logo_path in _logo_candidates():
        if logo_path.exists() and logo_path.is_file():
            try:
                st.sidebar.image(str(logo_path), use_container_width=True)
                return
            except Exception:
                pass
    st.sidebar.markdown("## Analytical Vision")


def inject_styles() -> None:
    st.markdown(
        """
        <style>
        .av-kpi-card {
            border: 1px solid rgba(255,255,255,0.08);
            border-radius: 16px;
            padding: 16px 18px;
            margin-bottom: 12px;
            background: rgba(255,255,255,0.03);
        }
        .av-kpi-title {
            font-size: 0.92rem;
            opacity: 0.80;
            margin-bottom: 6px;
        }
        .av-kpi-value {
            font-size: 1.8rem;
            font-weight: 700;
            line-height: 1.2;
        }
        .av-kpi-sub {
            font-size: 0.9rem;
            margin-top: 6px;
            opacity: 0.80;
        }
        .av-chat-card {
            border: 1px solid rgba(255,255,255,0.08);
            border-radius: 14px;
            padding: 12px 14px;
            margin-bottom: 10px;
            background: rgba(255,255,255,0.025);
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _extract_capacity_thresholds(config_or_green_max=None, yellow_max=None) -> tuple[float, float]:
    if isinstance(config_or_green_max, dict):
        web_cfg = (config_or_green_max.get("web", {}) or {})
        cap_cfg = (web_cfg.get("capacity_colors", {}) or {})
        try:
            green = float(cap_cfg.get("green_max_percent", 60))
        except Exception:
            green = 60.0
        try:
            yellow = float(cap_cfg.get("yellow_max_percent", 90))
        except Exception:
            yellow = 90.0
        return green, yellow

    try:
        green = float(config_or_green_max if config_or_green_max is not None else 60)
    except Exception:
        green = 60.0

    try:
        yellow = float(yellow_max if yellow_max is not None else 90)
    except Exception:
        yellow = 90.0

    return green, yellow


def percent_color(percent: float, config_or_green_max=None, yellow_max=None) -> str:
    try:
        p = float(percent)
    except Exception:
        p = 0.0

    green, yellow = _extract_capacity_thresholds(config_or_green_max, yellow_max)

    if p <= green:
        return "#16a34a"
    if p <= yellow:
        return "#eab308"
    return "#dc2626"


def kpi_card(title: str, value: str, subtext: str = "", color: str = "#16a34a") -> None:
    st.markdown(
        f"""
        <div class="av-kpi-card">
            <div class="av-kpi-title">{title}</div>
            <div class="av-kpi-value" style="color:{color};">{value}</div>
            <div class="av-kpi-sub">{subtext}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )