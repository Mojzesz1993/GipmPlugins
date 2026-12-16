# ASCII-art

Wtyczka do GIMP 3.x zamieniająca obraz na grafikę ze znaków ASCII lub bloków Unicode. Renderuje warstwę graficzną dopasowaną 1:1 do rozmiaru obrazu (przez `pycairo`, z obsługą kolorów na każdy znak), opcjonalnie tworzy edytowalną warstwę tekstową oraz eksportuje wynik do czystego pliku `.txt` lub kolorowego `.html`.

## Wymagania

- GIMP 3.x (działa na wbudowanym Pythonie i bibliotece `pycairo` — brak zewnętrznych zależności).
- Wspólny moduł `wspolne/gimp_pomoc.py` w katalogu wtyczek.

## Instalacja

Skopiuj foldery `wspolne` oraz `ascii-art` do katalogu wtyczek GIMP-a (np. `%APPDATA%\GIMP\3.2\plug-ins\` na Windows albo użyj głównego skryptu `zainstaluj.bat` z katalogu repozytorium). Na Linux/macOS nadaj prawo wykonywania: `chmod +x ascii-art.py`.

## Użycie

Menu: **Filtry › Artystyczne › ASCII-art...**

| Opcja | Opis |
|---|---|
| **Źródło** | *Widoczny obraz* (wszystkie widoczne warstwy) lub *Aktywna warstwa*. |
| **Zestaw znaków** | Gotowa paleta: *Klasyczny* (`@%#*+=-:. `), *Szczegółowy* (70 znaków), *Bloki Unicode* (`█▓▒░ `), *Prosty* (`#*+-. `), *Binarny* (`01 `) albo *Własny zestaw znaków*. |
| **Własne znaki** | Ciąg znaków od najciemniejszego do najjaśniejszego (używany, gdy wybrano *Własny zestaw znaków*). |
| **Szerokość [znaki]** | Liczba znaków w jednym wierszu (16–300, domyślnie 100). Liczba wierszy wyliczana jest automatycznie. |
| **Proporcja znaku (szer./wys.)** | Stosunek szerokości do wysokości znaku (0,3–1,0, domyślnie 0,55) — zapobiega rozciągnięciu obrazu w pionie. |
| **Gamma** | Korekcja jasności (poniżej 1 — jaśniej, powyżej 1 — ciemniej). |
| **Odwróć jasność** | Odwraca przypisanie znaków do jasności (przydatne przy jasnych znakach na ciemnym tle). |
| **Tryb kolorów** | *Jeden kolor znaków*, *Kolor z oryginału* lub *Matrix* (zielony terminal na czarnym tle). |
| **Kolor znaków / Kolor tła** | Kolory używane w trybie jednego koloru i przy wypełnieniu tła. |
| **Wypełnij tło** | Wyłączenie pozostawia przezroczyste tło pod znakami. |
| **Dodaj warstwę tekstową** | Tworzy dodatkową, początkowo ukrytą, edytowalną warstwę tekstową GIMP-a z czcionką `Monospace` (nie zakrywa kolorowej warstwy graficznej). |
| **Eksport do pliku / Plik eksportu** | Zapisuje wynik jako czysty plik tekstowy (`.txt`) lub samodzielną stronę HTML z kolorami inline (`.html`). |

## Wskazówki

- W trybie **Matrix** jasne obszary zdjęcia automatycznie otrzymują gęstsze i jaśniejsze zielone znaki na ciemnym tle (zaznaczenie *Odwróć jasność* odwraca ten efekt).
- Zestaw **Bloki Unicode** w połączeniu z trybem **Kolor z oryginału** daje efekt stylizowanego mozaikowego piksel-artu z miękkimi przejściami.
- Przy eksporcie do **TXT** (do wklejenia w terminalu lub edytorze) użyj szerokości 80–120 znaków i proporcji ~0,5.
