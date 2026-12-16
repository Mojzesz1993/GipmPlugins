# Zdjęcie na tekst (OCR)

Wtyczka do **GIMP 3.x** rozpoznająca tekst ze zdjęcia, skanu lub zrzutu ekranu przy użyciu silnika **Tesseract OCR**. Obsługuje język polski i wiele innych, wbudowane przetwarzanie wstępne obrazu (wzmocnienie kontrastu i próg Otsu), kopiowanie wyniku do schowka, zapis do pliku `.txt` oraz dodanie rozpoznanego tekstu jako warstwy tekstowej.

## Wymagania

- **GIMP 3.0+** (z obsługą wtyczek Python 3).
- **Tesseract OCR**:
  - **Windows**:
    ```powershell
    winget install UB-Mannheim.TesseractOCR
    ```
    Podczas instalacji zaznacz dodatkowy pakiet języka polskiego (**Polish**). Wtyczka automatycznie wykrywa instalację w `PATH` oraz w katalogach `C:\Program Files\Tesseract-OCR\`, `C:\Program Files (x86)\Tesseract-OCR\` i `%LOCALAPPDATA%\Programs\Tesseract-OCR\`.
  - **Linux (Debian / Ubuntu)**:
    ```bash
    sudo apt install tesseract-ocr tesseract-ocr-pol
    ```
  - **macOS (Homebrew)**:
    ```bash
    brew install tesseract tesseract-lang
    ```

## Instalacja wtyczki

1. Skopiuj katalog `zdjecie-na-tekst` oraz katalog `wspolne` do folderu wtyczek GIMP-a:
   - **Windows**: `%APPDATA%\GIMP\3.0\plug-ins\`
   - **Linux**: `~/.config/GIMP/3.0/plug-ins/`
   - **macOS**: `~/Library/Application Support/GIMP/3.0/plug-ins/`
2. Na Linuxie / macOS nadaj uprawnienia uruchamiania: `chmod +x zdjecie-na-tekst/zdjecie-na-tekst.py`.
3. Uruchom ponownie GIMP-a.

## Menu

`Filtry` → `Zdjęcie na tekst (OCR)...`

## Opcje

| Opcja | Opis | Domyślnie |
|-------|------|-----------|
| **Źródło** | `Widoczny obraz`, `Aktywna warstwa` lub `Obszar zaznaczenia` (gdy brak zaznaczenia — cały widoczny obraz). | `Widoczny obraz` |
| **Język** | `Polski + Angielski (pol+eng)`, `Polski (pol)`, `Angielski (eng)`, `Niemiecki (deu)` lub `Własny`. | `pol+eng` |
| **Własny kod języka** | Kod języka Tesseract (używany po wybraniu opcji `Własny`, np. `pol+eng+fra`). | `pol+eng` |
| **Tryb układu (PSM)** | `3` (automatyczny układ strony), `6` (jednolity blok tekstu), `7` (pojedyncza linia), `11` (rzadki tekst w różnych miejscach). | `3` |
| **Przetwarzanie wstępne** | `Bez zmian`, `Skala szarości + wzmocnienie kontrastu` lub `Czarno-biały (próg Otsu — dla skanów)`. | `Bez zmian` |
| **Kopiuj wynik do schowka** | Kopiuje rozpoznany tekst do schowka systemowego (pełne wsparcie polskich znaków UTF-8). | `Włączone` |
| **Dodaj warstwę tekstową** | Tworzy w obrazie nową warstwę tekstową z rozpoznanym tekstem. | `Wyłączone` |
| **Zapisz do pliku .txt** | Opcjonalna ścieżka do zapisu rozpoznanego tekstu w UTF-8 (puste pole = nie zapisuj). | *(brak)* |
| **Plik Tesseract** | Ręczna ścieżka do `tesseract(.exe)`. Puste pole włącza autodetekcję. | *(autodetekcja)* |

## Wskazówki

- Dla zdjęć dokumentów lub skanów z nierównym oświetleniem wypróbuj przetwarzanie wstępne **Czarno-biały (próg Otsu)** albo **Skala szarości + wzmocnienie kontrastu**.
- Aby rozpoznać tylko fragment zdjęcia (np. tabliczkę, paragon, akapit), zaznacz go prostokątem i wybierz źródło **Obszar zaznaczenia**.
- W trybie interaktywnym po zakończeniu pojawia się okno z przewijanym polem tekstowym (możesz w nim poprawić tekst) i przyciskiem **Kopiuj do schowka**.
