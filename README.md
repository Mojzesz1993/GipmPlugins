# Wtyczki do GIMP 3.x

Zbiór wtyczek w Pythonie dla **GIMP 3.x** (testowane na GIMP 3.2). Każda wtyczka znajduje się w osobnym katalogu z własną dokumentacją (`README.md`).

## Spis wtyczek

| Katalog | Menu w GIMP-ie | Opis | Wymagania opcjonalne |
|---|---|---|---|
| [WektoryWGimp](WektoryWGimp/README.md) | `Plik › Wektoryzuj i eksportuj...` | Wektoryzacja obrazu i eksport do SVG, PDF, EPS, DXF | brak |
| [inteligentne-kadrowanie](inteligentne-kadrowanie/README.md) | `Obraz › Inteligentne kadrowanie...` | Proporcje (1:1, 4:5, 16:9, 9:16 itd.), automatyczne szukanie kadru, prowadnice trójpodziału / złotego podziału | brak |
| [usuwanie-tla](usuwanie-tla/README.md) | `Warstwa › Przezroczystość › Usuń tło (AI / rembg)...` | Usuwanie tła przez AI (`rembg`) lub wbudowany tryb offline dla jednolitego tła | `rembg` (opcjonalnie) |
| [upscaling](upscaling/README.md) | `Obraz › Powiększ obraz (AI / Real-ESRGAN)...` | Powiększanie 2×/3×/4× przez Real-ESRGAN (Vulkan) lub wbudowane NoHalo + wyostrzanie | `realesrgan-ncnn-vulkan` (opcjonalnie) |
| [zdjecie-na-tekst](zdjecie-na-tekst/README.md) | `Filtry › Zdjęcie na tekst (OCR)...` | Rozpoznawanie tekstu (Tesseract OCR) do schowka, pliku `.txt` lub warstwy tekstowej | `tesseract` |
| [automatyczne-zaznaczanie](automatyczne-zaznaczanie/README.md) | `Zaznaczenie › Automatyczne zaznaczanie obiektu (SAM)...` | Zaznaczanie obiektu ze ścieżki, ramki lub punktu (SAM / MobileSAM / FastSAM lub tryb offline) | `ultralytics` / `segment-anything` (opcjonalnie) |
| [halftone](halftone/README.md) | `Filtry › Artystyczne › Halftone (raster druku)...` | Raster drukarski (koło, kwadrat, romb, elipsa, linia), tryb mono, kolor i 4-warstwowy CMYK + eksport SVG/PDF | brak |
| [ascii-art](ascii-art/README.md) | `Filtry › Artystyczne › ASCII-art...` | Zamiana obrazu na grafikę ze znaków ASCII/Unicode (mono, kolor, matrix) + eksport TXT/HTML | brak |
| [mozaika](mozaika/README.md) | `Filtry › Artystyczne › Mozaika...` | Mozaika z płytek (kwadrat, cegiełka, plaster miodu, trójkąty, Voronoi) z fugą, efektem 3D i eksportem SVG/PDF | brak |
| [stippling](stippling/README.md) | `Filtry › Artystyczne › Stippling (kropkowanie)...` | Kropkowanie (ważony rozkład z relaksacją lub dithering pod laser) + eksport SVG/PDF | brak |
| [wzory-bezszwowe](wzory-bezszwowe/README.md) | `Filtry › Odwzorowania › Wzór bezszwowy...` | Tworzenie kafelków bezszwowych (przesunięcie z wtapianiem, odbicie lustrzane, wtapianie krawędzi), podgląd 2×2/3×3 i zapis jako wzór GIMP-a | brak |
| [generatory](generatory/README.md) | `Filtry › Renderowanie › Generatory (QR, kody, siatki, kalendarz)...` | Kody QR (UTF-8), Code 128, EAN-13, siatki (kwadratowa, izometryczna, heksagonalna, kropkowa), kalendarz miesięczny PL, gilosz/rozeta + eksport SVG/PDF | brak |

## Instalacja (spójny instalator dla wszystkich 12 wtyczek)

Repozytorium zawiera wspólny instalator (`instalator.py`) z uruchamiaczami dla Windows (`zainstaluj.bat`) oraz Linux/macOS (`zainstaluj.sh`). Automatycznie wykrywa profile GIMP 3.x (Windows, Linux, Flatpak, Snap, macOS), instaluje lub aktualizuje wybrane wtyczki wraz z modułem `wspolne`, umożliwia ich odinstalowanie oraz sprawdza dostępność opcjonalnych narzędzi AI/OCR.

### Windows
Uruchom dwukrotnie **`zainstaluj.bat`** — otworzy się interaktywne menu ze statusem wszystkich 12 wtyczek (domyślny Enter instaluje/aktualizuje wszystkie). Jeśli na komputerze nie ma systemowego Pythona, `zainstaluj.bat` automatycznie przełączy się w tryb awaryjny i zainstaluje wszystkie wtyczki.

### Linux / macOS
```bash
chmod +x zainstaluj.sh
./zainstaluj.sh
```

### Przykłady z wiersza poleceń (CLI)
```bash
# Pokaż status wtyczek i opcjonalnych narzędzi AI/OCR
python instalator.py --status

# Zainstaluj/zaktualizuj wszystkie wtyczki bez pytań
python instalator.py --wszystkie

# Zainstaluj tylko wybrane wtyczki
python instalator.py --tylko halftone,mozaika,generatory

# Odinstaluj wybrane albo wszystkie wtyczki z tego repo
python instalator.py --odinstaluj --tylko ascii-art
python instalator.py --odinstaluj

# Własny katalog docelowy plug-ins
python instalator.py --wszystkie --cel "C:\sciezka\do\plug-ins"
```

### Ręczna instalacja pojedynczej wtyczki
1. Skopiuj katalog `wspolne` do folderu wtyczek GIMP-a (`Edycja › Preferencje › Katalogi › Wtyczki`).
2. Skopiuj wybrany katalog wtyczki (np. `halftone`) obok `wspolne`.
3. Na Linux/macOS nadaj głównemu plikowi `.py` prawo wykonywania (`chmod +x nazwa.py`).
4. Uruchom ponownie GIMP-a.
