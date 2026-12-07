@echo off
rem Recree la copie locale de la base logger depuis le dump le plus recent de sql\ (voir utils\windows\copie_locale_db.ps1)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0utils\windows\copie_locale_db.ps1" %*
