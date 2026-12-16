@echo off
setlocal enabledelayedexpansion
rem Instalator wtyczki "Wektoryzacja i eksport" dla GIMP 3.x (Windows)
rem Kopiuje folder wtyczki do profilu uzytkownika GIMP-a.

set "SRC=%~dp0wektoryzacja-eksport"
if not exist "%SRC%\wektoryzacja-eksport.py" (
  echo Nie znaleziono folderu wtyczki obok tego pliku.
  pause
  exit /b 1
)

set FOUND=0
for /d %%V in ("%APPDATA%\GIMP\3.*") do (
  set "DST=%%V\plug-ins\wektoryzacja-eksport"
  if not exist "%%V\plug-ins" mkdir "%%V\plug-ins"
  if not exist "!DST!" mkdir "!DST!"
  copy /Y "%SRC%\wektoryzacja-eksport.py" "!DST!\" >nul
  copy /Y "%SRC%\vektoryzator.py" "!DST!\" >nul
  echo Zainstalowano w: !DST!
  set FOUND=1
)

if "%FOUND%"=="0" (
  echo Nie znaleziono profilu GIMP 3 w %APPDATA%\GIMP\
  echo Uruchom GIMP-a raz, zamknij go i uruchom ten instalator ponownie,
  echo albo skopiuj folder "wektoryzacja-eksport" recznie do folderu wtyczek
  echo (GIMP: Edycja ^> Preferencje ^> Katalogi ^> Wtyczki).
  pause
  exit /b 1
)

echo.
echo Gotowe. Uruchom ponownie GIMP-a i wybierz: Plik ^> Wektoryzuj i eksportuj...
pause
