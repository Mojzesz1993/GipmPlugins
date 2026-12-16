#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Inteligentne kadrowanie - wtyczka do GIMP 3.x

Automatycznie lub ręcznie dobiera kadr o zadanych proporcjach (1:1, 4:5,
16:9, 9:16, 3:2, 4:3, 21:9 lub własnych). W trybie automatycznym analizuje
mapę energii obrazu (gradient krawędzi + nasycenie + preferencja centrum
i punktów trójpodziału) na zmniejszonej kopii. Wynik może dodać jako
prowadnice (z opcjonalną siatką trójpodziału lub złotego podziału), ustawić
jako zaznaczenie prostokątne, przyciąć bieżący obraz albo utworzyć nowy obraz
(z opcjonalnym skalowaniem dłuższego boku).

Menu: Obraz > Inteligentne kadrowanie...
"""

import math
import os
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

PROC_NAME = "plug-in-pl-inteligentne-kadrowanie"
PLUGIN_BINARY = "inteligentne-kadrowanie"

PROPORCJE = {
    "1x1": (1, 1),
    "4x5": (4, 5),
    "16x9": (16, 9),
    "9x16": (9, 16),
    "3x2": (3, 2),
    "4x3": (4, 3),
    "21x9": (21, 9),
}

PHI = (1.0 + math.sqrt(5.0)) / 2.0
GOLDEN_A = 1.0 - 1.0 / PHI   # ~0.381966
GOLDEN_B = 1.0 / PHI         # ~0.618034


# --------------------------------------------------------------------------
#  Obliczanie kadru i analiza energii
# --------------------------------------------------------------------------

def rozmiar_kadru(W, H, rw, rh):
    """Maksymalny prostokąt (cw, ch) o proporcjach rw:rh mieszczący się w W×H."""
    ar = float(rw) / float(rh)
    if W / float(H) > ar:
        ch = H
        cw = max(1, min(W, int(round(H * ar))))
    else:
        cw = W
        ch = max(1, min(H, int(round(W / ar))))
    return cw, ch


def _waga_kompozycji(u):
    """Waga preferująca centrum (0.5) i punkty trójpodziału (1/3, 2/3) dla u w [0, 1]."""
    dc = (u - 0.5) / 0.28
    d1 = (u - (1.0 / 3.0)) / 0.10
    d2 = (u - (2.0 / 3.0)) / 0.10
    return (1.0
            + 0.25 * math.exp(-dc * dc)
            + 0.15 * math.exp(-d1 * d1)
            + 0.15 * math.exp(-d2 * d2))


def mapa_energii(rgba, w, h):
    """Zwraca płaską listę energii (float) o długości w*h:
    gradient kolorów (krawędzie) + nasycenie, ważone kanałem alfa."""
    n = w * h
    energy = [0.0] * n
    if w < 2 or h < 2:
        return energy

    inv765 = 1.0 / 765.0
    inv255 = 1.0 / 255.0

    for y in range(h):
        ym = (y - 1) if y > 0 else 0
        yp = (y + 1) if y < h - 1 else h - 1
        row_off = y * w
        row_m = ym * w
        row_p = yp * w
        for x in range(w):
            idx = row_off + x
            j = idx * 4
            a = rgba[j + 3]
            if a == 0:
                continue
            r = rgba[j]
            g = rgba[j + 1]
            b = rgba[j + 2]

            # Nasycenie (chroma)
            mx = r if r >= g else g
            if b > mx:
                mx = b
            mn = r if r <= g else g
            if b < mn:
                mn = b
            sat = (mx - mn) * inv255

            # Gradient krawędzi (różnica centralna po R, G, B)
            xm = (x - 1) if x > 0 else 0
            xp = (x + 1) if x < w - 1 else w - 1
            jl = (row_off + xm) * 4
            jr = (row_off + xp) * 4
            ju = (row_m + x) * 4
            jd = (row_p + x) * 4

            gx = (abs(rgba[jr] - rgba[jl])
                  + abs(rgba[jr + 1] - rgba[jl + 1])
                  + abs(rgba[jr + 2] - rgba[jl + 2]))
            gy = (abs(rgba[jd] - rgba[ju])
                  + abs(rgba[jd + 1] - rgba[ju + 1])
                  + abs(rgba[jd + 2] - rgba[ju + 2]))
            grad = (gx + gy) * 0.5 * inv765

            e = 0.70 * grad + 0.30 * sat
            if a != 255:
                e *= a * inv255
            energy[idx] = e

    return energy


def znajdz_kadr_auto(image, W, H, cw, ch):
    """Szuka najlepszego położenia (ox, oy) kadru cw×ch na zmniejszonej kopii obrazu."""
    max_ox = W - cw
    max_oy = H - ch
    if max_ox <= 0 and max_oy <= 0:
        return 0, 0

    rgba, sw, sh, _skala = gp.piksele(image, None, max_rozmiar=200)
    energy = mapa_energii(rgba, sw, sh)

    if max_ox > 0:
        # Przesuwanie w poziomie
        scw = max(1, min(sw, int(round(sw * (cw / float(W))))))
        smax = sw - scw
        if smax <= 0:
            return max_ox // 2, 0

        # Profil kolumn ważony pionową kompozycją
        row_w = [_waga_kompozycji((y + 0.5) / sh) for y in range(sh)]
        col_e = [0.0] * sw
        for y in range(sh):
            rw = row_w[y]
            off = y * sw
            for x in range(sw):
                col_e[x] += energy[off + x] * rw

        win_w = [_waga_kompozycji((dx + 0.5) / scw) for dx in range(scw)]
        mid = smax * 0.5
        best_x = int(round(mid))
        best_score = -1.0
        for x0 in range(smax + 1):
            s = 0.0
            for dx in range(scw):
                s += col_e[x0 + dx] * win_w[dx]
            # Lekkie preferowanie centrum obrazu przy remisach / jednolitym tle
            center_bias = 1.0 + 0.03 * (1.0 - abs(x0 - mid) / max(1.0, mid))
            score = s * center_bias + 1e-6 * center_bias
            if score > best_score:
                best_score = score
                best_x = x0

        ox = int(round(best_x * (max_ox / float(smax))))
        return max(0, min(max_ox, ox)), 0

    else:
        # Przesuwanie w pionie
        sch = max(1, min(sh, int(round(sh * (ch / float(H))))))
        smax = sh - sch
        if smax <= 0:
            return 0, max_oy // 2

        # Profil wierszy ważony poziomą kompozycją
        col_w = [_waga_kompozycji((x + 0.5) / sw) for x in range(sw)]
        row_e = [0.0] * sh
        for y in range(sh):
            off = y * sw
            acc = 0.0
            for x in range(sw):
                acc += energy[off + x] * col_w[x]
            row_e[y] = acc

        win_w = [_waga_kompozycji((dy + 0.5) / sch) for dy in range(sch)]
        mid = smax * 0.5
        best_y = int(round(mid))
        best_score = -1.0
        for y0 in range(smax + 1):
            s = 0.0
            for dy in range(sch):
                s += row_e[y0 + dy] * win_w[dy]
            center_bias = 1.0 + 0.03 * (1.0 - abs(y0 - mid) / max(1.0, mid))
            score = s * center_bias + 1e-6 * center_bias
            if score > best_score:
                best_score = score
                best_y = y0

        oy = int(round(best_y * (max_oy / float(smax))))
        return 0, max(0, min(max_oy, oy))


def oblicz_pozycje(image, W, H, cw, ch, pozycja, przesuniecie):
    """Zwraca (ox, oy) dla wybranego trybu pozycjonowania."""
    max_ox = max(0, W - cw)
    max_oy = max(0, H - ch)
    if pozycja == "auto":
        return znajdz_kadr_auto(image, W, H, cw, ch)
    if pozycja == "center":
        return max_ox // 2, max_oy // 2
    if pozycja == "start":
        return 0, 0
    if pozycja == "end":
        return max_ox, max_oy
    # manual: -100..100 % -> 0..1
    t = max(0.0, min(1.0, (przesuniecie + 100.0) / 200.0))
    return int(round(max_ox * t)), int(round(max_oy * t))


# --------------------------------------------------------------------------
#  Prowadnice i skalowanie
# --------------------------------------------------------------------------

def usun_prowadnice(image):
    """Usuwa wszystkie istniejące prowadnice z obrazu."""
    try:
        gid = image.find_next_guide(0)
        while gid != 0:
            nxt = image.find_next_guide(gid)
            image.delete_guide(gid)
            gid = nxt
    except Exception:
        pass


def dodaj_prowadnice_ramki(image, ox, oy, cw, ch):
    """Dodaje prowadnice wyznaczające ramkę kadru (ox, oy, cw, ch)."""
    W, H = image.get_width(), image.get_height()
    xs = set()
    ys = set()
    for x in (ox, ox + cw):
        if 0 < x < W:
            xs.add(int(x))
    for y in (oy, oy + ch):
        if 0 < y < H:
            ys.add(int(y))
    for x in sorted(xs):
        image.add_vguide(x)
    for y in sorted(ys):
        image.add_hguide(y)


def dodaj_prowadnice_kompozycji(image, ox, oy, cw, ch, tryb):
    """Dodaje prowadnice trójpodziału lub złotego podziału wewnątrz kadru."""
    if tryb == "thirds":
        ul = (1.0 / 3.0, 2.0 / 3.0)
    elif tryb == "golden":
        ul = (GOLDEN_A, GOLDEN_B)
    else:
        return
    W, H = image.get_width(), image.get_height()
    for f in ul:
        gx = int(round(ox + cw * f))
        gy = int(round(oy + ch * f))
        if 0 < gx < W:
            image.add_vguide(gx)
        if 0 < gy < H:
            image.add_hguide(gy)


def przeskaluj_dluzszy_bok(image, docelowy):
    """Skaluje obraz tak, by dłuższy bok miał `docelowy` pikseli (gdy > 0)."""
    if docelowy <= 0:
        return
    w, h = image.get_width(), image.get_height()
    maks = max(w, h)
    if maks == docelowy or maks <= 0:
        return
    k = float(docelowy) / float(maks)
    nw = max(1, int(round(w * k)))
    nh = max(1, int(round(h * k)))
    image.scale(nw, nh)


# --------------------------------------------------------------------------
#  Wtyczka
# --------------------------------------------------------------------------

class InteligentneKadrowanie(Gimp.PlugIn):

    def do_query_procedures(self):
        return [PROC_NAME]

    def do_set_i18n(self, name):
        return False

    def do_create_procedure(self, name):
        p = Gimp.ImageProcedure.new(self, name, Gimp.PDBProcType.PLUGIN, self.run, None)
        p.set_image_types("*")
        p.set_sensitivity_mask(Gimp.ProcedureSensitivityMask.DRAWABLE |
                               Gimp.ProcedureSensitivityMask.DRAWABLES |
                               Gimp.ProcedureSensitivityMask.NO_DRAWABLES)
        p.set_menu_label("Inteligentne kadrowanie...")
        p.add_menu_path("<Image>/Image")
        p.set_documentation(
            "Automatyczne lub ręczne kadrowanie do wybranych proporcji z prowadnicami kompozycji",
            "Dobiera kadr o zadanych proporcjach (1:1, 4:5, 16:9, 9:16, 3:2, 4:3, 21:9 lub własnych). "
            "Tryb automatyczny szuka najciekawszego obszaru obrazu na podstawie mapy energii "
            "(krawędzie, nasycenie, centrum i trójpodział). Może dodać prowadnice, ustawić zaznaczenie, "
            "przyciąć obraz albo utworzyć nową kopię z opcjonalnym skalowaniem.",
            name)
        p.set_attribution("Wtyczki GIMP PL", "Wtyczki GIMP PL", "2026")
        f = GObject.ParamFlags.READWRITE

        aspect = Gimp.Choice.new()
        aspect.add("1x1", 0, "1:1 (Instagram kwadrat)", "")
        aspect.add("4x5", 1, "4:5 (Instagram pion)", "")
        aspect.add("16x9", 2, "16:9 (YouTube / HD)", "")
        aspect.add("9x16", 3, "9:16 (Reels / TikTok / Shorts)", "")
        aspect.add("3x2", 4, "3:2 (fotografia)", "")
        aspect.add("4x3", 5, "4:3", "")
        aspect.add("21x9", 6, "21:9 (kinowe)", "")
        aspect.add("custom", 7, "Własne proporcje", "")
        p.add_choice_argument("aspect", "_Proporcje", "Docelowe proporcje kadru",
                              aspect, "1x1", f)

        p.add_int_argument("custom-w", "Własna _szerokość",
                           "Szerokość proporcji (tylko gdy wybrano Własne proporcje)",
                           1, 10000, 16, f)
        p.add_int_argument("custom-h", "Własna _wysokość",
                           "Wysokość proporcji (tylko gdy wybrano Własne proporcje)",
                           1, 10000, 9, f)

        pos = Gimp.Choice.new()
        pos.add("auto", 0, "Automatycznie (najciekawszy obszar)", "")
        pos.add("center", 1, "Środek", "")
        pos.add("start", 2, "Góra / lewo", "")
        pos.add("end", 3, "Dół / prawo", "")
        pos.add("manual", 4, "Przesunięcie ręczne", "")
        p.add_choice_argument("position", "P_ozycjonowanie", "Sposób ustawienia kadru",
                              pos, "auto", f)

        p.add_double_argument("manual-offset", "Przesunięcie _ręczne [%]",
                              "-100% = góra/lewo, 0% = środek, +100% = dół/prawo",
                              -100.0, 100.0, 0.0, f)

        act = Gimp.Choice.new()
        act.add("guides", 0, "Dodaj prowadnice kadru", "")
        act.add("select", 1, "Ustaw zaznaczenie prostokątne", "")
        act.add("crop", 2, "Przytnij bieżący obraz", "")
        act.add("copy", 3, "Utwórz nowy obraz z kadrem", "")
        p.add_choice_argument("action", "_Akcja", "Co zrobić z wyliczonym kadrem",
                              act, "guides", f)

        comp = Gimp.Choice.new()
        comp.add("none", 0, "Brak", "")
        comp.add("thirds", 1, "Trójpodział", "")
        comp.add("golden", 2, "Złoty podział", "")
        p.add_choice_argument("composition-guides", "Prowadnice _kompozycji",
                              "Dodatkowe prowadnice pomocnicze wewnątrz kadru",
                              comp, "thirds", f)

        p.add_boolean_argument("clear-guides", "_Usuń stare prowadnice",
                               "Usuń istniejące prowadnice przed dodaniem nowych",
                               False, f)

        p.add_int_argument("target-size", "Docelowy _dłuższy bok [px]",
                           "0 = bez skalowania (dotyczy akcji Przytnij i Nowy obraz)",
                           0, 32000, 0, f)
        return p

    # ----------------------------------------------------------------------

    def run(self, procedure, run_mode, image, drawables, config, run_data):
        Gegl.init(None)
        if not gp.okno(procedure, config, run_mode, PLUGIN_BINARY, "Inteligentne kadrowanie"):
            return gp.anuluj(procedure)

        aspect = config.get_property("aspect")
        custom_w = int(config.get_property("custom-w"))
        custom_h = int(config.get_property("custom-h"))
        position = config.get_property("position")
        manual_offset = float(config.get_property("manual-offset"))
        action = config.get_property("action")
        comp_guides = config.get_property("composition-guides")
        clear_guides = bool(config.get_property("clear-guides"))
        target_size = int(config.get_property("target-size"))

        if aspect == "custom":
            rw, rh = max(1, custom_w), max(1, custom_h)
        else:
            rw, rh = PROPORCJE.get(aspect, (1, 1))

        W, H = image.get_width(), image.get_height()
        if W <= 0 or H <= 0:
            return gp.blad(procedure, "Nieprawidłowy rozmiar obrazu.")

        Gimp.progress_init("Inteligentne kadrowanie...")
        undo_otwarte = False
        try:
            cw, ch = rozmiar_kadru(W, H, rw, rh)
            Gimp.progress_update(0.15)

            if position == "auto":
                Gimp.progress_set_text("Analiza obrazu...")
            ox, oy = oblicz_pozycje(image, W, H, cw, ch, position, manual_offset)
            Gimp.progress_update(0.75)

            if action == "copy":
                Gimp.progress_set_text("Tworzenie nowego obrazu...")
                dup = image.duplicate()
                try:
                    dup.undo_disable()
                except Exception:
                    pass
                dup.crop(cw, ch, ox, oy)
                przeskaluj_dluzszy_bok(dup, target_size)
                if clear_guides:
                    usun_prowadnice(dup)
                dodaj_prowadnice_kompozycji(dup, 0, 0, dup.get_width(), dup.get_height(),
                                            comp_guides)
                try:
                    dup.undo_enable()
                except Exception:
                    pass
                try:
                    Gimp.Display.new(dup)
                except Exception:
                    pass
            else:
                image.undo_group_start()
                undo_otwarte = True
                if action == "guides":
                    if clear_guides:
                        usun_prowadnice(image)
                    dodaj_prowadnice_ramki(image, ox, oy, cw, ch)
                    dodaj_prowadnice_kompozycji(image, ox, oy, cw, ch, comp_guides)
                elif action == "select":
                    image.select_rectangle(Gimp.ChannelOps.REPLACE,
                                           float(ox), float(oy), float(cw), float(ch))
                    if clear_guides:
                        usun_prowadnice(image)
                    dodaj_prowadnice_kompozycji(image, ox, oy, cw, ch, comp_guides)
                elif action == "crop":
                    image.crop(cw, ch, ox, oy)
                    przeskaluj_dluzszy_bok(image, target_size)
                    if clear_guides:
                        usun_prowadnice(image)
                    dodaj_prowadnice_kompozycji(image, 0, 0, image.get_width(),
                                                image.get_height(), comp_guides)

            Gimp.progress_update(1.0)
        except Exception as e:
            traceback.print_exc()
            return gp.blad(procedure, "Błąd inteligentnego kadrowania: %s" % e)
        finally:
            if undo_otwarte:
                image.undo_group_end()
            Gimp.progress_end()

        Gimp.displays_flush()
        return gp.sukces(procedure)


Gimp.main(InteligentneKadrowanie.__gtype__, sys.argv)
