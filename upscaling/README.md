# Powiększ obraz (AI / Real-ESRGAN)

Wtyczka do **GIMP 3.x** powiększająca obraz 2×, 3× lub 4× z użyciem sieci neuronowej **Real-ESRGAN** (`realesrgan-ncnn-vulkan`, przyspieszanej przez GPU Vulkan) albo **wbudowanego trybu** bez zewnętrznych programów (interpolacja NoHalo + filtr wyostrzający GEGL `unsharp-mask`).

## Wymagania

- **GIMP 3.0+** (z obsługą wtyczek Python 3).
- **Tryb wbudowany**: brak dodatkowych wymagań — działa od razu.
- **Tryb Real-ESRGAN (AI)**: pobrana binarka `realesrgan-ncnn-vulkan` (wraz z katalogiem `models/`):
  - Pobierz archiwum dla swojego systemu ze strony wydań: [github.com/xinntao/Real-ESRGAN/releases](https://github.com/xinntao/Real-ESRGAN/releases) (np. `realesrgan-ncnn-vulkan-*-windows.zip`).
  - Rozpakuj archiwum np. do `C:\Tools\realesrgan\`, `%LOCALAPPDATA%\realesrgan\`, `C:\Program Files\realesrgan\` lub dodaj katalog do zmiennej `PATH` (albo wskaż plik `.exe` ręcznie w oknie wtyczki).

## Instalacja wtyczki

1. Skopiuj katalog `upscaling` oraz katalog `wspolne` do folderu wtyczek GIMP-a:
   - **Windows**: `%APPDATA%\GIMP\3.0\plug-ins\`
   - **Linux**: `~/.config/GIMP/3.0/plug-ins/`
   - **macOS**: `~/Library/Application Support/GIMP/3.0/plug-ins/`
2. Na Linuxie / macOS nadaj uprawnienia uruchamiania: `chmod +x upscaling/upscaling.py`.
3. Uruchom ponownie GIMP-a.

## Menu

`Obraz` → `Powiększ obraz (AI / Real-ESRGAN)...`

## Opcje

| Opcja | Opis | Domyślnie |
|-------|------|-----------|
| **Silnik** | `Real-ESRGAN (AI, zewnętrzny program)` lub `Wbudowany (NoHalo + wyostrzanie)` | `Real-ESRGAN` |
| **Skala** | Współczynnik powiększenia: `2×`, `3×` lub `4×` | `2×` |
| **Model AI** | Model Real-ESRGAN: `realesrgan-x4plus` (zdjęcia, ogólny), `realesrgan-x4plus-anime` (ilustracje / anime), `realesr-animevideov3` (szybki, natywnie 2×/3×/4×) | `realesrgan-x4plus` |
| **Rozmiar kafelka [px]** | Rozmiar kafelka dla GPU (`0` = automatycznie, `32–1024`). Zmniejsz (np. do `128` lub `64`), jeśli brakuje pamięci VRAM. | `0` |
| **Siła wyostrzania** | Siła filtra `gegl:unsharp-mask` (`0.0–2.0`) w trybie wbudowanym (`0` wyłącza wyostrzanie). | `0.6` |
| **Cel wyniku** | `Nowy obraz` (bezpiecznie, nie zmienia oryginału), `Powiększ bieżący obraz` (skaluje płótno i wstawia powiększoną warstwę na wierzch) lub `Nowa warstwa` (wstawia powiększoną warstwę bez zmiany rozmiaru płótna). | `Nowy obraz` |
| **Plik Real-ESRGAN** | Ręczna ścieżka do pliku `realesrgan-ncnn-vulkan(.exe)`. Puste pole włącza autodetekcję. | *(autodetekcja)* |

## Wskazówki

- Modele `realesrgan-x4plus` i `realesrgan-x4plus-anime` zawsze liczą w skali 4× — gdy wybierzesz skalę `2×` lub `3×`, wtyczka automatycznie i precyzyjnie przeskaluje wynik w dół (NoHalo) do dokładnego rozmiaru docelowego.
- Jeśli nie masz zainstalowanego Real-ESRGAN lub karty z obsługą Vulkan, przełącz **Silnik** na **Wbudowany (NoHalo + wyostrzanie)**.
- Tryb `Nowy obraz` jest najbezpieczniejszy — pozwala porównać powiększenie z oryginałem przed zapisaniem.
