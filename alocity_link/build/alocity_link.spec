# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller build: one executable in one folder.

    AlocityLink.exe    the window, the service body, and the command line

Which of the three it does depends on how it is started — see ``alocity_link/entry.py``.
It is built windowed so double-clicking never flashes a console, and reattaches to the
parent terminal when it is used as a command line.

    pyinstaller build/alocity_link.spec --noconfirm

Run from the repository root; the result lands in dist/AlocityLink/, which is the whole
deployable — copy the folder and it runs.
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
    "alocity_link.entry",
    "alocity_link.gui.main",
    "alocity_link.service.windows_service",
    "alocity_link.tools.api_tester",
    "alocity_link.tools.mock_alocity",
    # The service body is reached through the same binary, so pywin32 has to be inside it.
    "win32timezone",
    "win32serviceutil",
    "win32service",
    "win32event",
    "servicemanager",
    *collect_submodules("alocity_link"),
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

analysis = Analysis(                                                              # noqa: F821
    [str(ROOT / "build" / "entry.py")],
    pathex=[str(SRC)],
    binaries=[],
    datas=DATAS,
    hiddenimports=HIDDEN,
    hookspath=[],
    runtime_hooks=[],
    excludes=QT_EXCLUDES,
    noarchive=False,
)

pyz = PYZ(analysis.pure, analysis.zipped_data)                                    # noqa: F821

exe = EXE(                                                                        # noqa: F821
    pyz, analysis.scripts, [],
    exclude_binaries=True,
    name="AlocityLink",
    # Windowed, so double-clicking opens the application cleanly. The command line
    # reattaches to the terminal that launched it — see alocity_link/entry.py.
    console=False,
    icon=str(ICON),
    version=str(ROOT / "build" / "version_info.txt"),
)

COLLECT(                                                                          # noqa: F821
    exe, analysis.binaries, analysis.datas,
    strip=False,
    upx=False,
    name="AlocityLink",
)
