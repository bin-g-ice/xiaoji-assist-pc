@echo off
if exist "%~dp0watchdog.log" (
    start notepad "%~dp0watchdog.log"
) else (
    echo watchdog.log not found - the watchdog has not run yet.
    pause
)
