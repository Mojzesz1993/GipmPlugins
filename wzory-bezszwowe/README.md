# Wzór bezszwowy

Wtyczka do GIMP 3.x zamieniająca obraz lub aktywną warstwę w bezszwowy kafelek (seamless tile), który można powtarzać bez widocznych łączeń. Wynik trafia na nową warstwę (bez niszczenia oryginału), może zostać obejrzany w podglądzie siatki 2×2 lub 3×3 oraz zapisany bezpośrednio jako wzór GIMP-a.

## Wymagania

- GIMP 3.x (działa na wbudowanym Pythonie i bibliotece `pycairo` — brak zewnętrznych zależności).
- Wspólny moduł `wspolne/gimp_pomoc.py` w katalogu wtyczek.

## Instalacja

Skopiuj foldery `wspolne` oraz `wzory-bezszwowe` do katalogu wtyczek GIMP-a (np. `%APPDATA%\GIMP\3.2\plug-ins\` na Windows albo użyj skryptu `zainstaluj.bat` z katalogu repozytorium). Na Linux/macOS nadaj prawo wykonywania: `chmod +x wzory-bezszwowe.py`.

## Użycie

Menu: **Filtry › Odwzorowania › Wzór bezszwowy...**

| Opcja | Opis |
|---|---|
| **Źródło** | *Widoczny obraz* (wszystkie widoczne warstwy) lub *Aktywna warstwa*. |
| **Metoda** | *Przesunięcie (W/2, H/2) i wtopienie szwów*, *Odbicie lustrzane 2×2*, *Odbicie lustrzane w poziomie*, *Odbicie lustrzane w pionie* albo *Wtapianie krawędzi (tekstury)*. |
| **Szerokość strefy przejścia [%]** | Zakres `5–45%` (domyślnie `25%`). Określa szerokość płynnego, kosinusowego wtapiania dla metod *Przesunięcie* oraz *Wtapianie krawędzi*. |
| **Zachowaj oryginalny rozmiar przy odbiciu** | Włączone — utrzymuje wymiary `W×H`; wyłączone — powiększa kafelek 2× w osi odbicia (i dopasowuje płótno). |
| **Podgląd powtarzalności** | *Brak*, *Podgląd 2×2* lub *Podgląd 3×3* — otwiera nowy obraz z powtórzonym kafelkiem do szybkiej oceny szwów. |
| **Zapisz jako wzór GIMP-a** | Zapisuje wynikowy kafelek jako plik PNG w katalogu `patterns` GIMP-a i odświeża listę wzorów. |
| **Nazwa wzoru** | Nazwa pliku zapisywanego w katalogu wzorów GIMP-a. |

## Wskazówki

- Dla nieregularnych tekstur organicznych (trawa, kamień, tkanina, drewno) najlepiej sprawdzają się metody **Przesunięcie** lub **Wtapianie krawędzi** ze strefą przejścia 20–30%.
- Dla wzorów geometrycznych lub abstrakcyjnych użyj **Odbicia lustrzanego 2×2** — tworzy idealnie symetryczny, całkowicie bezszwowy kafelek.
- Włącz **Podgląd 2×2** lub **3×3**, aby od razu zweryfikować, czy w powtarzanej teksturze nie widać powtarzających się plam lub granic.
