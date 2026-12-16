@echo off
setlocal enabledelayedexpansion
rem Instalator wszystkich wtyczek z repozytorium WtyczkiGimp dla GIMP 3.x (Windows)

set "ROOT=%~dp0"
set "PLUGINS=inteligentne-kadrowanie usuwanie-tla upscaling zdjecie-na-tekst automatyczne-zaznaczanie halftone ascii-art mozaika stippling wzory-bezszwowe generatory"

set FOUND=0
for /d %%V in ("%APPDATA%\GIMP\3.*") do (
  set "PL=%%V\plug-ins"
  if not exist "!PL!" mkdir "!PL!"

  rem Wspolny modul pomocniczy
  if exist "%ROOT%wspolne\gimp_pomoc.py" (
    if not exist "!PL!\wspolne" mkdir "!PL!\wspolne"
    copy /Y "%ROOT%wspolne\gimp_pomoc.py" "!PL!\wspolne\" >nul
  )

  rem Wtyczki z glownego katalogu
  for %%P in (%PLUGINS%) do (
    if exist "%ROOT%%%P\%%P.py" (
      if not exist "!PL!\%%P" mkdir "!PL!\%%P"
      copy /Y "%ROOT%%%P\*.py" "!PL!\%%P\" >nul
      echo   [+] %%P
    )
  )

  rem WektoryWGimp
  if exist "%ROOT%WektoryWGimp\wektoryzacja-eksport\wektoryzacja-eksport.py" (
    if not exist "!PL!\wektoryzacja-eksport" mkdir "!PL!\wektoryzacja-eksport"
    copy /Y "%ROOT%WektoryWGimp\wektoryzacja-eksport\*.py" "!PL!\wektoryzacja-eksport\" >nul
    echo   [+] wektoryzacja-eksport
  )

  echo Zainstalowano w: !PL!
  set FOUND=1
)

if "%FOUND%"=="0" (
  echo Nie znaleziono profilu GIMP 3 w %APPDATA%\GIMP\
  echo Uruchom GIMP-a raz, zamknij go i uruchom ten instalator ponownie,
  echo albo skopiuj foldery wtyczek oraz folder "wspolne" recznie do katalogu wtyczek
  echo (GIMP: Edycja ^> Preferencje ^> Katalogi ^> Wtyczki).
  pause
  exit /b 1
)

echo.
echo Gotowe! Uruchom ponownie GIMP-a 3.x, aby zaladowac wtyczki.
pause
