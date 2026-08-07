@echo off
REM Alocity Link — one entry point for everything.
REM
REM   AlocityLink.bat                     open the desktop application
REM   AlocityLink.bat verify              self-test the whole pipeline
REM   AlocityLink.bat check               prove the feed and the Alocity account
REM   AlocityLink.bat --once --dry-run    a safe single cycle, no writes
REM   AlocityLink.bat --once --live       LIVE: creates real users
REM   AlocityLink.bat service install     install the background service
REM
REM A packaged installation is a single AlocityLink.exe next to this file, so this script
REM is only needed when running from source. It falls back to a bundled python, then to
REM python on PATH.

setlocal
cd /d "%~dp0"

if exist "%~dp0AlocityLink.exe" (
    "%~dp0AlocityLink.exe" %*
    goto :done
)

if exist "%~dp0python\python.exe" (
    set "PYTHONPATH=%~dp0src"
    "%~dp0python\python.exe" -m alocity_link %*
    goto :done
)

set "PYTHONPATH=%~dp0src"
python -m alocity_link %*

:done
endlocal
