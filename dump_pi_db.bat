@echo off
rem ============================================================================
rem dump_pi_db.bat  -  Joseph Metrailler, 2026  -  version 1.0 du 07.12.2026
rem
rem Fait un dump de la base logger du Raspberry Pi (MariaDB) et le copie sur ce PC
rem dans sql\AAAAMMJJ_logger_dump.sql.gz, ou copie_locale_db.bat le trouve ensuite.
rem Une copie reste aussi sur le Pi dans ~/projets_jo/logger/sql/.
rem
rem Lancement (depuis le dossier du projet, a la maison, Pi joignable) :
rem     .\dump_pi_db.bat
rem Mots de passe demandes : ssh du Pi (sauf cle ssh), puis root de MariaDB, puis ssh pour la copie.
rem ============================================================================
setlocal
set PI=pi@192.168.1.165
set DOSSIER_PI=projets_jo/logger/sql
cd /d "%~dp0"
if not exist sql mkdir sql

for /f %%d in ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd"') do set JOUR=%%d
set NOM=%JOUR%_logger_dump.sql.gz

echo Dump de la base logger sur le Pi : ~/%DOSSIER_PI%/%NOM%
ssh -t %PI% "set -o pipefail; mkdir -p ~/%DOSSIER_PI% && mariadb-dump -u root -p --single-transaction --routines --databases logger | gzip > ~/%DOSSIER_PI%/%NOM% && gzip -t ~/%DOSSIER_PI%/%NOM% && ls -lh ~/%DOSSIER_PI%/%NOM%"
if errorlevel 1 (
    echo ERREUR : le dump sur le Pi a echoue.
    exit /b 1
)

echo Copie vers %CD%\sql\%NOM%
scp %PI%:%DOSSIER_PI%/%NOM% sql\%NOM%
if errorlevel 1 (
    echo ERREUR : la copie vers le PC a echoue.
    exit /b 1
)
echo.
echo Termine : sql\%NOM%
echo Pour recharger la copie locale : .\copie_locale_db.bat
endlocal
