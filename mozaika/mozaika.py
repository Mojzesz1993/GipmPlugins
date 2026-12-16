#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Mozaika - wtyczka do GIMP 3.x

Zamienia obraz na mozaikę z płytek (kwadraty, cegiełki, sześciokąty,
trójkąty lub nieregularne wielokąty Woronoja) z konfigurowalną fugą,
wariacją koloru płytek, efektem 3D (wypukłe krawędzie) oraz eksportem
wektorowym do SVG lub PDF.

Menu: Filtry > Artystyczne > Mozaika...
"""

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

PROC_NAME = "plug-in-pl-mozaika"
PLUGIN_BINARY = "mozaika"


class Ustawienia:
    pass


# --------------------------------------------------------------------------
#  Próbkowanie obrazu
# --------------------------------------------------------------------------

class Probnik:
    """Dwuliniowe próbkowanie zmniejszonej kopii obrazu (kanały 0..1,
    przezroczystość mieszana z kolorem fugi)."""

    def __init__(self, rgba, w, h, skala, tlo_rgb=(0.2, 0.2, 0.2)):
        self.w, self.h, self.skala = w, h, skala
        tr, tg, tb = tlo_rgb[0], tlo_rgb[1], tlo_rgb[2]
        n = w * h
        r = [0.0] * n
        g = [0.0] * n
        b = [0.0] * n
        for i in range(n):
            j = i * 4
            a = rgba[j + 3] / 255.0
            ia = 1.0 - a
            r[i] = (rgba[j] / 255.0) * a + tr * ia
            g[i] = (rgba[j + 1] / 255.0) * a + tg * ia
            b[i] = (rgba[j + 2] / 255.0) * a + tb * ia
        self.r, self.g, self.b = r, g, b

    def rgb(self, x, y):
        u = x / self.skala - 0.5
        v = y / self.skala - 0.5
        w, h = self.w, self.h
        if u < 0.0:
            u = 0.0
        elif u > w - 1:
            u = float(w - 1)
        if v < 0.0:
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
        w00 = (1.0 - fx) * (1.0 - fy)
        w10 = fx * (1.0 - fy)
        w01 = (1.0 - fx) * fy
        w11 = fx * fy
        r, g, b = self.r, self.g, self.b
        return (
            r[i00] * w00 + r[i10] * w10 + r[i01] * w01 + r[i11] * w11,
            g[i00] * w00 + g[i10] * w10 + g[i01] * w01 + g[i11] * w11,
            b[i00] * w00 + b[i10] * w10 + b[i01] * w01 + b[i11] * w11,
        )


# --------------------------------------------------------------------------
#  Geometria płytek
# --------------------------------------------------------------------------

def zapewnij_cw(poly):
    """Zapewnia orientację zgodną ze wskazówkami zegara w układzie ekranowym
    (oś Y w dół -> pole zorientowane > 0)."""
    n = len(poly)
    if n < 3:
        return poly
    area2 = 0.0
    x0, y0 = poly[-1]
    for x1, y1 in poly:
        area2 += x0 * y1 - x1 * y0
        x0, y0 = x1, y1
    if area2 < 0.0:
        poly = list(reversed(poly))
    return poly


def srodek_wielokata(poly):
    n = len(poly)
    if n == 0:
        return (0.0, 0.0)
    sx = sum(p[0] for p in poly) / n
    sy = sum(p[1] for p in poly) / n
    return (sx, sy)


def przytnij_polplaszczyzna(poly, px, py, qx, qy):
    """Algorytm Sutherlanda-Hodgmana: przycina wielokąt wypukły `poly`
    do półpłaszczyzny bliższej punktu P niż punktu Q."""
    if not poly:
        return poly
    nx = qx - px
    ny = qy - py
    mx = 0.5 * (px + qx)
    my = 0.5 * (py + qy)

    # szybkie sprawdzenie, czy jakiekolwiek wierzchołki wystają poza półpłaszczyznę
    dists = [(x - mx) * nx + (y - my) * ny for x, y in poly]
    if max(dists) <= 0.0:
        return poly
    if min(dists) > 0.0:
        return []

    out = []
    n = len(poly)
    ax, ay = poly[-1]
    da = dists[-1]
    for i in range(n):
        bx, by = poly[i]
        db = dists[i]
        in_a = da <= 0.0
        in_b = db <= 0.0
        if in_a and in_b:
            out.append((bx, by))
        elif in_a and not in_b:
            denom = da - db
            if abs(denom) > 1e-12:
                t = da / denom
                out.append((ax + t * (bx - ax), ay + t * (by - ay)))
        elif not in_a and in_b:
            denom = da - db
            if abs(denom) > 1e-12:
                t = da / denom
                out.append((ax + t * (bx - ax), ay + t * (by - ay)))
            out.append((bx, by))
        ax, ay, da = bx, by, db
    return out


def generuj_plytki(W, H, ksztalt, s, seed):
    """Zwraca listę (cx, cy, poly) wszystkich płytek pokrywających prostokąt W×H.
    Wszystkie wielokąty mają orientację CW (w układzie ekranowym Y w dół)."""
    plytki = []

    if ksztalt == "square":
        cols = int(math.ceil(W / s))
        rows = int(math.ceil(H / s))
        for r in range(rows):
            y0 = r * s
            y1 = y0 + s
            cy = y0 + 0.5 * s
            for c in range(cols):
                x0 = c * s
                x1 = x0 + s
                plytki.append((x0 + 0.5 * s, cy,
                               [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]))

    elif ksztalt == "brick":
        bw = s * 1.4
        bh = s * 0.7
        rows = int(math.ceil(H / bh))
        cols = int(math.ceil(W / bw)) + 1
        for r in range(rows):
            y0 = r * bh
            y1 = y0 + bh
            cy = y0 + 0.5 * bh
            shift = -0.5 * bw if (r % 2 == 1) else 0.0
            for c in range(cols):
                x0 = c * bw + shift
                x1 = x0 + bw
                if x1 <= 0.0 or x0 >= W:
                    continue
                plytki.append((x0 + 0.5 * bw, cy,
                               [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]))

    elif ksztalt == "hex":
        # sześciokąty pointy-top o odległości między środkami równej s
        R = s / math.sqrt(3.0)
        dx = s
        dy = 1.5 * R
        katy = [math.radians(a) for a in (30, 90, 150, 210, 270, 330)]
        off = [(R * math.cos(k), R * math.sin(k)) for k in katy]
        rows = int(math.ceil(H / dy)) + 2
        cols = int(math.ceil(W / dx)) + 2
        for r in range(-1, rows):
            cy = r * dy
            shift = 0.5 * dx if (r % 2 != 0) else 0.0
            for c in range(-1, cols):
                cx = c * dx + shift
                if cx + R < 0.0 or cx - R > W or cy + R < 0.0 or cy - R > H:
                    continue
                poly = [(cx + ox, cy + oy) for ox, oy in off]
                plytki.append((cx, cy, zapewnij_cw(poly)))

    elif ksztalt == "triangle":
        # siatka trójkątów równobocznych o boku s
        a = s
        th = a * math.sqrt(3.0) / 2.0
        rows = int(math.ceil(H / th)) + 1
        cols = int(math.ceil(W / (0.5 * a))) + 2
        for r in range(rows):
            y0 = r * th
            y1 = y0 + th
            for c in range(-1, cols):
                x = c * 0.5 * a
                up = ((r + c) % 2 == 0)
                if up:
                    poly = [(x + 0.5 * a, y0), (x + a, y1), (x, y1)]
                else:
                    poly = [(x, y0), (x + a, y0), (x + 0.5 * a, y1)]
                # pomiń trójkąty w całości poza obrazem
                xs = (poly[0][0], poly[1][0], poly[2][0])
                if max(xs) <= 0.0 or min(xs) >= W:
                    continue
                cx = (poly[0][0] + poly[1][0] + poly[2][0]) / 3.0
                cy = (poly[0][1] + poly[1][1] + poly[2][1]) / 3.0
                plytki.append((cx, cy, zapewnij_cw(poly)))

    elif ksztalt == "voronoi":
        rng = random.Random(seed)
        cols = int(math.ceil(W / s))
        rows = int(math.ceil(H / s))
        # margines 2 komórek z każdej strony zapewnia poprawne domknięcie brzegów
        pad = 2
        gw = cols + 2 * pad
        gh = rows + 2 * pad
        punkty = [None] * (gw * gh)
        for gy in range(gh):
            by = (gy - pad) * s
            row_off = gy * gw
            for gx in range(gw):
                bx = (gx - pad) * s
                px = bx + (0.15 + 0.70 * rng.random()) * s
                py = by + (0.15 + 0.70 * rng.random()) * s
                punkty[row_off + gx] = (px, py)

        # przycinamy dla komórek pokrywających obraz (z 1-komórkowym zapasem)
        rad = 2.0 * s
        for gy in range(1, gh - 1):
            for gx in range(1, gw - 1):
                px, py = punkty[gy * gw + gx]
                poly = [
                    (px - rad, py - rad),
                    (px + rad, py - rad),
                    (px + rad, py + rad),
                    (px - rad, py + rad),
                ]
                # najpierw 8 najbliższych sąsiadów (3×3), potem pierścień 5×5
                for dy_n in (-1, 0, 1):
                    ny_i = gy + dy_n
                    row_off = ny_i * gw
                    for dx_n in (-1, 0, 1):
                        if dx_n == 0 and dy_n == 0:
                            continue
                        qx, qy = punkty[row_off + gx + dx_n]
                        poly = przytnij_polplaszczyzna(poly, px, py, qx, qy)
                        if len(poly) < 3:
                            break
                    if len(poly) < 3:
                        break

                if len(poly) >= 3:
                    for dy_n in (-2, -1, 0, 1, 2):
                        ny_i = gy + dy_n
                        if ny_i < 0 or ny_i >= gh:
                            continue
                        row_off = ny_i * gw
                        for dx_n in (-2, -1, 0, 1, 2):
                            if abs(dx_n) <= 1 and abs(dy_n) <= 1:
                                continue
                            nx_i = gx + dx_n
                            if nx_i < 0 or nx_i >= gw:
                                continue
                            qx, qy = punkty[row_off + nx_i]
                            poly = przytnij_polplaszczyzna(poly, px, py, qx, qy)
                            if len(poly) < 3:
                                break
                        if len(poly) < 3:
                            break

                if len(poly) < 3:
                    continue
                # odrzuć wielokąty w całości poza obrazem
                xs = [p[0] for p in poly]
                ys = [p[1] for p in poly]
                if max(xs) <= 0.0 or min(xs) >= W or max(ys) <= 0.0 or min(ys) >= H:
                    continue
                cx, cy = srodek_wielokata(poly)
                plytki.append((cx, cy, zapewnij_cw(poly)))

    return plytki


# --------------------------------------------------------------------------
#  Rysowanie mozaiki w cairo (warstwa i eksport SVG/PDF)
# --------------------------------------------------------------------------

def dodaj_sciezke(ctx, poly):
    x0, y0 = poly[0]
    ctx.move_to(x0, y0)
    for x, y in poly[1:]:
        ctx.line_to(x, y)
    ctx.close_path()


def rysuj_bevel(ctx, poly, bevel_w, grout_w):
    """Rysuje wypukłe krawędzie (3D) wewnątrz wielokąta płytki.
    Światło z lewego górnego rogu (-0.707, -0.707)."""
    ctx.save()
    dodaj_sciezke(ctx, poly)
    ctx.clip()

    stroke_w = grout_w + 2.0 * bevel_w
    ctx.set_line_width(stroke_w)
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)

    inv_sq2 = 0.70710678
    n = len(poly)
    for i in range(n):
        x0, y0 = poly[i]
        x1, y1 = poly[(i + 1) % n]
        dx = x1 - x0
        dy = y1 - y0
        dl = math.hypot(dx, dy)
        if dl < 1e-6:
            continue
        # dla orientacji CW w układzie ekranowym Y-w-dół normalna zewnętrzna to (dy, -dx) / dl
        nx = dy / dl
        ny = -dx / dl
        # iloczyn skalarny z kierunkiem światła (-1, -1) / sqrt(2)
        dot = -(nx + ny) * inv_sq2
        if dot > 0.05:
            ctx.set_source_rgba(1.0, 1.0, 1.0, 0.36 * dot)
        elif dot < -0.05:
            ctx.set_source_rgba(0.0, 0.0, 0.0, 0.42 * (-dot))
        else:
            continue
        ctx.move_to(x0, y0)
        ctx.line_to(x1, y1)
        ctx.stroke()

    ctx.restore()


def przypisz_kolory(plytki, probnik, jitter, seed):
    """Zwraca listę kolorów (r, g, b) dla każdej płytki (z opcjonalnym jitterem)."""
    rng = random.Random(seed ^ 0x5A3C9)
    kolory = []
    for cx, cy, _poly in plytki:
        r, g, b = probnik.rgb(cx, cy)
        if jitter > 0.0:
            d = rng.uniform(-jitter, jitter)
            r = max(0.0, min(1.0, r + d))
            g = max(0.0, min(1.0, g + d))
            b = max(0.0, min(1.0, b + d))
        kolory.append((r, g, b))
    return kolory


def rysuj_mozaike(ctx, W, H, plytki, kolory, o, postep=None):
    """Rysuje kompletną mozaikę (tło fugi, płytki, opcjonalny bevel 3D, fuga)."""
    ctx.save()
    ctx.rectangle(0, 0, W, H)
    ctx.clip()

    # tło w kolorze fugi (zapobiega prześwitom na krawędziach i antyaliasingu)
    ctx.set_source_rgb(o.fuga_kolor[0], o.fuga_kolor[1], o.fuga_kolor[2])
    ctx.rectangle(0, 0, W, H)
    ctx.fill()

    n = len(plytki)
    krok = max(1, n // 40)
    bevel_w = max(1.0, min(4.0, o.rozmiar * 0.11))

    # 1. Wypełnienie płytek i opcjonalny bevel 3D
    bez_fugi = (o.fuga_szer <= 0.0)
    if bez_fugi:
        ctx.set_line_width(0.75)
        ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    for i, ((_cx, _cy, poly), rgb) in enumerate(zip(plytki, kolory)):
        dodaj_sciezke(ctx, poly)
        ctx.set_source_rgb(rgb[0], rgb[1], rgb[2])
        if bez_fugi:
            ctx.fill_preserve()
            ctx.stroke()
        else:
            ctx.fill()
        if o.bevel:
            rysuj_bevel(ctx, poly, bevel_w, o.fuga_szer)
        if postep and i % krok == 0:
            postep(0.85 * (i / float(max(1, n))))

    # 2. Fuga na krawędziach wszystkich płytek
    if o.fuga_szer > 0.0:
        ctx.set_source_rgb(o.fuga_kolor[0], o.fuga_kolor[1], o.fuga_kolor[2])
        ctx.set_line_width(o.fuga_szer)
        ctx.set_line_join(cairo.LINE_JOIN_ROUND)
        ctx.set_line_cap(cairo.LINE_CAP_ROUND)
        for i, (_cx, _cy, poly) in enumerate(plytki):
            dodaj_sciezke(ctx, poly)
            # rysuj partiami, żeby nie budować gigantycznej ścieżki dla tysięcy płytek
            if i % 256 == 255:
                ctx.stroke()
        ctx.stroke()

    if postep:
        postep(1.0)
    ctx.restore()


# --------------------------------------------------------------------------
#  Wtyczka
# --------------------------------------------------------------------------

class Mozaika(Gimp.PlugIn):

    def do_query_procedures(self):
        return [PROC_NAME]

    def do_set_i18n(self, name):
        return False

    def do_create_procedure(self, name):
        p = Gimp.ImageProcedure.new(self, name, Gimp.PDBProcType.PLUGIN, self.run, None)
        p.set_image_types("*")
        p.set_sensitivity_mask(Gimp.ProcedureSensitivityMask.DRAWABLE |
                               Gimp.ProcedureSensitivityMask.DRAWABLES)
        p.set_menu_label("Mozaika...")
        p.add_menu_path("<Image>/Filters/Artistic")
        p.set_documentation(
            "Mozaika z płytek (kwadraty, cegiełki, sześciokąty, trójkąty, Woronoj) z eksportem SVG/PDF",
            "Tworzy nową warstwę z mozaiką z płytek w kolorach oryginału. Obsługuje 5 kształtów "
            "(kwadraty, cegiełki, sześciokąty, trójkąty, nieregularne wielokąty Woronoja), "
            "konfigurowalną fugę, wariację koloru płytek, efekt 3D (wypukłość krawędzi) "
            "oraz wektorowy eksport do SVG lub PDF.",
            name)
        p.set_attribution("Wtyczki GIMP PL", "Wtyczki GIMP PL", "2026")
        f = GObject.ParamFlags.READWRITE

        src = Gimp.Choice.new()
        src.add("visible", 0, "Widoczny obraz", "")
        src.add("layer", 1, "Aktywna warstwa", "")
        p.add_choice_argument("source", "Ź_ródło", "Co zamienić na mozaikę", src, "visible", f)

        sh = Gimp.Choice.new()
        sh.add("square", 0, "Kwadraty", "")
        sh.add("brick", 1, "Cegiełki (przesunięte rzędy)", "")
        sh.add("hex", 2, "Sześciokąty (plaster miodu)", "")
        sh.add("triangle", 3, "Trójkąty", "")
        sh.add("voronoi", 4, "Woronoj (nieregularne wielokąty)", "")
        p.add_choice_argument("shape", "_Kształt płytek", "Kształt pojedynczych płytek mozaiki",
                              sh, "hex", f)

        p.add_double_argument("tile-size", "_Wielkość płytki [px]",
                              "Średni rozmiar płytki w pikselach", 6.0, 300.0, 24.0, f)
        p.add_double_argument("grout-width", "_Grubość fugi [px]",
                              "Szerokość spoiny między płytkami (0 — bez fugi)", 0.0, 20.0, 2.0, f)
        p.add_color_argument("grout-color", "Kolor _fugi", "Kolor spoiny między płytkami",
                             False, gp.nowy_kolor(0.2, 0.2, 0.2), f)
        p.add_double_argument("color-jitter", "Wariacja _koloru",
                              "Lekka losowa zmiana jasności każdej płytki dla naturalnego efektu",
                              0.0, 0.3, 0.05, f)
        p.add_boolean_argument("bevel", "Efekt _3D (wypukłe krawędzie)",
                               "Rozjaśnia górne/lewe i przyciemnia dolne/prawe krawędzie płytek",
                               True, f)
        p.add_int_argument("seed", "_Ziarno losowości",
                           "Ziarno generatora dla wariacji koloru i kształtu Woronoja",
                           0, 99999, 42, f)

        exp = Gimp.Choice.new()
        exp.add("none", 0, "Nie zapisuj", "")
        exp.add("svg", 1, "SVG", "")
        exp.add("pdf", 2, "PDF", "")
        p.add_choice_argument("export", "_Eksport wektorowy", "Zapis mozaiki jako wektorowy plik",
                              exp, "none", f)
        p.add_file_argument("export-file", "_Plik eksportu", "Plik SVG lub PDF",
                            Gimp.FileChooserAction.SAVE, True, None, f)
        return p

    # ----------------------------------------------------------------------

    def run(self, procedure, run_mode, image, drawables, config, run_data):
        Gegl.init(None)
        if run_mode == Gimp.RunMode.INTERACTIVE:
            if gp.sciezka_pliku(config.get_property("export-file")) is None:
                config.set_property("export-file",
                                    gp.plik_domyslny(image, None, "-mozaika", "svg"))
        if not gp.okno(procedure, config, run_mode, PLUGIN_BINARY, "Mozaika"):
            return gp.anuluj(procedure)

        o = Ustawienia()
        o.zrodlo = config.get_property("source")
        o.ksztalt = config.get_property("shape")
        o.rozmiar = float(config.get_property("tile-size"))
        o.fuga_szer = float(config.get_property("grout-width"))
        o.fuga_kolor = gp.kolor_rgba(config.get_property("grout-color"), (0.2, 0.2, 0.2, 1.0))
        o.jitter = float(config.get_property("color-jitter"))
        o.bevel = bool(config.get_property("bevel"))
        o.seed = int(config.get_property("seed"))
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

        Gimp.progress_init("Mozaika...")
        image.undo_group_start()
        try:
            # zmniejszona kopia wystarczająca do dokładnego uśrednienia koloru każdej płytki
            maks = int(max(W, H) * 2.0 / max(2.0, o.rozmiar)) + 4
            maks = max(64, min(maks, max(W, H)))
            rgba, ww, wh, skala = gp.piksele(image, warstwa, maks)
            probnik = Probnik(rgba, ww, wh, skala, o.fuga_kolor[:3])
            Gimp.progress_update(0.10)

            plytki = generuj_plytki(W, H, o.ksztalt, o.rozmiar, o.seed)
            kolory = przypisz_kolory(plytki, probnik, o.jitter, o.seed)
            Gimp.progress_update(0.25)

            def post(fr):
                Gimp.progress_update(0.25 + 0.65 * fr)

            surf = gp.surface(W, H)
            ctx = cairo.Context(surf)
            rysuj_mozaike(ctx, W, H, plytki, kolory, o, post)
            gp.warstwa_z_surface(image, surf, "Mozaika (%s)" % o.ksztalt, ox, oy)

            info = ""
            if eksport != "none":
                if not plik:
                    raise RuntimeError("Nie wybrano pliku eksportu.")
                Gimp.progress_set_text("Zapis %s..." % eksport.upper())

                def rysuj_eksport(c):
                    rysuj_mozaike(c, W, H, plytki, kolory, o)

                plik = gp.eksportuj_rysunek(plik, W, H, rysuj_eksport, eksport,
                                            gp.dpi_obrazu(image))
                info = "Zapisano: %s" % plik
            Gimp.progress_update(1.0)
        except Exception as e:
            traceback.print_exc()
            return gp.blad(procedure, "Błąd mozaiki: %s" % e)
        finally:
            image.undo_group_end()
            Gimp.progress_end()

        Gimp.displays_flush()
        if info:
            gp.komunikat(run_mode, info)
        return gp.sukces(procedure)


Gimp.main(Mozaika.__gtype__, sys.argv)
