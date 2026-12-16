#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Wzór bezszwowy - wtyczka do GIMP 3.x

Zamienia obraz lub aktywną warstwę w bezszwowy kafelek (seamless tile)
gotowy do powtarzania jako tekstura lub wzór GIMP-a. Obsługuje 5 metod:
  - przesunięcie o połowę (W/2, H/2) i płynne wtopienie szwów krzywą kosinusową,
  - odbicie lustrzane 2×2, w poziomie lub w pionie (w oryginalnym albo 2× rozmiarze),
  - wtapianie krawędzi dla nieregularnych tekstur.
Opcjonalnie tworzy podgląd powtarzalności (2×2 lub 3×3) i zapisuje wynik
w katalogu wzorów GIMP-a.

Menu: Filtry > Odwzorowania > Wzór bezszwowy...
"""

import math
import os
import re
import sys
import traceback

import gi
gi.require_version("Gimp", "3.0")
gi.require_version("Gegl", "0.4")
from gi.repository import Gimp, Gegl, GObject  # noqa: E402

_DIR = os.path.dirname(os.path.abspath(__file__))
for _p in (_DIR, os.path.join(os.path.dirname(_DIR), "wspolne")):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import gimp_pomoc as gp  # noqa: E402
import cairo  # noqa: E402

PROC_NAME = "plug-in-pl-wzory-bezszwowe"
PLUGIN_BINARY = "wzory-bezszwowe"

KROKI_GRADIENTU = 16


def _surface_z_warstwy(drawable):
    """Powierzchnia cairo ARGB32 z pikselami warstwy (bezpieczna pamięć cairo)."""
    data, w, h = gp.czytaj(drawable, gp.FMT_CAIRO)
    buf = bytearray(data)
    tmp_s = cairo.ImageSurface.create_for_data(buf, cairo.FORMAT_ARGB32, w, h, w * 4)
    s = gp.surface(w, h)
    c = cairo.Context(s)
    c.set_operator(cairo.OPERATOR_SOURCE)
    c.set_source_surface(tmp_s, 0, 0)
    c.paint()
    s.flush()
    return s


# --------------------------------------------------------------------------
#  Algorytmy kafelkowania (cairo - w C, bez pętli po pikselach)
# --------------------------------------------------------------------------

def _gradient_kosinus_sym(x0, y0, x1, y1, ulamek):
    """Gradient liniowy 0 -> 1 -> 0 z płynną krzywą kosinusową na obu końcach
    (strefa przejścia = ulamek długości, 0 < ulamek < 0.5)."""
    g = cairo.LinearGradient(x0, y0, x1, y1)
    u = max(0.01, min(0.49, float(ulamek)))
    g.add_color_stop_rgba(0.0, 0.0, 0.0, 0.0, 0.0)
    for k in range(1, KROKI_GRADIENTU + 1):
        t = k / float(KROKI_GRADIENTU)
        a = 0.5 * (1.0 - math.cos(math.pi * t))
        g.add_color_stop_rgba(u * t, 0.0, 0.0, 0.0, a)
    g.add_color_stop_rgba(1.0 - u, 0.0, 0.0, 0.0, 1.0)
    for k in range(1, KROKI_GRADIENTU + 1):
        t = k / float(KROKI_GRADIENTU)
        a = 0.5 * (1.0 + math.cos(math.pi * t))
        g.add_color_stop_rgba(1.0 - u + u * t, 0.0, 0.0, 0.0, a)
    return g


def _gradient_kosinus_spadek(x0, y0, x1, y1):
    """Gradient liniowy 1 -> 0 z płynną krzywą kosinusową."""
    g = cairo.LinearGradient(x0, y0, x1, y1)
    for k in range(KROKI_GRADIENTU + 1):
        t = k / float(KROKI_GRADIENTU)
        a = 0.5 * (1.0 + math.cos(math.pi * t))
        g.add_color_stop_rgba(t, 0.0, 0.0, 0.0, a)
    return g


def kafelek_offset(src, blend_pct):
    """Dwuetapowe przesunięcie o W/2 i H/2 z płynnym kosinusowym wtopieniem szwów."""
    W, H = src.get_width(), src.get_height()
    u = max(0.05, min(0.45, blend_pct / 100.0))

    # Etap 1: bezszwowość pozioma (przesunięcie W/2, maska 1D po X)
    hx = W // 2
    s_h = gp.surface(W, H)
    ctx = cairo.Context(s_h)
    pat_src = cairo.SurfacePattern(src)
    pat_src.set_extend(cairo.EXTEND_REPEAT)
    ctx.save()
    ctx.translate(-hx, 0)
    ctx.set_operator(cairo.OPERATOR_SOURCE)
    ctx.set_source(pat_src)
    ctx.paint()
    ctx.restore()

    gx = _gradient_kosinus_sym(0.0, 0.0, float(W), 0.0, u)
    ctx.set_operator(cairo.OPERATOR_DEST_OUT)
    ctx.set_source(gx)
    ctx.paint()
    ctx.set_operator(cairo.OPERATOR_ADD)
    ctx.set_source_surface(src, 0, 0)
    ctx.mask(gx)

    # Etap 2: bezszwowość pionowa (przesunięcie H/2, maska 1D po Y)
    hy = H // 2
    s_out = gp.surface(W, H)
    ctx = cairo.Context(s_out)
    pat_h = cairo.SurfacePattern(s_h)
    pat_h.set_extend(cairo.EXTEND_REPEAT)
    ctx.save()
    ctx.translate(0, -hy)
    ctx.set_operator(cairo.OPERATOR_SOURCE)
    ctx.set_source(pat_h)
    ctx.paint()
    ctx.restore()

    gy = _gradient_kosinus_sym(0.0, 0.0, 0.0, float(H), u)
    ctx.set_operator(cairo.OPERATOR_DEST_OUT)
    ctx.set_source(gy)
    ctx.paint()
    ctx.set_operator(cairo.OPERATOR_ADD)
    ctx.set_source_surface(s_h, 0, 0)
    ctx.mask(gy)

    return s_out


def kafelek_edge_blend(src, blend_pct):
    """Wtapianie przeciwległych krawędzi (nakładka z krzywą kosinusową)
    i płynne dopasowanie z powrotem do rozmiaru W×H."""
    W, H = src.get_width(), src.get_height()
    if W < 4 or H < 4:
        return kafelek_offset(src, blend_pct)

    u = max(0.05, min(0.45, blend_pct / 100.0))
    bw = max(1, min(W // 2 - 1, int(round(W * u))))
    bh = max(1, min(H // 2 - 1, int(round(H * u))))
    W1 = W - bw
    H1 = H - bh

    # Etap 1: wtopienie prawej krawędzi w lewą -> W1 × H
    s_h = gp.surface(W1, H)
    ctx = cairo.Context(s_h)
    ctx.set_operator(cairo.OPERATOR_SOURCE)
    ctx.set_source_surface(src, 0, 0)
    ctx.paint()

    gx = _gradient_kosinus_spadek(0.0, 0.0, float(bw), 0.0)
    ctx.save()
    ctx.rectangle(0, 0, bw, H)
    ctx.clip()
    ctx.set_operator(cairo.OPERATOR_DEST_OUT)
    ctx.set_source(gx)
    ctx.paint()
    ctx.set_operator(cairo.OPERATOR_ADD)
    ctx.set_source_surface(src, -W1, 0)
    ctx.mask(gx)
    ctx.restore()

    # Etap 2: wtopienie dolnej krawędzi w górną -> W1 × H1
    s_v = gp.surface(W1, H1)
    ctx = cairo.Context(s_v)
    ctx.set_operator(cairo.OPERATOR_SOURCE)
    ctx.set_source_surface(s_h, 0, 0)
    ctx.paint()

    gy = _gradient_kosinus_spadek(0.0, 0.0, 0.0, float(bh))
    ctx.save()
    ctx.rectangle(0, 0, W1, bh)
    ctx.clip()
    ctx.set_operator(cairo.OPERATOR_DEST_OUT)
    ctx.set_source(gy)
    ctx.paint()
    ctx.set_operator(cairo.OPERATOR_ADD)
    ctx.set_source_surface(s_h, 0, -H1)
    ctx.mask(gy)
    ctx.restore()

    # Skalowanie z powrotem do W × H z zawijaniem krawędzi (EXTEND_REPEAT)
    s_out = gp.surface(W, H)
    ctx = cairo.Context(s_out)
    ctx.set_operator(cairo.OPERATOR_SOURCE)
    ctx.scale(W / float(W1), H / float(H1))
    pat = cairo.SurfacePattern(s_v)
    pat.set_extend(cairo.EXTEND_REPEAT)
    pat.set_filter(cairo.FILTER_BILINEAR)
    ctx.set_source(pat)
    ctx.paint()
    return s_out


def kafelek_odbicie(src, metoda, zachowaj_rozmiar):
    """Odbicie lustrzane: mirror-xy (2×2), mirror-x (poziomo) lub mirror-y (pionowo)."""
    W, H = src.get_width(), src.get_height()
    ox = metoda in ("mirror-xy", "mirror-x")
    oy = metoda in ("mirror-xy", "mirror-y")

    if zachowaj_rozmiar:
        out_w, out_h = W, H
        sx = 0.5 if ox else 1.0
        sy = 0.5 if oy else 1.0
    else:
        out_w = W * 2 if ox else W
        out_h = H * 2 if oy else H
        sx = 1.0
        sy = 1.0

    half_w = out_w / 2.0 if ox else float(out_w)
    half_h = out_h / 2.0 if oy else float(out_h)

    s_out = gp.surface(out_w, out_h)
    ctx = cairo.Context(s_out)
    ctx.set_operator(cairo.OPERATOR_SOURCE)

    def rysuj_cwiartke(clip_x, clip_y, clip_w, clip_h, tx, ty, fx, fy):
        ctx.save()
        ctx.rectangle(clip_x, clip_y, clip_w, clip_h)
        ctx.clip()
        ctx.translate(tx, ty)
        ctx.scale(fx, fy)
        ctx.set_source_surface(src, 0, 0)
        ctx.paint()
        ctx.restore()

    # Lewa-góra (normalna)
    rysuj_cwiartke(0, 0, half_w, half_h, 0.0, 0.0, sx, sy)
    if ox:
        # Prawa-góra (odbicie X)
        rysuj_cwiartke(half_w, 0, out_w - half_w, half_h, float(out_w), 0.0, -sx, sy)
    if oy:
        # Lewa-dół (odbicie Y)
        rysuj_cwiartke(0, half_h, half_w, out_h - half_h, 0.0, float(out_h), sx, -sy)
    if ox and oy:
        # Prawa-dół (odbicie X i Y)
        rysuj_cwiartke(half_w, half_h, out_w - half_w, out_h - half_h,
                       float(out_w), float(out_h), -sx, -sy)

    return s_out


def stworz_podglad(tile_surf, n, nazwa):
    """Tworzy nowy obraz z powtórzonym kafelkiem n×n."""
    tw, th = tile_surf.get_width(), tile_surf.get_height()
    pw, ph = tw * n, th * n
    skala = 1.0
    maks = max(pw, ph)
    if maks > 4096:
        skala = 4096.0 / float(maks)
        pw = max(1, int(round(pw * skala)))
        ph = max(1, int(round(ph * skala)))

    s = gp.surface(pw, ph)
    ctx = cairo.Context(s)
    ctx.set_operator(cairo.OPERATOR_SOURCE)
    if skala != 1.0:
        ctx.scale(skala, skala)
    pat = cairo.SurfacePattern(tile_surf)
    pat.set_extend(cairo.EXTEND_REPEAT)
    pat.set_filter(cairo.FILTER_BILINEAR)
    ctx.set_source(pat)
    ctx.paint()

    img, layer = gp.nowy_obraz(pw, ph, nazwa_warstwy=nazwa, pokaz=False)
    gp.surface_do_warstwy(layer, s, undo=False)
    try:
        Gimp.Display.new(img)
    except Exception:
        pass
    return img


def zapisz_wzor_gimpa(tile_surf, nazwa_wzoru):
    """Zapisuje kafelek jako PNG w katalogu wzorów GIMP-a i odświeża listę wzorów."""
    bezpieczna = re.sub(r'[\\/:*?"<>|]+', "_", (nazwa_wzoru or "").strip())
    if not bezpieczna:
        bezpieczna = "Wzor_bezszwowy"
    if not bezpieczna.lower().endswith(".png"):
        bezpieczna += ".png"
    katalog = os.path.join(Gimp.directory(), "patterns")
    os.makedirs(katalog, exist_ok=True)
    sciezka = os.path.join(katalog, bezpieczna)
    tile_surf.flush()
    tile_surf.write_to_png(sciezka)
    try:
        Gimp.patterns_refresh()
    except Exception:
        pass
    return sciezka


# --------------------------------------------------------------------------
#  Wtyczka
# --------------------------------------------------------------------------

class WzoryBezszwowe(Gimp.PlugIn):

    def do_query_procedures(self):
        return [PROC_NAME]

    def do_set_i18n(self, name):
        return False

    def do_create_procedure(self, name):
        p = Gimp.ImageProcedure.new(self, name, Gimp.PDBProcType.PLUGIN, self.run, None)
        p.set_image_types("*")
        p.set_sensitivity_mask(Gimp.ProcedureSensitivityMask.DRAWABLE |
                               Gimp.ProcedureSensitivityMask.DRAWABLES)
        p.set_menu_label("Wzór bezszwowy...")
        p.add_menu_path("<Image>/Filters/Map")
        p.set_documentation(
            "Tworzy bezszwowy kafelek (wzór) metodą przesunięcia, odbicia lub wtapiania krawędzi",
            "Zamienia obraz lub aktywną warstwę w bezszwowy kafelek gotowy do powtarzania. "
            "Dostępne metody: przesunięcie W/2, H/2 z kosinusowym wtopieniem szwów, odbicie "
            "lustrzane (2×2, w poziomie lub w pionie) oraz wtapianie krawędzi dla tekstur. "
            "Może wygenerować podgląd siatki 2×2 lub 3×3 i zapisać wynik jako wzór GIMP-a.",
            name)
        p.set_attribution("Wtyczki GIMP PL", "Wtyczki GIMP PL", "2026")
        f = GObject.ParamFlags.READWRITE

        src = Gimp.Choice.new()
        src.add("visible", 0, "Widoczny obraz", "")
        src.add("layer", 1, "Aktywna warstwa", "")
        p.add_choice_argument("source", "Ź_ródło", "Co zamienić na wzór bezszwowy",
                              src, "visible", f)

        method = Gimp.Choice.new()
        method.add("offset", 0, "Przesunięcie (W/2, H/2) i wtopienie szwów", "")
        method.add("mirror-xy", 1, "Odbicie lustrzane 2×2", "")
        method.add("mirror-x", 2, "Odbicie lustrzane w poziomie", "")
        method.add("mirror-y", 3, "Odbicie lustrzane w pionie", "")
        method.add("edge-blend", 4, "Wtapianie krawędzi (tekstury)", "")
        p.add_choice_argument("method", "_Metoda", "Algorytm tworzenia bezszwowego kafelka",
                              method, "offset", f)

        p.add_int_argument("blend-width", "Szerokość strefy _przejścia [%]",
                           "Szerokość płynnego wtapiania dla metod Przesunięcie i Wtapianie krawędzi",
                           5, 45, 25, f)

        p.add_boolean_argument("mirror-keep-size", "Zachowaj oryginalny _rozmiar przy odbiciu",
                               "Wyłączone - powiększa kafelek 2× w osi odbicia",
                               True, f)

        prev = Gimp.Choice.new()
        prev.add("none", 0, "Brak", "")
        prev.add("2x2", 1, "Podgląd 2×2 (nowy obraz)", "")
        prev.add("3x3", 2, "Podgląd 3×3 (nowy obraz)", "")
        p.add_choice_argument("preview-tiles", "Podgląd po_wtarzalności",
                              "Tworzy dodatkowy obraz z powtórzonym kafelkiem",
                              prev, "none", f)

        p.add_boolean_argument("save-pattern", "_Zapisz jako wzór GIMP-a",
                               "Zapisuje wynik jako PNG w katalogu patterns i odświeża wzory",
                               False, f)

        p.add_string_argument("pattern-name", "_Nazwa wzoru",
                              "Nazwa pliku PNG w katalogu wzorów GIMP-a",
                              "Wzor bezszwowy", f)
        return p

    # ----------------------------------------------------------------------

    def run(self, procedure, run_mode, image, drawables, config, run_data):
        Gegl.init(None)
        if not gp.okno(procedure, config, run_mode, PLUGIN_BINARY, "Wzór bezszwowy"):
            return gp.anuluj(procedure)

        source = config.get_property("source")
        method = config.get_property("method")
        blend_width = int(config.get_property("blend-width"))
        mirror_keep_size = bool(config.get_property("mirror-keep-size"))
        preview_tiles = config.get_property("preview-tiles")
        save_pattern = bool(config.get_property("save-pattern"))
        pattern_name = config.get_property("pattern-name") or "Wzor bezszwowy"

        warstwa = None
        if source == "layer":
            warstwa = gp.aktywna_warstwa(image, drawables)
            if warstwa is None:
                return gp.blad(procedure, "Zaznacz warstwę (nie grupę ani maskę).")
            _ok, ox, oy = warstwa.get_offsets()
        else:
            ox, oy = 0, 0

        Gimp.progress_init("Tworzenie wzoru bezszwowego...")
        image.undo_group_start()
        info = ""
        try:
            tmp, tmp_layer, _skala = gp.obraz_roboczy(image, warstwa, max_rozmiar=0, z_alfa=True)
            try:
                src_surf = _surface_z_warstwy(tmp_layer)
            finally:
                tmp.delete()
            Gimp.progress_update(0.25)

            Gimp.progress_set_text("Generowanie kafelka...")
            if method == "offset":
                tile_surf = kafelek_offset(src_surf, blend_width)
                nazwa_w = "Wzór bezszwowy (przesunięcie)"
            elif method == "edge-blend":
                tile_surf = kafelek_edge_blend(src_surf, blend_width)
                nazwa_w = "Wzór bezszwowy (krawędzie)"
            elif method in ("mirror-xy", "mirror-x", "mirror-y"):
                tile_surf = kafelek_odbicie(src_surf, method, mirror_keep_size)
                etyk = {"mirror-xy": "odbicie 2×2", "mirror-x": "odbicie X",
                        "mirror-y": "odbicie Y"}[method]
                nazwa_w = "Wzór bezszwowy (%s)" % etyk
            else:
                raise RuntimeError("Nieznana metoda: %s" % method)
            Gimp.progress_update(0.70)

            tw, th = tile_surf.get_width(), tile_surf.get_height()
            if method.startswith("mirror-") and not mirror_keep_size:
                # Jeśli kafelek jest większy niż płótno, dopasuj płótno
                if tw > image.get_width() or th > image.get_height():
                    image.resize(max(tw, image.get_width()),
                                 max(th, image.get_height()), 0, 0)
                    ox, oy = 0, 0

            gp.warstwa_z_surface(image, tile_surf, nazwa_w, ox, oy, None, 0)
            Gimp.progress_update(0.85)

            if preview_tiles in ("2x2", "3x3"):
                n = 2 if preview_tiles == "2x2" else 3
                Gimp.progress_set_text("Tworzenie podglądu %s..." % preview_tiles)
                stworz_podglad(tile_surf, n, "Podgląd wzoru %s" % preview_tiles)

            if save_pattern:
                Gimp.progress_set_text("Zapisywanie wzoru GIMP-a...")
                sciezka = zapisz_wzor_gimpa(tile_surf, pattern_name)
                info = "Zapisano wzór: %s" % sciezka

            Gimp.progress_update(1.0)
        except Exception as e:
            traceback.print_exc()
            return gp.blad(procedure, "Błąd tworzenia wzoru bezszwowego: %s" % e)
        finally:
            image.undo_group_end()
            Gimp.progress_end()

        Gimp.displays_flush()
        if info:
            gp.komunikat(run_mode, info)
        return gp.sukces(procedure)


Gimp.main(WzoryBezszwowe.__gtype__, sys.argv)
