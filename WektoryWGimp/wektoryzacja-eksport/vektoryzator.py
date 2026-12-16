#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
vektoryzator.py - silnik wektoryzacji grafiki rastrowej (czysty Python 3).

Nie wymaga żadnych bibliotek spoza standardowej biblioteki Pythona, dzięki
czemu działa w Pythonie dołączonym do GIMP-a 3 (Windows / Linux / macOS).

Etapy:
  1. redukcja kolorów (progowanie czarno-białe albo k-means dla koloru),
  2. śledzenie konturów obszarów (krawędzie pikseli, warstwy "stosowe"
     bez szczelin między kolorami),
  3. wygładzanie: wykrywanie narożników + dopasowanie krzywych Béziera
     (algorytm Schneidera) lub uproszczenie do wielokątów (Douglas-Peucker),
  4. zapis do SVG, PDF, EPS lub DXF.

Można go też używać samodzielnie z wiersza poleceń:
    python vektoryzator.py wejscie.png wyjscie.svg --kolory 8
"""

import math
import random
import re
import struct
import zlib
from collections import Counter

__version__ = "1.0.0"

FORMATS = ("svg", "pdf", "eps", "dxf")
NONE_LABEL = 255          # etykieta piksela "nie rysuj" (przezroczysty / tło)


# --------------------------------------------------------------------------
#  Opcje i struktury danych
# --------------------------------------------------------------------------

class Options(object):
    """Parametry wektoryzacji."""

    def __init__(self, **kw):
        self.mode = "color"          # "bw" (czarno-biały) | "color"
        self.threshold = 128         # próg jasności dla trybu "bw" (0-255)
        self.invert = False          # "bw": wektoryzuj jasne zamiast ciemnych
        self.fill_color = (0, 0, 0)  # "bw": kolor wypełnienia
        self.colors = 8              # "color": liczba kolorów (2-32)
        self.skip_background = False # "color": pomiń kolor tła (najczęstszy na brzegach)
        self.curves = True           # True = krzywe Béziera, False = wielokąty
        self.tolerance = 1.0         # dokładność dopasowania [px]
        self.corner_angle = 60.0     # kąt [°], powyżej którego jest narożnik
        self.despeckle = 4           # usuń plamki o polu < N px²
        self.remove_thin = True      # "color": usuń paski węższe niż ~1,5 px
                                     # (obwódki z antyaliasingu)
        self.alpha_threshold = 128   # piksele o alfie < progu są pomijane
        for k, v in kw.items():
            if not hasattr(self, k):
                raise TypeError("Nieznana opcja: %s" % k)
            setattr(self, k, v)


class VectorImage(object):
    """Wynik wektoryzacji.

    layers: lista krotek (kolor_rgb, podścieżki), rysowanych w kolejności.
    Podścieżka: (punkt_startowy, [segmenty]); segment to
        ("L", (x, y))  lub  ("C", (x1, y1), (x2, y2), (x, y)).
    Wszystkie podścieżki są zamknięte, wypełnienie regułą even-odd.
    Współrzędne w pikselach, oś Y w dół (jak w obrazie).
    """

    def __init__(self, width, height):
        self.width = width
        self.height = height
        self.layers = []

    def scale(self, sx, sy=None):
        if sy is None:
            sy = sx
        if sx == 1 and sy == 1:
            return self

        def tp(p):
            return (p[0] * sx, p[1] * sy)

        new_layers = []
        for color, subpaths in self.layers:
            nsp = []
            for start, segs in subpaths:
                nsegs = []
                for s in segs:
                    if s[0] == "L":
                        nsegs.append(("L", tp(s[1])))
                    else:
                        nsegs.append(("C", tp(s[1]), tp(s[2]), tp(s[3])))
                nsp.append((tp(start), nsegs))
            new_layers.append((color, nsp))
        self.layers = new_layers
        self.width *= sx
        self.height *= sy
        return self

    def stats(self):
        paths = sum(len(sp) for _, sp in self.layers)
        segs = sum(len(s) for _, sp in self.layers for _, s in sp)
        return {"layers": len(self.layers), "paths": paths, "segments": segs}


# --------------------------------------------------------------------------
#  1. Etykietowanie pikseli (redukcja kolorów)
# --------------------------------------------------------------------------

def _labels_bw(rgba, opt):
    R, G, B, A = rgba[0::4], rgba[1::4], rgba[2::4], rgba[3::4]
    t1000 = int(opt.threshold) * 1000
    at = int(opt.alpha_threshold)
    if opt.invert:
        lab = bytes([0 if (a >= at and r * 299 + g * 587 + b * 114 >= t1000)
                     else NONE_LABEL for r, g, b, a in zip(R, G, B, A)])
    else:
        lab = bytes([0 if (a >= at and r * 299 + g * 587 + b * 114 < t1000)
                     else NONE_LABEL for r, g, b, a in zip(R, G, B, A)])
    return lab, [tuple(int(c) for c in opt.fill_color[:3])]


def _background_first(labels, palette, w, h):
    """Kolor najczęstszy na brzegach obrazu uznajemy za tło i rysujemy
    jako pierwszy (etykieta 0)."""
    if len(palette) < 2:
        return labels, palette
    border = labels[:w] + labels[(h - 1) * w:] + labels[::w] + labels[w - 1::w]
    cnt = Counter(b for b in border if b != NONE_LABEL)
    if not cnt:
        return labels, palette
    bg = cnt.most_common(1)[0][0]
    if bg == 0:
        return labels, palette
    table = bytearray(range(256))
    table[0], table[bg] = bg, 0
    palette = list(palette)
    palette[0], palette[bg] = palette[bg], palette[0]
    return labels.translate(bytes(table)), palette


def _cdist(p, q):
    dr = p[0] - q[0]
    dg = p[1] - q[1]
    db = p[2] - q[2]
    return 2 * dr * dr + 4 * dg * dg + 3 * db * db


def _nearest(p, centers):
    best = 0
    bd = None
    for j, c in enumerate(centers):
        d = _cdist(p, c)
        if bd is None or d < bd:
            bd = d
            best = j
    return best


def _kmeans(pts, wts, k, iters=12, seed=1234):
    """Ważony k-means (k-means++), punkty to kolory RGB."""
    rnd = random.Random(seed)
    if len(pts) <= k:
        return [tuple(map(float, p)) for p in pts]
    # start: najczęstszy kolor
    first = max(range(len(pts)), key=lambda i: wts[i])
    centers = [tuple(map(float, pts[first]))]
    d2 = [_cdist(p, centers[0]) for p in pts]
    while len(centers) < k:
        weights = [d * w for d, w in zip(d2, wts)]
        s = sum(weights)
        if s <= 0:
            break
        r = rnd.random() * s
        acc = 0.0
        idx = len(pts) - 1
        for i, wv in enumerate(weights):
            acc += wv
            if acc >= r:
                idx = i
                break
        c = tuple(map(float, pts[idx]))
        centers.append(c)
        d2 = [min(d, _cdist(p, c)) for d, p in zip(d2, pts)]

    kk = len(centers)
    for _ in range(iters):
        sums = [[0.0, 0.0, 0.0, 0.0] for _ in range(kk)]
        for p, w in zip(pts, wts):
            s = sums[_nearest(p, centers)]
            s[0] += p[0] * w
            s[1] += p[1] * w
            s[2] += p[2] * w
            s[3] += w
        moved = 0.0
        new = []
        for c, s in zip(centers, sums):
            if s[3] > 0:
                nc = (s[0] / s[3], s[1] / s[3], s[2] / s[3])
            else:
                nc = c
            moved = max(moved, _cdist(c, nc))
            new.append(nc)
        centers = new
        if moved < 1.0:
            break
    return centers


def _labels_color(rgba, opt, progress=None):
    n = len(rgba) // 4
    R, G, B, A = rgba[0::4], rgba[1::4], rgba[2::4], rgba[3::4]
    at = int(opt.alpha_threshold)
    t5 = bytes(i >> 3 for i in range(256))
    ta = bytes(0 if i >= at else 1 for i in range(256))
    R5, G5, B5, A1 = R.translate(t5), G.translate(t5), B.translate(t5), A.translate(ta)
    keys = [(a << 15) | (r << 10) | (g << 5) | b for r, g, b, a in zip(R5, G5, B5, A1)]
    hist = Counter(keys)
    opaque = [(k, c) for k, c in hist.items() if k < 32768]
    if not opaque:
        return bytes([NONE_LABEL]) * n, []
    if progress:
        progress(0.05)

    pts = [(((k >> 10) & 31) * 8 + 4, ((k >> 5) & 31) * 8 + 4, (k & 31) * 8 + 4)
           for k, _ in opaque]
    wts = [c for _, c in opaque]
    ncol = max(1, min(int(opt.colors), 254))
    centers = _kmeans(pts, wts, ncol)
    if progress:
        progress(0.12)

    assign = [_nearest(p, centers) for p in pts]
    counts = [0] * len(centers)
    for a, w in zip(assign, wts):
        counts[a] += w
    order = [i for i in sorted(range(len(centers)), key=lambda i: -counts[i])
             if counts[i] > 0]
    rank = {old: new for new, old in enumerate(order)}

    lut = bytearray([NONE_LABEL]) * 65536
    for (key, _), a in zip(opaque, assign):
        lut[key] = rank[a]
    labels = bytes(map(lut.__getitem__, keys))

    # dokładne kolory palety = średnia z oryginalnych pikseli
    nc = len(order)
    sr, sg, sb, sc = [0] * nc, [0] * nc, [0] * nc, [0] * nc
    for l, r, g, b in zip(labels, R, G, B):
        if l != NONE_LABEL:
            sr[l] += r
            sg[l] += g
            sb[l] += b
            sc[l] += 1
    palette = [(int(round(sr[i] / sc[i])), int(round(sg[i] / sc[i])),
                int(round(sb[i] / sc[i]))) for i in range(nc)]
    if progress:
        progress(0.2)
    return labels, palette


# --------------------------------------------------------------------------
#  2. Śledzenie konturów
# --------------------------------------------------------------------------

_RUN = re.compile(b"\x01+")


def trace_mask(mask, w, h):
    """Zwraca listę zamkniętych pętli (listy wierzchołków (x, y) na siatce
    narożników pikseli). Zewnętrzne kontury są zgodne z ruchem wskazówek
    zegara (oś Y w dół), dziury - przeciwnie. mask: bytes 0/1, w*h."""
    W1 = w + 1
    out = {}

    def add(x0, y0, x1, y1):
        v = y0 * W1 + x0
        e = y1 * W1 + x1
        lst = out.get(v)
        if lst is None:
            out[v] = [e]
        else:
            lst.append(e)

    zero = bytes(w)
    prev_i = 0
    for y in range(h + 1):
        row = mask[y * w:(y + 1) * w] if y < h else zero
        ri = int.from_bytes(row, "big")
        top = ri & (ri ^ prev_i)        # wypełnione, nad nimi puste
        bot = prev_i & (prev_i ^ ri)    # wiersz wyżej wypełniony, ten pusty
        if top:
            for m in _RUN.finditer(top.to_bytes(w, "big")):
                a, b = m.span()
                add(a, y, b, y)
        if bot:
            for m in _RUN.finditer(bot.to_bytes(w, "big")):
                a, b = m.span()
                add(b, y, a, y)
        if y < h and ri:
            for m in _RUN.finditer(row):
                a, b = m.span()
                add(a, y + 1, a, y)     # lewa krawędź (w górę)
                add(b, y, b, y + 1)     # prawa krawędź (w dół)
        prev_i = ri

    loops = []
    for start in list(out.keys()):
        while start in out:
            ends = out[start]
            loop = [start]
            cur = ends.pop()
            if not ends:
                del out[start]
            prev = start
            while cur != start:
                loop.append(cur)
                cand = out[cur]
                if len(cand) == 1:
                    nxt = cand[0]
                    del out[cur]
                else:
                    # punkt siodłowy: skręcamy w prawo (rozdziela piksele po skosie)
                    pdx = cur % W1 - prev % W1
                    pdy = cur // W1 - prev // W1
                    best_i = 0
                    best_s = None
                    for i, e in enumerate(cand):
                        dx = e % W1 - cur % W1
                        dy = e // W1 - cur // W1
                        cr = pdx * dy - pdy * dx      # >0 = skręt w prawo
                        dt = pdx * dx + pdy * dy
                        sc = (cr > 0, dt > 0)
                        if best_s is None or sc > best_s:
                            best_s = sc
                            best_i = i
                    nxt = cand.pop(best_i)
                    if not cand:
                        del out[cur]
                prev = cur
                cur = nxt
            loops.append([(v % W1, v // W1) for v in loop])
    return loops


def loop_perimeter(loop):
    p = 0
    n = len(loop)
    for i in range(n):
        x0, y0 = loop[i]
        x1, y1 = loop[(i + 1) % n]
        p += abs(x1 - x0) + abs(y1 - y0)
    return p


def loop_area(loop):
    a = 0
    n = len(loop)
    for i in range(n):
        x0, y0 = loop[i]
        x1, y1 = loop[(i + 1) % n]
        a += x0 * y1 - x1 * y0
    return a / 2.0


# --------------------------------------------------------------------------
#  3. Wygładzanie: narożniki + krzywe Béziera (Schneider)
# --------------------------------------------------------------------------

def _midpoints(loop):
    """Zagęszcza pętlę do kroków 1 px i bierze środki odcinków - usuwa
    efekt "schodków", a narożniki ścina tylko o pół piksela."""
    pts = []
    n = len(loop)
    for i in range(n):
        x0, y0 = loop[i]
        x1, y1 = loop[(i + 1) % n]
        dx = (x1 > x0) - (x1 < x0)
        dy = (y1 > y0) - (y1 < y0)
        L = abs(x1 - x0) + abs(y1 - y0)
        for t in range(L):
            pts.append((x0 + dx * (t + 0.5), y0 + dy * (t + 0.5)))
    return pts


def _norm(v):
    l = math.hypot(v[0], v[1])
    if l < 1e-12:
        return (0.0, 0.0)
    return (v[0] / l, v[1] / l)


def _cos_profile(P, k):
    n = len(P)
    cosv = [1.0] * n
    for i in range(n):
        p = P[i]
        a = P[i - k]
        b = P[(i + k) % n]
        ax, ay = p[0] - a[0], p[1] - a[1]
        bx, by = b[0] - p[0], b[1] - p[1]
        la = math.hypot(ax, ay)
        lb = math.hypot(bx, by)
        if la > 0 and lb > 0:
            cosv[i] = (ax * bx + ay * by) / (la * lb)
    return cosv


def _find_corners(P, k, angle_deg):
    """Narożnik musi być widoczny w małej i dużej skali - drobne
    poszarpania krawędzi (szum, antyaliasing) nie tworzą narożników."""
    n = len(P)
    if n < 2 * k + 2:
        return []
    cthr = math.cos(math.radians(angle_deg))
    cosv = _cos_profile(P, k)
    K = min(2 * k, (n - 1) // 3)
    big = _cos_profile(P, K) if K > k else cosv
    cthr_big = math.cos(math.radians(angle_deg * 0.8))
    corners = []
    for i in range(n):
        c = cosv[i]
        if c >= cthr:
            continue
        # w dużej skali sprawdzamy minimum w otoczeniu (narożnik mógł się przesunąć)
        if min(big[(i + j) % n] for j in range(-1, 2)) >= cthr_big:
            continue
        ok = True
        for j in range(1, k + 1):
            if cosv[i - j] <= c or cosv[(i + j) % n] < c:
                ok = False
                break
        if ok:
            corners.append(i)
    return corners


def _refine_corner(P, i, k):
    """Przesuwa narożnik do przecięcia prostych przed i za nim."""
    n = len(P)
    p1 = P[(i - 1) % n]
    q1 = P[(i - 1 - k) % n]
    p2 = P[(i + 1) % n]
    q2 = P[(i + 1 + k) % n]
    d1 = (p1[0] - q1[0], p1[1] - q1[1])
    d2 = (q2[0] - p2[0], q2[1] - p2[1])
    den = d1[0] * d2[1] - d1[1] * d2[0]
    if abs(den) < 1e-9:
        return P[i]
    t = ((p2[0] - p1[0]) * d2[1] - (p2[1] - p1[1]) * d2[0]) / den
    x = (p1[0] + d1[0] * t, p1[1] + d1[1] * t)
    if math.hypot(x[0] - P[i][0], x[1] - P[i][1]) <= 1.2:
        return x
    return P[i]


def _bez(b, t):
    mt = 1.0 - t
    a0 = mt * mt * mt
    a1 = 3 * mt * mt * t
    a2 = 3 * mt * t * t
    a3 = t * t * t
    return (a0 * b[0][0] + a1 * b[1][0] + a2 * b[2][0] + a3 * b[3][0],
            a0 * b[0][1] + a1 * b[1][1] + a2 * b[2][1] + a3 * b[3][1])


def _chord_param(pts):
    u = [0.0]
    for i in range(1, len(pts)):
        u.append(u[-1] + math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]))
    tot = u[-1]
    if tot <= 0:
        return [i / max(1, len(pts) - 1) for i in range(len(pts))]
    return [x / tot for x in u]


def _generate(pts, u, t1, t2):
    p0 = pts[0]
    p3 = pts[-1]
    c00 = c01 = c11 = x0 = x1 = 0.0
    for p, t in zip(pts, u):
        mt = 1.0 - t
        b0 = mt * mt * mt
        b1 = 3 * t * mt * mt
        b2 = 3 * t * t * mt
        b3 = t * t * t
        a1x, a1y = t1[0] * b1, t1[1] * b1
        a2x, a2y = t2[0] * b2, t2[1] * b2
        c00 += a1x * a1x + a1y * a1y
        c01 += a1x * a2x + a1y * a2y
        c11 += a2x * a2x + a2y * a2y
        tx = p[0] - (p0[0] * (b0 + b1) + p3[0] * (b2 + b3))
        ty = p[1] - (p0[1] * (b0 + b1) + p3[1] * (b2 + b3))
        x0 += a1x * tx + a1y * ty
        x1 += a2x * tx + a2y * ty
    det = c00 * c11 - c01 * c01
    seg = math.hypot(p3[0] - p0[0], p3[1] - p0[1])
    if abs(det) > 1e-12:
        al = (x0 * c11 - x1 * c01) / det
        ar = (c00 * x1 - c01 * x0) / det
    else:
        al = ar = 0.0
    eps = 1e-6 * seg
    if al < eps or ar < eps or al > 2 * seg or ar > 2 * seg:
        al = ar = seg / 3.0
    return (p0, (p0[0] + t1[0] * al, p0[1] + t1[1] * al),
            (p3[0] + t2[0] * ar, p3[1] + t2[1] * ar), p3)


def _max_error(pts, b, u):
    me = 0.0
    split = len(pts) // 2
    for i in range(1, len(pts) - 1):
        q = _bez(b, u[i])
        d = (q[0] - pts[i][0]) ** 2 + (q[1] - pts[i][1]) ** 2
        if d >= me:
            me = d
            split = i
    return math.sqrt(me), split


def _newton(b, p, t):
    q = _bez(b, t)
    # pierwsza i druga pochodna
    q1 = [(3 * (b[i + 1][0] - b[i][0]), 3 * (b[i + 1][1] - b[i][1])) for i in range(3)]
    q2 = [(2 * (q1[i + 1][0] - q1[i][0]), 2 * (q1[i + 1][1] - q1[i][1])) for i in range(2)]
    mt = 1 - t
    d1 = (mt * mt * q1[0][0] + 2 * mt * t * q1[1][0] + t * t * q1[2][0],
          mt * mt * q1[0][1] + 2 * mt * t * q1[1][1] + t * t * q1[2][1])
    d2 = (mt * q2[0][0] + t * q2[1][0], mt * q2[0][1] + t * q2[1][1])
    num = (q[0] - p[0]) * d1[0] + (q[1] - p[1]) * d1[1]
    den = d1[0] ** 2 + d1[1] ** 2 + (q[0] - p[0]) * d2[0] + (q[1] - p[1]) * d2[1]
    if abs(den) < 1e-12:
        return t
    nt = t - num / den
    return min(1.0, max(0.0, nt))


def _fit_cubic(pts, t1, t2, err, depth=0):
    if len(pts) == 2 or depth > 30:
        p0, p3 = pts[0], pts[-1]
        d = math.hypot(p3[0] - p0[0], p3[1] - p0[1]) / 3.0
        return [(p0, (p0[0] + t1[0] * d, p0[1] + t1[1] * d),
                 (p3[0] + t2[0] * d, p3[1] + t2[1] * d), p3)]
    u = _chord_param(pts)
    b = _generate(pts, u, t1, t2)
    me, split = _max_error(pts, b, u)
    if me < err:
        return [b]
    if me < err * 3:
        for _ in range(4):
            u = [_newton(b, p, t) for p, t in zip(pts, u)]
            b = _generate(pts, u, t1, t2)
            me, split = _max_error(pts, b, u)
            if me < err:
                return [b]
    split = max(1, min(len(pts) - 2, split))
    # styczna liczona w szerszym oknie - odporna na "schodki" pikseli
    wnd = max(1, min(4, split, len(pts) - 1 - split))
    tc = _norm((pts[split - wnd][0] - pts[split + wnd][0], pts[split - wnd][1] - pts[split + wnd][1]))
    if tc == (0.0, 0.0):
        tc = _norm((pts[split - 1][0] - pts[split][0], pts[split - 1][1] - pts[split][1]))
    left = _fit_cubic(pts[:split + 1], t1, tc, err, depth + 1)
    right = _fit_cubic(pts[split:], (-tc[0], -tc[1]), t2, err, depth + 1)
    return left + right


def _dist_to_seg(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    l2 = dx * dx + dy * dy
    if l2 < 1e-12:
        return math.hypot(p[0] - a[0], p[1] - a[1])
    t = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / l2
    t = min(1.0, max(0.0, t))
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


def _bez_to_seg(b):
    """Krzywą prawie prostą zapisuje jako odcinek."""
    if _dist_to_seg(b[1], b[0], b[3]) < 0.15 and _dist_to_seg(b[2], b[0], b[3]) < 0.15:
        return ("L", b[3])
    return ("C", b[1], b[2], b[3])


def _dp_open(pts, tol):
    n = len(pts)
    if n < 3:
        return list(pts)
    keep = [False] * n
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    while stack:
        a, b = stack.pop()
        md = -1.0
        mi = -1
        for i in range(a + 1, b):
            d = _dist_to_seg(pts[i], pts[a], pts[b])
            if d > md:
                md = d
                mi = i
        if mi >= 0 and md > tol:
            keep[mi] = True
            stack.append((a, mi))
            stack.append((mi, b))
    return [p for p, k in zip(pts, keep) if k]


def _polygonize(P, tol, fixed):
    """Douglas-Peucker dla pętli zamkniętej; 'fixed' = indeksy zachowane."""
    n = len(P)
    if not fixed:
        far = max(range(n), key=lambda i: (P[i][0] - P[0][0]) ** 2 + (P[i][1] - P[0][1]) ** 2)
        fixed = [0, far] if far != 0 else [0]
    out = []
    m = len(fixed)
    for j in range(m):
        a = fixed[j]
        b = fixed[(j + 1) % m]
        if b <= a:
            b += n
        chain = [P[i % n] for i in range(a, b + 1)]
        out.extend(_dp_open(chain, tol)[:-1])
    return out


def smooth_loop(loop, opt):
    """Zamienia pętlę pikselową na podścieżkę (start, segmenty)."""
    P = _midpoints(loop)
    n = len(P)
    if n < 8:
        return (P[0], [("L", p) for p in P[1:]])
    k = 3 if n >= 24 else 2
    corners = _find_corners(P, k, opt.corner_angle)
    for c in corners:
        P[c] = _refine_corner(P, c, k)
    # wygładzenie "schodków" między narożnikami (narożniki pozostają)
    fixed = set(corners)
    for _ in range(4):
        Q = list(P)
        for i in range(n):
            if i in fixed or ((i - 1) % n) in fixed or ((i + 1) % n) in fixed:
                continue
            a = P[i - 1]
            b = P[(i + 1) % n]
            Q[i] = (0.25 * a[0] + 0.5 * P[i][0] + 0.25 * b[0],
                    0.25 * a[1] + 0.5 * P[i][1] + 0.25 * b[1])
        P = Q

    if not opt.curves:
        poly = _polygonize(P, max(0.3, opt.tolerance * 0.75), corners)
        if len(poly) < 3:
            poly = P
        return (poly[0], [("L", p) for p in poly[1:]])

    tol = max(0.05, float(opt.tolerance))
    if corners:
        splits = corners
        smooth = False
    else:
        splits = [0, n // 2]
        smooth = True
    segs = []
    m = len(splits)
    for j in range(m):
        a = splits[j]
        b = splits[(j + 1) % m]
        if b <= a:
            b += n
        pts = [P[i % n] for i in range(a, b + 1)]
        if len(pts) < 2:
            continue
        if smooth:
            ta = _norm((P[(a + 4) % n][0] - P[(a - 4) % n][0], P[(a + 4) % n][1] - P[(a - 4) % n][1]))
            tb = _norm((P[(b - 4) % n][0] - P[(b + 4) % n][0], P[(b - 4) % n][1] - P[(b + 4) % n][1]))
        else:
            q = min(3, len(pts) - 1)
            ta = _norm((pts[q][0] - pts[0][0], pts[q][1] - pts[0][1]))
            tb = _norm((pts[-1 - q][0] - pts[-1][0], pts[-1 - q][1] - pts[-1][1]))
        if not smooth and len(pts) > 2:
            # odcinek między narożnikami bliski prostej -> linia prosta
            lt = max(0.6, 0.6 * tol)
            if all(_dist_to_seg(p, pts[0], pts[-1]) <= lt for p in pts):
                segs.append(("L", pts[-1]))
                continue
        for bz in _fit_cubic(pts, ta, tb, tol):
            segs.append(_bez_to_seg(bz))
    return (P[splits[0]], segs)


# --------------------------------------------------------------------------
#  Główna funkcja
# --------------------------------------------------------------------------

def vectorize(rgba, width, height, opt=None, progress=None):
    """rgba: bytes/bytearray w formacie RGBA 8 bit (width*height*4)."""
    if opt is None:
        opt = Options()
    rgba = bytes(rgba)
    if len(rgba) != width * height * 4:
        raise ValueError("Rozmiar bufora nie zgadza się z wymiarami obrazu")

    def prog(f):
        if progress:
            progress(max(0.0, min(1.0, f)))

    if opt.mode == "bw":
        labels, palette = _labels_bw(rgba, opt)
        prog(0.1)
    else:
        labels, palette = _labels_color(rgba, opt, prog)
        labels, palette = _background_first(labels, palette, width, height)

    vec = VectorImage(width, height)
    start_layer = 1 if (opt.mode != "bw" and opt.skip_background) else 0
    nl = len(palette)
    span = max(1, nl - start_layer)
    base = 0.2 if opt.mode != "bw" else 0.1
    for li in range(start_layer, nl):
        # warstwa "stosowa": ten kolor + wszystkie rysowane później
        table = bytes(1 if (li <= i < NONE_LABEL) else 0 for i in range(256))
        mask = labels.translate(table)
        loops = trace_mask(mask, width, height)
        subpaths = []
        thin = opt.remove_thin and opt.mode != "bw"
        for lp in loops:
            ar = abs(loop_area(lp))
            if ar < opt.despeckle:
                continue
            if thin and ar < 0.75 * loop_perimeter(lp):
                continue
            subpaths.append(smooth_loop(lp, opt))
        if subpaths:
            vec.layers.append((palette[li], subpaths))
        prog(base + (1 - base) * (li - start_layer + 1) / span)
    return vec


# --------------------------------------------------------------------------
#  4. Zapis
# --------------------------------------------------------------------------

def _f(v):
    s = "%.2f" % v
    s = s.rstrip("0").rstrip(".")
    if s in ("-0", ""):
        s = "0"
    return s


def _hex(c):
    return "#%02x%02x%02x" % tuple(c[:3])


def to_svg(vec, dpi=72.0, unit="mm"):
    W, H = vec.width, vec.height
    if unit == "mm":
        ws, hs = _f(W / dpi * 25.4) + "mm", _f(H / dpi * 25.4) + "mm"
    else:
        ws, hs = _f(W), _f(H)
    out = ['<?xml version="1.0" encoding="UTF-8"?>\n',
           '<svg xmlns="http://www.w3.org/2000/svg" version="1.1" width="%s" height="%s" '
           'viewBox="0 0 %s %s">\n' % (ws, hs, _f(W), _f(H)),
           '<!-- Wygenerowano: Wektoryzacja i eksport dla GIMP (vektoryzator %s) -->\n' % __version__]
    for i, (color, subpaths) in enumerate(vec.layers):
        d = []
        for start, segs in subpaths:
            d.append("M%s %s" % (_f(start[0]), _f(start[1])))
            for s in segs:
                if s[0] == "L":
                    d.append("L%s %s" % (_f(s[1][0]), _f(s[1][1])))
                else:
                    d.append("C%s %s %s %s %s %s" % (_f(s[1][0]), _f(s[1][1]), _f(s[2][0]),
                                                     _f(s[2][1]), _f(s[3][0]), _f(s[3][1])))
            d.append("Z")
        out.append('<path id="kolor%d" fill="%s" fill-rule="evenodd" d="%s"/>\n'
                   % (i + 1, _hex(color), "".join(d)))
    out.append("</svg>\n")
    return "".join(out)


def _ps_path(vec_layer_subpaths, H, fmt_m, fmt_l, fmt_c, fmt_h, flip=True):
    out = []
    for start, segs in vec_layer_subpaths:
        out.append(fmt_m % (_f(start[0]), _f(H - start[1] if flip else start[1])))
        for s in segs:
            if s[0] == "L":
                p = s[1]
                out.append(fmt_l % (_f(p[0]), _f(H - p[1] if flip else p[1])))
            else:
                a, b, p = s[1], s[2], s[3]
                if flip:
                    out.append(fmt_c % (_f(a[0]), _f(H - a[1]), _f(b[0]), _f(H - b[1]),
                                        _f(p[0]), _f(H - p[1])))
                else:
                    out.append(fmt_c % (_f(a[0]), _f(a[1]), _f(b[0]), _f(b[1]), _f(p[0]), _f(p[1])))
        out.append(fmt_h)
    return out


def to_pdf(vec, dpi=72.0):
    s = 72.0 / dpi
    Wpt, Hpt = vec.width * s, vec.height * s
    cs = ["q %.6f 0 0 %.6f 0 %.4f cm" % (s, -s, Hpt)]
    # współrzędne w pikselach, oś Y odwrócona macierzą cm
    for color, subpaths in vec.layers:
        cs.append("%.4f %.4f %.4f rg" % tuple(c / 255.0 for c in color[:3]))
        cs.extend(_ps_path(subpaths, 0, "%s %s m", "%s %s l", "%s %s %s %s %s %s c", "h", flip=False))
        cs.append("f*")
    cs.append("Q")
    stream = zlib.compress("\n".join(cs).encode("ascii"), 9)
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        ("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %s %s] /Resources << >> /Contents 4 0 R >>"
         % (_f(Wpt), _f(Hpt))).encode("ascii"),
        b"<< /Length " + str(len(stream)).encode() + b" /Filter /FlateDecode >>\nstream\n"
        + stream + b"\nendstream",
        ("<< /Producer (vektoryzator %s) >>" % __version__).encode("ascii"),
    ]
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for i, o in enumerate(objs):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % (i + 1) + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size %d /Root 1 0 R /Info 5 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return bytes(out)


def to_eps(vec, dpi=72.0):
    s = 72.0 / dpi
    Wpt, Hpt = vec.width * s, vec.height * s
    out = ["%!PS-Adobe-3.0 EPSF-3.0",
           "%%%%BoundingBox: 0 0 %d %d" % (int(math.ceil(Wpt)), int(math.ceil(Hpt))),
           "%%%%HiResBoundingBox: 0 0 %s %s" % (_f(Wpt), _f(Hpt)),
           "%%Creator: vektoryzator " + __version__,
           "%%LanguageLevel: 2",
           "%%Pages: 1",
           "%%EndComments",
           "/m {moveto} bind def /l {lineto} bind def /c {curveto} bind def",
           "/h {closepath} bind def",
           "%%Page: 1 1",
           "gsave",
           "0 %.4f translate %.6f %.6f scale" % (Hpt, s, -s)]
    for color, subpaths in vec.layers:
        out.append("%.4f %.4f %.4f setrgbcolor newpath" % tuple(c / 255.0 for c in color[:3]))
        out.extend(_ps_path(subpaths, 0, "%s %s m", "%s %s l", "%s %s %s %s %s %s c", "h", flip=False))
        out.append("eofill")
    out += ["grestore", "showpage", "%%EOF", ""]
    return "\n".join(out)


def _flatten(start, segs, tol=0.25):
    pts = [start]
    cur = start
    for s in segs:
        if s[0] == "L":
            pts.append(s[1])
            cur = s[1]
        else:
            b = (cur, s[1], s[2], s[3])
            ln = (math.hypot(b[1][0] - b[0][0], b[1][1] - b[0][1]) +
                  math.hypot(b[2][0] - b[1][0], b[2][1] - b[1][1]) +
                  math.hypot(b[3][0] - b[2][0], b[3][1] - b[2][1]))
            steps = max(2, min(64, int(math.sqrt(ln / tol)) + 1))
            for i in range(1, steps + 1):
                pts.append(_bez(b, i / float(steps)))
            cur = s[3]
    if len(pts) > 1 and math.hypot(pts[-1][0] - pts[0][0], pts[-1][1] - pts[0][1]) < 1e-6:
        pts.pop()
    return pts


def to_dxf(vec, dpi=72.0):
    """DXF R12 (ASCII), jednostki: milimetry, krzywe spłaszczone do polilinii."""
    k = 25.4 / dpi
    H = vec.height
    out = ["0", "SECTION", "2", "HEADER", "9", "$ACADVER", "1", "AC1009",
           "9", "$EXTMIN", "10", "0.0", "20", "0.0",
           "9", "$EXTMAX", "10", "%.3f" % (vec.width * k), "20", "%.3f" % (H * k),
           "0", "ENDSEC"]
    names = ["KOLOR_%02X%02X%02X" % tuple(c[:3]) for c, _ in vec.layers]
    out += ["0", "SECTION", "2", "TABLES", "0", "TABLE", "2", "LAYER", "70", str(len(names))]
    for nm in names:
        out += ["0", "LAYER", "2", nm, "70", "0", "62", "7", "6", "CONTINUOUS"]
    out += ["0", "ENDTAB", "0", "ENDSEC", "0", "SECTION", "2", "ENTITIES"]
    for (color, subpaths), nm in zip(vec.layers, names):
        for start, segs in subpaths:
            pts = _flatten(start, segs)
            if len(pts) < 2:
                continue
            out += ["0", "POLYLINE", "8", nm, "66", "1", "70", "1", "10", "0.0", "20", "0.0", "30", "0.0"]
            for x, y in pts:
                out += ["0", "VERTEX", "8", nm, "10", "%.4f" % (x * k), "20", "%.4f" % ((H - y) * k), "30", "0.0"]
            out += ["0", "SEQEND", "8", nm]
    out += ["0", "ENDSEC", "0", "EOF", ""]
    return "\r\n".join(out)


def save(vec, path, fmt=None, dpi=72.0, svg_unit="mm"):
    """Zapisuje wynik; format z argumentu lub z rozszerzenia pliku."""
    if not fmt or fmt == "auto":
        fmt = path.rsplit(".", 1)[-1].lower() if "." in path else "svg"
    fmt = fmt.lower()
    if fmt not in FORMATS:
        raise ValueError("Nieobsługiwany format: %s (dostępne: %s)" % (fmt, ", ".join(FORMATS)))
    if not dpi or dpi <= 0:
        dpi = 72.0
    if fmt == "svg":
        data = to_svg(vec, dpi, svg_unit).encode("utf-8")
    elif fmt == "pdf":
        data = to_pdf(vec, dpi)
    elif fmt == "eps":
        data = to_eps(vec, dpi).encode("ascii")
    else:
        data = to_dxf(vec, dpi).encode("ascii")
    with open(path, "wb") as fh:
        fh.write(data)
    return fmt


# --------------------------------------------------------------------------
#  Prosty czytnik PNG (dla trybu wiersza poleceń, bez Pillow)
# --------------------------------------------------------------------------

def read_png(path):
    """Zwraca (szerokość, wysokość, bytes RGBA). Używa Pillow, jeśli jest."""
    try:
        from PIL import Image  # noqa
        im = Image.open(path).convert("RGBA")
        return im.size[0], im.size[1], im.tobytes()
    except ImportError:
        pass
    with open(path, "rb") as fh:
        data = fh.read()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("To nie jest plik PNG (bez Pillow obsługiwany jest tylko PNG)")
    pos = 8
    idat = []
    plte = trns = None
    while pos < len(data):
        ln, = struct.unpack(">I", data[pos:pos + 4])
        typ = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + ln]
        pos += 12 + ln
        if typ == b"IHDR":
            w, h, bd, ct, _, _, il = struct.unpack(">IIBBBBB", body)
        elif typ == b"PLTE":
            plte = body
        elif typ == b"tRNS":
            trns = body
        elif typ == b"IDAT":
            idat.append(body)
        elif typ == b"IEND":
            break
    if bd != 8 or il != 0:
        raise ValueError("Obsługiwane są tylko PNG 8-bit bez przeplotu (zainstaluj Pillow)")
    ch = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ct]
    raw = zlib.decompress(b"".join(idat))
    stride = w * ch
    img = bytearray(h * stride)
    prev = bytearray(stride)
    p = 0
    for y in range(h):
        f = raw[p]
        line = bytearray(raw[p + 1:p + 1 + stride])
        p += 1 + stride
        if f == 1:
            for i in range(ch, stride):
                line[i] = (line[i] + line[i - ch]) & 255
        elif f == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 255
        elif f == 3:
            for i in range(stride):
                left = line[i - ch] if i >= ch else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 255
        elif f == 4:
            for i in range(stride):
                a = line[i - ch] if i >= ch else 0
                b = prev[i]
                c = prev[i - ch] if i >= ch else 0
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                line[i] = (line[i] + pr) & 255
        img[y * stride:(y + 1) * stride] = line
        prev = line
    out = bytearray(w * h * 4)
    if ct == 6:
        out[:] = img
    elif ct == 2:
        out[0::4], out[1::4], out[2::4] = img[0::3], img[1::3], img[2::3]
        out[3::4] = b"\xff" * (w * h)
    elif ct == 0:
        out[0::4] = out[1::4] = out[2::4] = img
        out[3::4] = b"\xff" * (w * h)
    elif ct == 4:
        out[0::4] = out[1::4] = out[2::4] = img[0::2]
        out[3::4] = img[1::2]
    else:
        alpha = bytearray(b"\xff" * 256)
        if trns:
            alpha[:len(trns)] = trns
        for i, ix in enumerate(img):
            out[4 * i:4 * i + 3] = plte[3 * ix:3 * ix + 3]
            out[4 * i + 3] = alpha[ix]
    return w, h, bytes(out)


def main(argv=None):
    import argparse
    import time
    ap = argparse.ArgumentParser(description="Wektoryzacja obrazu rastrowego do SVG/PDF/EPS/DXF")
    ap.add_argument("wejscie", help="plik PNG (inne formaty wymagają Pillow)")
    ap.add_argument("wyjscie", help="plik wynikowy: .svg .pdf .eps .dxf")
    ap.add_argument("--tryb", choices=["kolor", "cb"], default="kolor")
    ap.add_argument("--kolory", type=int, default=8)
    ap.add_argument("--prog", type=int, default=128)
    ap.add_argument("--odwroc", action="store_true")
    ap.add_argument("--bez-tla", action="store_true")
    ap.add_argument("--wielokaty", action="store_true")
    ap.add_argument("--tolerancja", type=float, default=1.0)
    ap.add_argument("--narozniki", type=float, default=60.0)
    ap.add_argument("--plamki", type=int, default=4)
    ap.add_argument("--zostaw-cienkie", action="store_true")
    ap.add_argument("--dpi", type=float, default=72.0)
    a = ap.parse_args(argv)
    w, h, rgba = read_png(a.wejscie)
    opt = Options(mode="bw" if a.tryb == "cb" else "color", colors=a.kolory, threshold=a.prog,
                  invert=a.odwroc, skip_background=a.bez_tla, curves=not a.wielokaty,
                  tolerance=a.tolerancja, corner_angle=a.narozniki, despeckle=a.plamki,
                  remove_thin=not a.zostaw_cienkie)
    t = time.time()
    vec = vectorize(rgba, w, h, opt)
    fmt = save(vec, a.wyjscie, dpi=a.dpi)
    st = vec.stats()
    print("Zapisano %s (%s): %d kolorów, %d ścieżek, %d segmentów, %.1f s"
          % (a.wyjscie, fmt.upper(), st["layers"], st["paths"], st["segments"], time.time() - t))


if __name__ == "__main__":
    main()
