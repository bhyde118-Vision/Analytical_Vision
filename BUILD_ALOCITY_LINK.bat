@echo off
REM ============================================================================
REM  Alocity Link — build the Windows release from nothing.
REM
REM  Put this file in an empty folder and double-click it. It will:
REM
REM     1. check you have Python and Git
REM     2. download the source from GitHub (or update it if already there)
REM     3. make its own private virtual environment
REM     4. install the dependencies into it
REM     5. run the test suite
REM     6. build AlocityLink.exe with PyInstaller
REM     7. self-test the executable it just built
REM
REM  It touches nothing outside its own folder — no system-wide installs, and
REM  your other Python projects are unaffected.
REM
REM  What you end up with:  dist\AlocityLink\AlocityLink.exe
REM  Copy that whole folder to the target machine. That is the deployment.
REM
REM  Takes about 5-10 minutes the first time, ~2 minutes after that.
REM ============================================================================

setlocal enabledelayedexpansion
cd /d "%~dp0"

set "REPO_URL=https://github.com/bhyde118-Vision/Analytical_Vision.git"
set "BRANCH=claude/alocity-ftp-api-product-mgxnsh"
set "CHECKOUT=Analytical_Vision"

echo.
echo   ============================================================
echo     Alocity Link - Windows build
echo   ============================================================
echo.

REM ---------------------------------------------------------------- 1. Python
echo   [1/7] Looking for Python...

REM The py launcher is preferred: it finds Python even when it is not on PATH,
REM which is the single commonest reason a build like this fails on a fresh machine.
set "PY="
py -3 --version >nul 2>&1 && set "PY=py -3"
if not defined PY (
    python --version >nul 2>&1 && set "PY=python"
)

if not defined PY (
    echo.
    echo   PROBLEM: Python was not found.
    echo.
    echo   Install Python 3.11 or 3.12 from:
    echo       https://www.python.org/downloads/
    echo.
    echo   IMPORTANT: tick "Add python.exe to PATH" on the first screen of the
    echo   installer. Then close this window and run this file again.
    echo.
    goto :fail
)

for /f "tokens=*" %%v in ('%PY% --version 2^>^&1') do set "PYVER=%%v"
echo         found !PYVER!

REM ------------------------------------------------------------------ 2. Git
echo   [2/7] Looking for Git...
git --version >nul 2>&1
if errorlevel 1 (
    echo.
    echo   PROBLEM: Git was not found.
    echo.
    echo   Install Git for Windows from:
    echo       https://git-scm.com/download/win
    echo.
    echo   Accept every default. Then close this window and run this file again.
    echo.
    goto :fail
)
echo         found

REM --------------------------------------------------------------- 3. Source
REM Two cases: this file sits next to an existing checkout, or it does not.
if exist "%CHECKOUT%\alocity_link\pyproject.toml" (
    echo   [3/7] Updating the source...
    pushd "%CHECKOUT%"
    git fetch origin %BRANCH%
    if errorlevel 1 goto :git_failed
    git checkout -B %BRANCH% origin/%BRANCH%
    if errorlevel 1 goto :git_failed
    popd
) else if exist "alocity_link\pyproject.toml" (
    echo   [3/7] Using the source in this folder...
    set "CHECKOUT=."
) else (
    echo   [3/7] Downloading the source ^(this needs your GitHub login^)...
    echo.
    git clone --branch %BRANCH% "%REPO_URL%" "%CHECKOUT%"
    if errorlevel 1 goto :git_failed
    echo.
)

set "ROOT=%CD%\%CHECKOUT%\alocity_link"
if "%CHECKOUT%"=="." set "ROOT=%CD%\alocity_link"

if not exist "%ROOT%\pyproject.toml" (
    echo.
    echo   PROBLEM: the source does not look right - %ROOT%\pyproject.toml is missing.
    goto :fail
)

REM ------------------------------------------------------- 4. Virtualenv
echo   [4/7] Preparing the build environment...
set "VENV=%ROOT%\.buildvenv"
if not exist "%VENV%\Scripts\python.exe" (
    %PY% -m venv "%VENV%"
    if errorlevel 1 (
        echo.
        echo   PROBLEM: could not create the virtual environment.
        goto :fail
    )
)
set "VPY=%VENV%\Scripts\python.exe"

REM -------------------------------------------------------- 5. Dependencies
echo   [5/7] Installing dependencies ^(a few minutes the first time^)...
"%VPY%" -m pip install --upgrade pip --quiet --disable-pip-version-check
if errorlevel 1 goto :pip_failed
"%VPY%" -m pip install -r "%ROOT%\requirements.txt" --quiet --disable-pip-version-check
if errorlevel 1 goto :pip_failed
"%VPY%" -m pip install pyinstaller pytest pytest-cov pyftpdlib --quiet --disable-pip-version-check
if errorlevel 1 goto :pip_failed

REM -------------------------------------------------------------- 6. Tests
REM Run before building rather than after. A broken build is worth finding out
REM about in ninety seconds, not after ten minutes of PyInstaller.
pushd "%ROOT%"
set "PYTHONPATH=%ROOT%\src"

if /i "%~1"=="/notests" (
    echo   [6/7] Skipping the tests ^(/notests^)...
) else (
    echo   [6/7] Running the tests ^(about 90 seconds^)...
    "%VPY%" -m pytest -q
    if errorlevel 1 (
        popd
        echo.
        echo   PROBLEM: the tests failed, so nothing was built.
        echo   Scroll up for which ones. Send me that output and I will fix it.
        echo.
        echo   To build anyway despite this, run:  BUILD_ALOCITY_LINK.bat /notests
        echo.
        goto :fail
    )
)

REM -------------------------------------------------------------- 7. Build
echo   [7/7] Building AlocityLink.exe ^(a few minutes^)...
"%VPY%" -m alocity_link.branding.generate_icon
if errorlevel 1 (
    popd
    echo   PROBLEM: could not generate the application icon.
    goto :fail
)

if exist "%ROOT%\dist" rmdir /s /q "%ROOT%\dist"
if exist "%ROOT%\build\pyi" rmdir /s /q "%ROOT%\build\pyi"

"%VPY%" -m PyInstaller "%ROOT%\build\alocity_link.spec" --noconfirm ^
    --distpath "%ROOT%\dist" --workpath "%ROOT%\build\pyi" --log-level WARN
if errorlevel 1 (
    popd
    echo.
    echo   PROBLEM: PyInstaller failed. Scroll up for the reason.
    goto :fail
)

set "OUT=%ROOT%\dist\AlocityLink"
if not exist "%OUT%\AlocityLink.exe" (
    popd
    echo.
    echo   PROBLEM: the build finished but AlocityLink.exe is not in %OUT%.
    goto :fail
)

REM ------------------------------------------------- assemble the folder
echo         assembling the deployable folder...
copy /y "%ROOT%\README.md" "%OUT%\" >nul
copy /y "%ROOT%\config.example.json" "%OUT%\" >nul 2>&1
xcopy /e /i /y /q "%ROOT%\sample_data" "%OUT%\sample_data" >nul
xcopy /e /i /y /q "%ROOT%\docs" "%OUT%\docs" >nul
if not exist "%OUT%\service" mkdir "%OUT%\service"
copy /y "%ROOT%\src\alocity_link\service\*.ps1" "%OUT%\service\" >nul
if not exist "%OUT%\branding" mkdir "%OUT%\branding"
> "%OUT%\branding\PUT_OFFICIAL_ICON_HERE.txt" (
    echo Drop Alocity's official icon here as alocity.ico ^(or alocity.png^) and the
    echo application picks it up at next launch, in preference to the generated mark.
    echo Nothing needs rebuilding.
)

REM ------------------------------------------- prove the exe actually works
REM Building successfully and running correctly are different things. PyInstaller
REM can leave a module out and only fail at runtime, so the packaged build is made
REM to prove itself before this script claims success.
echo         self-testing the executable...
"%OUT%\AlocityLink.exe" verify
if errorlevel 1 (
    popd
    echo.
    echo   PROBLEM: the executable was built but failed its own self-test.
    echo   Do not ship it. Send me the output above.
    echo.
    goto :fail
)
popd

echo.
echo   ============================================================
echo     BUILD COMPLETE
echo   ============================================================
echo.
echo     Your build is here:
echo         %OUT%
echo.
echo     Copy that whole folder to the target machine - USB stick, email,
echo     network share, whatever. Nothing needs installing there.
echo.
echo     On the target machine:
echo         AlocityLink.exe                 opens the application
echo         AlocityLink.exe verify          self-test, touches nothing real
echo         AlocityLink.exe livecheck --email you@alocity.com
echo                                         tests the REAL Alocity account
echo.
echo     Background running is turned on from Settings - Background.
echo.
start "" explorer "%OUT%"
goto :done

REM ------------------------------------------------------------------ errors
:git_failed
popd 2>nul
echo.
echo   PROBLEM: Git could not fetch the code.
echo.
echo   If it asked for a password: GitHub no longer accepts account passwords.
echo   Create a token at  https://github.com/settings/tokens
echo   ^(Generate new token ^(classic^) - tick "repo"^) and paste the token in
echo   where it asks for the password.
echo.
goto :fail

:pip_failed
popd 2>nul
echo.
echo   PROBLEM: a dependency failed to install. The usual cause is no internet,
echo   or a proxy or antivirus blocking pip. Scroll up for the actual error.
echo.
goto :fail

:fail
echo.
pause
exit /b 1

:done
echo   Press any key to close.
pause >nul
exit /b 0
