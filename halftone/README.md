# Halftone (raster druku)

Wtyczka do GIMP 3.x zamieniająca obraz na raster drukarski z kropek lub linii, których wielkość zależy od jasności pikseli. Wynik trafia na nową warstwę (lub grupę warstw CMYK) i opcjonalnie może zostać zapisany wektorowo jako SVG lub PDF (np. do sitodruku, druku lub cięcia/grawerowania).

## Wymagania

- GIMP 3.x (działa na wbudowanym Pythonie i bibliotece `pycairo` — brak zewnętrznych zależności).
- Wspólny moduł `wspolne/gimp_pomoc.py` w katalogu wtyczek.

## Instalacja

Skopiuj foldery `wspolne` oraz `halftone` do katalogu wtyczek GIMP-a (np. `%APPDATA%\GIMP\3.2\plug-ins\` na Windows albo użyj głównego skryptu `zainstaluj.bat` z katalogu repozytorium). Na Linux/macOS nadaj prawo wykonywania: `chmod +x halftone.py`.

## Użycie

Menu: **Filtry › Artystyczne › Halftone (raster druku)...**

| Opcja | Opis |
|---|---|
| **Źródło** | *Widoczny obraz* (wszystkie widoczne warstwy) lub *Aktywna warstwa*. |
| **Tryb** | *Jeden kolor* (farba na papierze), *Kropki w kolorach oryginału*, lub *CMYK* (4 warstwy w trybie mnożenia z klasycznymi kątami 15°, 75°, 0°, 45°). |
| **Kształt** | Koło, kwadrat, romb, elipsa lub linia. |
| **Wielkość komórki [px]** | Odległość między środkami kolejnych punktów rastra. |
| **Kąt [°]** | Obrót siatki (w trybie CMYK kąt kanału czarnego K; pozostałe są przesunięte względem niego). |
| **Gamma** | Poniżej 1 — jaśniej (mniejsze kropki), powyżej 1 — ciemniej. |
| **Odwróć** | Zamienia jasne i ciemne tony (duże kropki w jasnych miejscach). |
| **Kolor farby / Kolor papieru** | Kolor punktów (tryb jednego koloru) oraz tła. |
| **Wypełnij tło kolorem papieru** | Wyłączenie zostawia przezroczyste tło (same kropki). |
| **Eksport wektorowy / Plik eksportu** | Zapisuje raster jako wektorowy plik SVG lub PDF w rozmiarze fizycznym zgodnym z DPI obrazu. |

## Wskazówki

- Do grawerowania laserowego dobrze sprawdza się tryb **Jeden kolor**, kształt **Koło** lub **Linia**, komórka 6–12 px oraz eksport do **SVG**.
- W trybie **CMYK** każda separacja jest osobną warstwą w grupie `Halftone CMYK` — możesz regulować ich krycie albo ukryć wybrany kanał.
