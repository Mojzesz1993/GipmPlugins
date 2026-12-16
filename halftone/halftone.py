#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Halftone - wtyczka do GIMP 3.x

Zamienia obraz na raster drukarski: kropki (koła, kwadraty, romby, elipsy)
albo linie, których wielkość zależy od jasności. Tryby: jeden kolor,
kropki w kolorach oryginału oraz rozbicie CMYK na 4 warstwy z klasycznymi
kątami rastra. Wynik trafia na nową warstwę (lub grupę) i opcjonalnie
do pliku wektorowego SVG / PDF (np. do sitodruku, lasera, plotera).

Menu: Filtry > Artystyczne > Halftone (raster druku)...
"""

import math
import os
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

PROC_NAME = "plug-in-pl-halftone"
PLUGIN_BINARY = "halftone"

# kolory i kąty separacji CMYK (kąt względem ustawionego kąta głównego - 45°)
CMYK = [
    ("Cyjan (C)", (0.0, 0.68, 0.94), 15.0, 0),
    ("Magenta (M)", (0.93, 0.0, 0.55), 75.0, 1),
    ("Żółty (Y)", (1.0, 0.95, 0.0), 0.0, 2),
    ("Czarny (K)", (0.0, 0.0, 0.0), 45.0, 3),
]


# --------------------------------------------------------------------------
#  Próbkowanie obrazu
# --------------------------------------------------------------------------

class Probnik:
    """Dwuliniowe próbkowanie zmniejszonej kopii obrazu (kanały 0..1,
    przezroczystość mieszana z bielą)."""

    def __init__(self, rgba, w, h, skala):
        self.w, self.h, self.skala = w, h, skala
        n = w * h
        r = [0.0] * n
        g = [0.0] * n
        b = [0.0] * n
        for i in range(n):
            j = i * 4
            a = rgba[j + 3] / 255.0
            ia = 1.0 - a
            r[i] = (rgba[j] / 255.0) * a + ia
            g[i] = (rgba[j + 1] / 255.0) * a + ia
            b[i] = (rgba[j + 2] / 255.0) * a + ia
        self.r, self.g, self.b = r, g, b

    def rgb(self, x, y):
        """Kolor w punkcie (x, y) we współrzędnych oryginału."""
        u = x / self.skala - 0.5
        v = y / self.skala - 0.5
        w, h = self.w, self.h
        if u < 0:
            u = 0.0
        elif u > w - 1:
            u = float(w - 1)
        if v < 0:
            v = 0.0
        elif v > h - 1:
            v = float(h - 1)
        x0 = int(u)
        y0 = int(v)
        x1 = x0 + 1 if x0 < w - 1 else x0
        y1 = y0 + 1 if y0 < h - 1 else y0
        fx = u - x0
        fy = v - y0
        i00 = y0 * w + x0
        i10 = y0 * w + x1
        i01 = y1 * w + x0
        i11 = y1 * w + x1
        w00 = (1 - fx) * (1 - fy)
        w10 = fx * (1 - fy)
        w01 = (1 - fx) * fy
        w11 = fx * fy
        r, g, b = self.r, self.g, self.b
        return (r[i00] * w00 + r[i10] * w10 + r[i01] * w01 + r[i11] * w11,
                g[i00] * w00 + g[i10] * w10 + g[i01] * w01 + g[i11] * w11,
                b[i00] * w00 + b[i10] * w10 + b[i01] * w01 + b[i11] * w11)


def jasnosc(rgb):
    return 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]


def cmyk(rgb):
    r, g, b = rgb
    k = 1.0 - max(r, g, b)
    if k >= 0.9999:
        return (0.0, 0.0, 0.0, 1.0)
    d = 1.0 - k
    return ((1.0 - r - k) / d, (1.0 - g - k) / d, (1.0 - b - k) / d, k)


# --------------------------------------------------------------------------
#  Geometria rastra
# --------------------------------------------------------------------------

def punkty_rastra(W, H, cela, kat_deg):
    """Generator (x, y) środków komórek obróconej siatki pokrywającej W×H."""
    t = math.radians(kat_deg)
    ct, st = math.cos(t), math.sin(t)
    cx, cy = W / 2.0, H / 2.0
    R = math.hypot(W, H) / 2.0 + cela
    n = int(R / cela) + 1
    for j in range(-n, n + 1):
        v = (j + 0.5) * cela
        for i in range(-n, n + 1):
            u = (i + 0.5) * cela
            x = cx + u * ct - v * st
            y = cy + u * st + v * ct
            if -cela <= x <= W + cela and -cela <= y <= H + cela:
                yield x, y


R_MAX = 0.7072  # promień koła, przy którym sąsiednie koła zakrywają całą komórkę


def dodaj_ksztalt(ctx, ksztalt, x, y, c, cela, t):
    """Dodaje do ścieżki cairo kształt o pokryciu c (0..1) komórki."""
    if c <= 0.002:
        return
    if c > 1.0:
        c = 1.0
    if ksztalt == "kolo":
        if c <= math.pi / 4:
            r = cela * math.sqrt(c / math.pi)
        else:
            r = cela * (0.5 + (c - math.pi / 4) / (1 - math.pi / 4) * (R_MAX - 0.5))
        ctx.new_sub_path()
        ctx.arc(x, y, r, 0, 2 * math.pi)
        ctx.close_path()
        return
    ct, st = math.cos(t), math.sin(t)
    if ksztalt == "kwadrat":
        a = cela * math.sqrt(c) / 2.0
        pts = [(-a, -a), (a, -a), (a, a), (-a, a)]
    elif ksztalt == "romb":
        d = cela * min(1.0, math.sqrt(c / 2.0) * 1.0)
        pts = [(0, -d), (d, 0), (0, d), (-d, 0)]
    elif ksztalt == "linia":
        a = cela / 2.0 + 0.01  # lekka zakładka, żeby linie się łączyły
        b = cela * c / 2.0
        pts = [(-a, -b), (a, -b), (a, b), (-a, b)]
    elif ksztalt == "elipsa":
        if c <= math.pi / 4:
            r = cela * math.sqrt(c / math.pi)
        else:
            r = cela * (0.5 + (c - math.pi / 4) / (1 - math.pi / 4) * (R_MAX - 0.5))
        ctx.save()
        ctx.translate(x, y)
        ctx.rotate(t)
        ctx.scale(1.4, 0.72)
        ctx.new_sub_path()
        ctx.arc(0, 0, r, 0, 2 * math.pi)
        ctx.close_path()
        ctx.restore()
        return
    else:
        return
    first = True
    for px, py in pts:
        X = x + px * ct - py * st
        Y = y + px * st + py * ct
        if first:
            ctx.move_to(X, Y)
            first = False
        else:
            ctx.line_to(X, Y)
    ctx.close_path()


class Ustawienia:
    pass


def pokrycie_mono(o, rgb):
    L = jasnosc(rgb)
    if o.gamma != 1.0:
        L = L ** o.gamma
    c = 1.0 - L
    if o.odwroc:
        c = 1.0 - c
    return c


def rysuj_separacje(ctx, o, probnik, W, H, ox, oy, separacja, postep=None):
    """Rysuje jedną separację (lub tryb mono/kolor) w kontekście ctx.
    (ox, oy) - przesunięcie obszaru źródłowego w obrazie (dla próbnika)."""
    if separacja is None:
        kat = o.kat
    else:
        kat = separacja[2] + (o.kat - 45.0)
    t = math.radians(kat)
    pts = list(punkty_rastra(W, H, o.cela, kat))
    n = len(pts)
    krok = max(1, n // 50)
    if o.tryb == "kolor":
        for i, (x, y) in enumerate(pts):
            rgb = probnik.rgb(x, y)
            c = pokrycie_mono(o, rgb)
            if c <= 0.002:
                continue
            dodaj_ksztalt(ctx, o.ksztalt, x, y, c, o.cela, t)
            ctx.set_source_rgb(*rgb) if not o.odwroc else ctx.set_source_rgb(*rgb)
            ctx.fill()
            if postep and i % krok == 0:
                postep(i / float(n))
        return
    for i, (x, y) in enumerate(pts):
        rgb = probnik.rgb(x, y)
        if separacja is None:
            c = pokrycie_mono(o, rgb)
        else:
            c = cmyk(rgb)[separacja[3]]
            if o.gamma != 1.0:
                c = c ** (1.0 / o.gamma)
            if o.odwroc:
                c = 1.0 - c
        dodaj_ksztalt(ctx, o.ksztalt, x, y, c, o.cela, t)
        if postep and i % krok == 0:
            postep(i / float(n))
    ctx.fill()


# --------------------------------------------------------------------------
#  Wtyczka
# --------------------------------------------------------------------------

class Halftone(Gimp.PlugIn):

    def do_query_procedures(self):
        return [PROC_NAME]

    def do_set_i18n(self, name):
        return False

    def do_create_procedure(self, name):
        p = Gimp.ImageProcedure.new(self, name, Gimp.PDBProcType.PLUGIN, self.run, None)
        p.set_image_types("*")
        p.set_sensitivity_mask(Gimp.ProcedureSensitivityMask.DRAWABLE |
                               Gimp.ProcedureSensitivityMask.DRAWABLES)
        p.set_menu_label("Halftone (raster druku)...")
        p.add_menu_path("<Image>/Filters/Artistic")
        p.set_documentation(
            "Raster drukarski: kropki lub linie zależne od jasności, z eksportem do SVG/PDF",
            "Tworzy nową warstwę z rastrem (halftone). Tryby: jeden kolor, kropki w kolorach "
            "oryginału, rozbicie CMYK na 4 warstwy w trybie mnożenia. Kształty: koło, kwadrat, "
            "romb, elipsa, linia. Wynik można zapisać wektorowo do SVG lub PDF.",
            name)
        p.set_attribution("Wtyczki GIMP PL", "Wtyczki GIMP PL", "2026")
        f = GObject.ParamFlags.READWRITE

        src = Gimp.Choice.new()
        src.add("visible", 0, "Widoczny obraz", "")
        src.add("layer", 1, "Aktywna warstwa", "")
        p.add_choice_argument("source", "Ź_ródło", "Co zamienić na raster", src, "visible", f)

        mode = Gimp.Choice.new()
        mode.add("mono", 0, "Jeden kolor (farba na papierze)", "")
        mode.add("kolor", 1, "Kropki w kolorach oryginału", "")
        mode.add("cmyk", 2, "CMYK - 4 warstwy (mnożenie)", "")
        p.add_choice_argument("mode", "_Tryb", "Tryb rastra", mode, "mono", f)

        shape = Gimp.Choice.new()
        shape.add("kolo", 0, "Koło", "")
        shape.add("kwadrat", 1, "Kwadrat", "")
        shape.add("romb", 2, "Romb", "")
        shape.add("elipsa", 3, "Elipsa", "")
        shape.add("linia", 4, "Linia", "")
        p.add_choice_argument("shape", "_Kształt", "Kształt punktu rastra", shape, "kolo", f)

        p.add_double_argument("cell", "_Wielkość komórki [px]",
                              "Odległość między środkami punktów rastra", 2.0, 500.0, 10.0, f)
        p.add_double_argument("angle", "_Kąt [°]",
                              "Kąt rastra (w trybie CMYK: kąt kanału K; pozostałe są przesunięte)",
                              -90.0, 90.0, 45.0, f)
        p.add_double_argument("gamma", "_Gamma",
                              "Poniżej 1 - jaśniej (mniejsze kropki), powyżej 1 - ciemniej",
                              0.1, 5.0, 1.0, f)
        p.add_boolean_argument("invert", "_Odwróć", "Duże punkty w jasnych miejscach", False, f)
        p.add_color_argument("ink", "Kolor _farby", "Kolor punktów (tryb jednego koloru)", False,
                             gp.nowy_kolor(0, 0, 0), f)
        p.add_color_argument("paper", "Kolor _papieru", "Kolor tła", False,
                             gp.nowy_kolor(1, 1, 1), f)
        p.add_boolean_argument("fill-paper", "Wypełnij _tło kolorem papieru",
                               "Wyłączone - punkty na przezroczystym tle", True, f)

        exp = Gimp.Choice.new()
        exp.add("none", 0, "Nie zapisuj", "")
        exp.add("svg", 1, "SVG", "")
        exp.add("pdf", 2, "PDF", "")
        p.add_choice_argument("export", "_Eksport wektorowy", "Zapis rastra do pliku", exp, "none", f)
        p.add_file_argument("export-file", "_Plik eksportu", "Plik SVG lub PDF",
                            Gimp.FileChooserAction.SAVE, True, None, f)
        return p

    # ----------------------------------------------------------------------

    def run(self, procedure, run_mode, image, drawables, config, run_data):
        Gegl.init(None)
        if run_mode == Gimp.RunMode.INTERACTIVE:
            if gp.sciezka_pliku(config.get_property("export-file")) is None:
                config.set_property("export-file",
                                    gp.plik_domyslny(image, None, "-halftone", "svg"))
        if not gp.okno(procedure, config, run_mode, PLUGIN_BINARY, "Halftone (raster druku)"):
            return gp.anuluj(procedure)

        o = Ustawienia()
        o.zrodlo = config.get_property("source")
        o.tryb = config.get_property("mode")
        o.ksztalt = config.get_property("shape")
        o.cela = float(config.get_property("cell"))
        o.kat = float(config.get_property("angle"))
        o.gamma = float(config.get_property("gamma"))
        o.odwroc = bool(config.get_property("invert"))
        o.farba = gp.kolor_rgba(config.get_property("ink"), (0, 0, 0, 1))
        o.papier = gp.kolor_rgba(config.get_property("paper"), (1, 1, 1, 1))
        o.tlo = bool(config.get_property("fill-paper"))
        eksport = config.get_property("export")
        plik = gp.sciezka_pliku(config.get_property("export-file"))

        warstwa = None
        if o.zrodlo == "layer":
            warstwa = gp.aktywna_warstwa(image, drawables)
            if warstwa is None:
                return gp.blad(procedure, "Zaznacz warstwę (nie grupę ani maskę).")
            _ok, ox, oy = warstwa.get_offsets()
            W, H = warstwa.get_width(), warstwa.get_height()
        else:
            ox, oy = 0, 0
            W, H = image.get_width(), image.get_height()

        Gimp.progress_init("Halftone...")
        image.undo_group_start()
        try:
            maks = int(max(W, H) * 2.0 / o.cela) + 2
            maks = max(32, min(maks, max(W, H)))
            rgba, ww, wh, skala = gp.piksele(image, warstwa, maks)
            probnik = Probnik(rgba, ww, wh, skala)
            Gimp.progress_update(0.05)

            separacje = [s for s in CMYK] if o.tryb == "cmyk" else [None]

            def rysuj_tlo(ctx):
                if o.tlo:
                    ctx.set_source_rgba(*o.papier)
                    ctx.rectangle(0, 0, W, H)
                    ctx.fill()

            def ustaw_kolor(ctx, sep):
                if sep is None:
                    ctx.set_source_rgba(*o.farba)
                else:
                    ctx.set_source_rgb(*sep[1])

            # --- warstwy w GIMP-ie
            if o.tryb == "cmyk":
                grupa = gp.nowa_grupa(image, "Halftone CMYK")
                rodzic, poz = grupa, 0
            else:
                grupa, rodzic, poz = None, None, -1

            nsep = len(separacje)
            for k, sep in enumerate(separacje):
                s = gp.surface(W, H)
                ctx = cairo.Context(s)
                ctx.set_fill_rule(cairo.FILL_RULE_WINDING)
                if o.tryb != "cmyk":
                    rysuj_tlo(ctx)
                ustaw_kolor(ctx, sep)
                base = 0.05 + 0.85 * k / nsep

                def post(fr, base=base):
                    Gimp.progress_update(base + 0.85 / nsep * fr)

                rysuj_separacje(ctx, o, probnik, W, H, ox, oy, sep, post)
                nazwa = "Halftone" if sep is None else sep[0]
                tryb = Gimp.LayerMode.MULTIPLY if o.tryb == "cmyk" else None
                gp.warstwa_z_surface(image, s, nazwa, ox, oy, rodzic,
                                     0 if rodzic is not None else -1, tryb)
            if o.tryb == "cmyk" and o.tlo:
                s = gp.surface(W, H)
                ctx = cairo.Context(s)
                rysuj_tlo(ctx)
                gp.warstwa_z_surface(image, s, "Papier", ox, oy, grupa, len(separacje))

            # --- eksport
            info = ""
            if eksport != "none":
                if not plik:
                    raise RuntimeError("Nie wybrano pliku eksportu.")
                Gimp.progress_set_text("Zapis %s..." % eksport.upper())

                def rysuj_wszystko(ctx):
                    rysuj_tlo(ctx)
                    for sep in separacje:
                        if sep is not None:
                            ctx.set_operator(cairo.OPERATOR_MULTIPLY)
                        ustaw_kolor(ctx, sep)
                        rysuj_separacje(ctx, o, probnik, W, H, ox, oy, sep)
                    ctx.set_operator(cairo.OPERATOR_OVER)

                plik = gp.eksportuj_rysunek(plik, W, H, rysuj_wszystko, eksport,
                                            gp.dpi_obrazu(image))
                info = "Zapisano: %s" % plik
            Gimp.progress_update(1.0)
        except Exception as e:
            traceback.print_exc()
            return gp.blad(procedure, "Błąd halftone: %s" % e)
        finally:
            image.undo_group_end()
            Gimp.progress_end()

        Gimp.displays_flush()
        if info:
            gp.komunikat(run_mode, info)
        return gp.sukces(procedure)


Gimp.main(Halftone.__gtype__, sys.argv)
