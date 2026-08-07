@echo off
REM Alocity Link — open the desktop application.

setlocal
cd /d "%~dp0"

if exist "%~dp0AlocityLink.exe" (
    start "" "%~dp0AlocityLink.exe" %*
    goto :done
)

if exist "%~dp0python\pythonw.exe" (
    set "PYTHONPATH=%~dp0src"
    start "" "%~dp0python\pythonw.exe" -m alocity_link.cli gui %*
    goto :done
)

set "PYTHONPATH=%~dp0src"
python -m alocity_link.cli gui %*

:done
endlocal
