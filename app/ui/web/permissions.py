from __future__ import annotations


def _web_cfg(context: dict) -> dict:
    config = context.get("config", {}) or {}
    web = config.get("web", {}) or {}
    return web if isinstance(web, dict) else {}


def _permissions_cfg(context: dict) -> dict:
    perms = _web_cfg(context).get("permissions", {}) or {}
    return perms if isinstance(perms, dict) else {}


def _normalize_role(role: str | None) -> str:
    return (role or "").strip().lower()


def _user_role(user: dict) -> str:
    return _normalize_role(user.get("role"))


def _allowed_roles(context: dict, key: str, fallback: list[str]) -> set[str]:
    perms = _permissions_cfg(context)
    raw = perms.get(key, fallback)

    if not isinstance(raw, list):
        raw = fallback

    return {_normalize_role(value) for value in raw if str(value).strip()}


def _has_role(user: dict, context: dict, key: str, fallback: list[str]) -> bool:
    role = _user_role(user)
    if not role:
        return False

    allowed = _allowed_roles(context, key, fallback)

    # Always let Admin through unless you explicitly want to block it.
    if role == "admin":
        return True

    return role in allowed


def can_adjust_headcount(user: dict, context: dict) -> bool:
    return _has_role(
        user,
        context,
        "headcount_adjust_roles",
        ["Admin", "Manager", "Security"],
    )


def can_create_incident(user: dict, context: dict) -> bool:
    return _has_role(
        user,
        context,
        "incident_create_roles",
        ["Admin", "Manager", "Security"],
    )


def can_update_incident(user: dict, context: dict) -> bool:
    return _has_role(
        user,
        context,
        "incident_update_roles",
        ["Admin", "Manager", "Security"],
    )


def can_view_hotlist(user: dict, context: dict) -> bool:
    return _has_role(
        user,
        context,
        "hotlist_view_roles",
        ["Admin", "Manager", "Security", "ReadOnly"],
    )


def can_edit_hotlist(user: dict, context: dict) -> bool:
    return _has_role(
        user,
        context,
        "hotlist_edit_roles",
        ["Admin", "Manager", "Security"],
    )


def can_view_chat(user: dict, context: dict) -> bool:
    return _has_role(
        user,
        context,
        "chat_view_roles",
        ["Admin", "Manager", "Security", "ReadOnly"],
    )


def can_post_chat(user: dict, context: dict) -> bool:
    return _has_role(
        user,
        context,
        "chat_post_roles",
        ["Admin", "Manager", "Security"],
    )


def can_delete_chat(user: dict, context: dict) -> bool:
    return _has_role(
        user,
        context,
        "chat_delete_roles",
        ["Admin", "Manager"],
    )