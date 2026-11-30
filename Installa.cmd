@echo off
rem Installa il programma Mappe tattili: prepara il suo ambiente Python (.venv) e mette
rem l'icona "Mappe tattili" sul desktop. Serve Python 3.11 o piu' recente (python.org).
rem Installs the Tactile maps program: its Python environment and a desktop icon.
setlocal
cd /d "%~dp0"
echo Installazione di Mappe tattili in %CD%
echo.

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY goto nopython
%PY% -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul
if errorlevel 1 goto oldpython

if not exist ".venv\Scripts\python.exe" (
  echo Preparo l'ambiente del programma ^(.venv^)...
  %PY% -m venv .venv
  if errorlevel 1 goto failed
)
echo Scarico e installo le librerie: qualche minuto...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -e .
if errorlevel 1 goto failed

if defined MAPPE_NO_SHORTCUT goto done
powershell -NoProfile -ExecutionPolicy Bypass -Command "$s = (New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop') + '\Mappe tattili.lnk'); $s.TargetPath = '%~dp0Avvia mappe tattili.cmd'; $s.WorkingDirectory = '%~dp0'; $s.Description = 'Mappe tattili: dalla mappa di orienteering al modello da stampare'; $s.Save()"
if errorlevel 1 (
  echo Non sono riuscito a mettere l'icona sul desktop: avvia il programma con "Avvia mappe tattili.cmd" in questa cartella.
) else (
  echo Ho messo l'icona "Mappe tattili" sul desktop.
)

:done
echo.
echo Fatto. Per usare il programma fai doppio clic su "Mappe tattili" sul desktop,
echo oppure su "Avvia mappe tattili.cmd" in questa cartella.
if not defined MAPPE_NO_PAUSE pause
exit /b 0

:nopython
echo Python non e' installato. Scaricalo da https://www.python.org/downloads/ (versione 3.11 o piu' recente),
echo e durante l'installazione spunta "Add python.exe to PATH". Poi fai di nuovo doppio clic su Installa.cmd.
if not defined MAPPE_NO_PAUSE pause
exit /b 1

:oldpython
echo Questo Python e' troppo vecchio: serve la versione 3.11 o piu' recente, da https://www.python.org/downloads/
if not defined MAPPE_NO_PAUSE pause
exit /b 1

:failed
echo L'installazione non e' riuscita: leggi il messaggio qui sopra. Serve la connessione a internet.
if not defined MAPPE_NO_PAUSE pause
exit /b 1
