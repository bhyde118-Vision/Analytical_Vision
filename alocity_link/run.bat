@echo off
REM Alocity Link — run the sync engine.
REM
REM   run.bat --once --dry-run            safe single cycle, no writes
REM   run.bat --once --dry-run --limit 5  same, first 5 net-new residents only
REM   run.bat --once --live --limit 5     LIVE: creates up to 5 real users
REM   run.bat --live                      LIVE: persistent loop, unbounded
REM   run.bat                             whatever config.json says
REM
REM The packaged build ships alocity-link.exe next to this file. From source it falls back
REM to the bundled python\python.exe, then to python on PATH.

setlocal
cd /d "%~dp0"

if exist "%~dp0alocity-link.exe" (
    "%~dp0alocity-link.exe" %*
    goto :done
)

if exist "%~dp0python\python.exe" (
    set "PYTHONPATH=%~dp0src"
    "%~dp0python\python.exe" -m alocity_link.cli %*
    goto :done
)

set "PYTHONPATH=%~dp0src"
python -m alocity_link.cli %*

:done
endlocal
