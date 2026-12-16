# Stippling (kropkowanie) — wtyczka do GIMP 3.x

Zamienia obraz na tysiące punktów (kropek) o zagęszczeniu — i opcjonalnie wielkości — zależnym od jasności. Daje klasyczny efekt rysunku tuszem (stippling) oraz czysty wektorowy rysunek gotowy pod grawerowanie laserowe lub ploter piórkowy.

Wynik trafia na nową warstwę (oryginał pozostaje nietknięty) i może zostać wyeksportowany bezpośrednio do pliku **SVG** lub **PDF**.

## Wymagania

- GIMP 3.0 lub nowszy (testowane w GIMP 3.2 z wbudowanym Pythonem i `pycairo`).
- Brak dodatkowych zależności.

## Instalacja

1. Skopiuj foldery `stippling` oraz `wspolne` do katalogu wtyczek GIMP-a:
   - Windows: `%APPDATA%\GIMP\3.0\plug-ins\`
   - Linux: `~/.config/GIMP/3.0/plug-ins/`
   - macOS: `~/Library/Application Support/GIMP/3.0/plug-ins/`
2. Na systemach Linux/macOS nadaj plikowi `stippling/stippling.py` uprawnienia wykonywania (`chmod +x`).
3. Uruchom ponownie GIMP-a.

## Menu

**Filtry → Artystyczne → Stippling (kropkowanie)...**
(`<Image>/Filters/Artistic`)

Nazwa procedury PDB: `plug-in-pl-stippling`.

## Opcje

| Opcja | Opis | Domyślnie |
|---|---|---|
| **Źródło** (`source`) | `Widoczny obraz` (spłaszczona kopia) lub `Aktywna warstwa`. | `visible` |
| **Metoda** (`method`) | `weighted` — ważone próbkowanie z relaksacją odpychającą na siatce 2D (organiczny efekt blue-noise, kropki nie nachodzą na siebie); `dither` — dithering Floyd-Steinberg zamieniony na kropki o stałym promieniu (bardzo szybki, świetny pod laser); `random` — szybkie ważone losowanie bez relaksacji. | `weighted` |
| **Liczba kropek** (`dot-count`) | Docelowa liczba punktów (200–60000). Dla `dither` określa gęstość siatki ditheringu. | `6000` |
| **Min. promień kropki [px]** (`min-radius`) | Minimalny promień kropki (0.3–20.0). W metodzie `dither` to stały promień wszystkich kropek. | `1.2` |
| **Maks. promień kropki [px]** (`max-radius`) | Maksymalny promień kropki (0.3–30.0). Gdy równy minimalnemu — wszystkie kropki są jednakowe (idealne pod laser). Gdy większy — ciemniejsze miejsca otrzymują większe kropki. | `2.5` |
| **Kroki relaksacji** (`relax-steps`) | Liczba iteracji odpychania kropek dla metody `weighted` (0–10). | `3` |
| **Gamma** (`gamma`) | Korekcja tonów (0.2–4.0). Wartości > 1 przyciemniają półtony (więcej kropek), < 1 rozjaśniają. | `1.2` |
| **Odwróć jasność** (`invert`) | Umieszcza kropki w jasnych partiach obrazu (np. jasny tusz na czarnym tle). | `False` |
| **Tryb koloru** (`color-mode`) | `mono` — jeden kolor tuszu; `color` — każda kropka pobiera kolor z oryginału. | `mono` |
| **Kolor tuszu** (`ink-color`) | Kolor kropek w trybie `mono`. | Czarny |
| **Kolor papieru** (`paper-color`) | Kolor tła warstwy i eksportu. | Biały |
| **Wypełnij tło kolorem papieru** (`fill-paper`) | Gdy wyłączone — kropki powstają na przezroczystej warstwie. | `True` |
| **Ziarno losowości** (`seed`) | Liczba 0–99999 zapewniająca powtarzalność rozkładu kropek. | `42` |
| **Eksport wektorowy** (`export`) | `none` / `svg` / `pdf`. | `none` |
| **Plik eksportu** (`export-file`) | Ścieżka docelowego pliku SVG lub PDF. | `<obraz>-stippling.svg` |

## Wskazówki

- **Pod grawerowanie laserowe**: wybierz metodę `dither` (lub `weighted` z `min-radius` równym `max-radius`), włącz eksport do `SVG` i wyłącz wypełnianie tła (`fill-paper`), aby w pliku wektorowym znalazły się wyłącznie kółka.
- **Efekt rysunku piórkiem / tuszem**: metoda `weighted`, 8000–20000 kropek, 3–5 kroków relaksacji, `min-radius = 0.8`, `max-radius = 2.2`, `gamma = 1.3`.
- **Portrety**: dobrze działa zwiększenie kontrastu oryginału przed uruchomieniem wtyczki.
