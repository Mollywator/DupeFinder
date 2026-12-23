@echo off
rem Developer launcher. End users get DupeFinder.exe from the GitHub release.
rem The first run installs the dependencies into .venv (needs internet once).
cd /d "%~dp0"
set "VENV=.venv\Scripts"
if exist "%VENV%\python.exe" "%VENV%\python.exe" -c "import customtkinter, imagehash, pillow_heif" >nul 2>nul && goto run

where python >nul 2>nul || (echo Python wurde nicht gefunden. Bitte DupeFinder.exe verwenden. & pause & exit /b 1)
echo Erster Start: Die benoetigten Pakete werden in den Ordner .venv installiert...
python -m venv .venv || (echo Die Umgebung konnte nicht angelegt werden. & pause & exit /b 1)
"%VENV%\python.exe" -m pip install --quiet --disable-pip-version-check -c constraints-release.txt -e ".[gui]" || (echo Die Installation ist fehlgeschlagen. & pause & exit /b 1)

:run
start "" "%VENV%\pythonw.exe" DupeFinder.pyw
