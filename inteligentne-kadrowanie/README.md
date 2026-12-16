# Inteligentne kadrowanie

Wtyczka do GIMP 3.x dobierająca optymalny kadr o wybranych proporcjach (media społecznościowe, fotografia, kino lub własne). W trybie automatycznym analizuje mapę energii obrazu (gradient krawędzi, nasycenie kolorów oraz lekką preferencję centrum i punktów trójpodziału) na zmniejszonej kopii.

## Wymagania

- GIMP 3.x (działa na wbudowanym Pythonie — brak zewnętrznych zależności).
- Wspólny moduł `wspolne/gimp_pomoc.py` w katalogu wtyczek.

## Instalacja

Skopiuj foldery `wspolne` oraz `inteligentne-kadrowanie` do katalogu wtyczek GIMP-a (np. `%APPDATA%\GIMP\3.2\plug-ins\` na Windows albo użyj skryptu `zainstaluj.bat` z katalogu repozytorium). Na Linux/macOS nadaj prawo wykonywania: `chmod +x inteligentne-kadrowanie.py`.

## Użycie

Menu: **Obraz › Inteligentne kadrowanie...**

| Opcja | Opis |
|---|---|
| **Proporcje** | Gotowe formaty: `1:1` (Instagram kwadrat), `4:5` (Instagram pion), `16:9` (YouTube / HD), `9:16` (Reels / TikTok / Shorts), `3:2` (fotografia), `4:3`, `21:9` (kinowe) lub *Własne proporcje*. |
| **Własna szerokość / wysokość** | Proporcje używane po wybraniu opcji *Własne proporcje*. |
| **Pozycjonowanie** | *Automatycznie* (szuka najciekawszego obszaru), *Środek*, *Góra / lewo*, *Dół / prawo* albo *Przesunięcie ręczne*. |
| **Przesunięcie ręczne [%]** | Położenie kadru w trybie ręcznym: `-100%` = góra/lewo, `0%` = środek, `+100%` = dół/prawo. |
| **Akcja** | *Dodaj prowadnice kadru*, *Ustaw zaznaczenie prostokątne*, *Przytnij bieżący obraz* lub *Utwórz nowy obraz z kadrem*. |
| **Prowadnice kompozycji** | Opcjonalna siatka pomocnicza wewnątrz kadru: *Brak*, *Trójpodział* lub *Złoty podział*. |
| **Usuń stare prowadnice** | Usuwa istniejące prowadnice przed dodaniem nowych. |
| **Docelowy dłuższy bok [px]** | Opcjonalne przeskalowanie wyniku (`0` = bez skalowania); działa dla akcji *Przytnij* i *Nowy obraz*. |

## Wskazówki

- Domyślna akcja **Dodaj prowadnice kadru** nie modyfikuje obrazu — pozwala szybko sprawdzić proponowany kadr przed przycięciem.
- Akcja **Utwórz nowy obraz z kadrem** wraz z opcją **Docelowy dłuższy bok** (np. `1080` lub `1920`) ułatwia przygotowanie serii formatów z jednego projektu bez naruszania oryginału.
