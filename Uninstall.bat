@echo off
rem ShellShock-Live-Bot deinstallieren / uninstall
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0installer\uninstall.ps1" %*
pause
