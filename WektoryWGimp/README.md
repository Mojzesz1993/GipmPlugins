# Wektoryzacja i eksport – wtyczka do GIMP 3

Zamienia grafikę rastrową (PNG, JPG, skany, logotypy) na **grafikę wektorową** i od razu zapisuje ją do pliku **SVG, PDF, EPS lub DXF**. Nie trzeba instalować Inkscape, Potrace ani żadnych bibliotek: silnik wektoryzacji jest napisany w czystym Pythonie i działa w Pythonie dołączonym do GIMP-a.

## Wymagania

- GIMP **3.0 lub nowszy** (3.0.x, 3.2.x) z obsługą Pythona. W oficjalnym instalatorze dla Windows Python jest instalowany domyślnie.
- GIMP 2.10 **nie jest** obsługiwany (inny system wtyczek).

## Instalacja

### Windows – automatycznie
1. Uruchom GIMP-a przynajmniej raz (tworzy się wtedy profil użytkownika), potem go zamknij.
2. Kliknij dwukrotnie **`zainstaluj.bat`**. Skrypt skopiuje wtyczkę do każdego znalezionego profilu GIMP 3.x (`%APPDATA%\GIMP\3.0\plug-ins`, `%APPDATA%\GIMP\3.2\plug-ins` …).
3. Uruchom GIMP-a ponownie.

### Ręcznie (Windows / Linux / macOS)
1. W GIMP-ie otwórz **Edycja › Preferencje › Katalogi (Foldery) › Wtyczki** i sprawdź ścieżkę folderu użytkownika.
2. Skopiuj **cały folder `wektoryzacja-eksport`** (z oboma plikami `.py`) do tego folderu, tak aby powstało:
   ```
   …/plug-ins/wektoryzacja-eksport/wektoryzacja-eksport.py
   …/plug-ins/wektoryzacja-eksport/vektoryzator.py
   ```
   Nazwa folderu musi być taka sama jak nazwa pliku `wektoryzacja-eksport.py`.
3. Linux/macOS: nadaj plikowi prawo wykonywania: `chmod +x wektoryzacja-eksport.py`
4. Uruchom GIMP-a ponownie.

## Użycie

Otwórz obraz i wybierz **Plik › Wektoryzuj i eksportuj...**

Wektoryzowane jest to, co widać na płótnie (wszystkie widoczne warstwy). Oryginalny obraz nie jest zmieniany.

| Opcja | Opis |
|---|---|
| **Plik wyjściowy** | Gdzie zapisać wynik. Domyślnie nazwa obrazu w jego folderze. |
| **Format** | *Według rozszerzenia* albo wymuszony: SVG, PDF, EPS, DXF. Rozszerzenie pliku jest poprawiane automatycznie. |
| **Tryb** | *Kolorowy* – redukcja do N kolorów i warstwy bez szczelin. *Czarno-biały* – jeden kolor, kształty z progu jasności. |
| **Liczba kolorów** | 2–32. Dla logo zwykle 3–8, dla ilustracji 8–16. |
| **Pomiń tło** | Nie zapisuje koloru tła (najczęstszego na brzegach obrazu): przydatne do naklejek, nadruków, cięcia laserem. |
| **Usuń obwódki z antyaliasingu** | Usuwa paski węższe niż ok. 1,5 px, powstające na wygładzonych krawędziach. |
| **Próg jasności / Odwróć / Kolor wypełnienia** | Ustawienia trybu czarno-białego. |
| **Kształt konturów** | Gładkie krzywe Béziera albo wielokąty (same odcinki). |
| **Dokładność [px]** | Ile kontur może odbiegać od pikseli. 0,5 = wierniej, 2–3 = gładziej i mniejszy plik. |
| **Kąt narożnika [°]** | Załamania ostrzejsze od tego kąta zostają ostrymi narożnikami. Mniej = więcej narożników. |
| **Usuń plamki mniejsze niż [px²]** | Pomija drobny szum i kurz ze skanów. |
| **Odszumianie (mediana)** | Wstępne wygładzenie obrazu (1–3 dla zdjęć i skanów JPG). |
| **Maks. rozmiar przetwarzania** | Większe obrazy są na czas obliczeń zmniejszane, ale wynik ma oryginalne wymiary. |
| **Wczytaj wynik jako ścieżki** | Dodaje kontury do obrazu jako ścieżki GIMP-a (panel *Ścieżki*). |

Ustawienia są zapamiętywane między uruchomieniami. Fizyczny rozmiar pliku (mm/pt) wynika z rozdzielczości obrazu (**Obraz › Rozmiar wydruku**).

## Formaty

- **SVG** – Inkscape, Illustrator, przeglądarki, CorelDRAW, Figma. Każdy kolor to osobna ścieżka (`id="kolor1"`, …).
- **PDF** – druk, Illustrator, CorelDRAW, Affinity. Wektorowy, skompresowany.
- **EPS** – DTP i starsze programy, drukarnie.
- **DXF** (R12, milimetry) – AutoCAD, LibreCAD, plotery tnące, lasery, CNC. Krzywe są zamieniane na zamknięte polilinie, każdy kolor na osobnej warstwie `KOLOR_RRGGBB`. Do cięcia zwykle warto włączyć **Pomiń tło**.

## Wskazówki

- **Logo / grafika płaska:** tryb kolorowy, liczba kolorów = liczba kolorów w logo (+1 na tło), dokładność 0,7–1.
- **Tekst, rysunek tuszem, podpis:** tryb czarno-biały, próg 128 (jaśniejszy skan → podnieś próg).
- **Zdjęcie (efekt plakatu):** 8–16 kolorów, odszumianie 2, plamki 20–50, maks. rozmiar 1500.
- **Kolorowe obwódki przy krawędziach** (np. zielone piksele wokół czarnego tekstu): zwiększ liczbę kolorów o 1–2 albo włącz odszumianie.
- Obraz o niskiej rozdzielczości: przed wektoryzacją powiększ go w GIMP-ie 2–4× (**Obraz › Skaluj obraz**, interpolacja NoHalo). Kontury wyjdą gładsze.

## Użycie bez GIMP-a (wiersz poleceń)

Silnik działa też samodzielnie:
```
python vektoryzator.py logo.png logo.svg --kolory 6
python vektoryzator.py skan.png skan.dxf --tryb cb --prog 140 --dpi 300
python vektoryzator.py --help
```
Bez biblioteki Pillow obsługiwany jest tylko PNG; z Pillow każdy format.

## Jak to działa

1. Redukcja kolorów: progowanie jasności lub ważony k-means (k-means++) na histogramie kolorów.
2. Śledzenie konturów po krawędziach pikseli; kolory układane są w „stos” (każda warstwa obejmuje też obszary rysowane później), dzięki czemu między kolorami nie ma szczelin.
3. Usuwanie schodków, wieloskalowe wykrywanie narożników, dopasowanie krzywych Béziera (algorytm Schneidera); odcinki proste zapisywane są jako linie.
4. Zapis wektorowy z regułą wypełnienia *even-odd* (dziury w literach itp.).

## Pliki

```
wektoryzacja-eksport/
  wektoryzacja-eksport.py   – wtyczka GIMP (okno dialogowe, eksport)
  vektoryzator.py           – silnik wektoryzacji i zapis formatów
zainstaluj.bat              – instalator dla Windows
przyklad/                   – przykładowy obraz i wyniki (SVG, PDF, DXF)
```
