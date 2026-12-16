#!/usr/bin/env bash
# Spójny instalator wszystkich wtyczek WtyczkiGimp dla GIMP 3.x (Linux/macOS)
# Uruchamia instalator.py (menu + flagi CLI); bez Pythona używa trybu awaryjnego.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if command -v python3 >/dev/null 2>&1; then
  exec python3 "$ROOT/instalator.py" "$@"
fi

echo "Nie znaleziono python3 — uruchamiam szybką instalację wszystkich wtyczek..."
PLUGINS=(
  inteligentne-kadrowanie
  usuwanie-tla
  upscaling
  zdjecie-na-tekst
  automatyczne-zaznaczanie
  halftone
  ascii-art
  mozaika
  stippling
  wzory-bezszwowe
  generatory
)

TARGETS=()
for base in "${HOME}/.config/GIMP" "${HOME}/.var/app/org.gimp.GIMP/config/GIMP" "${HOME}/snap/gimp/current/.config/GIMP" "${HOME}/Library/Application Support/GIMP"; do
  if [ -d "$base" ]; then
    for v in "$base"/3.*; do
      [ -d "$v" ] && TARGETS+=("$v/plug-ins")
    done
  fi
done

if [ "${#TARGETS[@]}" -eq 0 ]; then
  echo "Nie znaleziono profilu GIMP 3.x. Uruchom GIMP-a raz i spróbuj ponownie."
  exit 1
fi

for pl in "${TARGETS[@]}"; do
  mkdir -p "$pl/wspolne"
  cp -f "$ROOT/wspolne/gimp_pomoc.py" "$pl/wspolne/"

  for p in "${PLUGINS[@]}"; do
    if [ -f "$ROOT/$p/$p.py" ]; then
      mkdir -p "$pl/$p"
      cp -f "$ROOT/$p/"*.py "$pl/$p/"
      chmod +x "$pl/$p/$p.py"
      echo "  [+] $p"
    fi
  done

  if [ -f "$ROOT/WektoryWGimp/wektoryzacja-eksport/wektoryzacja-eksport.py" ]; then
    mkdir -p "$pl/wektoryzacja-eksport"
    cp -f "$ROOT/WektoryWGimp/wektoryzacja-eksport/"*.py "$pl/wektoryzacja-eksport/"
    chmod +x "$pl/wektoryzacja-eksport/wektoryzacja-eksport.py"
    echo "  [+] wektoryzacja-eksport"
  fi

  echo "Zainstalowano w: $pl"
done

echo "Gotowe! Uruchom ponownie GIMP-a 3.x."
