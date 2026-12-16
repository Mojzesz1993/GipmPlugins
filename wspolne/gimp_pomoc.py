#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
gimp_pomoc - wspólne funkcje dla wtyczek GIMP 3.x w Pythonie.

Moduł NIE jest wtyczką (GIMP pomija ten folder). Wtyczki importują go tak:

    _DIR = os.path.dirname(os.path.abspath(__file__))
    for _p in (_DIR, os.path.join(os.path.dirname(_DIR), "wspolne")):
        if _p not in sys.path:
            sys.path.insert(0, _p)
    import gimp_pomoc as gp

Zawiera:
  * zwracanie wyników procedur (sukces / błąd / anulowanie) i okno dialogowe,
  * odczyt i zapis pikseli (bajty RGBA, Y, powierzchnie cairo),
  * tworzenie warstw, kanałów i zaznaczeń z danych,
  * eksport rysunku cairo do SVG / PDF / PNG,
  * uruchamianie programów zewnętrznych (Tesseract, Real-ESRGAN, Python z rembg...).
"""

import os
import sys
import shutil
import subprocess
import tempfile
import time

import gi
gi.require_version("Gimp", "3.0")
gi.require_version("Gegl", "0.4")
from gi.repository import Gimp, Gegl, GLib, Gio  # noqa: E402

try:
    Gegl.init(None)
except Exception:
    pass

try:
    import cairo  # pycairo jest dołączony do GIMP-a 3
except Exception:  # pragma: no cover
    cairo = None


# ==========================================================================
#  Wyniki procedur
# ==========================================================================

def blad(procedure, msg):
    """Wartości zwrotne z błędem (GIMP pokaże komunikat)."""
    try:
        err = GLib.Error.new_literal(Gimp.PlugIn.error_quark(), msg, 0)
    except Exception:
        err = GLib.Error(msg)
    return procedure.new_return_values(Gimp.PDBStatusType.EXECUTION_ERROR, err)


def sukces(procedure):
    return procedure.new_return_values(Gimp.PDBStatusType.SUCCESS, GLib.Error())


def anuluj(procedure):
    return procedure.new_return_values(Gimp.PDBStatusType.CANCEL, GLib.Error())


def init_ui(binary):
    gi.require_version("GimpUi", "3.0")
    from gi.repository import GimpUi
    GimpUi.init(binary)
    return GimpUi


def okno(procedure, config, run_mode, binary, title, pola=None):
    """Pokazuje standardowe okno dialogowe procedury (tylko w trybie
    interaktywnym). Zwraca True, gdy można kontynuować.
    `pola` - opcjonalna lista nazw argumentów do pokazania (kolejność)."""
    if run_mode != Gimp.RunMode.INTERACTIVE:
        return True
    GimpUi = init_ui(binary)
    dialog = GimpUi.ProcedureDialog(procedure=procedure, config=config, title=title)
    dialog.fill(pola)
    ok = dialog.run()
    dialog.destroy()
    return bool(ok)


def komunikat(run_mode, msg):
    """Gimp.message tylko w trybie interaktywnym."""
    if run_mode == Gimp.RunMode.INTERACTIVE:
        Gimp.message(msg)


# ==========================================================================
#  Kolory
# ==========================================================================

def _lin_to_srgb(c):
    c = max(0.0, min(1.0, c))
    if c <= 0.0031308:
        return 12.92 * c
    return 1.055 * (c ** (1 / 2.4)) - 0.055


def kolor_rgba(color, domyslny=(0.0, 0.0, 0.0, 1.0), bez_alfa=True):
    """Gegl.Color -> (r, g, b, a) w sRGB, wartości 0..1.
    Gdy bez_alfa=True (argument z has_alpha=False), pusty kolor (0,0,0,0)
    zwracany czasem przez PDB GIMP 3.x jest zastępowany przez `domyslny`."""
    if color is None:
        return domyslny
    try:
        rgba = color.get_rgba()          # GEGL zwraca RGB liniowe
        if len(rgba) == 5:               # (ok, r, g, b, a) w części wiązań
            rgba = rgba[1:]
        r, g, b, a = rgba[:4]
        if bez_alfa and a <= 0.0:
            return domyslny
        return (_lin_to_srgb(r), _lin_to_srgb(g), _lin_to_srgb(b),
                1.0 if bez_alfa else max(0.0, min(1.0, a)))
    except Exception:
        return domyslny


def kolor_rgb255(color, domyslny=(0, 0, 0)):
    r, g, b, _a = kolor_rgba(color, tuple(v / 255.0 for v in domyslny) + (1.0,))
    return (int(round(r * 255)), int(round(g * 255)), int(round(b * 255)))


def _srgb_to_lin(c):
    c = max(0.0, min(1.0, c))
    if c <= 0.04045:
        return c / 12.92
    return ((c + 0.055) / 1.055) ** 2.4


def nowy_kolor(r, g, b, a=1.0):
    """Gegl.Color z wartości sRGB 0..1."""
    c = Gegl.Color.new("#%02x%02x%02x" % (
        int(round(max(0.0, min(1.0, r)) * 255)),
        int(round(max(0.0, min(1.0, g)) * 255)),
        int(round(max(0.0, min(1.0, b)) * 255)),
    ))
    if a < 1.0:
        c.set_rgba(_srgb_to_lin(r), _srgb_to_lin(g), _srgb_to_lin(b), float(a))
    return c


def kolor_hex(rgb255):
    return "#%02x%02x%02x" % tuple(int(v) for v in rgb255[:3])


# ==========================================================================
#  Piksele
# ==========================================================================

FMT_RGBA = "R'G'B'A u8"
FMT_RGB = "R'G'B' u8"
FMT_Y = "Y' u8"          # jasność (percepcyjna)
FMT_MASKA = "Y u8"        # maski i kanały GIMP-a są liniowe
FMT_CAIRO = "cairo-ARGB32"


def czytaj(drawable, fmt=FMT_RGBA, rect=None):
    """Zwraca (bytes, w, h) pikseli warstwy/kanału w podanym formacie babl.
    rect = (x, y, w, h) we współrzędnych warstwy."""
    if rect is None:
        rect = (0, 0, drawable.get_width(), drawable.get_height())
    x, y, w, h = rect
    buf = drawable.get_buffer()
    data = buf.get(Gegl.Rectangle.new(x, y, w, h), 1.0, fmt, Gegl.AbyssPolicy.CLAMP)
    return bytes(data), w, h


def zapisz(drawable, data, fmt=FMT_RGBA, rect=None, undo=False):
    """Zapisuje bajty do warstwy/kanału. undo=True - przez bufor cienia
    (z historią cofania), przydatne przy zmianie istniejącej warstwy."""
    if rect is None:
        rect = (0, 0, drawable.get_width(), drawable.get_height())
    x, y, w, h = rect
    r = Gegl.Rectangle.new(x, y, w, h)
    if undo:
        buf = drawable.get_shadow_buffer()
        if (x, y, w, h) != (0, 0, drawable.get_width(), drawable.get_height()):
            # cień jest pusty - skopiuj resztę, by nie wyzerować nieobjętych pikseli
            full, fw, fh = czytaj(drawable, fmt)
            buf.set(Gegl.Rectangle.new(0, 0, fw, fh), fmt, full)
        buf.set(r, fmt, data)
        buf.flush()
        drawable.merge_shadow(True)
    else:
        buf = drawable.get_buffer()
        buf.set(r, fmt, data)
        buf.flush()
    drawable.update(x, y, w, h)


def obraz_roboczy(image, warstwa=None, max_rozmiar=0, z_alfa=True):
    """Tworzy tymczasowy obraz RGB z jedną warstwą: kopią `warstwa`
    (albo całego widocznego obrazu, gdy warstwa=None). Opcjonalnie zmniejsza
    go tak, by dłuższy bok <= max_rozmiar (skalowanie GIMP-a = uśrednianie).
    Zwraca (tmp_image, layer, skala) - skala = rozmiar_oryginalny / roboczy.
    Pamiętaj o tmp_image.delete()."""
    if warstwa is None:
        tmp = image.duplicate()
        try:
            tmp.undo_disable()
        except Exception:
            pass
        if tmp.get_base_type() != Gimp.ImageBaseType.RGB:
            tmp.convert_rgb()
        layer = tmp.merge_visible_layers(Gimp.MergeType.CLIP_TO_IMAGE)
        if layer is None:
            tmp.delete()
            raise RuntimeError("Obraz nie ma widocznych warstw.")
        try:
            layer.resize_to_image_size()
        except Exception:
            pass
    else:
        w, h = warstwa.get_width(), warstwa.get_height()
        tmp = Gimp.Image.new(w, h, Gimp.ImageBaseType.RGB)
        try:
            tmp.undo_disable()
        except Exception:
            pass
        layer = Gimp.Layer.new_from_drawable(warstwa, tmp)
        tmp.insert_layer(layer, None, 0)
        layer.set_offsets(0, 0)
        try:
            layer.set_visible(True)
            layer.set_opacity(100.0)
            layer.set_mode(Gimp.LayerMode.NORMAL)
        except Exception:
            pass
        if hasattr(layer, "get_mask") and layer.get_mask() is not None:
            layer.remove_mask(Gimp.MaskApplyMode.APPLY)
    if z_alfa and not layer.has_alpha():
        layer.add_alpha()
    skala = 1.0
    w0, h0 = layer.get_width(), layer.get_height()
    if max_rozmiar and max(w0, h0) > max_rozmiar:
        k = float(max_rozmiar) / max(w0, h0)
        nw, nh = max(1, int(round(w0 * k))), max(1, int(round(h0 * k)))
        tmp.scale(nw, nh)
        skala = float(w0) / nw
    return tmp, layer, skala


def piksele(image, warstwa=None, max_rozmiar=0, fmt=FMT_RGBA):
    """Skrót: (bytes, w, h, skala) z widocznego obrazu lub warstwy."""
    tmp, layer, skala = obraz_roboczy(image, warstwa, max_rozmiar)
    try:
        data, w, h = czytaj(layer, fmt)
    finally:
        tmp.delete()
    return data, w, h, skala


def jasnosc(rgba, tlo=255):
    """RGBA u8 -> lista jasności 0..255 (przezroczystość mieszana z tłem)."""
    n = len(rgba) // 4
    out = bytearray(n)
    for i in range(n):
        j = i * 4
        a = rgba[j + 3]
        y = (rgba[j] * 299 + rgba[j + 1] * 587 + rgba[j + 2] * 114) // 1000
        if a != 255:
            y = (y * a + tlo * (255 - a)) // 255
        out[i] = y
    return out


# ==========================================================================
#  Warstwy, kanały, zaznaczenia
# ==========================================================================

def nowa_warstwa(image, nazwa, w=None, h=None, x=0, y=0, rodzic=None, pozycja=-1,
                 tryb=None, krycie=100.0, alfa=True):
    """Tworzy pustą (przezroczystą) warstwę RGBA i wstawia ją do obrazu
    (domyślnie nad aktywną warstwą)."""
    if w is None:
        w = image.get_width()
    if h is None:
        h = image.get_height()
    typ = Gimp.ImageType.RGBA_IMAGE if alfa else Gimp.ImageType.RGB_IMAGE
    layer = Gimp.Layer.new(image, nazwa, int(w), int(h), typ, float(krycie),
                           tryb if tryb is not None else Gimp.LayerMode.NORMAL)
    image.insert_layer(layer, rodzic, pozycja)
    layer.set_offsets(int(x), int(y))
    return layer


def nowa_grupa(image, nazwa, rodzic=None, pozycja=-1):
    g = Gimp.GroupLayer.new(image, nazwa)
    image.insert_layer(g, rodzic, pozycja)
    return g


def nowy_obraz(w, h, nazwa_warstwy="Tło", kolor_tla=None, pokaz=True):
    """Nowy obraz RGB z jedną warstwą (wypełnioną kolorem lub przezroczystą).
    Zwraca (image, layer)."""
    image = Gimp.Image.new(int(w), int(h), Gimp.ImageBaseType.RGB)
    layer = Gimp.Layer.new(image, nazwa_warstwy, int(w), int(h), Gimp.ImageType.RGBA_IMAGE,
                           100.0, Gimp.LayerMode.NORMAL)
    image.insert_layer(layer, None, 0)
    if kolor_tla is not None:
        r, g, b = kolor_tla[:3]
        px = bytes((int(r), int(g), int(b), 255))
        zapisz(layer, px * (int(w) * int(h)), FMT_RGBA)
    if pokaz:
        try:
            Gimp.Display.new(image)
        except Exception:
            pass
    return image, layer


def ustaw_maske_warstwy(layer, dane_y8, zastap=True):
    """Dodaje (lub zastępuje) maskę warstwy z bajtów Y u8 o rozmiarze warstwy."""
    old = layer.get_mask()
    if old is not None:
        if not zastap:
            zapisz(old, dane_y8, FMT_MASKA)
            return old
        layer.remove_mask(Gimp.MaskApplyMode.DISCARD)
    mask = layer.create_mask(Gimp.AddMaskType.WHITE)
    layer.add_mask(mask)
    zapisz(mask, dane_y8, FMT_MASKA)
    return mask


def kanal_z_maski(image, dane_y8, w, h, nazwa="Maska", wstaw=True):
    """Tworzy kanał (Gimp.Channel) z bajtów Y u8."""
    kolor = nowy_kolor(1.0, 0.0, 0.0, 1.0)
    ch = Gimp.Channel.new(image, nazwa, int(w), int(h), 50.0, kolor)
    if wstaw:
        image.insert_channel(ch, None, 0)
    zapisz(ch, dane_y8, FMT_MASKA)
    return ch


def zaznacz_z_maski(image, dane_y8, w, h, x=0, y=0, operacja=None, zachowaj_kanal=False,
                    nazwa="Maska"):
    """Ustawia zaznaczenie z maski Y u8 (w×h) położonej w (x, y) obrazu."""
    if operacja is None:
        operacja = Gimp.ChannelOps.REPLACE
    W, H = image.get_width(), image.get_height()
    if (x, y, w, h) != (0, 0, W, H):
        # rozszerz maskę do rozmiaru obrazu (kanały mają rozmiar obrazu)
        full = bytearray(W * H)
        for row in range(h):
            iy = y + row
            if iy < 0 or iy >= H:
                continue
            x0 = max(0, x)
            x1 = min(W, x + w)
            if x1 <= x0:
                continue
            src = row * w + (x0 - x)
            full[iy * W + x0: iy * W + x1] = dane_y8[src: src + (x1 - x0)]
        dane_y8, w, h = bytes(full), W, H
    ch = kanal_z_maski(image, dane_y8, w, h, nazwa, wstaw=True)
    image.select_item(operacja, ch)
    if not zachowaj_kanal:
        image.remove_channel(ch)
    return ch if zachowaj_kanal else None


def granice_zaznaczenia(image):
    """(x1, y1, x2, y2) zaznaczenia albo None, gdy brak zaznaczenia."""
    try:
        res = Gimp.Selection.bounds(image)
        # (non_empty, x1, y1, x2, y2) albo (success, non_empty, x1, y1, x2, y2)
        vals = list(res)
        bools = [v for v in vals if isinstance(v, bool)]
        ints = [v for v in vals if isinstance(v, int) and not isinstance(v, bool)]
        non_empty = bools[-1] if bools else True
        if not non_empty or len(ints) < 4:
            return None
        x1, y1, x2, y2 = ints[-4:]
        if x2 <= x1 or y2 <= y1:
            return None
        if (x1, y1, x2, y2) == (0, 0, image.get_width(), image.get_height()):
            # pełne zaznaczenie albo brak - sprawdź
            try:
                if Gimp.Selection.is_empty(image):
                    return None
            except Exception:
                pass
        return (x1, y1, x2, y2)
    except Exception:
        return None


def aktywna_warstwa(image, drawables):
    """Pierwsza zaznaczona warstwa (nie maska/kanał) albo None."""
    for d in (drawables or []):
        try:
            if d.is_layer() and not d.is_group_layer():
                return d
        except Exception:
            pass
    try:
        for d in image.get_selected_layers():
            if not d.is_group_layer():
                return d
    except Exception:
        pass
    return None


# ==========================================================================
#  Cairo
# ==========================================================================

def surface(w, h):
    """Nowa przezroczysta powierzchnia cairo ARGB32."""
    return cairo.ImageSurface(cairo.FORMAT_ARGB32, int(w), int(h))


def surface_z_warstwy(drawable):
    """Powierzchnia cairo z pikselami warstwy (własny bufor pycairo)."""
    data, w, h = czytaj(drawable, FMT_CAIRO)
    buf = bytearray(data)
    tmp = cairo.ImageSurface.create_for_data(buf, cairo.FORMAT_ARGB32, w, h, w * 4)
    out = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
    ctx = cairo.Context(out)
    ctx.set_operator(cairo.OPERATOR_SOURCE)
    ctx.set_source_surface(tmp, 0, 0)
    ctx.paint()
    out.flush()
    return out


def warstwa_z_surface(image, surf, nazwa, x=0, y=0, rodzic=None, pozycja=-1, tryb=None,
                      krycie=100.0):
    """Nowa warstwa z zawartości powierzchni cairo."""
    surf.flush()
    w, h = surf.get_width(), surf.get_height()
    layer = nowa_warstwa(image, nazwa, w, h, x, y, rodzic, pozycja, tryb, krycie)
    data = bytes(surf.get_data())
    stride = surf.get_stride()
    if stride != w * 4:
        data = b"".join(data[r * stride: r * stride + w * 4] for r in range(h))
    zapisz(layer, data, FMT_CAIRO)
    return layer


def surface_do_warstwy(layer, surf, undo=True):
    """Zapisuje powierzchnię cairo (rozmiar warstwy) do istniejącej warstwy."""
    surf.flush()
    w, h = surf.get_width(), surf.get_height()
    data = bytes(surf.get_data())
    stride = surf.get_stride()
    if stride != w * 4:
        data = b"".join(data[r * stride: r * stride + w * 4] for r in range(h))
    zapisz(layer, data, FMT_CAIRO, undo=undo)


def eksportuj_rysunek(sciezka, w, h, rysuj, fmt=None, dpi=72.0):
    """Zapisuje rysunek wektorowo. `rysuj(ctx)` rysuje w pikselach obrazu
    (0..w, 0..h). fmt: 'svg', 'pdf', 'png' albo None (wg rozszerzenia).
    Fizyczny rozmiar SVG/PDF wynika z dpi. Zwraca ścieżkę pliku."""
    if fmt is None:
        fmt = os.path.splitext(sciezka)[1].lower().lstrip(".") or "svg"
    base, ext = os.path.splitext(sciezka)
    if ext.lower().lstrip(".") != fmt:
        sciezka = (base if ext else sciezka) + "." + fmt
    folder = os.path.dirname(sciezka)
    if folder and not os.path.isdir(folder):
        os.makedirs(folder, exist_ok=True)
    k = 72.0 / (dpi if dpi and dpi > 0 else 72.0)   # px -> pt
    if fmt == "svg":
        s = cairo.SVGSurface(sciezka, w * k, h * k)
        try:
            s.set_document_unit(cairo.SVGUnit.MM)
        except Exception:
            pass
    elif fmt == "pdf":
        s = cairo.PDFSurface(sciezka, w * k, h * k)
    elif fmt == "png":
        s = surface(w, h)
        k = 1.0
    else:
        raise ValueError("Nieobsługiwany format: %s" % fmt)
    ctx = cairo.Context(s)
    ctx.scale(k, k)
    rysuj(ctx)
    if fmt == "png":
        s.write_to_png(sciezka)
    s.finish()
    return sciezka


def dpi_obrazu(image):
    try:
        res = image.get_resolution()
        vals = [v for v in res if isinstance(v, float)]
        if vals and vals[0] > 0:
            return float(vals[0])
    except Exception:
        pass
    return 72.0


# ==========================================================================
#  Pliki
# ==========================================================================

def plik_domyslny(image, poprzedni, sufiks, ext):
    """Gio.File: <folder obrazu>/<nazwa obrazu><sufiks>.<ext>; jeśli był
    poprzedni wybór - jego folder."""
    folder = None
    stem = "obraz"
    try:
        f = image.get_file() if image is not None else None
        if f is None and image is not None:
            f = image.get_imported_file()
        if f is not None and f.get_path():
            folder = os.path.dirname(f.get_path())
            stem = os.path.splitext(os.path.basename(f.get_path()))[0]
    except Exception:
        pass
    try:
        if poprzedni is not None and poprzedni.get_path():
            pdir = os.path.dirname(poprzedni.get_path())
            if os.path.isdir(pdir):
                folder = pdir
    except Exception:
        pass
    if not folder:
        folder = os.path.expanduser("~")
    return Gio.File.new_for_path(os.path.join(folder, stem + sufiks + "." + ext))


def sciezka_pliku(gfile):
    try:
        if gfile is not None and gfile.get_path():
            return gfile.get_path()
    except Exception:
        pass
    return None


def zapisz_png(drawable, sciezka):
    """Zapisuje warstwę do PNG (przez cairo, 8 bit sRGB z alfą)."""
    s = surface_z_warstwy(drawable)
    s.write_to_png(sciezka)
    return sciezka


def wczytaj_png(sciezka):
    """Wczytuje PNG do powierzchni cairo ARGB32."""
    s = cairo.ImageSurface.create_from_png(sciezka)
    if s.get_format() != cairo.FORMAT_ARGB32:
        s2 = surface(s.get_width(), s.get_height())
        c = cairo.Context(s2)
        c.set_source_surface(s, 0, 0)
        c.paint()
        s = s2
    return s


def kanal_z_surface(surf, kanal="szary"):
    """Bajty Y u8 z powierzchni cairo: 'szary' (kanał R obrazu w odcieniach
    szarości) albo 'alfa'."""
    surf.flush()
    w, h = surf.get_width(), surf.get_height()
    data = bytes(surf.get_data())
    stride = surf.get_stride()
    if stride != w * 4:
        data = b"".join(data[r * stride: r * stride + w * 4] for r in range(h))
    if sys.byteorder == "little":
        idx = {"alfa": 3, "szary": 2}[kanal]   # BGRA
    else:
        idx = {"alfa": 0, "szary": 1}[kanal]   # ARGB
    return data[idx::4]


class KatalogTymczasowy:
    """with KatalogTymczasowy() as d: ... (usuwany po zakończeniu)."""

    def __enter__(self):
        self.path = tempfile.mkdtemp(prefix="gimp_wtyczka_")
        return self.path

    def __exit__(self, *a):
        shutil.rmtree(self.path, ignore_errors=True)
        return False


# ==========================================================================
#  Programy zewnętrzne
# ==========================================================================

def _katalog_gimpa():
    try:
        return os.path.normcase(os.path.dirname(os.path.realpath(sys.executable)))
    except Exception:
        return ""


def _poza_gimpem(path):
    """True, gdy plik nie należy do instalacji GIMP-a (np. jego Pythona)."""
    if not path:
        return False
    try:
        p = os.path.normcase(os.path.realpath(path))
    except Exception:
        p = os.path.normcase(path)
    g = _katalog_gimpa()
    return not (g and p.startswith(g))


def znajdz_program(nazwy, gfile=None, kandydaci=()):
    """Szuka programu: najpierw plik wskazany w ustawieniach, potem PATH,
    potem typowe lokalizacje (mogą zawierać %ZMIENNE% i * w nazwie katalogu).
    Zwraca pełną ścieżkę albo None."""
    p = sciezka_pliku(gfile)
    if p and os.path.isfile(p):
        return p
    if isinstance(nazwy, str):
        nazwy = [nazwy]
    for n in nazwy:
        w = shutil.which(n)
        if w and _poza_gimpem(w):
            return w
    import glob
    for k in kandydaci:
        k = os.path.expandvars(os.path.expanduser(k))
        for hit in sorted(glob.glob(k), reverse=True):
            if os.path.isfile(hit):
                return hit
    return None


def znajdz_pythona(gfile=None):
    """Zwraca polecenie (listę) uruchamiające zewnętrzny Python 3 użytkownika
    (NIE Pythona GIMP-a, który nie ma bibliotek AI), albo None.
    Najpierw sprawdza dedykowane środowisko WtyczkiGimp (venv)."""
    p = sciezka_pliku(gfile)
    if p and os.path.isfile(p):
        return [p]
    # Dedykowany venv dla wtyczek AI (Windows / Linux / macOS)
    if os.name == "nt":
        venv_py = os.path.expandvars(r"%LOCALAPPDATA%\WtyczkiGimp\venv\Scripts\python.exe")
    else:
        venv_py = os.path.expanduser("~/.local/share/WtyczkiGimp/venv/bin/python")
    if os.path.isfile(venv_py):
        return [venv_py]
    if os.name == "nt":
        py = shutil.which("py")
        if py and _poza_gimpem(py):
            return [py, "-3"]
    for n in ("python3", "python"):
        w = shutil.which(n)
        if w and _poza_gimpem(w):
            return [w]
    import glob
    for k in (r"%LOCALAPPDATA%\Programs\Python\Python3*\python.exe",
              r"%LOCALAPPDATA%\Python\pythoncore-3*\python.exe",
              r"C:\Python3*\python.exe",
              r"%ProgramFiles%\Python3*\python.exe",
              "/usr/local/bin/python3", "/usr/bin/python3", "/opt/homebrew/bin/python3"):
        for hit in sorted(glob.glob(os.path.expandvars(k)), reverse=True):
            if os.path.isfile(hit):
                return [hit]
    return None


def uruchom(cmd, timeout=None, cwd=None, tekst_postepu=None, wejscie=None):
    """Uruchamia proces bez okna konsoli, w międzyczasie pulsując paskiem
    postępu GIMP-a. Zwraca (kod, stdout, stderr) jako tekst.
    timeout w sekundach (None = bez limitu)."""
    kwargs = {}
    if os.name == "nt":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    env = dict(os.environ)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env["PYTHONUTF8"] = "1"
    # Python GIMP-a ustawia własne ścieżki - nie przekazuj ich obcemu Pythonowi
    for v in ("PYTHONHOME", "PYTHONPATH", "GI_TYPELIB_PATH"):
        env.pop(v, None)
    if tekst_postepu:
        try:
            Gimp.progress_set_text(tekst_postepu)
        except Exception:
            pass
    proc = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            stdin=subprocess.PIPE if wejscie is not None else subprocess.DEVNULL,
                            env=env, **kwargs)
    start = time.time()
    data_in = wejscie.encode("utf-8") if isinstance(wejscie, str) else wejscie
    while True:
        try:
            out, err = proc.communicate(input=data_in, timeout=0.3)
            break
        except subprocess.TimeoutExpired:
            data_in = None
            try:
                Gimp.progress_pulse()
            except Exception:
                pass
            if timeout and time.time() - start > timeout:
                proc.kill()
                out, err = proc.communicate()
                raise RuntimeError("Przekroczono limit czasu (%d s): %s" % (timeout, cmd[0]))
    dec = lambda b: (b or b"").decode("utf-8", errors="replace")
    return proc.returncode, dec(out), dec(err)


def ostatnie_linie(tekst, n=12):
    lines = [l for l in (tekst or "").strip().splitlines() if l.strip()]
    return "\n".join(lines[-n:])
