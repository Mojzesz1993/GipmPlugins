#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Zdjęcie na tekst (OCR) - wtyczka do GIMP 3.x

Rozpoznaje tekst z widocznego obrazu, aktywnej warstwy lub zaznaczenia
za pomocą silnika Tesseract OCR. Obsługuje wstępne przetwarzanie obrazu
(wzmocnienie kontrastu, binaryzacja Otsu), kopiowanie wyniku do schowka,
zapis do pliku .txt oraz tworzenie warstwy tekstowej.

Menu: Filtry > Zdjęcie na tekst (OCR)...
"""

import os
import shutil
import subprocess
import sys
import traceback

import gi
gi.require_version("Gimp", "3.0")
gi.require_version("Gegl", "0.4")
from gi.repository import Gimp, Gegl, GObject, GLib  # noqa: E402

_DIR = os.path.dirname(os.path.abspath(__file__))
for _p in (_DIR, os.path.join(os.path.dirname(_DIR), "wspolne")):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import gimp_pomoc as gp  # noqa: E402
import cairo  # noqa: E402

PROC_NAME = "plug-in-pl-zdjecie-na-tekst"
PLUGIN_BINARY = "zdjecie-na-tekst"

TESSERACT_NAZWY = (
    ("tesseract.exe", "tesseract")
    if os.name == "nt"
    else ("tesseract",)
)

TESSERACT_KANDYDACI = (
    r"C:\Program Files\Tesseract-OCR\tesseract.exe",
    r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    r"%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe",
    r"%LOCALAPPDATA%\Tesseract-OCR\tesseract.exe",
    "/usr/bin/tesseract",
    "/usr/local/bin/tesseract",
    "/opt/homebrew/bin/tesseract",
)

KOMUNIKAT_BRAK_TESSERACT = (
    "Nie znaleziono programu Tesseract OCR.\n\n"
    "Zainstaluj Tesseract OCR dla swojego systemu:\n"
    "• Windows (PowerShell / wiersz poleceń):\n"
    "  winget install UB-Mannheim.TesseractOCR\n"
    "  (podczas instalacji zaznacz pakiet języka polskiego — Polish)\n"
    "• Linux (Debian / Ubuntu):\n"
    "  sudo apt install tesseract-ocr tesseract-ocr-pol\n"
    "• macOS (Homebrew):\n"
    "  brew install tesseract tesseract-lang\n\n"
    "Jeśli Tesseract jest już zainstalowany w niestandardowym folderze, "
    "wskaż plik tesseract.exe ręcznie w opcji „Plik Tesseract”."
)


# --------------------------------------------------------------------------
#  Wstępne przetwarzanie obrazu (szybkie: babl + bytes.count / translate)
# --------------------------------------------------------------------------

def zapisz_warstwe_png(drawable, sciezka):
    """Zapisuje warstwę do PNG przez cairo (omija błąd _bufor w gimp_pomoc)."""
    data, w, h = gp.czytaj(drawable, gp.FMT_CAIRO)
    buf = bytearray(data)
    surf = cairo.ImageSurface.create_for_data(buf, cairo.FORMAT_ARGB32, w, h, w * 4)
    surf.write_to_png(sciezka)
    return sciezka


def przetworz_kontrast(layer):
    """Konwertuje warstwę do skali szarości i rozciąga kontrast (percentyle 2%–98%)."""
    data, w, h = gp.czytaj(layer, gp.FMT_Y)
    n = len(data)
    if n == 0:
        return
    hist = [data.count(v) for v in range(256)]
    cel_lo = int(n * 0.02)
    cel_hi = int(n * 0.98)

    suma = 0
    lo = 0
    for v in range(256):
        suma += hist[v]
        if suma >= cel_lo:
            lo = v
            break

    suma = 0
    hi = 255
    for v in range(256):
        suma += hist[v]
        if suma >= cel_hi:
            hi = v
            break

    if hi > lo:
        span = float(hi - lo)
        lut = bytes(
            0 if i <= lo else (255 if i >= hi else int(round((i - lo) * 255.0 / span)))
            for i in range(256)
        )
        out = data.translate(lut)
    else:
        out = data
    gp.zapisz(layer, out, gp.FMT_Y)


def prog_otsu(hist, n):
    """Oblicza optymalny próg binaryzacji metodą Otsu (0..255)."""
    if n <= 0:
        return 128
    suma_calk = sum(i * hist[i] for i in range(256))
    suma_b = 0.0
    w_b = 0
    naj_var = -1.0
    prog = 128
    for t in range(256):
        w_b += hist[t]
        if w_b == 0:
            continue
        w_f = n - w_b
        if w_f == 0:
            break
        suma_b += t * hist[t]
        m_b = suma_b / w_b
        m_f = (suma_calk - suma_b) / w_f
        diff = m_b - m_f
        var_between = float(w_b) * float(w_f) * diff * diff
        if var_between > naj_var:
            naj_var = var_between
            prog = t
    return prog


def przetworz_otsu(layer):
    """Konwertuje warstwę do czarno-białej przy użyciu progu Otsu."""
    data, w, h = gp.czytaj(layer, gp.FMT_Y)
    n = len(data)
    if n == 0:
        return
    hist = [data.count(v) for v in range(256)]
    t = prog_otsu(hist, n)
    lut = bytes(0 if i <= t else 255 for i in range(256))
    gp.zapisz(layer, data.translate(lut), gp.FMT_Y)


# --------------------------------------------------------------------------
#  Schowek systemowy
# --------------------------------------------------------------------------

def _kopiuj_schowek_win32(tekst):
    """Bezpośredni zapis UTF-16LE do schowka Windows przez Win32 API."""
    import ctypes
    from ctypes import wintypes

    CF_UNICODETEXT = 13
    GMEM_MOVEABLE = 0x0002

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32

    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE

    data = (tekst + "\0").encode("utf-16-le")
    hmem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
    if not hmem:
        return False
    ptr = kernel32.GlobalLock(hmem)
    if not ptr:
        kernel32.GlobalFree(hmem)
        return False
    try:
        ctypes.memmove(ptr, data, len(data))
    finally:
        kernel32.GlobalUnlock(hmem)

    if not user32.OpenClipboard(None):
        kernel32.GlobalFree(hmem)
        return False
    try:
        user32.EmptyClipboard()
        if not user32.SetClipboardData(CF_UNICODETEXT, hmem):
            kernel32.GlobalFree(hmem)
            return False
        return True
    finally:
        user32.CloseClipboard()


def kopiuj_do_schowka(tekst):
    """Kopiuje tekst do schowka systemowego (Windows / macOS / Linux).
    Zwraca True, jeśli się udało."""
    if not tekst:
        return False

    kwargs = {}
    if os.name == "nt":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
        try:
            if _kopiuj_schowek_win32(tekst):
                return True
        except Exception:
            pass
        # Fallback: PowerShell Set-Clipboard z UTF-8
        ps = shutil.which("powershell")
        if ps:
            try:
                p = subprocess.run(
                    [
                        ps, "-NoProfile", "-Command",
                        "[Console]::InputEncoding = [System.Text.Encoding]::UTF8; "
                        "Set-Clipboard -Value ([Console]::In.ReadToEnd())",
                    ],
                    input=tekst.encode("utf-8"),
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=10,
                    **kwargs,
                )
                if p.returncode == 0:
                    return True
            except Exception:
                pass
        # Fallback 2: clip.exe
        clip = shutil.which("clip")
        if clip:
            try:
                p = subprocess.run(
                    [clip],
                    input=tekst.encode("utf-16-le"),
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=10,
                    **kwargs,
                )
                if p.returncode == 0:
                    return True
            except Exception:
                pass
        return False

    if sys.platform == "darwin":
        pbcopy = shutil.which("pbcopy")
        if pbcopy:
            try:
                p = subprocess.run(
                    [pbcopy],
                    input=tekst.encode("utf-8"),
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=10,
                )
                return p.returncode == 0
            except Exception:
                return False
        return False

    # Linux / BSD
    for cmd in (
        ["wl-copy"],
        ["xclip", "-selection", "clipboard"],
        ["xsel", "--clipboard", "--input"],
    ):
        if shutil.which(cmd[0]):
            try:
                p = subprocess.run(
                    cmd,
                    input=tekst.encode("utf-8"),
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=10,
                )
                if p.returncode == 0:
                    return True
            except Exception:
                pass
    return False


# --------------------------------------------------------------------------
#  Warstwa tekstowa i okno wyników
# --------------------------------------------------------------------------

def znajdz_czcionke():
    """Zwraca dostępną czcionkę Gimp.Font."""
    try:
        f = Gimp.context_get_font()
        if f is not None:
            return f
    except Exception:
        pass
    for nazwa in ("Sans-serif", "Arial", "Segoe UI", "Consolas Regular", "Monospace"):
        try:
            f = Gimp.Font.get_by_name(nazwa)
            if f is not None:
                return f
        except Exception:
            pass
    return None


def dodaj_warstwe_tekstowa(image, tekst, x=10, y=10):
    """Tworzy nową warstwę tekstową z rozpoznanym tekstem i wstawia ją do obrazu."""
    font = znajdz_czcionke()
    H = image.get_height()
    rozmiar = max(14.0, min(48.0, H / 20.0))
    unit = Gimp.Unit.pixel()
    layer = Gimp.TextLayer.new(image, tekst, font, float(rozmiar), unit)
    layer.set_name("Tekst OCR")
    image.insert_layer(layer, None, 0)
    layer.set_offsets(int(x), int(y))
    return layer


def pokaz_okno_wyniku(tekst, info_dodatkowe=""):
    """Pokazuje okno GTK z rozpoznanym tekstem i przyciskiem Kopiuj do schowka.
    W razie błędu przechodzi na Gimp.message."""
    try:
        gp.init_ui(PLUGIN_BINARY)
        gi.require_version("Gtk", "3.0")
        from gi.repository import Gtk

        dialog = Gtk.Dialog(title="Rozpoznany tekst (OCR)")
        dialog.set_default_size(560, 420)
        dialog.add_button("Zamknij", Gtk.ResponseType.CLOSE)

        box = dialog.get_content_area()
        box.set_spacing(8)
        box.set_margin_top(10)
        box.set_margin_bottom(10)
        box.set_margin_start(10)
        box.set_margin_end(10)

        linie = tekst.count("\n") + (1 if tekst else 0)
        naglowek = "Rozpoznano %d znaków (%d linii)." % (len(tekst), linie)
        if info_dodatkowe:
            naglowek += " " + info_dodatkowe
        lbl_status = Gtk.Label(label=naglowek)
        lbl_status.set_xalign(0.0)
        lbl_status.set_line_wrap(True)
        box.pack_start(lbl_status, False, False, 0)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scrolled.set_shadow_type(Gtk.ShadowType.IN)
        scrolled.set_vexpand(True)

        tv = Gtk.TextView()
        tv.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        tv.set_left_margin(6)
        tv.set_right_margin(6)
        tv.set_top_margin(6)
        tv.set_bottom_margin(6)
        buf = tv.get_buffer()
        buf.set_text(tekst if tekst else "(Nie rozpoznano żadnego tekstu.)")
        scrolled.add(tv)
        box.pack_start(scrolled, True, True, 0)

        hbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        btn_kopiuj = Gtk.Button(label="Kopiuj do schowka")

        def on_kopiuj(_btn):
            aktualny = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), True)
            if kopiuj_do_schowka(aktualny):
                lbl_status.set_text("Skopiowano %d znaków do schowka." % len(aktualny))
            else:
                lbl_status.set_text("Nie udało się skopiować do schowka systemowego.")

        btn_kopiuj.connect("clicked", on_kopiuj)
        hbox.pack_start(btn_kopiuj, False, False, 0)
        box.pack_start(hbox, False, False, 0)

        dialog.show_all()
        dialog.run()
        dialog.destroy()
    except Exception:
        msg = tekst if tekst else "(Nie rozpoznano żadnego tekstu.)"
        if info_dodatkowe:
            msg = info_dodatkowe + "\n\n" + msg
        Gimp.message(msg)


# --------------------------------------------------------------------------
#  Wtyczka
# --------------------------------------------------------------------------

class ZdjecieNaTekst(Gimp.PlugIn):

    def do_query_procedures(self):
        return [PROC_NAME]

    def do_set_i18n(self, name):
        return False

    def do_create_procedure(self, name):
        p = Gimp.ImageProcedure.new(self, name, Gimp.PDBProcType.PLUGIN, self.run, None)
        p.set_image_types("*")
        p.set_sensitivity_mask(
            Gimp.ProcedureSensitivityMask.DRAWABLE
            | Gimp.ProcedureSensitivityMask.DRAWABLES
        )
        p.set_menu_label("Zdjęcie na tekst (OCR)...")
        p.add_menu_path("<Image>/Filters")
        p.set_documentation(
            "Rozpoznawanie tekstu ze zdjęcia (Tesseract OCR)",
            "Wyodrębnia tekst z widocznego obrazu, aktywnej warstwy lub zaznaczenia "
            "przy użyciu Tesseract OCR. Obsługuje wstępne przetwarzanie (kontrast, próg Otsu), "
            "kopiowanie do schowka, zapis do pliku .txt oraz dodanie warstwy tekstowej.",
            name,
        )
        p.set_attribution("Wtyczki GIMP PL", "Wtyczki GIMP PL", "2026")
        f = GObject.ParamFlags.READWRITE

        src = Gimp.Choice.new()
        src.add("visible", 0, "Widoczny obraz", "")
        src.add("layer", 1, "Aktywna warstwa", "")
        src.add("selection", 2, "Obszar zaznaczenia (lub cały obraz)", "")
        p.add_choice_argument(
            "source", "Ź_ródło", "Obszar poddawany rozpoznawaniu tekstu", src, "visible", f
        )

        lang = Gimp.Choice.new()
        lang.add("pol+eng", 0, "Polski + Angielski (pol+eng)", "")
        lang.add("pol", 1, "Polski (pol)", "")
        lang.add("eng", 2, "Angielski (eng)", "")
        lang.add("deu", 3, "Niemiecki (deu)", "")
        lang.add("custom", 4, "Własny (pole poniżej)", "")
        p.add_choice_argument(
            "lang", "_Język", "Język rozpoznawanego tekstu", lang, "pol+eng", f
        )

        p.add_string_argument(
            "custom-lang", "_Własny kod języka",
            "Kod języka Tesseract (używany, gdy wybrano „Własny”, np. pol+eng+deu)",
            "pol+eng", f,
        )

        psm = Gimp.Choice.new()
        psm.add("3", 0, "3 — Automatyczny układ strony", "")
        psm.add("6", 1, "6 — Jednolity blok tekstu", "")
        psm.add("7", 2, "7 — Pojedyncza linia tekstu", "")
        psm.add("11", 3, "11 — Rzadki tekst w różnych miejscach", "")
        p.add_choice_argument(
            "psm", "Tryb _układu (PSM)", "Tryb segmentacji strony Tesseract (--psm)",
            psm, "3", f,
        )

        prep = Gimp.Choice.new()
        prep.add("none", 0, "Bez zmian", "")
        prep.add("contrast", 1, "Skala szarości + wzmocnienie kontrastu", "")
        prep.add("threshold", 2, "Czarno-biały (próg Otsu — dla skanów)", "")
        p.add_choice_argument(
            "preprocess", "_Przetwarzanie wstępne",
            "Poprawa czytelności obrazu przed przekazaniem do OCR",
            prep, "none", f,
        )

        p.add_boolean_argument(
            "copy-clipboard", "Kopiuj wynik do _schowka",
            "Automatycznie kopiuje rozpoznany tekst do schowka systemowego",
            True, f,
        )

        p.add_boolean_argument(
            "add-text-layer", "Dodaj _warstwę tekstową",
            "Tworzy nową warstwę tekstową w obrazie z rozpoznanym tekstem",
            False, f,
        )

        p.add_file_argument(
            "save-file", "Zapisz do pliku ._txt",
            "Opcjonalny plik .txt do zapisu wyniku (puste = nie zapisuj)",
            Gimp.FileChooserAction.SAVE, True, None, f,
        )

        p.add_file_argument(
            "tesseract-exe", "Plik _Tesseract",
            "Ścieżka do tesseract.exe (puste = autodetekcja)",
            Gimp.FileChooserAction.OPEN, True, None, f,
        )
        return p

    # ----------------------------------------------------------------------

    def run(self, procedure, run_mode, image, drawables, config, run_data):
        Gegl.init(None)
        if not gp.okno(
            procedure, config, run_mode, PLUGIN_BINARY, "Zdjęcie na tekst (OCR)"
        ):
            return gp.anuluj(procedure)

        source = config.get_property("source")
        lang = config.get_property("lang")
        custom_lang = (config.get_property("custom-lang") or "").strip()
        psm = config.get_property("psm")
        preprocess = config.get_property("preprocess")
        copy_clip = bool(config.get_property("copy-clipboard"))
        add_text = bool(config.get_property("add-text-layer"))
        save_path = gp.sciezka_pliku(config.get_property("save-file"))
        tess_file = config.get_property("tesseract-exe")

        reczna = gp.sciezka_pliku(tess_file)
        if reczna and not os.path.isfile(reczna):
            return gp.blad(
                procedure,
                "Wskazany plik Tesseract nie istnieje:\n%s" % reczna,
            )
        tess_exe = gp.znajdz_program(TESSERACT_NAZWY, tess_file, TESSERACT_KANDYDACI)
        if not tess_exe:
            return gp.blad(procedure, KOMUNIKAT_BRAK_TESSERACT)

        lang_code = custom_lang if lang == "custom" else lang
        if not lang_code:
            lang_code = "pol+eng"

        warstwa = None
        tx, ty = 10, 10
        if source == "layer":
            warstwa = gp.aktywna_warstwa(image, drawables)
            if warstwa is None:
                return gp.blad(procedure, "Zaznacz warstwę (nie grupę ani maskę).")
            try:
                _ok, tx, ty = warstwa.get_offsets()
            except Exception:
                tx, ty = 0, 0

        Gimp.progress_init("Rozpoznawanie tekstu (OCR)...")
        tmp = None
        try:
            Gimp.progress_set_text("Przygotowywanie obrazu...")
            tmp, tmp_layer, _ = gp.obraz_roboczy(image, warstwa=warstwa, max_rozmiar=0, z_alfa=True)

            if source == "selection":
                bounds = gp.granice_zaznaczenia(image)
                if bounds is not None:
                    x1, y1, x2, y2 = bounds
                    tmp.crop(x2 - x1, y2 - y1, x1, y1)
                    tx, ty = x1, y1
            Gimp.progress_update(0.20)

            if preprocess == "contrast":
                Gimp.progress_set_text("Wzmocnienie kontrastu...")
                przetworz_kontrast(tmp_layer)
            elif preprocess == "threshold":
                Gimp.progress_set_text("Binaryzacja (próg Otsu)...")
                przetworz_otsu(tmp_layer)
            Gimp.progress_update(0.40)

            with gp.KatalogTymczasowy() as tmpdir:
                in_png = os.path.join(tmpdir, "ocr_wejscie.png")
                zapisz_warstwe_png(tmp_layer, in_png)

                cmd = [
                    tess_exe,
                    in_png,
                    "stdout",
                    "-l", lang_code,
                    "--psm", str(psm),
                ]
                kod, out, err = gp.uruchom(
                    cmd,
                    timeout=300,
                    tekst_postepu="Tesseract OCR (%s)..." % lang_code,
                )
                if kod != 0:
                    szczegoly = gp.ostatnie_linie(err or out)
                    raise RuntimeError(
                        "Tesseract zakończył się błędem (kod %d):\n%s" % (kod, szczegoly)
                    )

            tekst = (out or "").replace("\r\n", "\n").strip()
            Gimp.progress_update(0.85)

            notatki = []

            if copy_clip and tekst:
                if kopiuj_do_schowka(tekst):
                    notatki.append("Skopiowano do schowka.")
                else:
                    notatki.append("Nie udało się skopiować do schowka.")

            if save_path:
                folder = os.path.dirname(save_path)
                if folder and not os.path.isdir(folder):
                    os.makedirs(folder, exist_ok=True)
                with open(save_path, "w", encoding="utf-8") as fh:
                    fh.write(tekst)
                notatki.append("Zapisano: %s" % save_path)

            if add_text and tekst:
                image.undo_group_start()
                try:
                    dodaj_warstwe_tekstowa(image, tekst, tx, ty)
                finally:
                    image.undo_group_end()
                notatki.append("Dodano warstwę tekstową.")

            Gimp.progress_update(1.0)
        except Exception as e:
            traceback.print_exc()
            return gp.blad(procedure, "Błąd OCR: %s" % e)
        finally:
            if tmp is not None:
                try:
                    tmp.delete()
                except Exception:
                    pass
            Gimp.progress_end()

        Gimp.displays_flush()
        if run_mode == Gimp.RunMode.INTERACTIVE:
            pokaz_okno_wyniku(tekst, " ".join(notatki))
        return gp.sukces(procedure)


Gimp.main(ZdjecieNaTekst.__gtype__, sys.argv)
