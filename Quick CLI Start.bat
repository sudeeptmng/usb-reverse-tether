@echo off
title USB Reverse Tether (CLI)
cd /d "%~dp0"
set "ADB=%~dp0engine\adb.exe"
echo ============================================
echo   USB Reverse Tether (Direct Relay Mode)
echo   Socket: localabstract:gnirehtet -^> 31416
echo   DNS: 8.8.8.8,1.1.1.1
echo   No MIUI Security Toggle required!
echo   Press Ctrl+C to stop.
echo ============================================
echo.
"%ADB%" reverse localabstract:gnirehtet tcp:31416
"%ADB%" shell am start -n com.genymobile.gnirehtet/.LauncherActivity --esa dnsServers 8.8.8.8,1.1.1.1
echo.
echo Tap "CONNECT USB INTERNET" in the USB Tether app on your phone.
echo.
"%~dp0engine\gnirehtet.exe" relay -p 31416
"%ADB%" reverse --remove localabstract:gnirehtet >nul 2>&1
pause
