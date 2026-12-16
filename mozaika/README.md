# Mozaika

Wtyczka do GIMP 3.x zamieniająca obraz na mozaikę z płytek w kolorach oryginału. Obsługuje 5 kształtów płytek (kwadraty, cegiełki, sześciokąty, trójkąty oraz nieregularne wielokąty Woronoja), regulowaną fugę, naturalną wariację koloru płytek, efekt 3D (wypukłe krawędzie) oraz eksport wektorowy do SVG i PDF.

## Wymagania

- GIMP 3.x (działa na wbudowanym Pythonie i bibliotece `pycairo` — brak zewnętrznych zależności).
- Wspólny moduł `wspolne/gimp_pomoc.py` w katalogu wtyczek.

## Instalacja

Skopiuj foldery `wspolne` oraz `mozaika` do katalogu wtyczek GIMP-a (np. `%APPDATA%\GIMP\3.2\plug-ins\` na Windows albo użyj głównego skryptu `zainstaluj.bat` z katalogu repozytorium). Na Linux/macOS nadaj prawo wykonywania: `chmod +x mozaika.py`.

## Użycie

Menu: **Filtry › Artystyczne › Mozaika...**

| Opcja | Opis |
|---|---|
| **Źródło** | *Widoczny obraz* (wszystkie widoczne warstwy) lub *Aktywna warstwa*. |
| **Kształt płytek** | *Kwadraty*, *Cegiełki* (przesunięte rzędy), *Sześciokąty* (plaster miodu), *Trójkąty* lub *Woronoj* (nieregularne wielokąty). |
| **Wielkość płytki [px]** | Średni rozmiar pojedynczej płytki (6–300 px, domyślnie 24 px). |
| **Grubość fugi [px]** | Szerokość spoiny między płytkami (0–20 px, domyślnie 2 px; 0 oznacza brak fugi). |
| **Kolor fugi** | Kolor spoiny między płytkami (domyślnie ciemnoszary). |
| **Wariacja koloru** | Lekka losowa zmiana jasności każdej płytki (0,0–0,3, domyślnie 0,05) dla naturalnego efektu. |
| **Efekt 3D (wypukłe krawędzie)** | Dodaje jasną górną/lewą i ciemną dolną/prawą krawędź na każdej płytce. |
| **Ziarno losowości** | Powtarzalne ziarno generatora losowego dla wariacji koloru oraz nieregularnych płytek Woronoja. |
| **Eksport wektorowy / Plik eksportu** | Zapisuje mozaikę wektorowo jako SVG lub PDF w rozmiarze fizycznym zgodnym z DPI obrazu. |

## Wskazówki

- Kształt **Woronoj** w połączeniu z efektem **3D** i delikatną wariacją koloru (0,05–0,10) dobrze imituje witraż lub ręcznie układaną mozaikę ceramiczną.
- Do efektu nowoczesnego *low-poly* wybierz kształt **Trójkąty**, ustaw **Grubość fugi** na `0` i wyłącz **Efekt 3D**.
- Pliki **SVG** i **PDF** są w pełni wektorowe — nadają się do druku wielkoformatowego lub cięcia ploterem.
