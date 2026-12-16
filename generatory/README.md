# Generatory (QR, kody, siatki, kalendarz) — wtyczka do GIMP 3.x

Zestaw generatorów graficznych i technicznych rysowanych w pełni wektorowo (`pycairo`), bez żadnych zewnętrznych bibliotek:

- **Kod QR** — czysta implementacja zgodna z ISO/IEC 18004 (wersje 1–10, tryb bajtowy UTF-8, korekcja błędów L/M/Q/H z wielomianami Reed-Solomon w GF(256), automatyczny wybór najlepszej maski, cicha strefa 4 moduły).
- **Kod kreskowy Code 128B** — pełna tabela 107 wzorców, suma kontrolna mod 103, podpis pod kodem.
- **Kod kreskowy EAN-13** — przyjmuje 12 lub 13 cyfr (automatycznie wylicza lub weryfikuje cyfrę kontrolną), kodowanie L/G/R, przedłużone strażniki i układ cyfr.
- **Siatki** — kwadratowa / papier milimetrowy (co 5. linia główna), izometryczna (30°/150°/pionowe), sześciokątna oraz kropkowa (*bullet journal*).
- **Kalendarz miesięczny po polsku** — nazwy miesięcy i dni tygodnia (`Pn`–`Nd`), wyróżnione soboty i niedziele.
- **Wzór geometryczny (gilosz / rozeta)** — wielowarstwowe krzywe parametryczne (hipotrochoida).

Wtyczka działa zarówno na otwartym obrazie (dodaje nową warstwę o wymiarach obrazu), jak i bez żadnego otwartego obrazu (tworzy nowy dokument o wymiarach `width × height`). Każdy generator można wyeksportować wektorowo do **SVG** lub **PDF**.

## Wymagania

- GIMP 3.0 lub nowszy (testowane w GIMP 3.2 z wbudowanym Pythonem i `pycairo`).
- Brak dodatkowych zależności.

## Instalacja

1. Skopiuj foldery `generatory` oraz `wspolne` do katalogu wtyczek GIMP-a:
   - Windows: `%APPDATA%\GIMP\3.0\plug-ins\`
   - Linux: `~/.config/GIMP/3.0/plug-ins/`
   - macOS: `~/Library/Application Support/GIMP/3.0/plug-ins/`
2. Na systemach Linux/macOS nadaj plikowi `generatory/generatory.py` uprawnienia wykonywania (`chmod +x`).
3. Uruchom ponownie GIMP-a.

## Menu

**Filtry → Renderowanie → Generatory (QR, kody, siatki, kalendarz)...**
(`<Image>/Filters/Render`)

Nazwa procedury PDB: `plug-in-pl-generatory`.

## Opcje

| Opcja | Opis | Domyślnie |
|---|---|---|
| **Typ generatora** (`type`) | `qr`, `code128`, `ean13`, `grid-square`, `grid-iso`, `grid-hex`, `grid-dots`, `calendar`, `guilloche`. | `qr` |
| **Treść** (`text`) | Tekst UTF-8 dla QR, znaki ASCII (32–126) dla Code 128B lub 12–13 cyfr dla EAN-13. | `"https://gimp.org"` |
| **Korekcja błędów QR** (`qr-ec`) | Poziom korekcji błędów kodu QR: `L` (7%), `M` (15%), `Q` (25%), `H` (30%). | `M` |
| **Oczko siatki / gęstość [px]** (`step`) | Rozmiar komórki siatki (4–500 px) lub gęstość wstęg gilosza. | `32.0` |
| **Grubość linii [px]** (`line-width`) | Grubość linii dla siatek, kalendarza i gilosza (0.2–20 px). | `1.0` |
| **Rok** (`year`) | Rok kalendarza (1970–2100). | `2026` |
| **Miesiąc** (`month`) | Miesiąc kalendarza (1–12). | `12` |
| **Gilosz — parametr 1** (`param1`) | Liczba płatków / parametr *p* hipotrochoidy (1–100). | `7` |
| **Gilosz — parametr 2** (`param2`) | Drugi parametr *q* hipotrochoidy (1–100). | `3` |
| **Szerokość nowego obrazu [px]** (`width`) | Używana, gdy wtyczka jest uruchamiana bez otwartego obrazu (64–8192). | `800` |
| **Wysokość nowego obrazu [px]** (`height`) | Używana, gdy wtyczka jest uruchamiana bez otwartego obrazu (64–8192). | `800` |
| **Kolor rysunku** (`fg-color`) | Główny kolor kodu, linii, cyfr lub wzoru. | Czarny |
| **Kolor tła** (`bg-color`) | Kolor wypełnienia tła. | Biały |
| **Wypełnij tło** (`fill-bg`) | Wyłączone — generuje rysunek na przezroczystej warstwie. | `True` |
| **Eksport wektorowy** (`export`) | `none` / `svg` / `pdf`. | `none` |
| **Plik eksportu** (`export-file`) | Ścieżka docelowego pliku SVG lub PDF. | `<obraz>-generator.svg` |

## Wskazówki

- **Kod QR do druku**: ustaw eksport na `SVG` lub `PDF`, aby uzyskać idealnie ostre krawędzie w dowolnej skali. Dla kodów z logo na środku wybierz korekcję `H` (30%).
- **EAN-13**: wystarczy wpisać pierwsze 12 cyfr — 13. cyfra kontrolna zostanie obliczona automatycznie. Jeśli wpiszesz 13 cyfr, wtyczka sprawdzi ich poprawność.
- **Siatki jako warstwa pomocnicza**: wyłącz `Wypełnij tło` i ustaw półprzezroczysty kolor lub obniż krycie utworzonej warstwy.
