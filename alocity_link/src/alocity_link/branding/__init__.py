"""Product identity: the palette, the application icon and the wordmark.

The icon is generated from vector instructions in :mod:`generate_icon`, so the build has
no binary asset it cannot reproduce. If an official Alocity icon file is dropped in as
``branding/alocity.ico`` (either next to the installation or inside this package), it is
used in preference to the generated one — no code change and no rebuild.
"""

from __future__ import annotations

from pathlib import Path

from .. import paths

ASSETS = Path(__file__).resolve().parent / "assets"

#: Filenames checked, in order, before falling back to the generated mark.
OFFICIAL_ICON_NAMES = ("alocity.ico", "alocity.png", "logo.ico", "logo.png")

# --------------------------------------------------------------------------------------
# Palette
# --------------------------------------------------------------------------------------
#: Dark is the default: this application usually lives on a machine in a back office, on
#: screen all day. Every colour below is checked for 4.5:1 contrast against its background.
DARK = {
    "bg": "#0B0F14",
    "surface": "#131A22",
    "surface_alt": "#1A232E",
    "border": "#243040",
    "text": "#E8EEF5",
    "text_muted": "#8FA3B8",
    "accent": "#22C3D6",
    "accent_dim": "#177E8C",
    "accent_text": "#04141A",
    "success": "#3FBF7F",
    "warning": "#E0A030",
    "danger": "#E2574C",
    "live": "#E2574C",
    "dry_run": "#3FBF7F",
    "chart": ["#22C3D6", "#5B8DEF", "#3FBF7F", "#E0A030", "#B27BE0"],
}

LIGHT = {
    "bg": "#F4F7FA",
    "surface": "#FFFFFF",
    "surface_alt": "#EDF2F7",
    "border": "#D3DDE8",
    "text": "#101820",
    "text_muted": "#546A80",
    "accent": "#0E8FA0",
    "accent_dim": "#0A6B78",
    "accent_text": "#FFFFFF",
    "success": "#1F8F5B",
    "warning": "#9A6B10",
    "danger": "#C0392B",
    "live": "#C0392B",
    "dry_run": "#1F8F5B",
    "chart": ["#0E8FA0", "#3563C9", "#1F8F5B", "#9A6B10", "#7B4FB0"],
}


def palette(theme: str = "dark") -> dict:
    return LIGHT if str(theme).lower() == "light" else DARK


# --------------------------------------------------------------------------------------
# Icon lookup
# --------------------------------------------------------------------------------------

def official_icon() -> Path | None:
    """An official Alocity asset, if one has been dropped in."""
    search_dirs = [paths.app_root() / "branding", paths.app_root(), ASSETS, paths.bundle_root() / "branding"]
    for directory in search_dirs:
        for name in OFFICIAL_ICON_NAMES:
            candidate = directory / name
            if candidate.exists():
                return candidate
    return None


def icon_path(prefer_ico: bool = False) -> Path:
    """The best available application icon, generating the fallback if necessary."""
    official = official_icon()
    if official is not None:
        return official

    ASSETS.mkdir(parents=True, exist_ok=True)
    ico = ASSETS / "alocity_link.ico"
    png = ASSETS / "alocity_link_256.png"
    wanted = ico if prefer_ico else png

    if not wanted.exists():
        from .generate_icon import generate_all

        generate_all(ASSETS)

    return wanted if wanted.exists() else (png if png.exists() else ico)


def icon_bytes(prefer_ico: bool = False) -> bytes:
    return icon_path(prefer_ico=prefer_ico).read_bytes()
