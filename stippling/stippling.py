#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Stippling (kropkowanie) - wtyczka do GIMP 3.x

Zamienia obraz na tysiące punktów (kropek), których zagęszczenie i opcjonalnie
wielkość zależą od jasności oryginału. Daje efekt rysunku tuszem (stippling)
oraz gotowy materiał pod grawerowanie laserowe lub ploter (eksport SVG / PDF).

Metody:
  * weighted - ważone próbkowanie z relaksacją odpychającą na siatce 2D
               (rozkład zbliżony do blue-noise, kropki nie nachodzą na siebie),
  * dither   - dithering Floyd-Steinberg zamieniony na kropki o stałym promieniu,
  * random   - szybkie ważone próbkowanie bez relaksacji.

Menu: Filtry > Artystyczne > Stippling (kropkowanie)...
"""

import bisect
import math
import os
import random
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

PROC_NAME = "plug-in-pl-stippling"
PLUGIN_BINARY = "stippling"
TAU = 2.0 * math.pi


# --------------------------------------------------------------------------
#  Próbkowanie obrazu i mapa gęstości
# --------------------------------------------------------------------------

class MapaObrazu:
    """Przechowuje zmniejszoną kopię obrazu: mapę gęstości (0..1) oraz RGB."""

    def __init__(self, rgba, w, h, W, H, gamma, invert):
        self.w = w
        self.h = h
        self.W = float(W)
        self.H = float(H)
        self.sx = float(W) / w
        self.sy = float(H) / h
        n = w * h
        r = [0.0] * n
        g = [0.0] * n
        b = [0.0] * n
        dark = [0.0] * n
        use_gamma = abs(gamma - 1.0) > 1e-6
        for i in range(n):
            j = i * 4
            a = rgba[j + 3] / 255.0
            ia = 1.0 - a
            ri = (rgba[j] / 255.0) * a + ia
            gi_ = (rgba[j + 1] / 255.0) * a + ia
            bi = (rgba[j + 2] / 255.0) * a + ia
            r[i] = ri
            g[i] = gi_
            b[i] = bi
            lum = 0.299 * ri + 0.587 * gi_ + 0.114 * bi
            if use_gamma:
                lum = lum ** gamma
            d = lum if invert else (1.0 - lum)
            dark[i] = d if d > 0.0 else 0.0
        self.r = r
        self.g = g
        self.b = b
        self.dark = dark

    def gestosc(self, x, y):
        ix = int(x / self.sx)
        iy = int(y / self.sy)
        if ix < 0:
            ix = 0
        elif ix >= self.w:
            ix = self.w - 1
        if iy < 0:
            iy = 0
        elif iy >= self.h:
            iy = self.h - 1
        return self.dark[iy * self.w + ix]

    def rgb(self, x, y):
        ix = int(x / self.sx)
        iy = int(y / self.sy)
        if ix < 0:
            ix = 0
        elif ix >= self.w:
            ix = self.w - 1
        if iy < 0:
            iy = 0
        elif iy >= self.h:
            iy = self.h - 1
        idx = iy * self.w + ix
        return (self.r[idx], self.g[idx], self.b[idx])


# --------------------------------------------------------------------------
#  Algorytmy generowania kropek
# --------------------------------------------------------------------------

def _probkuj_cdf(mapa, liczba, rng):
    """Ważone próbkowanie punktów według mapy gęstości (dystrybuanta + bisect).
    Zwraca listy (xs, ys)."""
    dark = mapa.dark
    n = len(dark)
    cdf = [0.0] * n
    acc = 0.0
    for i in range(n):
        acc += dark[i]
        cdf[i] = acc
    if acc <= 1e-9:
        return [], []
    w = mapa.w
    sx = mapa.sx
    sy = mapa.sy
    W = mapa.W
    H = mapa.H
    xs = [0.0] * liczba
    ys = [0.0] * liczba
    rand = rng.random
    bleft = bisect.bisect_left
    for k in range(liczba):
        idx = bleft(cdf, rand() * acc)
        if idx >= n:
            idx = n - 1
        py = idx // w
        px = idx - py * w
        x = (px + rand()) * sx
        y = (py + rand()) * sy
        if x < 0.0:
            x = 0.0
        elif x > W:
            x = W
        if y < 0.0:
            y = 0.0
        elif y > H:
            y = H
        xs[k] = x
        ys[k] = y
    return xs, ys


def _relaksuj(xs, ys, mapa, min_r, max_r, kroki, rng, postep=None):
    """Przyspieszona relaksacja odpychająca na siatce przestrzennej 2D.
    Zapobiega nakładaniu się kropek i tworzy organiczny rozkład blue-noise."""
    n = len(xs)
    if n < 2 or kroki <= 0:
        return
    W = mapa.W
    H = mapa.H
    # Całkowita masa gęstości w pikselach docelowych
    total_mass = sum(mapa.dark) * mapa.sx * mapa.sy
    if total_mass <= 1e-6:
        return
    base_area = total_mass / float(n)
    avg_spacing = math.sqrt((W * H) / float(n))
    max_spacing = min(max(W, H) * 0.12, max(avg_spacing * 2.5, max_r * 4.0))
    cell = max(4.0, max_spacing)
    gw = max(1, int(math.ceil(W / cell)))
    gh = max(1, int(math.ceil(H / cell)))
    inv_cell = 1.0 / cell

    # Oblicz docelowy odstęp dla każdego punktu (zależny od lokalnej gęstości)
    dr = max(0.0, max_r - min_r)
    sqrt = math.sqrt

    for step in range(kroki):
        # Zaktualizuj lokalny docelowy odstęp dla każdego punktu
        spacings = [0.0] * n
        for i in range(n):
            d = mapa.gestosc(xs[i], ys[i])
            r_i = min_r + dr * d
            # Idealna odległość między sąsiadami przy lokalnej gęstości d
            s_i = 1.05 * sqrt(base_area / max(d, 0.03))
            min_sep = r_i * 2.05
            if s_i < min_sep:
                s_i = min_sep
            elif s_i > cell:
                s_i = cell
            spacings[i] = s_i

        # Zbuduj siatkę przestrzenną 2D
        grid = [[] for _ in range(gw * gh)]
        for i in range(n):
            cx = int(xs[i] * inv_cell)
            cy = int(ys[i] * inv_cell)
            if cx < 0:
                cx = 0
            elif cx >= gw:
                cx = gw - 1
            if cy < 0:
                cy = 0
            elif cy >= gh:
                cy = gh - 1
            grid[cy * gw + cx].append(i)

        fx = [0.0] * n
        fy = [0.0] * n
        damp = 0.35 * (1.0 - 0.3 * step / float(kroki))

        # Sprawdź pary w obrębie komórki i 4 sąsiednich komórek (symetrycznie)
        for cy in range(gh):
            row_off = cy * gw
            for cx in range(gw):
                cell_pts = grid[row_off + cx]
                m = len(cell_pts)
                if m == 0:
                    continue
                # Pary wewnątrz tej samej komórki
                for a in range(m):
                    i = cell_pts[a]
                    xi = xs[i]
                    yi = ys[i]
                    si = spacings[i]
                    for b in range(a + 1, m):
                        j = cell_pts[b]
                        dx = xi - xs[j]
                        dy = yi - ys[j]
                        target = 0.5 * (si + spacings[j])
                        d2 = dx * dx + dy * dy
                        if d2 < target * target:
                            if d2 > 1e-12:
                                dist = sqrt(d2)
                                push = (target - dist) / dist * damp
                                px = dx * push
                                py = dy * push
                            else:
                                ang = rng.random() * TAU
                                px = math.cos(ang) * target * 0.25
                                py = math.sin(ang) * target * 0.25
                            fx[i] += px
                            fy[i] += py
                            fx[j] -= px
                            fy[j] -= py

                # Pary z 4 sąsiednimi komórkami: (cx+1, cy), (cx-1, cy+1), (cx, cy+1), (cx+1, cy+1)
                neighbors = []
                if cx + 1 < gw:
                    neighbors.append(row_off + cx + 1)
                if cy + 1 < gh:
                    next_row = (cy + 1) * gw
                    if cx > 0:
                        neighbors.append(next_row + cx - 1)
                    neighbors.append(next_row + cx)
                    if cx + 1 < gw:
                        neighbors.append(next_row + cx + 1)

                for nidx in neighbors:
                    npts = grid[nidx]
                    if not npts:
                        continue
                    for i in cell_pts:
                        xi = xs[i]
                        yi = ys[i]
                        si = spacings[i]
                        for j in npts:
                            dx = xi - xs[j]
                            dy = yi - ys[j]
                            target = 0.5 * (si + spacings[j])
                            d2 = dx * dx + dy * dy
                            if d2 < target * target:
                                if d2 > 1e-12:
                                    dist = sqrt(d2)
                                    push = (target - dist) / dist * damp
                                    px = dx * push
                                    py = dy * push
                                else:
                                    ang = rng.random() * TAU
                                    px = math.cos(ang) * target * 0.25
                                    py = math.sin(ang) * target * 0.25
                                fx[i] += px
                                fy[i] += py
                                fx[j] -= px
                                fy[j] -= py

        # Zastosuj przesunięcia, chroniąc przed ucieczką w całkowicie białe tło
        for i in range(n):
            mx = fx[i]
            my = fy[i]
            if mx == 0.0 and my == 0.0:
                continue
            # Ogranicz maksymalny krok do połowy odstępu
            lim = spacings[i] * 0.5
            m2 = mx * mx + my * my
            if m2 > lim * lim:
                k = lim / sqrt(m2)
                mx *= k
                my *= k
            nx = xs[i] + mx
            ny = ys[i] + my
            if nx < 0.0:
                nx = 0.0
            elif nx > W:
                nx = W
            if ny < 0.0:
                ny = 0.0
            elif ny > H:
                ny = H
            old_d = mapa.gestosc(xs[i], ys[i])
            new_d = mapa.gestosc(nx, ny)
            if new_d >= 0.01 or new_d >= old_d:
                xs[i] = nx
                ys[i] = ny

        if postep:
            postep((step + 1) / float(kroki))


def generuj_kropki_dither(mapa, dot_count, min_r):
    """Dithering Floyd-Steinberg zamieniony na kropki o stałym promieniu."""
    W = mapa.W
    H = mapa.H
    aspect = W / max(1.0, H)
    # Przy 50% szarości połowa komórek siatki dostaje kropkę
    gh = max(10, int(round(math.sqrt(dot_count * 2.0 / max(0.05, aspect)))))
    gw = max(10, int(round(gh * aspect)))
    gw = min(gw, int(W))
    gh = min(gh, int(H))

    err = [0.0] * (gw * gh)
    step_x = W / float(gw)
    step_y = H / float(gh)
    for gy in range(gh):
        cy = (gy + 0.5) * step_y
        off = gy * gw
        for gx in range(gw):
            cx = (gx + 0.5) * step_x
            err[off + gx] = mapa.gestosc(cx, cy)

    kropki = []
    for gy in range(gh):
        off = gy * gw
        cy = (gy + 0.5) * step_y
        has_next_row = (gy + 1 < gh)
        next_off = off + gw
        for gx in range(gw):
            idx = off + gx
            old = err[idx]
            if old >= 0.5:
                val = 1.0
                kropki.append(((gx + 0.5) * step_x, cy, min_r))
            else:
                val = 0.0
            qe = old - val
            if gx + 1 < gw:
                err[idx + 1] += qe * (7.0 / 16.0)
            if has_next_row:
                if gx > 0:
                    err[next_off + gx - 1] += qe * (3.0 / 16.0)
                err[next_off + gx] += qe * (5.0 / 16.0)
                if gx + 1 < gw:
                    err[next_off + gx + 1] += qe * (1.0 / 16.0)
    return kropki


def generuj_kropki(mapa, metoda, dot_count, min_r, max_r, relax_steps, seed, postep=None):
    """Zwraca listę kropek (x, y, r) we współrzędnych obrazu docelowego."""
    if metoda == "dither":
        kropki = generuj_kropki_dither(mapa, dot_count, min_r)
        if postep:
            postep(1.0)
        return kropki

    rng = random.Random(seed)
    xs, ys = _probkuj_cdf(mapa, dot_count, rng)
    if postep:
        postep(0.25 if metoda == "weighted" and relax_steps > 0 else 0.9)

    if metoda == "weighted" and relax_steps > 0 and len(xs) > 1:
        def post_rel(f):
            if postep:
                postep(0.25 + 0.65 * f)
        _relaksuj(xs, ys, mapa, min_r, max_r, relax_steps, rng, post_rel)

    dr = max(0.0, max_r - min_r)
    kropki = []
    for i in range(len(xs)):
        x = xs[i]
        y = ys[i]
        d = mapa.gestosc(x, y)
        if d <= 0.002:
            continue
        r = min_r + dr * d
        kropki.append((x, y, r))
    if postep:
        postep(1.0)
    return kropki


def rysuj_kropki(ctx, kropki, W, H, mapa, color_mode, ink_rgba, paper_rgba, fill_paper):
    """Rysuje tło oraz wszystkie kropki w kontekście cairo."""
    if fill_paper:
        ctx.set_source_rgba(*paper_rgba)
        ctx.rectangle(0, 0, W, H)
        ctx.fill()

    if not kropki:
        return

    if color_mode == "color":
        for x, y, r in kropki:
            rgb = mapa.rgb(x, y)
            ctx.set_source_rgb(rgb[0], rgb[1], rgb[2])
            ctx.arc(x, y, r, 0.0, TAU)
            ctx.fill()
    else:
        ctx.set_source_rgba(*ink_rgba)
        batch = 4000
        for i, (x, y, r) in enumerate(kropki):
            ctx.new_sub_path()
            ctx.arc(x, y, r, 0.0, TAU)
            if (i + 1) % batch == 0:
                ctx.fill()
        if len(kropki) % batch != 0:
            ctx.fill()


# --------------------------------------------------------------------------
#  Wtyczka GIMP
# --------------------------------------------------------------------------

class Stippling(Gimp.PlugIn):

    def do_query_procedures(self):
        return [PROC_NAME]

    def do_set_i18n(self, name):
        return False

    def do_create_procedure(self, name):
        p = Gimp.ImageProcedure.new(self, name, Gimp.PDBProcType.PLUGIN, self.run, None)
        p.set_image_types("*")
        p.set_sensitivity_mask(Gimp.ProcedureSensitivityMask.DRAWABLE |
                               Gimp.ProcedureSensitivityMask.DRAWABLES)
        p.set_menu_label("Stippling (kropkowanie)...")
        p.add_menu_path("<Image>/Filters/Artistic")
        p.set_documentation(
            "Rysunek z tysięcy kropek (stippling) o zagęszczeniu zależnym od jasności, z eksportem SVG/PDF",
            "Tworzy nową warstwę złożoną z punktów o rozkładzie zależnym od jasności obrazu. "
            "Obsługuje ważone próbkowanie z relaksacją odpychającą (efekt tuszu), dithering "
            "Floyd-Steinberg (stały promień — idealny pod laser) oraz szybkie losowanie. "
            "Wynik można wyeksportować wektorowo do SVG lub PDF.",
            name)
        p.set_attribution("Wtyczki GIMP PL", "Wtyczki GIMP PL", "2026")
        f = GObject.ParamFlags.READWRITE

        src = Gimp.Choice.new()
        src.add("visible", 0, "Widoczny obraz", "")
        src.add("layer", 1, "Aktywna warstwa", "")
        p.add_choice_argument("source", "Ź_ródło", "Co zamienić na kropki", src, "visible", f)

        met = Gimp.Choice.new()
        met.add("weighted", 0, "Ważone z relaksacją (organiczne / blue-noise)", "")
        met.add("dither", 1, "Dithering Floyd-Steinberg (szybki, pod laser)", "")
        met.add("random", 2, "Szybkie ważone losowanie (bez relaksacji)", "")
        p.add_choice_argument("method", "_Metoda", "Algorytm rozmieszczania kropek", met, "weighted", f)

        p.add_int_argument("dot-count", "_Liczba kropek",
                           "Liczba punktów (dla ditheringu określa gęstość siatki)",
                           200, 60000, 6000, f)
        p.add_double_argument("min-radius", "_Min. promień kropki [px]",
                              "Najmniejszy promień kropki (w trybie dithering — stały promień)",
                              0.3, 20.0, 1.2, f)
        p.add_double_argument("max-radius", "Ma_ks. promień kropki [px]",
                              "Największy promień kropki (równy min. = jednakowe kropki pod laser)",
                              0.3, 30.0, 2.5, f)
        p.add_int_argument("relax-steps", "Kroki _relaksacji",
                           "Liczba iteracji wygładzania rozkładu (dla metody ważonej)",
                           0, 10, 3, f)
        p.add_double_argument("gamma", "_Gamma",
                              "Korekcja tonów (poniżej 1 = jaśniej, powyżej 1 = ciemniej)",
                              0.2, 4.0, 1.2, f)
        p.add_boolean_argument("invert", "_Odwróć jasność",
                               "Więcej kropek w jasnych obszarach zamiast ciemnych", False, f)

        cmode = Gimp.Choice.new()
        cmode.add("mono", 0, "Jeden kolor (tusz na papierze)", "")
        cmode.add("color", 1, "Kolory z obrazu", "")
        p.add_choice_argument("color-mode", "Tryb _koloru", "Kolorowanie kropek", cmode, "mono", f)

        p.add_color_argument("ink-color", "Kolor _tuszu",
                             "Kolor kropek (w trybie jednego koloru)", False,
                             gp.nowy_kolor(0, 0, 0), f)
        p.add_color_argument("paper-color", "Kolor _papieru",
                             "Kolor tła", False,
                             gp.nowy_kolor(1, 1, 1), f)
        p.add_boolean_argument("fill-paper", "Wypełnij _tło kolorem papieru",
                               "Wyłączone — kropki na przezroczystej warstwie", True, f)
        p.add_int_argument("seed", "_Ziarno losowości",
                           "Powtarzalny rozkład kropek dla tego samego ziarna",
                           0, 99999, 42, f)

        exp = Gimp.Choice.new()
        exp.add("none", 0, "Nie zapisuj", "")
        exp.add("svg", 1, "SVG", "")
        exp.add("pdf", 2, "PDF", "")
        p.add_choice_argument("export", "_Eksport wektorowy",
                              "Zapis kropek do pliku wektorowego", exp, "none", f)
        p.add_file_argument("export-file", "_Plik eksportu", "Plik SVG lub PDF",
                            Gimp.FileChooserAction.SAVE, True, None, f)
        return p

    # ----------------------------------------------------------------------

    def run(self, procedure, run_mode, image, drawables, config, run_data):
        Gegl.init(None)
        if run_mode == Gimp.RunMode.INTERACTIVE:
            if gp.sciezka_pliku(config.get_property("export-file")) is None:
                config.set_property("export-file",
                                    gp.plik_domyslny(image, None, "-stippling", "svg"))
        if not gp.okno(procedure, config, run_mode, PLUGIN_BINARY, "Stippling (kropkowanie)"):
            return gp.anuluj(procedure)

        zrodlo = config.get_property("source")
        metoda = config.get_property("method")
        dot_count = int(config.get_property("dot-count"))
        min_r = float(config.get_property("min-radius"))
        max_r = float(config.get_property("max-radius"))
        if max_r < min_r:
            max_r = min_r
        relax_steps = int(config.get_property("relax-steps"))
        gamma = float(config.get_property("gamma"))
        invert = bool(config.get_property("invert"))
        color_mode = config.get_property("color-mode")
        ink_rgba = gp.kolor_rgba(config.get_property("ink-color"), (0.0, 0.0, 0.0, 1.0))
        paper_rgba = gp.kolor_rgba(config.get_property("paper-color"), (1.0, 1.0, 1.0, 1.0))
        fill_paper = bool(config.get_property("fill-paper"))
        seed = int(config.get_property("seed"))
        eksport = config.get_property("export")
        plik = gp.sciezka_pliku(config.get_property("export-file"))

        warstwa = None
        if zrodlo == "layer":
            warstwa = gp.aktywna_warstwa(image, drawables)
            if warstwa is None:
                return gp.blad(procedure, "Zaznacz warstwę (nie grupę ani maskę).")
            _ok, ox, oy = warstwa.get_offsets()
            W, H = warstwa.get_width(), warstwa.get_height()
        else:
            ox, oy = 0, 0
            W, H = image.get_width(), image.get_height()

        Gimp.progress_init("Stippling...")
        image.undo_group_start()
        try:
            maks = min(max(W, H), 600)
            rgba, ww, wh, _skala = gp.piksele(image, warstwa, maks)
            mapa = MapaObrazu(rgba, ww, wh, W, H, gamma, invert)
            Gimp.progress_update(0.10)

            def post(fr):
                Gimp.progress_update(0.10 + 0.70 * fr)

            kropki = generuj_kropki(mapa, metoda, dot_count, min_r, max_r,
                                    relax_steps, seed, post)

            Gimp.progress_set_text("Rysowanie kropek...")
            surf = gp.surface(W, H)
            ctx = cairo.Context(surf)
            rysuj_kropki(ctx, kropki, W, H, mapa, color_mode,
                         ink_rgba, paper_rgba, fill_paper)
            Gimp.progress_update(0.90)

            nazwa = "Stippling (%s)" % metoda
            gp.warstwa_z_surface(image, surf, nazwa, ox, oy)

            info = ""
            if eksport != "none":
                if not plik:
                    raise RuntimeError("Nie wybrano pliku eksportu.")
                Gimp.progress_set_text("Zapis %s..." % eksport.upper())

                def rysuj_eksport(c):
                    rysuj_kropki(c, kropki, W, H, mapa, color_mode,
                                 ink_rgba, paper_rgba, fill_paper)

                plik = gp.eksportuj_rysunek(plik, W, H, rysuj_eksport, eksport,
                                            gp.dpi_obrazu(image))
                info = "Zapisano (%d kropek): %s" % (len(kropki), plik)
            Gimp.progress_update(1.0)
        except Exception as e:
            traceback.print_exc()
            return gp.blad(procedure, "Błąd stipplingu: %s" % e)
        finally:
            image.undo_group_end()
            Gimp.progress_end()

        Gimp.displays_flush()
        if info:
            gp.komunikat(run_mode, info)
        return gp.sukces(procedure)


Gimp.main(Stippling.__gtype__, sys.argv)
