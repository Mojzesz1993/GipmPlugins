# Usuwanie tła (AI / rembg + tryb offline)

Wtyczka do GIMP 3.x usuwająca tło z aktywnej warstwy. Działa w dwóch trybach:

1. **AI (`rembg`)** — korzysta z zewnętrznego interpretera Pythona z biblioteką `rembg` (modele `u2net`, `isnet`, `birefnet` i inne).
2. **Tryb wbudowany bez AI (`Szybkie usuwanie jednolitego tła`)** — działa od razu po instalacji, bez pobierania modeli i bez zewnętrznych pakietów. Próbkuje kolor tła z brzegów obrazu i usuwa tło algorytmem *flood-fill* (BFS) z miękkim wtapianiem krawędzi.

## Wymagania

- GIMP 3.0+ (przetestowane na GIMP 3.2).
- Moduł wspólny `wspolne/gimp_pomoc.py` w katalogu nadrzędnym wtyczki.
- **Opcjonalnie (dla trybu AI `rembg`):** zewnętrzny Python 3 (nie wbudowany Python GIMP-a) z pakietem `rembg`:
  ```bash
  pip install "rembg[cpu]"
  ```
  Dla kart graficznych NVIDIA z CUDA:
  ```bash
  pip install "rembg[gpu]"
  ```
  Przy pierwszym uruchomieniu wybranego modelu `rembg` automatycznie pobierze jego wagi do katalogu użytkownika (`~/.u2net`).

## Instalacja

Skopiuj katalogi `usuwanie-tla/` oraz `wspolne/` do folderu wtyczek GIMP-a (`Edycja → Preferencje → Katalogi → Wtyczki`). Na systemach Linux/macOS nadaj plikowi `usuwanie-tla.py` prawo wykonywania (`chmod +x usuwanie-tla.py`).

## Menu

`Warstwa → Przezroczystość → Usuń tło (AI / rembg)...`

## Opcje

| Opcja | Opis |
|-------|------|
| **Silnik** | `AI (rembg - zewnętrzny Python)` lub `Szybkie usuwanie jednolitego tła (bez AI)`. |
| **Model AI (rembg)** | Wybór modelu sieci neuronowej: `u2net` (uniwersalny), `u2netp` (szybki/lekki), `isnet-general-use` (dokładny), `isnet-anime` (ilustracje/anime), `silueta` (mały), `birefnet-general` (najwyższa jakość). |
| **Alpha matting** | Dokładniejsze wycinanie włosów, futra i półprzezroczystych krawędzi w `rembg` (wolniejsze). |
| **Tolerancja koloru (tryb bez AI)** | Maksymalna odległość koloru RGB od koloru tła przy brzegach (`5..150`, domyślnie `35`). |
| **Wtapianie krawędzi [px]** | Rozmycie Gaussa krawędzi maski (`0..20 px`, domyślnie `1.0`). |
| **Wynik** | `Maska aktywnej warstwy` (nieniszcząco — domyślnie), `Nowa warstwa bez tła` lub `Zaznaczenie obiektu`. |
| **Python z rembg (opcjonalnie)** | Ścieżka do `python.exe` / `python3` (np. ze środowiska `venv`). Pozostaw puste, aby wtyczka wykryła Pythona automatycznie. |

## Wskazówki

- Wybór **Maska aktywnej warstwy** pozwala łatwo poprawić krawędzie białym lub czarnym pędzlem bez utraty oryginalnych pikseli.
- Tryb **Szybkie usuwanie jednolitego tła (bez AI)** sprawdza się najlepiej dla zdjęć produktowych, logo, zrzutów ekranu i grafik na jednolitym lub lekko cieniowanym tle.
- Jeśli `rembg` jest zainstalowany w osobnym środowisku wirtualnym (`venv` / `conda`), wskaż bezpośrednio jego `python.exe` w polu *Python z rembg*.
