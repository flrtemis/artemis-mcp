@echo off
setlocal EnableExtensions

REM install_autostart.bat — One-click hidden Windows autostart for artemis-mcp
REM Runs mcp_server.py silently (no console window) on 0.0.0.0:9090 via pythonw.exe.
REM
REM Usage:
REM   install_autostart.bat             Install, register at logon, and start silently
REM   install_autostart.bat /uninstall  Stop and remove Task Scheduler / Startup entry

set "ROOT_DIR=%~dp0"
if "%ROOT_DIR:~-1%"=="\" set "ROOT_DIR=%ROOT_DIR:~0,-1%"
set "TASK_NAME=ARTEMIS-MCP"
set "HOST=0.0.0.0"
set "PORT=9090"
set "VBS_PATH=%ROOT_DIR%\launch_silent.vbs"
set "STARTUP_VBS=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\ARTEMIS-MCP.vbs"

if /I "%~1"=="/uninstall" (
  echo Removing %TASK_NAME% autostart entry...
  schtasks /End /TN "%TASK_NAME%" >nul 2>&1
  schtasks /Delete /TN "%TASK_NAME%" /F >nul 2>&1
  if exist "%STARTUP_VBS%" del /F /Q "%STARTUP_VBS%" >nul 2>&1
  if exist "%VBS_PATH%" del /F /Q "%VBS_PATH%" >nul 2>&1
  echo Done.
  exit /b 0
)

if "%PORT%"=="8000" (
  echo ERROR: Port 8000 is forbidden ^(collides with PdaNet^).
  exit /b 2
)

if not exist "%ROOT_DIR%\.venv\Scripts\python.exe" (
  echo Creating virtual environment at "%ROOT_DIR%\.venv" ...
  where py >nul 2>&1
  if %ERRORLEVEL%==0 (
    py -3 -m venv "%ROOT_DIR%\.venv"
  ) else (
    python -m venv "%ROOT_DIR%\.venv"
  )
  if errorlevel 1 (
    echo ERROR: Python 3.10+ is required.
    exit /b 1
  )
)

echo Installing minimal dependencies ^(mcp[cli], httpx^) ...
"%ROOT_DIR%\.venv\Scripts\python.exe" -m pip install -q --upgrade pip
"%ROOT_DIR%\.venv\Scripts\python.exe" -m pip install -q -r "%ROOT_DIR%\requirements.txt"
if errorlevel 1 (
  echo ERROR: Failed to install dependencies.
  exit /b 1
)

set "PY_BIN=%ROOT_DIR%\.venv\Scripts\pythonw.exe"
if not exist "%PY_BIN%" set "PY_BIN=%ROOT_DIR%\.venv\Scripts\python.exe"

REM Generate a tiny VBScript wrapper so Task Scheduler/Startup launches with 0 console flash.
> "%VBS_PATH%" (
  echo Set sh = CreateObject^("WScript.Shell"^)
  echo Set env = sh.Environment^("PROCESS"^)
  echo env^("NO_PROXY"^) = "127.0.0.1,localhost,172.16.0.0/12"
  echo env^("no_proxy"^) = "127.0.0.1,localhost,172.16.0.0/12"
  echo env^("PYTHONUNBUFFERED"^) = "1"
  echo sh.CurrentDirectory = "%ROOT_DIR%"
  echo sh.Run """%PY_BIN%"" ""%ROOT_DIR%\mcp_server.py"" --transport hybrid --host %HOST% --port %PORT%", 0, False
)

schtasks /Create /TN "%TASK_NAME%" /SC ONLOGON /TR "wscript.exe //B \"%VBS_PATH%\"" /F >nul 2>&1
if %ERRORLEVEL%==0 (
  echo Registered hidden logon task "%TASK_NAME%" in Windows Task Scheduler.
  schtasks /Run /TN "%TASK_NAME%" >nul 2>&1
) else (
  echo Task Scheduler unavailable; copying hidden launcher to Startup folder...
  copy /Y "%VBS_PATH%" "%STARTUP_VBS%" >nul
  start "" /B wscript.exe //B "%VBS_PATH%"
)

echo.
echo artemis-mcp is running silently in the background ^(no window^):
echo   SSE endpoint : http://127.0.0.1:%PORT%/sse
echo   HTTP endpoint: http://127.0.0.1:%PORT%/mcp
echo   Health check : http://127.0.0.1:%PORT%/health
endlocal
