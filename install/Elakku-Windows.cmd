@echo off
rem Start Elakku: double-click this file in Explorer. Nothing needs installing first.
rem It uses this computer's Python 3.10 to 3.13 when there is one; otherwise it downloads Astral's uv
rem (https://astral.sh/uv) and a private Python into the .elakku-tools folder next to Elakku (no admin rights,
rem nothing changed outside the Elakku folder). Then "start.py mine" installs what Elakku needs once, starts it and
rem opens the browser.
rem
rem   ELAKKU_LAUNCHER_CHECK=1   install, start, wait until Elakku answers, print OK and stop (CI; no browser, no pause)
rem   ELAKKU_FORCE_UV=1         ignore any Python on this computer and use uv's (to test that path)
rem   ELAKKU_MINE_DIR=C:\path   keep Elakku's data there instead of the Elakku folder in your user folder
setlocal EnableExtensions DisableDelayedExpansion
title Elakku
chcp 65001 >nul 2>&1

set "HERE=%~dp0"
if exist "%HERE%start.py" goto :found
if exist "%HERE%..\start.py" goto :parent
echo This file must stay in the Elakku folder, next to start.py. Unzip the whole Elakku download first
echo (right-click the zip, Extract All), then double-click this file inside the unzipped folder.
set "CODE=1"
goto :finish
:parent
set "HERE=%HERE%..\"
:found
cd /d "%HERE%"

echo Elakku
echo ------

set "PY="
if "%ELAKKU_FORCE_UV%"=="1" goto :uv
if exist ".venv\Scripts\python.exe" call :try ".venv\Scripts\python.exe"
if defined PY goto :run
call :try py -3.13
if defined PY goto :run
call :try py -3.12
if defined PY goto :run
call :try py -3.11
if defined PY goto :run
call :try py -3.10
if defined PY goto :run
call :try python
if defined PY goto :run

:uv
set "TOOLS=%CD%\.elakku-tools"
set "UV_PYTHON_INSTALL_DIR=%TOOLS%\python"
set "UV_CACHE_DIR=%TOOLS%\cache"
set "UV_PYTHON_PREFERENCE=only-managed"
set "UV_PYTHON_INSTALL_BIN=0"
set "UV_PYTHON_INSTALL_REGISTRY=0"
set "UV=%TOOLS%\uv.exe"
if exist "%UV%" goto :haveuv
set "UV=%TOOLS%\bin\uv.exe"
if exist "%UV%" goto :haveuv
echo This computer has no Python that Elakku can use, so Elakku is getting its own (about 60 MB, once)...
if not exist "%TOOLS%" mkdir "%TOOLS%"
rem uv, its Python and its downloads all stay in that folder: no PATH or registry changes, no update receipt.
set "UV_UNMANAGED_INSTALL=%TOOLS%"
powershell -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; irm https://astral.sh/uv/install.ps1 | iex" >nul
set "UV=%TOOLS%\uv.exe"
if exist "%UV%" goto :haveuv
set "UV=%TOOLS%\bin\uv.exe"
if exist "%UV%" goto :haveuv
echo The download didn't work. Check that this computer is online, then double-click Elakku again.
set "CODE=1"
goto :finish

:haveuv
"%UV%" python find 3.12 >nul 2>&1
if not errorlevel 1 goto :findpy
echo Downloading a private Python 3.12 for Elakku (once)...
"%UV%" python install 3.12
if errorlevel 1 goto :downloadfailed
:findpy
"%UV%" python find 3.12 > "%TOOLS%\python-path.txt"
if errorlevel 1 goto :downloadfailed
set /p PYPATH=<"%TOOLS%\python-path.txt"
set PY="%PYPATH%"
goto :run

:downloadfailed
echo The download didn't work. Check that this computer is online, then double-click Elakku again.
set "CODE=1"
goto :finish

:run
%PY% start.py mine
set "CODE=%ERRORLEVEL%"

:finish
if "%CODE%"=="0" goto :end
if "%ELAKKU_LAUNCHER_CHECK%"=="1" goto :end
echo.
pause
:end
endlocal & exit /b %CODE%

rem A Python that can run Elakku: 3.10 to 3.13, with venv and pip's installer. The "python" that only opens the
rem Microsoft Store fails this test.
:try
%* -c "import sys, venv, ensurepip; sys.exit(0 if (3, 10) <= sys.version_info[:2] <= (3, 13) else 1)" >nul 2>&1
if not errorlevel 1 set PY=%*
exit /b 0
