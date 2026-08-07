@echo off
REM Alocity Link — the standalone endpoint tester.
REM
REM Hits one Alocity endpoint at a time and shows the exact raw request and response.
REM Read-only actions run immediately; anything that writes asks for a typed confirmation.
REM Entirely independent of the sync pipeline and the state file.

setlocal
cd /d "%~dp0"

if exist "%~dp0alocity-link.exe" (
    "%~dp0alocity-link.exe" api %*
    goto :done
)

if exist "%~dp0python\python.exe" (
    set "PYTHONPATH=%~dp0src"
    "%~dp0python\python.exe" -m alocity_link.cli api %*
    goto :done
)

set "PYTHONPATH=%~dp0src"
python -m alocity_link.cli api %*

:done
endlocal
