@echo off
setlocal
cd /d "%~dp0"
title Building Studio 124 Media Lab

where py >nul 2>nul
if errorlevel 1 (
  echo Python is not installed. Get Python 3.11 or newer from https://www.python.org/downloads/
  echo and tick "Add python.exe to PATH" during install. Then run this again.
  pause
  exit /b 1
)

echo [1/4] Setting up Python environment...
if not exist .venv py -3 -m venv .venv
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip >nul
pip install -r requirements.txt pyinstaller || goto :fail

echo [2/4] Getting ffmpeg...
if exist ffmpeg\bin\ffmpeg.exe goto :haveff
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ProgressPreference='SilentlyContinue';" ^
  "Invoke-WebRequest 'https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip' -OutFile ffmpeg.zip;" ^
  "Expand-Archive ffmpeg.zip -DestinationPath ffmpeg_tmp -Force;" ^
  "$d = Get-ChildItem ffmpeg_tmp -Directory | Select-Object -First 1;" ^
  "New-Item -ItemType Directory -Force ffmpeg\bin | Out-Null;" ^
  "Copy-Item \"$($d.FullName)\bin\ffmpeg.exe\",\"$($d.FullName)\bin\ffprobe.exe\" ffmpeg\bin;" ^
  "Copy-Item \"$($d.FullName)\LICENSE\" ffmpeg\LICENSE.txt;" ^
  "Remove-Item ffmpeg.zip; Remove-Item ffmpeg_tmp -Recurse -Force" || goto :fail
:haveff

echo [3/4] Building the app...
pyinstaller --noconfirm --clean --windowed --name Studio124MediaLab ^
  --icon assets\icon.ico --add-data "assets;assets" main.py || goto :fail

echo [4/4] Adding ffmpeg...
xcopy /e /i /y ffmpeg "dist\Studio124MediaLab\ffmpeg" >nul

echo.
echo Done!  Your app is in:  dist\Studio124MediaLab\Studio124MediaLab.exe
echo Copy that whole folder anywhere (e.g. C:\Studio124MediaLab) and pin the exe to your taskbar.
explorer "dist\Studio124MediaLab"
pause
exit /b 0

:fail
echo.
echo Build failed - scroll up for the error.
pause
exit /b 1
