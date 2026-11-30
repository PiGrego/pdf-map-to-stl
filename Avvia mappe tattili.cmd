@echo off
rem Avvia il programma Mappe tattili nel browser (pdf-map-to-stl app).
rem Starts the Tactile maps program in the browser.
cd /d "%~dp0"
if not exist ".venv\Scripts\pdf-map-to-stl.exe" (
  echo Il programma non e' ancora installato: fai doppio clic su "Installa.cmd" oppure segui il README.
  echo The program is not installed yet: see the README.
  pause
  exit /b 1
)
".venv\Scripts\pdf-map-to-stl.exe" app
if errorlevel 1 pause
