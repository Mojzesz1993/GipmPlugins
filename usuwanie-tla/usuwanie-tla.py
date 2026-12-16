#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Usuwanie tła (AI / rembg + tryb offline) - wtyczka do GIMP 3.x

Usuwa tło z aktywnej warstwy na dwa sposoby:
  * AI (rembg): uruchamia zewnętrzny Python z biblioteką `rembg` (modele u2net,
    u2netp, isnet-general-use, isnet-anime, silueta, birefnet-general, opcjonalny
    alpha matting).
  * Tryb offline (bez AI): próbkuje kolor tła z brzegów obrazu i wykonuje
    flood-fill (BFS) z miękkim wtapianiem krawędzi na granicy tolerancji.

Wynik może zostać dodany jako nieniszcząca maska warstwy, nowa warstwa bez tła
albo zaznaczenie obiektu.

Menu: Warstwa > Przezroczystość > Usuń tło (AI / rembg)...
"""

from collections import deque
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

PROC_NAME = "plug-in-pl-usuwanie-tla"
PLUGIN_BINARY = "usuwanie-tla"

MAX_ROBOCZY_SIMPLE = 600


# --------------------------------------------------------------------------
#  Przetwarzanie maski (skalowanie, wtapianie)
# --------------------------------------------------------------------------

def skaluj_maske(dane_y8, w, h, nw, nh):
    """Skaluje maskę Y u8 (w×h -> nw×nh) przez silnik GIMP-a (w C)."""
    if w == nw and h == nh:
        return bytes(dane_y8)
    tmp = Gimp.Image.new(w, h, Gimp.ImageBaseType.GRAY)
    try:
        try:
            tmp.undo_disable()
        except Exception:
            pass
        l = Gimp.Layer.new(tmp, "m", w, h, Gimp.ImageType.GRAY_IMAGE,
                           100.0, Gimp.LayerMode.NORMAL)
        tmp.insert_layer(l, None, 0)
        gp.zapisz(l, bytes(dane_y8), gp.FMT_MASKA)
        tmp.scale(nw, nh)
        out, _ow, _oh = gp.czytaj(l, gp.FMT_MASKA)
        return out
    finally:
        tmp.delete()


def _rozmyj_maske_box(dane_y8, w, h, promien):
    """Szybkie 1D separowalne rozmycie pudełkowe (3 przebiegi ~ Gauss) jako zapas."""
    r = max(1, int(round(promien)))
    buf = list(dane_y8)
    for _ in range(3):
        # poziomo
        tmp = [0] * (w * h)
        okno = 2 * r + 1
        for y in range(h):
            row = y * w
            s = buf[row] * r
            for x in range(min(r + 1, w)):
                s += buf[row + x]
            if r + 1 > w:
                s += buf[row + w - 1] * (r + 1 - w)
            for x in range(w):
                tmp[row + x] = s // okno
                x_out = x - r
                x_in = x + r + 1
                s -= buf[row + (0 if x_out < 0 else x_out)]
                s += buf[row + (w - 1 if x_in >= w else x_in)]
        # pionowo
        out = [0] * (w * h)
        for x in range(w):
            s = tmp[x] * r
            for y in range(min(r + 1, h)):
                s += tmp[y * w + x]
            if r + 1 > h:
                s += tmp[(h - 1) * w + x] * (r + 1 - h)
            for y in range(h):
                out[y * w + x] = s // okno
                y_out = y - r
                y_in = y + r + 1
                s -= tmp[(0 if y_out < 0 else y_out) * w + x]
                s += tmp[(h - 1 if y_in >= h else y_in) * w + x]
        buf = out
    return bytes(buf)


def wtop_maske(dane_y8, w, h, feather):
    """Wygładza / wtapia krawędzie maski Y u8 przez rozmycie Gaussa (GEGL)."""
    if feather <= 0.05:
        return bytes(dane_y8)
    try:
        rect = Gegl.Rectangle.new(0, 0, w, h)
        fmt = Gegl.babl_format(gp.FMT_MASKA) if hasattr(Gegl, "babl_format") else None
        src_buf = Gegl.Buffer.new(gp.FMT_MASKA, 0, 0, w, h)
        src_buf.set(rect, gp.FMT_MASKA, bytes(dane_y8))

        graph = Gegl.Node()
        n_src = graph.create_child("gegl:buffer-source")
        n_src.set_property("buffer", src_buf)

        n_blur = graph.create_child("gegl:gaussian-blur")
        n_blur.set_property("std-dev-x", float(feather))
        n_blur.set_property("std-dev-y", float(feather))
        try:
            n_blur.set_property("abyss-policy", "clamp")
        except Exception:
            pass

        dst_buf = Gegl.Buffer.new(gp.FMT_MASKA, 0, 0, w, h)
        n_sink = graph.create_child("gegl:write-buffer")
        n_sink.set_property("buffer", dst_buf)

        n_src.link(n_blur)
        n_blur.link(n_sink)
        n_sink.process()

        out = dst_buf.get(rect, 1.0, gp.FMT_MASKA, Gegl.AbyssPolicy.CLAMP)
        return bytes(out)
    except Exception:
        # Zapas: rozmycie w czystym Pythonie na zmniejszonej kopii dla dużych obrazów
        if max(w, h) > MAX_ROBOCZY_SIMPLE:
            k = float(MAX_ROBOCZY_SIMPLE) / max(w, h)
            sw, sh = max(1, int(round(w * k))), max(1, int(round(h * k)))
            m_small = skaluj_maske(dane_y8, w, h, sw, sh)
            m_blur = _rozmyj_maske_box(m_small, sw, sh, max(1.0, feather * k))
            return skaluj_maske(m_blur, sw, sh, w, h)
        return _rozmyj_maske_box(dane_y8, w, h, feather)


# --------------------------------------------------------------------------
#  Tryb offline (bez AI): próbkowanie brzegów + BFS flood-fill
# --------------------------------------------------------------------------

def _mediana(wartosci):
    s = sorted(wartosci)
    n = len(s)
    if n == 0:
        return 255
    m = n // 2
    return s[m] if n % 2 else (s[m - 1] + s[m]) // 2


def maska_simple(image, layer, tolerancja, postep=None):
    """Oblicza maskę Y u8 obiektu metodą próbkowania tła z brzegów i BFS.
    Zwraca bajty Y u8 o wymiarach warstwy (W×H)."""
    W, H = layer.get_width(), layer.get_height()
    rgba, w, h, _skala = gp.piksele(image, layer, max_rozmiar=MAX_ROBOCZY_SIMPLE, fmt=gp.FMT_RGBA)
    if postep:
        postep(0.15)

    # 1. Próbkowanie koloru tła z brzegów obrazu
    rs, gs, bs = [], [], []
    brzeg = []
    for x in range(w):
        brzeg.append(x)
        if h > 1:
            brzeg.append((h - 1) * w + x)
    for y in range(1, h - 1):
        brzeg.append(y * w)
        if w > 1:
            brzeg.append(y * w + (w - 1))

    for idx in brzeg:
        j = idx * 4
        if rgba[j + 3] >= 16:
            rs.append(rgba[j])
            gs.append(rgba[j + 1])
            bs.append(rgba[j + 2])

    ma_tlo_kolor = len(rs) > 0
    br = _mediana(rs) if ma_tlo_kolor else 0
    bg = _mediana(gs) if ma_tlo_kolor else 0
    bb = _mediana(bs) if ma_tlo_kolor else 0

    tol = float(tolerancja)
    tol2 = tol * tol
    soft_max = tol * 1.5
    soft_max2 = soft_max * soft_max

    n = w * h
    tlo = bytearray(n)  # 1 = tło (usunięte), 0 = obiekt
    q = deque()

    # Inicjalizacja BFS od pikseli brzegowych pasujących do koloru tła (lub przezroczystych)
    for idx in brzeg:
        if tlo[idx]:
            continue
        j = idx * 4
        a = rgba[j + 3]
        if a < 16:
            tlo[idx] = 1
            q.append(idx)
        elif ma_tlo_kolor:
            dr = rgba[j] - br
            dg = rgba[j + 1] - bg
            db = rgba[j + 2] - bb
            if dr * dr + dg * dg + db * db <= tol2:
                tlo[idx] = 1
                q.append(idx)

    if postep:
        postep(0.25)

    # 2. BFS flood-fill (4-spójny)
    odwiedzonych = 0
    krok_post = max(1, n // 20)
    while q:
        idx = q.popleft()
        odwiedzonych += 1
        if postep and odwiedzonych % krok_post == 0:
            postep(0.25 + 0.45 * min(1.0, odwiedzonych / float(n)))

        x = idx % w
        y = idx // w

        # sąsiedzi 4-spójni
        if x > 0:
            ni = idx - 1
            if not tlo[ni]:
                j = ni * 4
                a = rgba[j + 3]
                if a < 16 or (ma_tlo_kolor and (
                    (rgba[j] - br) ** 2 + (rgba[j + 1] - bg) ** 2 + (rgba[j + 2] - bb) ** 2 <= tol2
                )):
                    tlo[ni] = 1
                    q.append(ni)
        if x + 1 < w:
            ni = idx + 1
            if not tlo[ni]:
                j = ni * 4
                a = rgba[j + 3]
                if a < 16 or (ma_tlo_kolor and (
                    (rgba[j] - br) ** 2 + (rgba[j + 1] - bg) ** 2 + (rgba[j + 2] - bb) ** 2 <= tol2
                )):
                    tlo[ni] = 1
                    q.append(ni)
        if y > 0:
            ni = idx - w
            if not tlo[ni]:
                j = ni * 4
                a = rgba[j + 3]
                if a < 16 or (ma_tlo_kolor and (
                    (rgba[j] - br) ** 2 + (rgba[j + 1] - bg) ** 2 + (rgba[j + 2] - bb) ** 2 <= tol2
                )):
                    tlo[ni] = 1
                    q.append(ni)
        if y + 1 < h:
            ni = idx + w
            if not tlo[ni]:
                j = ni * 4
                a = rgba[j + 3]
                if a < 16 or (ma_tlo_kolor and (
                    (rgba[j] - br) ** 2 + (rgba[j + 1] - bg) ** 2 + (rgba[j + 2] - bb) ** 2 <= tol2
                )):
                    tlo[ni] = 1
                    q.append(ni)

    if postep:
        postep(0.75)

    # 3. Budowa maski z miękkim wtapianiem krawędzi na granicy tolerancji
    maska = bytearray(n)
    zakres = max(1.0, soft_max - tol)
    for idx in range(n):
        if tlo[idx]:
            continue
        j = idx * 4
        a = rgba[j + 3]
        if a == 0:
            continue
        val = 255
        if ma_tlo_kolor:
            x = idx % w
            y = idx // w
            przy_tle = (
                (x > 0 and tlo[idx - 1]) or
                (x + 1 < w and tlo[idx + 1]) or
                (y > 0 and tlo[idx - w]) or
                (y + 1 < h and tlo[idx + w])
            )
            if przy_tle:
                dr = rgba[j] - br
                dg = rgba[j + 1] - bg
                db = rgba[j + 2] - bb
                d2 = dr * dr + dg * dg + db * db
                if d2 < soft_max2:
                    d = math.sqrt(d2)
                    val = int(round(255.0 * max(0.0, min(1.0, (d - tol) / zakres))))
        if a < 255:
            val = (val * a) // 255
        maska[idx] = val

    if postep:
        postep(0.88)

    return skaluj_maske(maska, w, h, W, H)


# --------------------------------------------------------------------------
#  Tryb AI (rembg)
# --------------------------------------------------------------------------

BLAD_BRAK_REMBG = (
    "Nie znaleziono zewnętrznego Pythona z zainstalowaną biblioteką rembg.\n\n"
    "Aby korzystać z usuwania tła AI:\n"
    "  1. Zainstaluj Python 3 (np. ze strony python.org).\n"
    "  2. W terminalu uruchom:\n"
    "       pip install \"rembg[cpu]\"\n"
    "     (dla kart NVIDIA z CUDA: pip install \"rembg[gpu]\")\n"
    "  3. Opcjonalnie wskaż plik python.exe w polu „Ścieżka do Pythona z rembg”.\n\n"
    "Wskazówka: możesz też od razu użyć trybu offline bez instalowania AI — "
    "wybierz silnik „Szybkie usuwanie jednolitego tła (bez AI)”."
)


def _zapisz_png(drawable, sciezka):
    """Zapisuje warstwę do PNG przez cairo (bez użycia gp.surface_z_warstwy)."""
    data, w, h = gp.czytaj(drawable, gp.FMT_CAIRO)
    buf = bytearray(data)
    surf = cairo.ImageSurface.create_for_data(buf, cairo.FORMAT_ARGB32, w, h, w * 4)
    surf.write_to_png(sciezka)
    return sciezka


def maska_rembg(layer, model, alpha_matting, python_gfile):
    """Uruchamia zewnętrzny skrypt worker_rembg.py i zwraca maskę Y u8 (W×H)."""
    py_cmd = gp.znajdz_pythona(python_gfile)
    if not py_cmd:
        raise LookupError(BLAD_BRAK_REMBG)

    worker = os.path.join(_DIR, "worker_rembg.py")
    if not os.path.isfile(worker):
        raise RuntimeError("Brak skryptu pomocniczego: %s" % worker)

    W, H = layer.get_width(), layer.get_height()
    with gp.KatalogTymczasowy() as tmpdir:
        in_png = os.path.join(tmpdir, "wejscie.png")
        out_png = os.path.join(tmpdir, "maska.png")
        _zapisz_png(layer, in_png)

        cmd = list(py_cmd) + [
            worker,
            "--input", in_png,
            "--output", out_png,
            "--model", model,
        ]
        if alpha_matting:
            cmd.append("--alpha-matting")

        rc, out, err = gp.uruchom(
            cmd,
            timeout=600,
            tekst_postepu="Usuwanie tła (AI / rembg: %s)..." % model,
        )
        if rc != 0:
            kom = (err or "") + "\n" + (out or "")
            if rc == 2 or "MISSING_REMBG" in kom or "No module named 'rembg'" in kom:
                raise LookupError(BLAD_BRAK_REMBG)
            raise RuntimeError(
                "Błąd uruchamiania rembg (kod %d):\n%s" % (rc, gp.ostatnie_linie(err or out))
            )

        if not os.path.isfile(out_png):
            raise RuntimeError("Skrypt rembg zakończył się bez błędu, ale nie utworzył pliku maski.")

        surf = gp.wczytaj_png(out_png)
        mw, mh = surf.get_width(), surf.get_height()
        maska = gp.kanal_z_surface(surf, "szary")
        if mw != W or mh != H:
            maska = skaluj_maske(maska, mw, mh, W, H)
        return maska


# --------------------------------------------------------------------------
#  Wtyczka GIMP
# --------------------------------------------------------------------------

class UsuwanieTla(Gimp.PlugIn):

    def do_query_procedures(self):
        return [PROC_NAME]

    def do_set_i18n(self, name):
        return False

    def do_create_procedure(self, name):
        p = Gimp.ImageProcedure.new(self, name, Gimp.PDBProcType.PLUGIN, self.run, None)
        p.set_image_types("*")
        p.set_sensitivity_mask(
            Gimp.ProcedureSensitivityMask.DRAWABLE |
            Gimp.ProcedureSensitivityMask.DRAWABLES
        )
        p.set_menu_label("Usuń tło (AI / rembg)...")
        p.add_menu_path("<Image>/Layer/Transparency")
        p.set_documentation(
            "Automatyczne usuwanie tła (AI rembg lub wbudowany tryb offline bez AI)",
            "Usuwa tło z aktywnej warstwy za pomocą zewnętrznego silnika AI (rembg) "
            "albo wbudowanego algorytmu offline (próbkowanie brzegów + flood-fill). "
            "Wynik może trafić na nieniszczącą maskę warstwy, nową warstwę albo zaznaczenie.",
            name,
        )
        p.set_attribution("Wtyczki GIMP PL", "Wtyczki GIMP PL", "2026")
        f = GObject.ParamFlags.READWRITE

        eng = Gimp.Choice.new()
        eng.add("rembg", 0, "AI (rembg - zewnętrzny Python)", "")
        eng.add("simple", 1, "Szybkie usuwanie jednolitego tła (bez AI)", "")
        p.add_choice_argument("engine", "_Silnik", "Metoda wykrywania tła", eng, "rembg", f)

        mdl = Gimp.Choice.new()
        mdl.add("u2net", 0, "u2net (uniwersalny)", "")
        mdl.add("u2netp", 1, "u2netp (szybki / lekki)", "")
        mdl.add("isnet-general-use", 2, "isnet-general-use (dokładny)", "")
        mdl.add("isnet-anime", 3, "isnet-anime (ilustracje / anime)", "")
        mdl.add("silueta", 4, "silueta (mały)", "")
        mdl.add("birefnet-general", 5, "birefnet-general (najwyższa jakość)", "")
        p.add_choice_argument("model", "_Model AI (rembg)", "Model sieci neuronowej dla trybu AI",
                              mdl, "u2net", f)

        p.add_boolean_argument(
            "alpha-matting", "_Alpha matting (dokładniejsze włosy/futro)",
            "Dokładniejsze wycinanie drobnych krawędzi w rembg (wolniejsze)", False, f
        )
        p.add_int_argument(
            "tolerance", "_Tolerancja koloru (tryb bez AI)",
            "Maksymalna różnica koloru RGB od tła przy brzegach (5..150)", 5, 150, 35, f
        )
        p.add_double_argument(
            "feather", "_Wtapianie krawędzi [px]",
            "Wygładzanie/rozmycie krawędzi maski w pikselach (0 = ostre)", 0.0, 20.0, 1.0, f
        )

        out = Gimp.Choice.new()
        out.add("mask", 0, "Maska aktywnej warstwy (nieniszcząco)", "")
        out.add("layer", 1, "Nowa warstwa bez tła", "")
        out.add("selection", 2, "Zaznaczenie obiektu", "")
        p.add_choice_argument("output", "W_ynik", "Sposób zastosowania maski", out, "mask", f)

        p.add_file_argument(
            "python-exe", "_Python z rembg (opcjonalnie)",
            "Ścieżka do pliku python.exe / python3 z zainstalowanym rembg (puste = autodetekcja)",
            Gimp.FileChooserAction.OPEN, True, None, f
        )
        return p

    # ----------------------------------------------------------------------

    def run(self, procedure, run_mode, image, drawables, config, run_data):
        Gegl.init(None)
        if not gp.okno(procedure, config, run_mode, PLUGIN_BINARY, "Usuń tło (AI / rembg)"):
            return gp.anuluj(procedure)

        engine = config.get_property("engine")
        model = config.get_property("model")
        alpha_matting = bool(config.get_property("alpha-matting"))
        tolerance = int(config.get_property("tolerance"))
        feather = float(config.get_property("feather"))
        output_mode = config.get_property("output")
        python_gfile = config.get_property("python-exe")

        layer = gp.aktywna_warstwa(image, drawables)
        if layer is None:
            return gp.blad(procedure, "Zaznacz warstwę (nie grupę ani maskę).")

        _ok, ox, oy = layer.get_offsets()
        W, H = layer.get_width(), layer.get_height()

        Gimp.progress_init("Usuwanie tła...")
        try:
            if engine == "rembg":
                maska = maska_rembg(layer, model, alpha_matting, python_gfile)
            else:
                maska = maska_simple(image, layer, tolerance, postep=Gimp.progress_update)

            if feather > 0.05:
                Gimp.progress_set_text("Wtapianie krawędzi maski...")
                maska = wtop_maske(maska, W, H, feather)

            Gimp.progress_update(0.95)
            image.undo_group_start()
            try:
                if output_mode == "mask":
                    gp.ustaw_maske_warstwy(layer, maska, zastap=True)
                elif output_mode == "layer":
                    kopia = layer.copy()
                    rodzic = layer.get_parent()
                    poz = image.get_item_position(layer)
                    image.insert_layer(kopia, rodzic, poz)
                    kopia.set_name(layer.get_name() + " (bez tła)")
                    if not kopia.has_alpha():
                        kopia.add_alpha()
                    gp.ustaw_maske_warstwy(kopia, maska, zastap=True)
                    kopia.remove_mask(Gimp.MaskApplyMode.APPLY)
                elif output_mode == "selection":
                    gp.zaznacz_z_maski(
                        image, maska, W, H, x=ox, y=oy,
                        operacja=Gimp.ChannelOps.REPLACE,
                        zachowaj_kanal=False,
                        nazwa="Obiekt (bez tła)",
                    )
            finally:
                image.undo_group_end()

            Gimp.progress_update(1.0)
        except LookupError as e:
            return gp.blad(procedure, str(e))
        except Exception as e:
            traceback.print_exc()
            return gp.blad(procedure, "Błąd usuwania tła: %s" % e)
        finally:
            Gimp.progress_end()

        Gimp.displays_flush()
        return gp.sukces(procedure)


Gimp.main(UsuwanieTla.__gtype__, sys.argv)
