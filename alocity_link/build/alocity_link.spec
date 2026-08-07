# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller build: three executables, one shared folder.

    AlocityLink.exe          the desktop application (no console window)
    alocity-link.exe         the command line — run, check, preview, qr, service
    AlocityLinkService.exe   the Windows Service body the SCM starts

They share one COLLECT, so Qt and the Python runtime are packaged once rather than three
times. Build it with:

    pyinstaller build/alocity_link.spec --noconfirm

Run from the repository root; the result lands in dist/AlocityLink/.
"""

from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).resolve().parent          # noqa: F821 - injected by PyInstaller
SRC = ROOT / "src"
ICON = SRC / "alocity_link" / "branding" / "assets" / "alocity_link.ico"

DATAS = [
    # The IANA database itself, not merely the tzdata package: Windows has no system copy,
    # and without it every schedule silently falls back to UTC.
    *collect_data_files("tzdata"),
    (str(SRC / "alocity_link" / "branding" / "assets"), "alocity_link/branding/assets"),
    (str(SRC / "alocity_link" / "service" / "install_service.ps1"), "alocity_link/service"),
    (str(SRC / "alocity_link" / "service" / "uninstall_service.ps1"), "alocity_link/service"),
]

HIDDEN = [
    "tzdata",
    "alocity_link.gui.main",
    "alocity_link.service.windows_service",
    "alocity_link.tools.api_tester",
    "alocity_link.tools.mock_alocity",
    *collect_submodules("alocity_link"),
]

SERVICE_HIDDEN = [
    "win32timezone",
    "win32serviceutil",
    "win32service",
    "win32event",
    "servicemanager",
]

# Qt modules the application does not use — dropping them saves roughly 80 MB.
QT_EXCLUDES = [
    "PySide6.Qt3DAnimation", "PySide6.Qt3DCore", "PySide6.Qt3DExtras", "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic", "PySide6.Qt3DRender", "PySide6.QtBluetooth", "PySide6.QtCharts",
    "PySide6.QtDataVisualization", "PySide6.QtMultimedia", "PySide6.QtMultimediaWidgets",
    "PySide6.QtNfc", "PySide6.QtPositioning", "PySide6.QtQml", "PySide6.QtQuick",
    "PySide6.QtQuick3D", "PySide6.QtQuickWidgets", "PySide6.QtRemoteObjects",
    "PySide6.QtScxml", "PySide6.QtSensors", "PySide6.QtSerialPort", "PySide6.QtSpatialAudio",
    "PySide6.QtTest", "PySide6.QtTextToSpeech", "PySide6.QtWebChannel",
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebSockets",
    "matplotlib", "numpy", "pandas", "scipy", "tkinter",
]


def analysis(entry: str, *, hidden: list[str], excludes: list[str]) -> Analysis:  # noqa: F821
    return Analysis(                                                             # noqa: F821
        [str(ROOT / "build" / entry)],
        pathex=[str(SRC)],
        binaries=[],
        datas=DATAS,
        hiddenimports=hidden,
        hookspath=[],
        runtime_hooks=[],
        excludes=excludes,
        noarchive=False,
    )


gui_analysis = analysis("entry_gui.py", hidden=HIDDEN, excludes=QT_EXCLUDES)
cli_analysis = analysis("entry_cli.py", hidden=HIDDEN, excludes=QT_EXCLUDES)
service_analysis = analysis(
    "entry_service.py", hidden=HIDDEN + SERVICE_HIDDEN, excludes=QT_EXCLUDES + ["PySide6"]
)

MERGE(                                                                            # noqa: F821
    (gui_analysis, "entry_gui", "AlocityLink"),
    (cli_analysis, "entry_cli", "alocity-link"),
    (service_analysis, "entry_service", "AlocityLinkService"),
)

gui_pyz = PYZ(gui_analysis.pure, gui_analysis.zipped_data)                         # noqa: F821
cli_pyz = PYZ(cli_analysis.pure, cli_analysis.zipped_data)                         # noqa: F821
service_pyz = PYZ(service_analysis.pure, service_analysis.zipped_data)             # noqa: F821

gui_exe = EXE(                                                                    # noqa: F821
    gui_pyz, gui_analysis.scripts, [],
    exclude_binaries=True,
    name="AlocityLink",
    console=False,
    icon=str(ICON),
    version=str(ROOT / "build" / "version_info.txt"),
)

cli_exe = EXE(                                                                    # noqa: F821
    cli_pyz, cli_analysis.scripts, [],
    exclude_binaries=True,
    name="alocity-link",
    console=True,
    icon=str(ICON),
    version=str(ROOT / "build" / "version_info.txt"),
)

service_exe = EXE(                                                                # noqa: F821
    service_pyz, service_analysis.scripts, [],
    exclude_binaries=True,
    name="AlocityLinkService",
    console=True,
    icon=str(ICON),
    version=str(ROOT / "build" / "version_info.txt"),
)

COLLECT(                                                                          # noqa: F821
    gui_exe, gui_analysis.binaries, gui_analysis.datas,
    cli_exe, cli_analysis.binaries, cli_analysis.datas,
    service_exe, service_analysis.binaries, service_analysis.datas,
    strip=False,
    upx=False,
    name="AlocityLink",
)
