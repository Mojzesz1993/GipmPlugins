#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Spójny instalator wszystkich wtyczek z repozytorium WtyczkiGimp dla GIMP 3.x.

Obsługuje Windows, Linux (w tym Flatpak/Snap) i macOS.
Działa w trybie interaktywnego menu oraz z wiersza poleceń (--help).
"""

import argparse
import glob
import hashlib
import os
import shutil
import stat
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))

# (id_wtyczki, ścieżka_źródłowa_względem_ROOT, nazwa_czytelna, czy_używa_wspolne, opcjonalne_narzędzie)
WTYCZKI = [
    ("wektoryzacja-eksport", os.path.join("WektoryWGimp", "wektoryzacja-eksport"),
     "Wektoryzacja i eksport (SVG/PDF/EPS/DXF)", False, None),
    ("inteligentne-kadrowanie", "inteligentne-kadrowanie",
     "Inteligentne kadrowanie (proporcje, prowadnice)", True, None),
    ("usuwanie-tla", "usuwanie-tla",
     "Usuwanie tła (AI rembg + tryb offline)", True, "rembg"),
    ("upscaling", "upscaling",
     "Powiększanie obrazu (Real-ESRGAN + NoHalo)", True, "realesrgan"),
    ("zdjecie-na-tekst", "zdjecie-na-tekst",
     "Zdjęcie na tekst (Tesseract OCR)", True, "tesseract"),
    ("automatyczne-zaznaczanie", "automatyczne-zaznaczanie",
     "Automatyczne zaznaczanie obiektu (SAM + offline)", True, "sam"),
    ("halftone", "halftone",
     "Halftone (raster druku + CMYK + SVG/PDF)", True, None),
    ("ascii-art", "ascii-art",
     "ASCII-art (mono/kolor/matrix + TXT/HTML)", True, None),
    ("mozaika", "mozaika",
     "Mozaika (płytki, Voronoi, 3D + SVG/PDF)", True, None),
    ("stippling", "stippling",
     "Stippling (kropkowanie + dithering pod laser)", True, None),
    ("wzory-bezszwowe", "wzory-bezszwowe",
     "Wzory bezszwowe (kafelki + zapis wzoru GIMP)", True, None),
    ("generatory", "generatory",
     "Generatory (QR, Code 128, EAN-13, siatki, kalendarz)", True, None),
]

WSPOLNE_SRC = os.path.join(ROOT, "wspolne")


# --------------------------------------------------------------------------
#  Wykrywanie profili GIMP 3.x
# --------------------------------------------------------------------------

def wykryj_katalogi_wtyczek():
    """Zwraca listę ścieżek do katalogów plug-ins znalezionych profili GIMP 3.x."""
    kandydaci = []
    if os.name == "nt":
        appdata = os.environ.get("APPDATA", "")
        if appdata:
            kandydaci.append(os.path.join(appdata, "GIMP", "3.*"))
    else:
        home = os.path.expanduser("~")
        kandydaci.extend([
            os.path.join(home, ".config", "GIMP", "3.*"),
            os.path.join(home, ".var", "app", "org.gimp.GIMP", "config", "GIMP", "3.*"),
            os.path.join(home, "snap", "gimp", "current", ".config", "GIMP", "3.*"),
            os.path.join(home, "Library", "Application Support", "GIMP", "3.*"),
        ])

    wynik = []
    widziane = set()
    for wzorzec in kandydaci:
        for sciezka in sorted(glob.glob(wzorzec)):
            if os.path.isdir(sciezka):
                pl = os.path.join(sciezka, "plug-ins")
                norm = os.path.normcase(os.path.abspath(pl))
                if norm not in widziane:
                    widziane.add(norm)
                    wynik.append(pl)
    return wynik


# --------------------------------------------------------------------------
#  Pliki i status
# --------------------------------------------------------------------------

def _pliki_py(katalog):
    if not os.path.isdir(katalog):
        return []
    return sorted(
        f for f in os.listdir(katalog)
        if f.endswith(".py") and os.path.isfile(os.path.join(katalog, f))
    )


def _hash_pliku(sciezka):
    h = hashlib.sha256()
    with open(sciezka, "rb") as fh:
        # ignoruj różnice CRLF/LF przy porównywaniu
        h.update(fh.read().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def status_wtyczki(wid, rel_src, plug_ins_dir):
    """Zwraca: 'brak', 'aktualna', 'nieaktualna' albo 'brak_zrodla'."""
    src = os.path.join(ROOT, rel_src)
    src_files = _pliki_py(src)
    if not src_files:
        return "brak_zrodla"
    dst = os.path.join(plug_ins_dir, wid)
    if not os.path.isdir(dst):
        return "brak"
    for f in src_files:
        dp = os.path.join(dst, f)
        if not os.path.isfile(dp):
            return "nieaktualna"
        if _hash_pliku(os.path.join(src, f)) != _hash_pliku(dp):
            return "nieaktualna"
    return "aktualna"


def _nadaj_wykonywalnosc(sciezka):
    if os.name == "nt":
        return
    try:
        st = os.stat(sciezka)
        os.chmod(sciezka, st.st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    except OSError:
        pass


def instaluj_wspolne(plug_ins_dir):
    src_file = os.path.join(WSPOLNE_SRC, "gimp_pomoc.py")
    if not os.path.isfile(src_file):
        return False
    dst_dir = os.path.join(plug_ins_dir, "wspolne")
    os.makedirs(dst_dir, exist_ok=True)
    shutil.copy2(src_file, os.path.join(dst_dir, "gimp_pomoc.py"))
    return True


def instaluj_wtyczki(wybrane, cele):
    """Instaluje listę wpisów z WTYCZKI do wszystkich katalogów w `cele`."""
    potrzebuje_wspolne = any(w[3] for w in wybrane)
    for cel in cele:
        os.makedirs(cel, exist_ok=True)
        print(f"\nKatalog docelowy: {cel}")
        if potrzebuje_wspolne:
            if instaluj_wspolne(cel):
                print("  [+] wspolne/gimp_pomoc.py")
        for wid, rel_src, nazwa, _wsp, _opt in wybrane:
            src = os.path.join(ROOT, rel_src)
            pliki = _pliki_py(src)
            if not pliki:
                print(f"  [!] Pominięto {wid} (brak plików w {src})")
                continue
            dst = os.path.join(cel, wid)
            os.makedirs(dst, exist_ok=True)
            for f in pliki:
                dp = os.path.join(dst, f)
                shutil.copy2(os.path.join(src, f), dp)
                if f == wid + ".py":
                    _nadaj_wykonywalnosc(dp)
            print(f"  [+] {wid} — {nazwa}")


def odinstaluj_wtyczki(wybrane, cele):
    """Usuwa wskazane wtyczki z `cele`. Jeśli żadna wtyczka korzystająca z
    `wspolne` nie pozostaje zainstalowana, usuwa także `wspolne`."""
    ids = {w[0] for w in wybrane}
    for cel in cele:
        print(f"\nKatalog docelowy: {cel}")
        for wid, _rel, nazwa, _wsp, _opt in wybrane:
            dst = os.path.join(cel, wid)
            if os.path.isdir(dst):
                shutil.rmtree(dst, ignore_errors=True)
                print(f"  [-] Usunięto: {wid} — {nazwa}")
            else:
                print(f"  [ ] Nie była zainstalowana: {wid}")

        # sprawdź, czy jeszcze jakaś nasza wtyczka używa wspolne
        zostaly_wspolne = any(
            os.path.isdir(os.path.join(cel, w[0]))
            for w in WTYCZKI
            if w[3] and w[0] not in ids
        )
        dst_wsp = os.path.join(cel, "wspolne")
        if not zostaly_wspolne and os.path.isdir(dst_wsp):
            shutil.rmtree(dst_wsp, ignore_errors=True)
            print("  [-] Usunięto: wspolne")


# --------------------------------------------------------------------------
#  Diagnostyka narzędzi opcjonalnych
# --------------------------------------------------------------------------

def sprawdz_narzedzia():
    import subprocess
    print("\nOpcjonalne narzędzia zewnętrzne (dla wtyczek AI / OCR):")

    if os.name == "nt":
        venv_py = os.path.expandvars(r"%LOCALAPPDATA%\WtyczkiGimp\venv\Scripts\python.exe")
    else:
        venv_py = os.path.expanduser("~/.local/share/WtyczkiGimp/venv/bin/python")
    ma_venv = os.path.isfile(venv_py)
    if ma_venv:
        print(f"  [OK] Środowisko AI (venv): {venv_py}")

    def _check_pkg(mod):
        if ma_venv:
            try:
                r = subprocess.run(
                    [venv_py, "-c", f"import importlib.util, sys; sys.exit(0 if importlib.util.find_spec({mod!r}) else 1)"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15
                )
                if r.returncode == 0:
                    return True
            except Exception:
                pass
        try:
            import importlib.util
            return importlib.util.find_spec(mod) is not None
        except Exception:
            return False

    # rembg
    if _check_pkg("rembg"):
        print("  [OK] rembg (Python) — tryb AI w 'usuwanie-tla' gotowy")
    else:
        print('  [--] rembg — brak (opcjonalne, wtyczka ma tryb offline). Instalacja: pip install "rembg[cpu]"')

    # SAM
    if _check_pkg("ultralytics") or _check_pkg("segment_anything"):
        print("  [OK] ultralytics / segment_anything — tryb AI w 'automatyczne-zaznaczanie' gotowy")
    else:
        print("  [--] SAM (ultralytics) — brak (opcjonalne, wtyczka ma tryb offline). Instalacja: pip install ultralytics")

    # Real-ESRGAN
    esrgan = shutil.which("realesrgan-ncnn-vulkan") or shutil.which("realesrgan-ncnn-vulkan.exe")
    if not esrgan and os.name == "nt":
        for pat in (
            r"%LOCALAPPDATA%\realesrgan*\realesrgan-ncnn-vulkan.exe",
            r"C:\Tools\realesrgan*\realesrgan-ncnn-vulkan.exe",
            r"%ProgramFiles%\realesrgan*\realesrgan-ncnn-vulkan.exe",
        ):
            hits = glob.glob(os.path.expandvars(pat))
            if hits:
                esrgan = hits[0]
                break
    if esrgan:
        print(f"  [OK] Real-ESRGAN: {esrgan}")
    else:
        print("  [--] realesrgan-ncnn-vulkan — brak (opcjonalne, wtyczka ma tryb NoHalo). Pobranie: https://github.com/xinntao/Real-ESRGAN/releases")

    # Tesseract
    tess = shutil.which("tesseract") or shutil.which("tesseract.exe")
    if not tess and os.name == "nt":
        for cand in (
            r"C:\Program Files\Tesseract-OCR\tesseract.exe",
            r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe"),
        ):
            if os.path.isfile(cand):
                tess = cand
                break
    if tess:
        print(f"  [OK] Tesseract OCR: {tess}")
    else:
        if os.name == "nt":
            hint = "winget install UB-Mannheim.TesseractOCR"
        else:
            hint = "sudo apt install tesseract-ocr tesseract-ocr-pol"
        print(f"  [--] Tesseract OCR — brak (wymagany przez 'zdjecie-na-tekst'). Instalacja: {hint}")


# --------------------------------------------------------------------------
#  Wyświetlanie i wybór
# --------------------------------------------------------------------------

ETYKIETY_STATUSU = {
    "aktualna": "zainstalowana",
    "nieaktualna": "do aktualizacji",
    "brak": "brak",
    "brak_zrodla": "brak źródła",
}


def pokaz_status(cele):
    print("\nWykryte katalogi wtyczek GIMP 3.x:")
    for c in cele:
        print(f"  - {c}")
    glowny = cele[0]
    print("\nLista wtyczek:")
    for idx, (wid, rel_src, nazwa, _wsp, opt) in enumerate(WTYCZKI, 1):
        st = status_wtyczki(wid, rel_src, glowny)
        tag = ETYKIETY_STATUSU.get(st, st)
        extra = f" [opcjonalnie: {opt}]" if opt else ""
        print(f"  {idx:2d}. [{tag:15s}] {wid:25s} — {nazwa}{extra}")


def parsuj_wybor(tekst, maks):
    """Parsuje zapis typu '1,3,5-8' -> posortowana lista indeksów 0-based."""
    wynik = set()
    for czesc in tekst.replace(";", ",").split(","):
        czesc = czesc.strip()
        if not czesc:
            continue
        if "-" in czesc:
            a, b = czesc.split("-", 1)
            ia, ib = int(a.strip()), int(b.strip())
            for i in range(min(ia, ib), max(ia, ib) + 1):
                if 1 <= i <= maks:
                    wynik.add(i - 1)
        else:
            i = int(czesc)
            if 1 <= i <= maks:
                wynik.add(i - 1)
    return sorted(wynik)


def menu_interaktywne(cele):
    print("=" * 68)
    print("  Instalator wtyczek WtyczkiGimp dla GIMP 3.x")
    print("=" * 68)
    pokaz_status(cele)

    print("\nCo chcesz zrobić?")
    print("  [1] Zainstaluj / zaktualizuj WSZYSTKIE wtyczki (domyślne)")
    print("  [2] Wybierz wtyczki do zainstalowania / aktualizacji")
    print("  [3] Odinstaluj wybrane wtyczki")
    print("  [4] Odinstaluj WSZYSTKIE wtyczki z tego repozytorium")
    print("  [5] Sprawdź opcjonalne narzędzia zewnętrzne (AI / OCR)")
    print("  [0] Wyjdź")

    try:
        wybor = input("\nWybór [1]: ").strip() or "1"
    except EOFError:
        wybor = "1"

    if wybor == "0":
        return 0
    if wybor == "1":
        instaluj_wtyczki(WTYCZKI, cele)
        print("\nGotowe! Uruchom ponownie GIMP-a 3.x, aby załadować wtyczki.")
        return 0
    if wybor == "2":
        try:
            numery = input("Podaj numery wtyczek (np. 1,3,6-10): ").strip()
            idx = parsuj_wybor(numery, len(WTYCZKI))
        except (ValueError, EOFError):
            print("Nieprawidłowy wybór.")
            return 1
        if not idx:
            print("Nie wybrano żadnej wtyczki.")
            return 0
        instaluj_wtyczki([WTYCZKI[i] for i in idx], cele)
        print("\nGotowe! Uruchom ponownie GIMP-a 3.x.")
        return 0
    if wybor == "3":
        try:
            numery = input("Podaj numery wtyczek do usunięcia (np. 2,4): ").strip()
            idx = parsuj_wybor(numery, len(WTYCZKI))
        except (ValueError, EOFError):
            print("Nieprawidłowy wybór.")
            return 1
        if not idx:
            print("Nie wybrano żadnej wtyczki.")
            return 0
        odinstaluj_wtyczki([WTYCZKI[i] for i in idx], cele)
        print("\nUsunięto wybrane wtyczki. Uruchom ponownie GIMP-a 3.x.")
        return 0
    if wybor == "4":
        odinstaluj_wtyczki(WTYCZKI, cele)
        print("\nUsunięto wszystkie wtyczki z tego repozytorium.")
        return 0
    if wybor == "5":
        sprawdz_narzedzia()
        return 0

    print("Nieznana opcja.")
    return 1


# --------------------------------------------------------------------------
#  CLI
# --------------------------------------------------------------------------

def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Spójny instalator wszystkich wtyczek WtyczkiGimp dla GIMP 3.x"
    )
    parser.add_argument("--wszystkie", "--all", action="store_true",
                        help="Zainstaluj/zaktualizuj wszystkie wtyczki bez pytań")
    parser.add_argument("--odinstaluj", "--uninstall", action="store_true",
                        help="Odinstaluj wszystkie (lub wskazane przez --tylko) wtyczki")
    parser.add_argument("--tylko", "--only", metavar="LISTA",
                        help="Nazwy katalogów wtyczek oddzielone przecinkami (np. halftone,mozaika)")
    parser.add_argument("--status", action="store_true",
                        help="Pokaż status wtyczek i opcjonalnych narzędzi zewnętrznych")
    parser.add_argument("--cel", "--target", metavar="KATALOG",
                        help="Własny katalog docelowy plug-ins zamiast autodetekcji")
    parser.add_argument("--bez-pauzy", "--no-pause", action="store_true",
                        help="Nie czekaj na naciśnięcie Enter po zakończeniu")
    args = parser.parse_args(argv)

    if args.cel:
        cele = [os.path.abspath(os.path.expanduser(args.cel))]
    else:
        cele = wykryj_katalogi_wtyczek()
        if not cele:
            print("Nie znaleziono profilu GIMP 3.x.")
            print("Uruchom GIMP-a 3.x raz i zamknij go, albo wskaż katalog ręcznie: --cel <ścieżka>")
            return 1

    if args.status:
        pokaz_status(cele)
        sprawdz_narzedzia()
        return 0

    wybrane = list(WTYCZKI)
    if args.tylko:
        szukane = [s.strip() for s in args.tylko.split(",") if s.strip()]
        mapa = {w[0]: w for w in WTYCZKI}
        nieznane = [s for s in szukane if s not in mapa]
        if nieznane:
            print("Nieznane wtyczki:", ", ".join(nieznane))
            print("Dostępne:", ", ".join(mapa.keys()))
            return 1
        wybrane = [mapa[s] for s in szukane]

    if args.odinstaluj:
        odinstaluj_wtyczki(wybrane, cele)
        print("\nGotowe! Uruchom ponownie GIMP-a 3.x.")
        return 0

    if args.wszystkie or args.tylko:
        instaluj_wtyczki(wybrane, cele)
        print("\nGotowe! Uruchom ponownie GIMP-a 3.x.")
        return 0

    return menu_interaktywne(cele)


if __name__ == "__main__":
    kod = main()
    # Pauza tylko przy uruchomieniu interaktywnym (np. dwuklik na Windows), bez --bez-pauzy
    if (os.name == "nt" and "--bez-pauzy" not in sys.argv and "--no-pause" not in sys.argv
            and sys.stdin is not None and sys.stdin.isatty() and len(sys.argv) == 1):
        try:
            input("\nNaciśnij Enter, aby zamknąć...")
        except EOFError:
            pass
    sys.exit(kod)
