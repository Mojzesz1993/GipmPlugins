# Automatyczne zaznaczanie obiektu (SAM + tryb offline)

Wtyczka do GIMP 3.x zaznaczająca wskazany obiekt na obrazie. Działa w dwóch trybach:

1. **AI (`SAM / FastSAM / MobileSAM`)** — uruchamia zewnętrzny Python z biblioteką `ultralytics` lub `segment_anything` (Segment Anything Model).
2. **Tryb wbudowany bez AI (`Szybka segmentacja kolorem`)** — działa natychmiast bez instalacji bibliotek AI. Wykonuje adaptacyjny *region growing* od wskazanego punktu (lub środka ramki zaznaczenia z marginesem) oraz morfologiczne domykanie i wygładzanie maski.

## Wymagania

- GIMP 3.0+ (przetestowane na GIMP 3.2).
- Moduł wspólny `wspolne/gimp_pomoc.py` w katalogu nadrzędnym wtyczki.
- **Opcjonalnie (dla trybu AI `SAM`):** zewnętrzny Python 3 z biblioteką `ultralytics` (zalecane, pobiera wagi modeli automatycznie):
  ```bash
  pip install ultralytics
  ```
  Alternatywnie klasyczny pakiet Meta `segment-anything` (wymaga wskazania pliku wag `.pth`):
  ```bash
  pip install segment-anything torch pillow numpy
  ```

## Instalacja

Skopiuj katalogi `automatyczne-zaznaczanie/` oraz `wspolne/` do folderu wtyczek GIMP-a (`Edycja → Preferencje → Katalogi → Wtyczki`). Na systemach Linux/macOS nadaj plikowi `automatyczne-zaznaczanie.py` prawo wykonywania (`chmod +x automatyczne-zaznaczanie.py`).

## Menu

`Zaznaczenie → Automatyczne zaznaczanie obiektu (SAM)...`

## Opcje

| Opcja | Opis |
|-------|------|
| **Wskazanie obiektu** | `Automatycznie` (ścieżka → zaznaczenie → punkt), `Punkt (X%, Y%)`, `Ramka z bieżącego zaznaczenia` albo `Punkty kotwiczne aktywnej ścieżki`. |
| **Punkt X [%] / Y [%]** | Współrzędne punktu wskazującego obiekt w procentach szerokości i wysokości obrazu (domyślnie `50%, 50%`). |
| **Silnik** | `AI (SAM / FastSAM / MobileSAM)` lub `Szybka segmentacja kolorem (bez AI)`. |
| **Model AI (SAM)** | `sam2_t.pt` (SAM 2 Tiny — szybki), `sam2_s.pt` (SAM 2 Small — dokładniejszy), `mobile_sam.pt` (bardzo lekki), `FastSAM-s.pt` (FastSAM Small) lub `sam_b.pt` (SAM Base). |
| **Tolerancja koloru (tryb bez AI)** | Tolerancja adaptacyjnej segmentacji kolorem (`5..150`, domyślnie `35`). |
| **Operacja na zaznaczeniu** | `Zastąp`, `Dodaj`, `Odejmij` lub `Część wspólna`. |
| **Zapisz maskę jako kanał** | Zachowuje wygenerowaną maskę w panelu *Kanały*. |
| **Dodaj jako maskę aktywnej warstwy** | Nakłada maskę bezpośrednio na aktywną warstwę (nieniszcząco). |
| **Python z SAM (opcjonalnie)** | Ścieżka do `python.exe` / `python3` z biblioteką SAM (puste = autodetekcja). |
| **Plik wag modelu SAM (opcjonalnie)** | Ścieżka do lokalnego pliku `.pt` lub `.pth` (jeśli nie chcesz pobierać automatycznie). |

## Wskazówki

- Najwygodniej wskazać obiekt narzędziem **Zaznaczenie prostokątne** (obrysowując obiekt z lekkim zapasem) albo klikając 1–3 punkty narzędziem **Ścieżki** wewnątrz obiektu, a następnie uruchamiając wtyczkę w domyślnym trybie **Automatycznie**.
- Aby zaznaczyć kilka osobnych obiektów, uruchom wtyczkę ponownie z operacją **Dodaj do zaznaczenia**.
- Tryb offline bez AI świetnie sprawdza się przy wyraźnym kontraście obiektu względem tła; w przypadku złożonych tekstur i wielu kolorów na jednym obiekcie wybierz tryb **AI (SAM)**.
