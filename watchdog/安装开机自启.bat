@echo off
setlocal
set "EXE=%~dp0XiaojiWatchdog.exe"
if not exist "%EXE%" (
    echo XiaojiWatchdog.exe not found in this folder.
    pause
    exit /b 1
)
set "LNK=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\XiaojiWatchdog.lnk"
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ws = New-Object -ComObject WScript.Shell; $s = $ws.CreateShortcut('%LNK%'); $s.TargetPath = '%EXE%'; $s.WorkingDirectory = '%~dp0'; $s.Save()"
if exist "%LNK%" (
    echo OK: startup shortcut created. The watchdog will start with Windows.
) else (
    echo FAILED: could not create startup shortcut.
)
pause
