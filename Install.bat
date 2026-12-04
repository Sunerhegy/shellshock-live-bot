@echo off
rem ShellShock-Live-Bot installieren / install  (By:Sunerhegy) - braucht das Bot Control Center
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0installer\install.ps1" %*
pause
