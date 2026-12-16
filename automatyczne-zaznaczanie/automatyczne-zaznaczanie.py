#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Automatyczne zaznaczanie obiektu (SAM + tryb offline) - wtyczka do GIMP 3.x

Zaznacza obiekt wskazany przez użytkownika:
  * punktami kotwicznymi aktywnej ścieżki,
  * ramką z bieżącego zaznaczenia,
  * albo punktem (X%, Y%) w obrazie.

Silniki:
  * AI (SAM / FastSAM / MobileSAM) przez zewnętrzny Python (`worker_sam.py`),
  * wbudowany tryb offline (bez AI): inteligentna segmentacja kolorem (region
    growing z adaptacyjną tolerancją + morfologiczne domykanie i wygładzanie).

Menu: Zaznaczenie > Automatyczne zaznaczanie obiektu (SAM)...
"""

from collections import deque
import json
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

PROC_NAME = "plug-in-pl-automatyczne-zaznaczanie"
PLUGIN_BINARY = "automatyczne-zaznaczanie"

MAX_ROBOCZY_SIMPLE = 512


# --------------------------------------------------------------------------
#  Odczyt wskazania obiektu (ścieżka / zaznaczenie / punkt)
# --------------------------------------------------------------------------

def punkty_ze_sciezki(image, W, H):
    """Zwraca listę punktów kotwicznych [(x, y), ...] z aktywnej ścieżki obrazu."""
    punkty = []
    try:
        paths = image.get_selected_paths()
    except Exception:
        paths = []
    for path in (paths or []):
        try:
            strokes = path.get_strokes()
        except Exception:
            strokes = []
        for sid in (strokes or []):
            try:
                res = path.stroke_get_points(sid)
                # (stroke_type, controlpoints, closed)
                cpts = None
                for item in res:
                    if isinstance(item, (list, tuple)):
                        cpts = item
                        break
                if not cpts:
                    continue
                # W GIMP ścieżka Béziera ma po 6 liczb na węzeł:
                # [uchwyt1_x, uchwyt1_y, kotwica_x, kotwica_y, uchwyt2_x, uchwyt2_y]
                if len(cpts) >= 6 and len(cpts) % 6 == 0:
                    for i in range(0, len(cpts), 6):
                        ax = max(0.0, min(float(W - 1), float(cpts[i + 2])))
                        ay = max(0.0, min(float(H - 1), float(cpts[i + 3])))
                        punkty.append((ax, ay))
                else:
                    for i in range(0, len(cpts) - 1, 2):
                        ax = max(0.0, min(float(W - 1), float(cpts[i])))
                        ay = max(0.0, min(float(H - 1), float(cpts[i + 1])))
                        punkty.append((ax, ay))
            except Exception:
                continue
    return punkty


def okresl_wskazanie(image, prompt_source, point_x, point_y):
    """Zwraca (points, box, opis) we współrzędnych obrazu (0..W, 0..H)."""
    W, H = image.get_width(), image.get_height()
    px = max(0.0, min(float(W - 1), W * float(point_x) / 100.0))
    py = max(0.0, min(float(H - 1), H * float(point_y) / 100.0))

    if prompt_source == "path":
        pts = punkty_ze_sciezki(image, W, H)
        if not pts:
            raise ValueError(
                "Brak aktywnej ścieżki z punktami kotwicznymi. "
                "Utwórz ścieżkę (narzędzie Ścieżki) albo zmień źródło wskazania."
            )
        return pts, None, "ścieżka (%d pkt)" % len(pts)

    if prompt_source == "selection":
        box = gp.granice_zaznaczenia(image)
        if box is None:
            raise ValueError(
                "Brak aktywnego zaznaczenia. Zaznacz prostokąt wokół obiektu "
                "albo zmień źródło wskazania."
            )
        return None, box, "zaznaczenie (%d,%d)-(%d,%d)" % box

    if prompt_source == "point":
        return [(px, py)], None, "punkt (%d, %d)" % (int(round(px)), int(round(py)))

    # tryb 'auto': ścieżka -> zaznaczenie -> punkt
    pts = punkty_ze_sciezki(image, W, H)
    if pts:
        return pts, None, "ścieżka (%d pkt)" % len(pts)
    box = gp.granice_zaznaczenia(image)
    if box is not None:
        return None, box, "zaznaczenie (%d,%d)-(%d,%d)" % box
    return [(px, py)], None, "punkt (%d, %d)" % (int(round(px)), int(round(py)))


# --------------------------------------------------------------------------
#  Przetwarzanie maski (skalowanie, morfologia, przycinanie do warstwy)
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


def _domknij_i_wygladz(bin_mask, w, h):
    """Morfologiczne domykanie (dylatacja 3×3 -> erozja 3×3) i lekkie
    wygładzanie brzegów (3×3) na masce binarnej 0/1 -> bytearray 0..255."""
    n = w * h
    # Dylatacja 3×3 (poziomo + pionowo = separowalna, bardzo szybka)
    tmp = bytearray(n)
    for y in range(h):
        row = y * w
        for x in range(w):
            v = bin_mask[row + x]
            if not v:
                if x > 0 and bin_mask[row + x - 1]:
                    v = 1
                elif x + 1 < w and bin_mask[row + x + 1]:
                    v = 1
            tmp[row + x] = v

    dil = bytearray(n)
    for y in range(h):
        row = y * w
        y0 = row - w if y > 0 else row
        y1 = row + w if y + 1 < h else row
        for x in range(w):
            dil[row + x] = 1 if (tmp[row + x] or tmp[y0 + x] or tmp[y1 + x]) else 0

    # Erozja 3×3 (poziomo + pionowo)
    tmp2 = bytearray(n)
    for y in range(h):
        row = y * w
        for x in range(w):
            if dil[row + x]:
                l = dil[row + x - 1] if x > 0 else 1
                r = dil[row + x + 1] if x + 1 < w else 1
                tmp2[row + x] = 1 if (l and r) else 0

    closed = bytearray(n)
    for y in range(h):
        row = y * w
        y0 = row - w if y > 0 else row
        y1 = row + w if y + 1 < h else row
        for x in range(w):
            if tmp2[row + x] and tmp2[y0 + x] and tmp2[y1 + x]:
                closed[row + x] = 1

    # Wygładzanie 3×3 (antyaliasing krawędzi)
    out = bytearray(n)
    for y in range(h):
        row = y * w
        ym = row - w if y > 0 else row
        yp = row + w if y + 1 < h else row
        for x in range(w):
            xm = x - 1 if x > 0 else 0
            xp = x + 1 if x + 1 < w else w - 1
            s = (
                closed[ym + xm] + closed[ym + x] + closed[ym + xp] +
                closed[row + xm] + closed[row + x] + closed[row + xp] +
                closed[yp + xm] + closed[yp + x] + closed[yp + xp]
            )
            if s == 9:
                out[row + x] = 255
            elif s > 0:
                out[row + x] = (s * 255) // 9
    return out


def wytnij_maske_dla_warstwy(maska_obrazu, W, H, ox, oy, lw, lh):
    """Przycina/dopełnia maskę obrazu (W×H) do obszaru warstwy o przesunięciu (ox, oy)."""
    if (ox, oy, lw, lh) == (0, 0, W, H):
        return maska_obrazu
    out = bytearray(lw * lh)
    for row in range(lh):
        iy = oy + row
        if iy < 0 or iy >= H:
            continue
        x0 = max(0, -ox)
        x1 = min(lw, W - ox)
        if x1 <= x0:
            continue
        src0 = iy * W + (ox + x0)
        out[row * lw + x0: row * lw + x1] = maska_obrazu[src0: src0 + (x1 - x0)]
    return bytes(out)


# --------------------------------------------------------------------------
#  Tryb offline (bez AI): adaptacyjny region growing + morfologia
# --------------------------------------------------------------------------

def _srednia_otoczenia(rgba, w, h, cx, cy, promien=1):
    sr = sg = sb = cnt = 0
    for dy in range(-promien, promien + 1):
        y = cy + dy
        if y < 0 or y >= h:
            continue
        for dx in range(-promien, promien + 1):
            x = cx + dx
            if x < 0 or x >= w:
                continue
            j = (y * w + x) * 4
            sr += rgba[j]
            sg += rgba[j + 1]
            sb += rgba[j + 2]
            cnt += 1
    if cnt == 0:
        return (0.0, 0.0, 0.0)
    return (sr / float(cnt), sg / float(cnt), sb / float(cnt))


def maska_simple(image, points, box, tolerancja, postep=None):
    """Segmentacja kolorem (adaptacyjny region growing + domykanie morfologiczne).
    Zwraca maskę Y u8 o wymiarach obrazu (W×H)."""
    W, H = image.get_width(), image.get_height()
    rgba, w, h, skala = gp.piksele(image, None, max_rozmiar=MAX_ROBOCZY_SIMPLE, fmt=gp.FMT_RGBA)
    if postep:
        postep(0.15)

    sx = float(w) / float(W)
    sy = float(h) / float(H)

    # Ustal obszar poszukiwań i punkty startowe
    if box is not None:
        x1, y1, x2, y2 = box
        bx1 = max(0, min(w - 1, int(round(x1 * sx))))
        by1 = max(0, min(h - 1, int(round(y1 * sy))))
        bx2 = max(bx1 + 1, min(w, int(round(x2 * sx))))
        by2 = max(by1 + 1, min(h, int(round(y2 * sy))))
        marg = max(4, int(round(0.08 * max(bx2 - bx1, by2 - by1))))
        rx1 = max(0, bx1 - marg)
        ry1 = max(0, by1 - marg)
        rx2 = min(w, bx2 + marg)
        ry2 = min(h, by2 + marg)
        cx = (bx1 + bx2) // 2
        cy = (by1 + by2) // 2
        start_pts = [(cx, cy)]
    else:
        rx1, ry1, rx2, ry2 = 0, 0, w, h
        start_pts = []
        for px, py in (points or []):
            ix = max(0, min(w - 1, int(round(px * sx))))
            iy = max(0, min(h - 1, int(round(py * sy))))
            start_pts.append((ix, iy))
        if not start_pts:
            start_pts = [(w // 2, h // 2)]

    tol = float(tolerancja)
    tol_seed2 = (tol * 1.25) ** 2
    tol_mean2 = (tol * 1.15) ** 2
    tol_step2 = max(14.0, tol * 0.65) ** 2

    n = w * h
    zazn = bytearray(n)
    odw = bytearray(n)

    # Uruchom adaptacyjny region growing dla każdego punktu startowego
    liczba_seed = len(start_pts)
    for si, (cx, cy) in enumerate(start_pts):
        sr, sg, sb = _srednia_otoczenia(rgba, w, h, cx, cy, promien=1)
        # Średnia bieżąca z początkową wagą 9 (żeby nie dryfowała zbyt szybko)
        sum_r = sr * 9.0
        sum_g = sg * 9.0
        sum_b = sb * 9.0
        cnt = 9

        idx0 = cy * w + cx
        q = deque([idx0])
        zazn[idx0] = 1
        odw[idx0] = 1

        # Osobny ślad odwiedzeń dla wielopunktowych ścieżek nie blokuje łączenia regionów
        lokal_odw = bytearray(n)
        lokal_odw[idx0] = 1

        while q:
            idx = q.popleft()
            x = idx % w
            y = idx // w
            jp = idx * 4
            pr, pg, pb = rgba[jp], rgba[jp + 1], rgba[jp + 2]

            mr = sum_r / cnt
            mg = sum_g / cnt
            mb = sum_b / cnt

            # 4 sąsiadów w granicach (rx1..rx2, ry1..ry2)
            sasiedzi = []
            if x > rx1:
                sasiedzi.append(idx - 1)
            if x + 1 < rx2:
                sasiedzi.append(idx + 1)
            if y > ry1:
                sasiedzi.append(idx - w)
            if y + 1 < ry2:
                sasiedzi.append(idx + w)

            for ni in sasiedzi:
                if lokal_odw[ni]:
                    continue
                lokal_odw[ni] = 1
                jq = ni * 4
                qr, qg, qb = rgba[jq], rgba[jq + 1], rgba[jq + 2]

                d_seed = (qr - sr) ** 2 + (qg - sg) ** 2 + (qb - sb) ** 2
                if d_seed > tol_seed2:
                    continue

                d_mean = (qr - mr) ** 2 + (qg - mg) ** 2 + (qb - mb) ** 2
                if d_mean > tol_mean2:
                    d_step = (qr - pr) ** 2 + (qg - pg) ** 2 + (qb - pb) ** 2
                    if d_step > tol_step2:
                        continue

                zazn[ni] = 1
                sum_r += qr
                sum_g += qg
                sum_b += qb
                cnt += 1
                q.append(ni)

        if postep:
            postep(0.20 + 0.55 * (si + 1) / float(liczba_seed))

    # Morfologiczne domykanie i wygładzanie krawędzi
    maska_robocza = _domknij_i_wygladz(zazn, w, h)
    if postep:
        postep(0.88)

    return skaluj_maske(maska_robocza, w, h, W, H)


# --------------------------------------------------------------------------
#  Tryb AI (SAM / FastSAM / MobileSAM)
# --------------------------------------------------------------------------

BLAD_BRAK_SAM = (
    "Nie znaleziono zewnętrznego Pythona z zainstalowaną biblioteką SAM (ultralytics lub segment-anything).\n\n"
    "Aby korzystać z automatycznego zaznaczania AI (SAM):\n"
    "  1. Zainstaluj Python 3 (np. ze strony python.org).\n"
    "  2. W terminalu uruchom:\n"
    "       pip install ultralytics\n"
    "     (alternatywnie: pip install segment-anything torch pillow numpy)\n"
    "  3. Opcjonalnie wskaż plik python.exe oraz plik wag w oknie wtyczki.\n\n"
    "Wskazówka: możesz też od razu użyć trybu offline bez instalowania AI — "
    "wybierz silnik „Szybka segmentacja kolorem (bez AI)”."
)


def _zapisz_png(drawable, sciezka):
    """Zapisuje warstwę do PNG przez cairo (bez użycia gp.surface_z_warstwy)."""
    data, w, h = gp.czytaj(drawable, gp.FMT_CAIRO)
    buf = bytearray(data)
    surf = cairo.ImageSurface.create_for_data(buf, cairo.FORMAT_ARGB32, w, h, w * 4)
    surf.write_to_png(sciezka)
    return sciezka


def maska_sam(image, model, points, box, python_gfile, weights_gfile):
    """Uruchamia zewnętrzny skrypt worker_sam.py i zwraca maskę Y u8 (W×H)."""
    py_cmd = gp.znajdz_pythona(python_gfile)
    if not py_cmd:
        raise LookupError(BLAD_BRAK_SAM)

    worker = os.path.join(_DIR, "worker_sam.py")
    if not os.path.isfile(worker):
        raise RuntimeError("Brak skryptu pomocniczego: %s" % worker)

    W, H = image.get_width(), image.get_height()
    weights_path = gp.sciezka_pliku(weights_gfile) or ""

    with gp.KatalogTymczasowy() as tmpdir:
        in_png = os.path.join(tmpdir, "wejscie.png")
        out_png = os.path.join(tmpdir, "maska.png")

        # Zapis widocznego obrazu do PNG
        tmp_img, tmp_layer, _skala = gp.obraz_roboczy(image, None, max_rozmiar=0, z_alfa=True)
        try:
            _zapisz_png(tmp_layer, in_png)
        finally:
            tmp_img.delete()

        cmd = list(py_cmd) + [
            worker,
            "--input", in_png,
            "--output", out_png,
            "--model", model,
        ]
        if weights_path:
            cmd += ["--weights", weights_path]
        if points:
            cmd += ["--points", json.dumps([[round(p[0], 2), round(p[1], 2)] for p in points])]
        if box is not None:
            cmd += ["--box", "%d,%d,%d,%d" % tuple(int(round(v)) for v in box)]

        rc, out, err = gp.uruchom(
            cmd,
            timeout=600,
            tekst_postepu="Segmentacja obiektu (AI / SAM: %s)..." % model,
        )
        if rc != 0:
            kom = (err or "") + "\n" + (out or "")
            if (rc == 2 or "MISSING_SAM" in kom or
                    "No module named 'ultralytics'" in kom or
                    "No module named 'segment_anything'" in kom):
                raise LookupError(BLAD_BRAK_SAM)
            raise RuntimeError(
                "Błąd uruchamiania SAM (kod %d):\n%s" % (rc, gp.ostatnie_linie(err or out))
            )

        if not os.path.isfile(out_png):
            raise RuntimeError("Skrypt SAM zakończył się bez błędu, ale nie utworzył pliku maski.")

        surf = gp.wczytaj_png(out_png)
        mw, mh = surf.get_width(), surf.get_height()
        maska = gp.kanal_z_surface(surf, "szary")
        if mw != W or mh != H:
            maska = skaluj_maske(maska, mw, mh, W, H)
        return maska


# --------------------------------------------------------------------------
#  Wtyczka GIMP
# --------------------------------------------------------------------------

OPERACJE = {
    "replace": Gimp.ChannelOps.REPLACE,
    "add": Gimp.ChannelOps.ADD,
    "subtract": Gimp.ChannelOps.SUBTRACT,
    "intersect": Gimp.ChannelOps.INTERSECT,
}


class AutomatyczneZaznaczanie(Gimp.PlugIn):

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
        p.set_menu_label("Automatyczne zaznaczanie obiektu (SAM)...")
        p.add_menu_path("<Image>/Select")
        p.set_documentation(
            "Automatyczne zaznaczanie obiektu (AI SAM lub wbudowany tryb offline)",
            "Zaznacza obiekt wskazany ścieżką, ramką zaznaczenia lub punktem (X%, Y%). "
            "Obsługuje zewnętrzne modele SAM / FastSAM / MobileSAM oraz wbudowany "
            "tryb offline bez AI (adaptacyjna segmentacja kolorem).",
            name,
        )
        p.set_attribution("Wtyczki GIMP PL", "Wtyczki GIMP PL", "2026")
        f = GObject.ParamFlags.READWRITE

        src = Gimp.Choice.new()
        src.add("auto", 0, "Automatycznie (ścieżka → zaznaczenie → punkt)", "")
        src.add("point", 1, "Punkt (X%, Y%)", "")
        src.add("selection", 2, "Ramka z bieżącego zaznaczenia", "")
        src.add("path", 3, "Punkty kotwiczne aktywnej ścieżki", "")
        p.add_choice_argument(
            "prompt-source", "_Wskazanie obiektu",
            "Skąd wtyczka ma wziąć punkt lub ramkę obiektu", src, "auto", f
        )

        p.add_double_argument(
            "point-x", "Punkt _X [%]",
            "Poziome położenie punktu w obrazie (0..100%)", 0.0, 100.0, 50.0, f
        )
        p.add_double_argument(
            "point-y", "Punkt _Y [%]",
            "Pionowe położenie punktu w obrazie (0..100%)", 0.0, 100.0, 50.0, f
        )

        eng = Gimp.Choice.new()
        eng.add("sam", 0, "AI (SAM / FastSAM / MobileSAM)", "")
        eng.add("simple", 1, "Szybka segmentacja kolorem (bez AI)", "")
        p.add_choice_argument("engine", "_Silnik", "Metoda segmentacji obiektu", eng, "sam", f)

        mdl = Gimp.Choice.new()
        mdl.add("sam2_t.pt", 0, "SAM 2 Tiny (sam2_t.pt - szybki)", "")
        mdl.add("sam2_s.pt", 1, "SAM 2 Small (sam2_s.pt - dokładniejszy)", "")
        mdl.add("mobile_sam.pt", 2, "MobileSAM (mobile_sam.pt - lekki)", "")
        mdl.add("FastSAM-s.pt", 3, "FastSAM Small (FastSAM-s.pt)", "")
        mdl.add("sam_b.pt", 4, "SAM Base (sam_b.pt - klasyczny)", "")
        p.add_choice_argument(
            "model", "_Model AI (SAM)", "Model sieci neuronowej dla trybu AI",
            mdl, "sam2_t.pt", f
        )

        p.add_int_argument(
            "tolerance", "_Tolerancja koloru (tryb bez AI)",
            "Tolerancja segmentacji kolorem w trybie offline (5..150)", 5, 150, 35, f
        )

        op = Gimp.Choice.new()
        op.add("replace", 0, "Zastąp zaznaczenie", "")
        op.add("add", 1, "Dodaj do zaznaczenia", "")
        op.add("subtract", 2, "Odejmij od zaznaczenia", "")
        op.add("intersect", 3, "Część wspólna z zaznaczeniem", "")
        p.add_choice_argument(
            "operation", "_Operacja na zaznaczeniu",
            "Jak połączyć wynik z bieżącym zaznaczeniem", op, "replace", f
        )

        p.add_boolean_argument(
            "save-channel", "Zapisz maskę jako _kanał",
            "Zachowuje wynikową maskę w panelu Kanały", False, f
        )
        p.add_boolean_argument(
            "apply-mask", "Dodaj jako _maskę aktywnej warstwy",
            "Nakłada wynikową maskę na aktywną warstwę", False, f
        )

        p.add_file_argument(
            "python-exe", "_Python z SAM (opcjonalnie)",
            "Ścieżka do python.exe / python3 z ultralytics lub segment_anything (puste = autodetekcja)",
            Gimp.FileChooserAction.OPEN, True, None, f
        )
        p.add_file_argument(
            "weights-file", "Plik _wag modelu SAM (opcjonalnie)",
            "Lokalny plik wag (.pt / .pth), jeśli nie chcesz pobierać automatycznie",
            Gimp.FileChooserAction.OPEN, True, None, f
        )
        return p

    # ----------------------------------------------------------------------

    def run(self, procedure, run_mode, image, drawables, config, run_data):
        Gegl.init(None)
        if not gp.okno(procedure, config, run_mode, PLUGIN_BINARY,
                       "Automatyczne zaznaczanie obiektu (SAM)"):
            return gp.anuluj(procedure)

        prompt_source = config.get_property("prompt-source")
        point_x = float(config.get_property("point-x"))
        point_y = float(config.get_property("point-y"))
        engine = config.get_property("engine")
        model = config.get_property("model")
        tolerance = int(config.get_property("tolerance"))
        op_name = config.get_property("operation")
        save_channel = bool(config.get_property("save-channel"))
        apply_mask = bool(config.get_property("apply-mask"))
        python_gfile = config.get_property("python-exe")
        weights_gfile = config.get_property("weights-file")

        W, H = image.get_width(), image.get_height()
        operacja = OPERACJE.get(op_name, Gimp.ChannelOps.REPLACE)

        try:
            points, box, opis_wskazania = okresl_wskazanie(image, prompt_source, point_x, point_y)
        except ValueError as e:
            return gp.blad(procedure, str(e))

        Gimp.progress_init("Automatyczne zaznaczanie (%s)..." % opis_wskazania)
        try:
            if engine == "sam":
                maska = maska_sam(image, model, points, box, python_gfile, weights_gfile)
            else:
                maska = maska_simple(image, points, box, tolerance, postep=Gimp.progress_update)

            Gimp.progress_update(0.95)
            image.undo_group_start()
            try:
                gp.zaznacz_z_maski(
                    image, maska, W, H, x=0, y=0,
                    operacja=operacja,
                    zachowaj_kanal=save_channel,
                    nazwa="Zaznaczenie obiektu (%s)" % opis_wskazania,
                )
                if apply_mask:
                    layer = gp.aktywna_warstwa(image, drawables)
                    if layer is not None:
                        _ok, ox, oy = layer.get_offsets()
                        lw, lh = layer.get_width(), layer.get_height()
                        lm = wytnij_maske_dla_warstwy(maska, W, H, ox, oy, lw, lh)
                        gp.ustaw_maske_warstwy(layer, lm, zastap=True)
            finally:
                image.undo_group_end()

            Gimp.progress_update(1.0)
        except LookupError as e:
            return gp.blad(procedure, str(e))
        except Exception as e:
            traceback.print_exc()
            return gp.blad(procedure, "Błąd automatycznego zaznaczania: %s" % e)
        finally:
            Gimp.progress_end()

        Gimp.displays_flush()
        return gp.sukces(procedure)


Gimp.main(AutomatyczneZaznaczanie.__gtype__, sys.argv)
