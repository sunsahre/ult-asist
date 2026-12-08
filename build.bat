@echo off
setlocal EnableExtensions

set "MODE_FLAG=--onedir"
set "IS_ONEFILE=0"
if /I "%~1"=="--onefile" (
    set "MODE_FLAG=--onefile"
    set "IS_ONEFILE=1"
)

echo [BUILD] Mode: %MODE_FLAG% --windowed

.\.venv\Scripts\pyinstaller.exe ^
  --noconfirm ^
  --clean ^
  %MODE_FLAG% ^
  --windowed ^
  --name EsliBot ^
  --hidden-import pystray._win32 ^
  --hidden-import PIL._tkinter_finder ^
  --hidden-import watchdog.observers.read_directory_changes ^
  --hidden-import imageio_ffmpeg ^
  --collect-binaries imageio_ffmpeg ^
  --hidden-import PySide6.QtCore ^
  --hidden-import PySide6.QtGui ^
  --hidden-import PySide6.QtWidgets ^
  --exclude-module PySide6.QtWebEngineCore ^
  --exclude-module PySide6.QtWebEngineWidgets ^
  --exclude-module PySide6.Qt3DCore ^
  --exclude-module PySide6.QtQml ^
  --exclude-module PySide6.QtQuick ^
  --exclude-module PySide6.QtMultimedia ^
  --exclude-module PySide6.QtSql ^
  main.py

if errorlevel 1 (
    echo.
    echo [ERROR] PyInstaller build failed with exit code %errorlevel%.
    exit /b %errorlevel%
)

echo.
if "%IS_ONEFILE%"=="1" (
    echo [SUCCESS] Portable build complete: dist\EsliBot.exe
    echo [REMINDER] User configuration is stored in %%APPDATA%%\EsliBot ^(or config.json alongside the exe^).
    exit /b 0
)

echo [SUCCESS] Commercial build complete: dist\EsliBot\EsliBot.exe

set "ISCC_EXE="
for /f "delims=" %%I in ('where ISCC.exe 2^>nul') do (
    set "ISCC_EXE=%%I"
    goto :found_iscc
)
if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC_EXE=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not defined ISCC_EXE if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC_EXE=%ProgramFiles%\Inno Setup 6\ISCC.exe"

:found_iscc
if not defined ISCC_EXE (
    echo.
    echo [INFO] Inno Setup 6 ^(ISCC.exe^) was not found.
    echo [INFO] Install Inno Setup 6 from https://jrsoftware.org/isdl.php
    echo [INFO] Then run: ISCC.exe installer\eslibot.iss
    exit /b 0
)

echo.
echo [INSTALLER] Compiling Inno Setup installer via "%ISCC_EXE%"...
"%ISCC_EXE%" installer\eslibot.iss
if errorlevel 1 (
    echo [ERROR] Inno Setup compilation failed with exit code %errorlevel%.
    exit /b %errorlevel%
)

echo [SUCCESS] Installer ready: installer\output\EsliBot-Setup.exe
endlocal
