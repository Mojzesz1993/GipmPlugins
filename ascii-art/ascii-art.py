#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ASCII-art - wtyczka do GIMP 3.x

Zamienia obraz na grafikę ze znaków ASCII lub bloków Unicode. Obsługuje
gotowe zestawy znaków oraz własny ciąg znaków, tryby: jeden kolor, kolory
oryginału i zielony terminal (Matrix). Wynik trafia na nową warstwę
renderowaną przez cairo (z dopasowaniem 1:1 do obrazu), opcjonalnie może
też dodać edytowalną warstwę tekstową oraz zapisać plik TXT lub kolorowy HTML.

Menu: Filtry > Artystyczne > ASCII-art...
"""

import html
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

PROC_NAME = "plug-in-pl-ascii-art"
PLUGIN_BINARY = "ascii-art"

ZESTAWY = {
    "classic": "@%#*+=-:. ",
    "detailed": "$@B%8&WM#*oahkbdpqwmZO0QLCJUYXzcvunxrjft/\\|()1{}[]?-_+~<>i!lI;:,\"^`'. ",
    "blocks": "█▓▒░ ",
    "simple": "#*+-. ",
    "binary": "01 ",
}


class Ustawienia:
    pass


# --------------------------------------------------------------------------
#  Próbkowanie i generowanie siatki znaków
# --------------------------------------------------------------------------

def probkuj_siatke(image, warstwa, cols, rows):
    """Skaluje widoczny obraz (lub aktywną warstwę) w GIMP-ie do rozmiaru
    cols × rows i zwraca bajty RGBA u8."""
    tmp, layer, _skala = gp.obraz_roboczy(image, warstwa, max_rozmiar=0, z_alfa=True)
    try:
        tmp.scale(int(cols), int(rows))
        data, sw, sh = gp.czytaj(layer, gp.FMT_RGBA)
        return data, sw, sh
    finally:
        tmp.delete()


def zbuduj_siatke(rgba, cols, rows, o, znaki):
    """Zwraca (linie_tekstu, kolory_rgb) na podstawie pikseli RGBA (cols×rows).
    linie_tekstu: lista stringów o długości cols (rows elementów).
    kolory_rgb: lista list krotek (r, g, b) w 0..1 (rows × cols)."""
    n_zn = len(znaki)
    # efektywny kolor tła do mieszania przezroczystości
    if o.tryb == "matrix":
        tlo_rgb = (0.0, 0.0, 0.0)
    else:
        tlo_rgb = (o.tlo_kolor[0], o.tlo_kolor[1], o.tlo_kolor[2])

    # w trybie matrix jasne fragmenty dostają gęstsze znaki na czarnym tle
    odwroc_ef = (not o.odwroc) if o.tryb == "matrix" else o.odwroc

    linie = []
    kolory = []
    for y in range(rows):
        wiersz_zn = []
        wiersz_kol = []
        row_off = y * cols * 4
        for x in range(cols):
            j = row_off + x * 4
            a = rgba[j + 3] / 255.0
            ia = 1.0 - a
            r = (rgba[j] / 255.0) * a + tlo_rgb[0] * ia
            g = (rgba[j + 1] / 255.0) * a + tlo_rgb[1] * ia
            b = (rgba[j + 2] / 255.0) * a + tlo_rgb[2] * ia

            L = 0.299 * r + 0.587 * g + 0.114 * b
            if o.gamma != 1.0:
                L = max(0.0, min(1.0, L)) ** o.gamma

            L_zn = (1.0 - L) if odwroc_ef else L
            idx = int(round(L_zn * (n_zn - 1)))
            if idx < 0:
                idx = 0
            elif idx >= n_zn:
                idx = n_zn - 1

            # całkowicie przezroczyste piksele bez wypełnienia tła -> spacja
            if a <= 0.01 and not o.wypelnij_tlo:
                ch = " "
            else:
                ch = znaki[idx]

            wiersz_zn.append(ch)
            if o.tryb == "color":
                wiersz_kol.append((r, g, b))
            elif o.tryb == "matrix":
                # intensywność zieleni zależna od jasności (po ew. odwróceniu)
                v = (1.0 - L) if o.odwroc else L
                v = max(0.0, min(1.0, v))
                if v > 0.85:
                    # lekki jasny błysk w najjaśniejszych punktach
                    t = (v - 0.85) / 0.15
                    wiersz_kol.append((0.15 + 0.45 * t, 0.85 + 0.15 * t, 0.2 + 0.45 * t))
                else:
                    wiersz_kol.append((0.02, 0.22 + 0.72 * v, 0.06 + 0.14 * v))
            else:
                wiersz_kol.append((o.znak_kolor[0], o.znak_kolor[1], o.znak_kolor[2]))
        linie.append("".join(wiersz_zn))
        kolory.append(wiersz_kol)
    return linie, kolory


# --------------------------------------------------------------------------
#  Renderowanie w cairo
# --------------------------------------------------------------------------

def wybierz_czcionke_cairo(ctx, jest_blocks):
    """Ustawia czcionkę o stałej szerokości (Consolas na Windows zapewnia
    pełną obsługę znaków blokowych Unicode)."""
    if os.name == "nt":
        rodzina = "Consolas"
    else:
        rodzina = "DejaVu Sans Mono" if jest_blocks else "Monospace"
    waga = cairo.FONT_WEIGHT_NORMAL if jest_blocks else cairo.FONT_WEIGHT_BOLD
    ctx.select_font_face(rodzina, cairo.FONT_SLANT_NORMAL, waga)


def renderuj_cairo(W, H, linie, kolory, o, jest_blocks, postep=None):
    """Renderuje siatkę ASCII do powierzchni cairo ARGB32 o rozmiarze W×H.
    Zwraca (surface, font_size)."""
    surf = gp.surface(W, H)
    ctx = cairo.Context(surf)

    rows = len(linie)
    cols = len(linie[0]) if rows else 1
    cell_w = W / float(cols)
    cell_h = H / float(rows)

    # tło
    if o.wypelnij_tlo:
        if o.tryb == "matrix":
            ctx.set_source_rgb(0.02, 0.04, 0.02)
        else:
            ctx.set_source_rgba(*o.tlo_kolor)
        ctx.rectangle(0, 0, W, H)
        ctx.fill()

    wybierz_czcionke_cairo(ctx, jest_blocks)

    # dopasowanie rozmiaru czcionki do komórki
    ctx.set_font_size(100.0)
    ext_m = ctx.text_extents("M")
    adv_100 = ext_m.x_advance if ext_m.x_advance > 0 else 60.0
    font_size_w = 100.0 * (cell_w / adv_100)
    f_ext = ctx.font_extents()
    fh_100 = (f_ext[0] + f_ext[1]) if (f_ext[0] + f_ext[1]) > 0 else 100.0
    font_size_h = 100.0 * (cell_h / fh_100)
    font_size = min(font_size_w * 1.04, font_size_h * 1.12)
    font_size = max(1.0, font_size)
    ctx.set_font_size(font_size)

    ascent, descent, _fheight, _max_x, _max_y = ctx.font_extents()
    y_offset = (cell_h + ascent - descent) / 2.0

    # pamięć podręczna szerokości znaków do idealnego wyśrodkowania w komórce
    adv_cache = {}
    for ch in set("".join(linie)):
        adv_cache[ch] = ctx.text_extents(ch).x_advance

    if o.tryb == "mono":
        ctx.set_source_rgba(*o.znak_kolor)

    krok = max(1, rows // 40)
    for r_idx, line in enumerate(linie):
        y0 = r_idx * cell_h
        by = y0 + y_offset
        row_kol = kolory[r_idx]

        for c_idx, ch in enumerate(line):
            if ch == " ":
                continue
            x0 = c_idx * cell_w
            if o.tryb != "mono":
                ctx.set_source_rgb(*row_kol[c_idx])

            # znaki blokowe rysujemy jako czyste prostokąty o różnym kryciu
            # lub pełny blok, jeśli czcionka nie wypełnia dokładnie komórki
            if ch in ("█", "▓", "▒", "░"):
                krycie = {"█": 1.0, "▓": 0.75, "▒": 0.5, "░": 0.25}[ch]
                if o.tryb == "mono":
                    cr, cg, cb = o.znak_kolor[0], o.znak_kolor[1], o.znak_kolor[2]
                else:
                    cr, cg, cb = row_kol[c_idx]
                ctx.set_source_rgba(cr, cg, cb, krycie)
                ctx.rectangle(x0, y0, cell_w + 0.35, cell_h + 0.35)
                ctx.fill()
                if o.tryb == "mono":
                    ctx.set_source_rgba(*o.znak_kolor)
            else:
                adv = adv_cache.get(ch, cell_w)
                tx = x0 + (cell_w - adv) / 2.0
                ctx.move_to(tx, by)
                ctx.show_text(ch)

        if postep and r_idx % krok == 0:
            postep(r_idx / float(rows))

    return surf, font_size


# --------------------------------------------------------------------------
#  Eksport TXT / HTML
# --------------------------------------------------------------------------

def dopisz_rozszerzenie(sciezka, ext):
    base, cur = os.path.splitext(sciezka)
    if cur.lower().lstrip(".") != ext:
        sciezka = (base if cur else sciezka) + "." + ext
    folder = os.path.dirname(sciezka)
    if folder and not os.path.isdir(folder):
        os.makedirs(folder, exist_ok=True)
    return sciezka


def _rgb_hex(rgb):
    return "#%02x%02x%02x" % (
        int(round(max(0.0, min(1.0, rgb[0])) * 255)),
        int(round(max(0.0, min(1.0, rgb[1])) * 255)),
        int(round(max(0.0, min(1.0, rgb[2])) * 255)),
    )


def zapisz_txt(sciezka, linie):
    sciezka = dopisz_rozszerzenie(sciezka, "txt")
    with open(sciezka, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(linie) + "\n")
    return sciezka


def zapisz_html(sciezka, linie, kolory, o):
    sciezka = dopisz_rozszerzenie(sciezka, "html")
    if o.tryb == "matrix":
        bg_hex = "#050a05"
        fg_hex = "#00e640"
    else:
        bg_hex = _rgb_hex(o.tlo_kolor) if o.wypelnij_tlo else "transparent"
        fg_hex = _rgb_hex(o.znak_kolor)

    out = [
        "<!DOCTYPE html>",
        '<html lang="pl">',
        "<head>",
        '<meta charset="utf-8">',
        "<title>ASCII-art</title>",
        "<style>",
        "body { margin: 16px; background: %s; color: %s; }" % (bg_hex, fg_hex),
        "pre { margin: 0; font-family: Consolas, 'DejaVu Sans Mono', 'Courier New', monospace; "
        "font-size: 12px; line-height: 1.05; letter-spacing: 0; white-space: pre; }",
        "</style>",
        "</head>",
        "<body>",
        "<pre>",
    ]

    if o.tryb == "mono":
        out.append(html.escape("\n".join(linie)))
    else:
        html_lines = []
        for r_idx, line in enumerate(linie):
            row_kol = kolory[r_idx]
            parts = []
            cur_hex = None
            buf = []
            for c_idx, ch in enumerate(line):
                h = None if ch == " " else _rgb_hex(row_kol[c_idx])
                if h == cur_hex:
                    buf.append(ch)
                else:
                    if buf:
                        txt = html.escape("".join(buf))
                        if cur_hex is None:
                            parts.append(txt)
                        else:
                            parts.append('<span style="color:%s">%s</span>' % (cur_hex, txt))
                    cur_hex = h
                    buf = [ch]
            if buf:
                txt = html.escape("".join(buf))
                if cur_hex is None:
                    parts.append(txt)
                else:
                    parts.append('<span style="color:%s">%s</span>' % (cur_hex, txt))
            html_lines.append("".join(parts))
        out.append("\n".join(html_lines))

    out.append("</pre>")
    out.append("</body>")
    out.append("</html>")

    with open(sciezka, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(out) + "\n")
    return sciezka


# --------------------------------------------------------------------------
#  Wtyczka
# --------------------------------------------------------------------------

class AsciiArt(Gimp.PlugIn):

    def do_query_procedures(self):
        return [PROC_NAME]

    def do_set_i18n(self, name):
        return False

    def do_create_procedure(self, name):
        p = Gimp.ImageProcedure.new(self, name, Gimp.PDBProcType.PLUGIN, self.run, None)
        p.set_image_types("*")
        p.set_sensitivity_mask(Gimp.ProcedureSensitivityMask.DRAWABLE |
                               Gimp.ProcedureSensitivityMask.DRAWABLES)
        p.set_menu_label("ASCII-art...")
        p.add_menu_path("<Image>/Filters/Artistic")
        p.set_documentation(
            "Zamienia obraz na grafikę ze znaków ASCII lub bloków Unicode (TXT/HTML)",
            "Tworzy nową warstwę z grafiką ASCII-art dopasowaną 1:1 do rozmiaru obrazu. "
            "Obsługuje kilka zestawów znaków oraz własny ciąg, tryb jednokolorowy, "
            "kolory oryginału i zielony terminal (Matrix), opcjonalną warstwę tekstową "
            "oraz eksport do plików TXT i kolorowego HTML.",
            name)
        p.set_attribution("Wtyczki GIMP PL", "Wtyczki GIMP PL", "2026")
        f = GObject.ParamFlags.READWRITE

        src = Gimp.Choice.new()
        src.add("visible", 0, "Widoczny obraz", "")
        src.add("layer", 1, "Aktywna warstwa", "")
        p.add_choice_argument("source", "Ź_ródło", "Co zamienić na ASCII-art", src, "visible", f)

        cs = Gimp.Choice.new()
        cs.add("classic", 0, "Klasyczny (@%#*+=-:. )", "")
        cs.add("detailed", 1, "Szczegółowy (70 znaków)", "")
        cs.add("blocks", 2, "Bloki Unicode (█▓▒░ )", "")
        cs.add("simple", 3, "Prosty (#*+-. )", "")
        cs.add("binary", 4, "Binarny (01 )", "")
        cs.add("custom", 5, "Własny zestaw znaków", "")
        p.add_choice_argument("charset", "_Zestaw znaków",
                              "Paleta znaków od najciemniejszego do najjaśniejszego",
                              cs, "classic", f)

        p.add_string_argument("custom-chars", "_Własne znaki",
                              "Ciąg znaków od najciemniejszego do najjaśniejszego (dla zestawu 'Własny')",
                              "@%#*+=-:. ", f)

        p.add_int_argument("cols", "_Szerokość [znaki]",
                           "Liczba znaków w jednym wierszu", 16, 300, 100, f)
        p.add_double_argument("char-aspect", "_Proporcja znaku (szer./wys.)",
                              "Stosunek szerokości do wysokości znaku (zapobiega rozciągnięciu w pionie)",
                              0.3, 1.0, 0.55, f)
        p.add_double_argument("gamma", "_Gamma",
                              "Korekcja jasności (poniżej 1 — jaśniej, powyżej 1 — ciemniej)",
                              0.2, 4.0, 1.0, f)
        p.add_boolean_argument("invert", "_Odwróć jasność",
                               "Odwraca mapowanie jasności (przydatne dla jasnych znaków na ciemnym tle)",
                               False, f)

        cm = Gimp.Choice.new()
        cm.add("mono", 0, "Jeden kolor znaków", "")
        cm.add("color", 1, "Kolor z oryginału", "")
        cm.add("matrix", 2, "Matrix (zielony terminal)", "")
        p.add_choice_argument("color-mode", "_Tryb kolorów", "Sposób kolorowania znaków", cm, "mono", f)

        p.add_color_argument("fg-color", "Kolor _znaków", "Kolor znaków w trybie jednego koloru",
                             False, gp.nowy_kolor(0, 0, 0), f)
        p.add_color_argument("bg-color", "Kolor _tła", "Kolor tła pod znakami",
                             False, gp.nowy_kolor(1, 1, 1), f)
        p.add_boolean_argument("fill-bg", "Wypełnij _tło",
                               "Wyłączenie pozostawia przezroczyste tło", True, f)
        p.add_boolean_argument("add-text-layer", "Dodaj warstwę _tekstową",
                               "Tworzy dodatkową edytowalną warstwę tekstową GIMP-a (czcionka Monospace)",
                               False, f)

        exp = Gimp.Choice.new()
        exp.add("none", 0, "Nie zapisuj", "")
        exp.add("txt", 1, "Tekst (.txt)", "")
        exp.add("html", 2, "Kolorowy HTML (.html)", "")
        p.add_choice_argument("export", "_Eksport do pliku", "Zapis wyniku jako TXT lub HTML",
                              exp, "none", f)
        p.add_file_argument("export-file", "_Plik eksportu", "Ścieżka pliku TXT lub HTML",
                            Gimp.FileChooserAction.SAVE, True, None, f)
        return p

    # ----------------------------------------------------------------------

    def run(self, procedure, run_mode, image, drawables, config, run_data):
        Gegl.init(None)
        if run_mode == Gimp.RunMode.INTERACTIVE:
            if gp.sciezka_pliku(config.get_property("export-file")) is None:
                config.set_property("export-file",
                                    gp.plik_domyslny(image, None, "-ascii", "txt"))
        if not gp.okno(procedure, config, run_mode, PLUGIN_BINARY, "ASCII-art"):
            return gp.anuluj(procedure)

        o = Ustawienia()
        o.zrodlo = config.get_property("source")
        o.zestaw = config.get_property("charset")
        o.wlasne_znaki = config.get_property("custom-chars") or ""
        o.cols = int(config.get_property("cols"))
        o.aspect = float(config.get_property("char-aspect"))
        o.gamma = float(config.get_property("gamma"))
        o.odwroc = bool(config.get_property("invert"))
        o.tryb = config.get_property("color-mode")
        o.znak_kolor = gp.kolor_rgba(config.get_property("fg-color"), (0.0, 0.0, 0.0, 1.0))
        o.tlo_kolor = gp.kolor_rgba(config.get_property("bg-color"), (1.0, 1.0, 1.0, 1.0))
        o.wypelnij_tlo = bool(config.get_property("fill-bg"))
        o.warstwa_tekstowa = bool(config.get_property("add-text-layer"))
        eksport = config.get_property("export")
        plik = gp.sciezka_pliku(config.get_property("export-file"))

        if o.zestaw == "custom":
            znaki = o.wlasne_znaki
            if len(znaki) < 2:
                return gp.blad(procedure, "Własny zestaw znaków musi zawierać co najmniej 2 znaki.")
        else:
            znaki = ZESTAWY.get(o.zestaw, ZESTAWY["classic"])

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

        cols = max(1, min(o.cols, W))
        cell_w = W / float(cols)
        cell_h_target = cell_w / max(0.1, o.aspect)
        rows = max(1, int(round(H / cell_h_target)))

        Gimp.progress_init("ASCII-art...")
        image.undo_group_start()
        try:
            rgba, sw, sh = probkuj_siatke(image, warstwa, cols, rows)
            Gimp.progress_update(0.15)

            linie, kolory = zbuduj_siatke(rgba, sw, sh, o, znaki)
            Gimp.progress_update(0.30)

            def post(fr):
                Gimp.progress_update(0.30 + 0.55 * fr)

            jest_blocks = (o.zestaw == "blocks")
            surf, font_size = renderuj_cairo(W, H, linie, kolory, o, jest_blocks, post)
            gp.warstwa_z_surface(image, surf, "ASCII-art", ox, oy)
            Gimp.progress_update(0.88)

            if o.warstwa_tekstowa:
                font = Gimp.Font.get_by_name("Monospace")
                if font is None:
                    font = Gimp.Font.get_by_name("Consolas Regular")
                if font is None:
                    font = Gimp.context_get_font()
                tl = Gimp.TextLayer.new(image, "\n".join(linie), font,
                                        max(4.0, float(font_size)), Gimp.Unit.pixel())
                if o.tryb == "matrix":
                    tl.set_color(gp.nowy_kolor(0.0, 0.9, 0.25))
                else:
                    tl.set_color(gp.nowy_kolor(*o.znak_kolor[:3]))
                tl.set_name("ASCII-art (tekst)")
                image.insert_layer(tl, None, -1)
                tl.set_offsets(ox, oy)
                tl.set_visible(False)

            info = ""
            if eksport != "none":
                if not plik:
                    raise RuntimeError("Nie wybrano pliku eksportu.")
                Gimp.progress_set_text("Zapis %s..." % eksport.upper())
                if eksport == "txt":
                    plik = zapisz_txt(plik, linie)
                elif eksport == "html":
                    plik = zapisz_html(plik, linie, kolory, o)
                info = "Zapisano: %s" % plik
            Gimp.progress_update(1.0)
        except Exception as e:
            traceback.print_exc()
            return gp.blad(procedure, "Błąd ASCII-art: %s" % e)
        finally:
            image.undo_group_end()
            Gimp.progress_end()

        Gimp.displays_flush()
        if info:
            gp.komunikat(run_mode, info)
        return gp.sukces(procedure)


Gimp.main(AsciiArt.__gtype__, sys.argv)
