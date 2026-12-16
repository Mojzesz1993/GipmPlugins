#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Generatory - wtyczka do GIMP 3.x

Zestaw generatorów graficznych i technicznych rysowanych wektorowo (cairo),
z opcjonalnym eksportem do SVG i PDF:
  * Kod QR (ISO/IEC 18004, wersje 1-10, UTF-8, korekcja L/M/Q/H, bez zewn. bibliotek),
  * Kod kreskowy Code 128B (z sumą kontrolną mod 103 i podpisem),
  * Kod kreskowy EAN-13 (12 lub 13 cyfr, automatyczna cyfra kontrolna),
  * Siatka kwadratowa / papier milimetrowy,
  * Siatka izometryczna (30° / 150° / pionowe),
  * Siatka sześciokątna,
  * Siatka kropkowa (bullet journal),
  * Kalendarz miesięczny po polsku (Pn-Nd, wyróżnione weekendy),
  * Wzór geometryczny (gilosz / rozeta parametryczna).

Działa zarówno na otwartym obrazie (dodaje nową warstwę o jego wymiarach),
jak i bez otwartego obrazu (tworzy nowy obraz o wymiarach width x height).

Menu: Filtry > Renderowanie > Generatory (QR, kody, siatki, kalendarz)...
"""

import calendar as pycal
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

PROC_NAME = "plug-in-pl-generatory"
PLUGIN_BINARY = "generatory"
TAU = 2.0 * math.pi


# ==========================================================================
#  1. Kod QR (ISO/IEC 18004, wersje 1-10, tryb bajtowy UTF-8, L/M/Q/H)
# ==========================================================================

_GF_EXP = [0] * 512
_GF_LOG = [0] * 256
_x = 1
for _i in range(255):
    _GF_EXP[_i] = _x
    _GF_LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _GF_EXP[_i] = _GF_EXP[_i - 255]


def _gf_mul(a, b):
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_generator(deg):
    poly = [1]
    for i in range(deg):
        nxt = [0] * (len(poly) + 1)
        root = _GF_EXP[i]
        for j, coeff in enumerate(poly):
            nxt[j] ^= coeff
            nxt[j + 1] ^= _gf_mul(coeff, root)
        poly = nxt
    return poly


def _rs_remainder(data, deg):
    gen = _rs_generator(deg)
    rem = [0] * deg
    for b in data:
        factor = b ^ rem[0]
        rem = rem[1:] + [0]
        if factor:
            for j in range(deg):
                rem[j] ^= _gf_mul(gen[j + 1], factor)
    return rem


# (ec_per_block, g1_blocks, g1_data_cw, g2_blocks, g2_data_cw)
_QR_SPEC = {
    1:  {"L": (7,  1, 19, 0, 0),  "M": (10, 1, 16, 0, 0),  "Q": (13, 1, 13, 0, 0),  "H": (17, 1, 9,  0, 0)},
    2:  {"L": (10, 1, 34, 0, 0),  "M": (16, 1, 28, 0, 0),  "Q": (22, 1, 22, 0, 0),  "H": (28, 1, 16, 0, 0)},
    3:  {"L": (15, 1, 55, 0, 0),  "M": (26, 1, 44, 0, 0),  "Q": (18, 2, 17, 0, 0),  "H": (22, 2, 13, 0, 0)},
    4:  {"L": (20, 1, 80, 0, 0),  "M": (18, 2, 32, 0, 0),  "Q": (26, 2, 24, 0, 0),  "H": (16, 4, 9,  0, 0)},
    5:  {"L": (26, 1, 108, 0, 0), "M": (24, 2, 43, 0, 0),  "Q": (18, 2, 15, 2, 16), "H": (22, 2, 11, 2, 12)},
    6:  {"L": (18, 2, 68, 0, 0),  "M": (16, 4, 27, 0, 0),  "Q": (24, 4, 19, 0, 0),  "H": (28, 4, 15, 0, 0)},
    7:  {"L": (20, 2, 78, 0, 0),  "M": (18, 4, 31, 0, 0),  "Q": (18, 2, 14, 4, 15), "H": (26, 4, 13, 1, 14)},
    8:  {"L": (24, 2, 97, 0, 0),  "M": (22, 2, 38, 2, 39), "Q": (22, 4, 18, 2, 19), "H": (26, 4, 14, 2, 15)},
    9:  {"L": (30, 2, 116, 0, 0), "M": (22, 3, 36, 2, 37), "Q": (20, 4, 16, 4, 17), "H": (24, 4, 12, 4, 13)},
    10: {"L": (18, 2, 68, 2, 69), "M": (26, 4, 43, 1, 44), "Q": (24, 6, 19, 2, 20), "H": (28, 6, 15, 2, 16)},
}

_QR_ALIGN = {
    1: [],
    2: [6, 18],
    3: [6, 22],
    4: [6, 26],
    5: [6, 30],
    6: [6, 34],
    7: [6, 22, 38],
    8: [6, 24, 42],
    9: [6, 26, 46],
    10: [6, 28, 50],
}

_QR_EC_BITS = {"L": 0b01, "M": 0b00, "Q": 0b11, "H": 0b10}

_QR_MASKS = [
    lambda r, c: (r + c) % 2 == 0,
    lambda r, c: r % 2 == 0,
    lambda r, c: c % 3 == 0,
    lambda r, c: (r + c) % 3 == 0,
    lambda r, c: (r // 2 + c // 3) % 2 == 0,
    lambda r, c: ((r * c) % 2 + (r * c) % 3) == 0,
    lambda r, c: (((r * c) % 2 + (r * c) % 3) % 2) == 0,
    lambda r, c: (((r + c) % 2 + (r * c) % 3) % 2) == 0,
]


def _qr_format_bits(ec_level, mask_id):
    data = (_QR_EC_BITS[ec_level] << 3) | mask_id
    rem = data << 10
    for i in range(14, 9, -1):
        if (rem >> i) & 1:
            rem ^= 0x537 << (i - 10)
    return ((data << 10) | rem) ^ 0x5412


def _qr_version_bits(version):
    rem = version << 12
    for i in range(17, 11, -1):
        if (rem >> i) & 1:
            rem ^= 0x1F25 << (i - 12)
    return (version << 12) | rem


def _qr_penalty(mod):
    n = len(mod)
    score = 0
    # N1: 5+ kolejnych modułów tego samego koloru w wierszach i kolumnach
    for r in range(n):
        row = mod[r]
        run_c = row[0]
        run_l = 1
        for c in range(1, n):
            if row[c] == run_c:
                run_l += 1
            else:
                if run_l >= 5:
                    score += run_l - 2
                run_c = row[c]
                run_l = 1
        if run_l >= 5:
            score += run_l - 2
    for c in range(n):
        run_c = mod[0][c]
        run_l = 1
        for r in range(1, n):
            if mod[r][c] == run_c:
                run_l += 1
            else:
                if run_l >= 5:
                    score += run_l - 2
                run_c = mod[r][c]
                run_l = 1
        if run_l >= 5:
            score += run_l - 2
    # N2: bloki 2x2 tego samego koloru
    for r in range(n - 1):
        r0, r1 = mod[r], mod[r + 1]
        for c in range(n - 1):
            v = r0[c]
            if v == r0[c + 1] == r1[c] == r1[c + 1]:
                score += 3
    # N3: wzorce przypominające finder (10111010000 lub 00001011101)
    p1 = (1, 0, 1, 1, 1, 0, 1, 0, 0, 0, 0)
    p2 = (0, 0, 0, 0, 1, 0, 1, 1, 1, 0, 1)
    for r in range(n):
        row = mod[r]
        for c in range(n - 10):
            sl = tuple(row[c:c + 11])
            if sl == p1 or sl == p2:
                score += 40
    for c in range(n):
        for r in range(n - 10):
            sl = tuple(mod[r + k][c] for k in range(11))
            if sl == p1 or sl == p2:
                score += 40
    # N4: równowaga ciemnych i jasnych modułów
    dark = sum(sum(row) for row in mod)
    pct = (dark * 100.0) / (n * n)
    k = int(abs(pct - 50.0) / 5.0)
    score += k * 10
    return score


def _qr_place_format(mod, size, fmt_bits):
    # Kopia 1 (wokół lewego górnego findera)
    coords1 = [
        (8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5), (8, 7), (8, 8),
        (7, 8), (5, 8), (4, 8), (3, 8), (2, 8), (1, 8), (0, 8),
    ]
    for idx, (r, c) in enumerate(coords1):
        mod[r][c] = (fmt_bits >> (14 - idx)) & 1
    # Kopia 2 (lewy dolny + prawy górny)
    for idx in range(7):
        mod[size - 1 - idx][8] = (fmt_bits >> (14 - idx)) & 1
    for idx in range(8):
        mod[8][size - 8 + idx] = (fmt_bits >> (7 - idx)) & 1


def qr_encode(text, ec_level="M"):
    """Koduje tekst UTF-8 do macierzy QR (wersje 1-10).
    Zwraca (matrix, version, mask_id), gdzie matrix to lista list 0/1."""
    ec_level = (ec_level or "M").upper()
    if ec_level not in _QR_EC_BITS:
        ec_level = "M"
    raw = (text or "").encode("utf-8")

    # Wybierz najmniejszą pasującą wersję 1..10
    version = None
    for v in range(1, 11):
        _ec, g1b, g1d, g2b, g2d = _QR_SPEC[v][ec_level]
        total_data_cw = g1b * g1d + g2b * g2d
        count_bits = 8 if v <= 9 else 16
        if 4 + count_bits + len(raw) * 8 <= total_data_cw * 8:
            version = v
            break
    if version is None:
        _ec, g1b, g1d, g2b, g2d = _QR_SPEC[10][ec_level]
        max_bytes = (g1b * g1d + g2b * g2d) - 3
        raise ValueError(
            "Tekst jest za długi dla kodu QR (wersja 10, korekcja %s: maks. %d bajtów UTF-8)."
            % (ec_level, max_bytes)
        )

    ec_per_block, g1b, g1d, g2b, g2d = _QR_SPEC[version][ec_level]
    total_data_cw = g1b * g1d + g2b * g2d
    count_bits = 8 if version <= 9 else 16

    # Strumień bitów (tryb bajtowy 0100)
    bits = []

    def push_bits(val, nbits):
        for shift in range(nbits - 1, -1, -1):
            bits.append((val >> shift) & 1)

    push_bits(0b0100, 4)
    push_bits(len(raw), count_bits)
    for b in raw:
        push_bits(b, 8)
    # Terminator (do 4 zer)
    cap_bits = total_data_cw * 8
    term = min(4, cap_bits - len(bits))
    bits.extend([0] * term)
    # Wyrównanie do bajtu
    while len(bits) % 8 != 0:
        bits.append(0)
    # Konwersja na bajty i dopełnienie 0xEC / 0x11
    data_cw = []
    for i in range(0, len(bits), 8):
        byte = 0
        for j in range(8):
            byte = (byte << 1) | bits[i + j]
        data_cw.append(byte)
    pad_bytes = (0xEC, 0x11)
    pidx = 0
    while len(data_cw) < total_data_cw:
        data_cw.append(pad_bytes[pidx & 1])
        pidx += 1

    # Podział na bloki i obliczenie korekcji Reed-Solomon
    blocks_data = []
    blocks_ec = []
    pos = 0
    for _ in range(g1b):
        blk = data_cw[pos:pos + g1d]
        pos += g1d
        blocks_data.append(blk)
        blocks_ec.append(_rs_remainder(blk, ec_per_block))
    for _ in range(g2b):
        blk = data_cw[pos:pos + g2d]
        pos += g2d
        blocks_data.append(blk)
        blocks_ec.append(_rs_remainder(blk, ec_per_block))

    # Przeplot (interleaving)
    interleaved = []
    max_d = max(g1d, g2d)
    for i in range(max_d):
        for blk in blocks_data:
            if i < len(blk):
                interleaved.append(blk[i])
    for i in range(ec_per_block):
        for ec in blocks_ec:
            interleaved.append(ec[i])

    # Strumień bitów końcowych
    final_bits = []
    for cw in interleaved:
        for shift in range(7, -1, -1):
            final_bits.append((cw >> shift) & 1)
    rem_bits = 7 if 2 <= version <= 6 else 0
    final_bits.extend([0] * rem_bits)

    # Budowa macierzy wzorców funkcyjnych
    size = 17 + 4 * version
    mod = [[0] * size for _ in range(size)]
    func = [[False] * size for _ in range(size)]

    def set_func(r, c, val):
        if 0 <= r < size and 0 <= c < size:
            mod[r][c] = val
            func[r][c] = True

    # Wzorce pozycjonowania (finder patterns 7x7 + biały separator)
    for fr, fc in ((0, 0), (0, size - 7), (size - 7, 0)):
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                rr, cc = fr + dr, fc + dc
                if 0 <= rr < size and 0 <= cc < size:
                    if 0 <= dr <= 6 and 0 <= dc <= 6:
                        val = 1 if (dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4)) else 0
                    else:
                        val = 0
                    set_func(rr, cc, val)

    # Wzorce wyrównania (alignment patterns 5x5)
    centers = _QR_ALIGN[version]
    for ar in centers:
        for ac in centers:
            if (ar < 9 and ac < 9) or (ar < 9 and ac >= size - 8) or (ar >= size - 8 and ac < 9):
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    val = 1 if (max(abs(dr), abs(dc)) != 1) else 0
                    set_func(ar + dr, ac + dc, val)

    # Wzorce taktowania (timing patterns)
    for i in range(8, size - 8):
        val = 1 if (i % 2 == 0) else 0
        set_func(6, i, val)
        set_func(i, 6, val)

    # Ciemny moduł (dark module)
    set_func(4 * version + 9, 8, 1)

    # Rezerwacja pól format info
    for i in range(9):
        if i != 6:
            func[8][i] = True
            func[i][8] = True
    for i in range(size - 8, size):
        func[8][i] = True
    for i in range(size - 7, size):
        func[i][8] = True

    # Informacja o wersji (dla v >= 7)
    if version >= 7:
        vbits = _qr_version_bits(version)
        for i in range(18):
            b = (vbits >> i) & 1
            a = i // 3
            c = size - 11 + (i % 3)
            set_func(a, c, b)
            set_func(c, a, b)

    # Wpisanie bitów danych zygzakiem
    bit_idx = 0
    col = size - 1
    up = True
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if up else range(size)
        for r in rows:
            for dc in (0, -1):
                c = col + dc
                if not func[r][c]:
                    mod[r][c] = final_bits[bit_idx] if bit_idx < len(final_bits) else 0
                    bit_idx += 1
        up = not up
        col -= 2

    # Wybór najlepszej maski (0..7) wg kryterium kary
    best_mask = 0
    best_score = None
    best_mod = None
    for m in range(8):
        mfn = _QR_MASKS[m]
        cand = [row[:] for row in mod]
        for r in range(size):
            for c in range(size):
                if not func[r][c] and mfn(r, c):
                    cand[r][c] ^= 1
        _qr_place_format(cand, size, _qr_format_bits(ec_level, m))
        sc = _qr_penalty(cand)
        if best_score is None or sc < best_score:
            best_score = sc
            best_mask = m
            best_mod = cand

    return best_mod, version, best_mask


def rysuj_qr(ctx, W, H, text, ec_level, fg, bg, fill_bg):
    if fill_bg:
        ctx.set_source_rgba(*bg)
        ctx.rectangle(0, 0, W, H)
        ctx.fill()
    mat, _ver, _mask = qr_encode(text, ec_level)
    n = len(mat)
    quiet = 4
    total = n + 2 * quiet
    side = float(min(W, H))
    mod_px = side / float(total)
    ox = (W - mod_px * total) * 0.5
    oy = (H - mod_px * total) * 0.5
    ctx.set_source_rgba(*fg)
    # Delikatne dopełnienie +0.02 zapobiega szczelinom antyaliasingu między modułami
    eps = 0.02
    for r in range(n):
        row = mat[r]
        y = oy + (r + quiet) * mod_px
        c = 0
        while c < n:
            if row[c]:
                start = c
                while c < n and row[c]:
                    c += 1
                x = ox + (start + quiet) * mod_px
                w = (c - start) * mod_px
                ctx.rectangle(x, y, w + eps, mod_px + eps)
            else:
                c += 1
    ctx.fill()


# ==========================================================================
#  2. Kod kreskowy Code 128B
# ==========================================================================

_CODE128_PATTERNS = [
    "212222", "222122", "222221", "121223", "121322", "131222", "122213", "122312",
    "132212", "221213", "221312", "231212", "112232", "122132", "122231", "113222",
    "123122", "123221", "223211", "221132", "221231", "213212", "223112", "312131",
    "311222", "321122", "321221", "312212", "322112", "322211", "212123", "212321",
    "232121", "111323", "131123", "131321", "112313", "132113", "132311", "211313",
    "231113", "231311", "112133", "112331", "132131", "113123", "113321", "133121",
    "313121", "211331", "231131", "213113", "213311", "213131", "311123", "311321",
    "331121", "312113", "312311", "332111", "314111", "221411", "431111", "111224",
    "111422", "121124", "121421", "141122", "141221", "112214", "112412", "122114",
    "122411", "142112", "142211", "241211", "221114", "413111", "241112", "134111",
    "111242", "121142", "121241", "114212", "124112", "124211", "411212", "421112",
    "421211", "212141", "214121", "412121", "111143", "111341", "131141", "114113",
    "114311", "411113", "411311", "113141", "114131", "311141", "411131", "211412",
    "211214", "211232", "2331112",
]


def code128b_encode(text):
    """Zwraca listę szerokości (pasek, przerwa, ...) dla kodu Code 128B."""
    if not text:
        raise ValueError("Podaj tekst do zakodowania w Code 128B.")
    codes = [104]  # Start B
    checksum = 104
    for idx, ch in enumerate(text):
        o = ord(ch)
        if o < 32 or o > 126:
            raise ValueError(
                "Code 128B obsługuje znaki ASCII 32..126 (nieobsługiwany znak: %r)." % ch
            )
        val = o - 32
        codes.append(val)
        checksum += val * (idx + 1)
    codes.append(checksum % 103)
    codes.append(106)  # Stop
    widths = []
    for c in codes:
        for d in _CODE128_PATTERNS[c]:
            widths.append(int(d))
    return widths


def rysuj_code128(ctx, W, H, text, fg, bg, fill_bg):
    if fill_bg:
        ctx.set_source_rgba(*bg)
        ctx.rectangle(0, 0, W, H)
        ctx.fill()
    widths = code128b_encode(text)
    quiet = 10
    total_mod = sum(widths) + 2 * quiet
    margin_x = W * 0.05
    avail_w = W - 2 * margin_x
    mod_w = avail_w / float(total_mod)
    ox = margin_x + quiet * mod_w

    bar_top = H * 0.14
    bar_h = H * 0.64
    ctx.set_source_rgba(*fg)
    x = ox
    is_bar = True
    for w in widths:
        bw = w * mod_w
        if is_bar:
            ctx.rectangle(x, bar_top, bw, bar_h)
        x += bw
        is_bar = not is_bar
    ctx.fill()

    # Podpis tekstu pod kodem
    font_sz = max(10.0, min(H * 0.11, avail_w / max(1, len(text)) * 1.4))
    ctx.select_font_face("Monospace", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(font_sz)
    ext = ctx.text_extents(text)
    tx = (W - ext.width) * 0.5 - ext.x_bearing
    ty = bar_top + bar_h + font_sz * 1.15
    ctx.move_to(tx, ty)
    ctx.show_text(text)


# ==========================================================================
#  3. Kod kreskowy EAN-13
# ==========================================================================

_EAN_L = [
    "0001101", "0011001", "0010011", "0111101", "0100011",
    "0110001", "0101111", "0111011", "0110111", "0001011",
]
_EAN_R = ["".join("1" if c == "0" else "0" for c in pat) for pat in _EAN_L]
_EAN_G = [pat[::-1] for pat in _EAN_R]
_EAN_PARITY = [
    "LLLLLL", "LLGLGG", "LLGGLG", "LLGGGL", "LGLLGG",
    "LGGLLG", "LGGGLL", "LGLGLG", "LGLGGL", "LGGLGL",
]


def ean13_normalize(text):
    """Waliduje 12 lub 13 cyfr i zwraca 13-cyfrowy ciąg EAN-13."""
    clean = "".join(ch for ch in (text or "") if ch not in " -")
    if not clean.isdigit() or len(clean) not in (12, 13):
        raise ValueError(
            "EAN-13 wymaga 12 lub 13 cyfr (podano: %r)." % (text or "")
        )
    digits = [int(c) for c in clean[:12]]
    s = sum(d * (1 if i % 2 == 0 else 3) for i, d in enumerate(digits))
    check = (10 - (s % 10)) % 10
    if len(clean) == 13 and int(clean[12]) != check:
        raise ValueError(
            "Niepoprawna cyfra kontrolna EAN-13: podano %s, oczekiwano %d (poprawny kod: %s%d)."
            % (clean[12], check, clean[:12], check)
        )
    return clean[:12] + str(check)


def ean13_bits(code13):
    """Zwraca (bits_str, guard_mask_bool_list) o długości 95 modułów."""
    first = int(code13[0])
    parity = _EAN_PARITY[first]
    bits = []
    guards = []

    def add(s, is_guard=False):
        for ch in s:
            bits.append(ch == "1")
            guards.append(is_guard)

    add("101", True)
    for i in range(6):
        d = int(code13[1 + i])
        add(_EAN_L[d] if parity[i] == "L" else _EAN_G[d], False)
    add("01010", True)
    for i in range(6):
        d = int(code13[7 + i])
        add(_EAN_R[d], False)
    add("101", True)
    return bits, guards


def rysuj_ean13(ctx, W, H, text, fg, bg, fill_bg):
    if fill_bg:
        ctx.set_source_rgba(*bg)
        ctx.rectangle(0, 0, W, H)
        ctx.fill()
    code13 = ean13_normalize(text)
    bits, guards = ean13_bits(code13)
    quiet_l = 11
    quiet_r = 7
    total_mod = quiet_l + 95 + quiet_r
    margin_x = W * 0.04
    avail_w = W - 2 * margin_x
    mod_w = avail_w / float(total_mod)
    ox = margin_x + quiet_l * mod_w

    bar_top = H * 0.14
    bar_h = H * 0.62
    guard_extra = H * 0.08
    ctx.set_source_rgba(*fg)
    for i, b in enumerate(bits):
        if b:
            bh = bar_h + (guard_extra if guards[i] else 0.0)
            ctx.rectangle(ox + i * mod_w, bar_top, mod_w + 0.02, bh)
    ctx.fill()

    # Cyfry pod kodem (klasyczny układ EAN-13)
    font_sz = max(10.0, min(H * 0.12, mod_w * 9.5))
    ctx.select_font_face("Monospace", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(font_sz)
    ty = bar_top + bar_h + font_sz * 0.95

    def draw_centered(s, cx):
        ext = ctx.text_extents(s)
        ctx.move_to(cx - ext.width * 0.5 - ext.x_bearing, ty)
        ctx.show_text(s)

    draw_centered(code13[0], ox - mod_w * 5.5)
    draw_centered(code13[1:7], ox + (3 + 21) * mod_w)
    draw_centered(code13[7:13], ox + (3 + 42 + 5 + 21) * mod_w)


# ==========================================================================
#  4. Siatki: kwadratowa, izometryczna, sześciokątna, kropkowa
# ==========================================================================

def _fill_bg(ctx, W, H, bg, fill_bg):
    if fill_bg:
        ctx.set_source_rgba(*bg)
        ctx.rectangle(0, 0, W, H)
        ctx.fill()


def rysuj_siatka_kwadrat(ctx, W, H, step, lw, fg, bg, fill_bg):
    _fill_bg(ctx, W, H, bg, fill_bg)
    step = max(4.0, float(step))
    r, g, b, a = fg

    # Linie pomocnicze (co 1 krok, oprócz co 5)
    ctx.set_source_rgba(r, g, b, a * 0.45)
    ctx.set_line_width(lw)
    i = 0
    while i * step <= W + 0.5:
        if i % 5 != 0:
            x = i * step + 0.5
            ctx.move_to(x, 0)
            ctx.line_to(x, H)
        i += 1
    j = 0
    while j * step <= H + 0.5:
        if j % 5 != 0:
            y = j * step + 0.5
            ctx.move_to(0, y)
            ctx.line_to(W, y)
        j += 1
    ctx.stroke()

    # Linie główne (co 5 kroków)
    ctx.set_source_rgba(r, g, b, a)
    ctx.set_line_width(lw * 2.0)
    i = 0
    while i * step <= W + 0.5:
        x = i * step + 0.5
        ctx.move_to(x, 0)
        ctx.line_to(x, H)
        i += 5
    j = 0
    while j * step <= H + 0.5:
        y = j * step + 0.5
        ctx.move_to(0, y)
        ctx.line_to(W, y)
        j += 5
    ctx.stroke()


def rysuj_siatka_iso(ctx, W, H, step, lw, fg, bg, fill_bg):
    _fill_bg(ctx, W, H, bg, fill_bg)
    step = max(4.0, float(step))
    dx = step * math.sqrt(3.0) * 0.5
    slope = 1.0 / math.sqrt(3.0)  # tan(30°)
    ctx.set_source_rgba(*fg)
    ctx.set_line_width(lw)

    # Linie pionowe
    x = 0.0
    while x <= W + 0.5:
        ctx.move_to(x, 0)
        ctx.line_to(x, H)
        x += dx

    # Linie 30° (opadające w prawo: y = y0 + x * slope)
    y_min = -W * slope
    k_start = int(math.floor(y_min / step)) - 1
    k_end = int(math.ceil(H / step)) + 1
    for k in range(k_start, k_end + 1):
        y0 = k * step
        ctx.move_to(0, y0)
        ctx.line_to(W, y0 + W * slope)

    # Linie 150° (wznoszące w prawo: y = y0 - x * slope)
    k_start2 = 0
    k_end2 = int(math.ceil((H + W * slope) / step)) + 1
    for k in range(k_start2, k_end2 + 1):
        y0 = k * step
        ctx.move_to(0, y0)
        ctx.line_to(W, y0 - W * slope)

    ctx.stroke()


def rysuj_siatka_hex(ctx, W, H, step, lw, fg, bg, fill_bg):
    _fill_bg(ctx, W, H, bg, fill_bg)
    step = max(6.0, float(step))
    # Sześciokąty o płaskiej górze (flat-top), wysokość = step
    R = step / math.sqrt(3.0)
    col_dx = 1.5 * R
    row_dy = step
    ctx.set_source_rgba(*fg)
    ctx.set_line_width(lw)

    cos6 = [math.cos(math.radians(60 * k)) for k in range(6)]
    sin6 = [math.sin(math.radians(60 * k)) for k in range(6)]

    cols = int(math.ceil(W / col_dx)) + 2
    rows = int(math.ceil(H / row_dy)) + 2
    for col in range(-1, cols):
        cx = col * col_dx
        y_off = (row_dy * 0.5) if (col & 1) else 0.0
        for row in range(-1, rows):
            cy = row * row_dy + y_off
            ctx.move_to(cx + R * cos6[0], cy + R * sin6[0])
            for k in range(1, 6):
                ctx.line_to(cx + R * cos6[k], cy + R * sin6[k])
            ctx.close_path()
    ctx.stroke()


def rysuj_siatka_kropki(ctx, W, H, step, lw, fg, bg, fill_bg):
    _fill_bg(ctx, W, H, bg, fill_bg)
    step = max(4.0, float(step))
    rad = max(0.8, lw * 1.2)
    ctx.set_source_rgba(*fg)
    y = step * 0.5
    while y < H:
        x = step * 0.5
        while x < W:
            ctx.new_sub_path()
            ctx.arc(x, y, rad, 0.0, TAU)
            x += step
        y += step
    ctx.fill()


# ==========================================================================
#  5. Kalendarz miesięczny po polsku
# ==========================================================================

_MIESIACE_PL = [
    "", "Styczeń", "Luty", "Marzec", "Kwiecień", "Maj", "Czerwiec",
    "Lipiec", "Sierpień", "Wrzesień", "Październik", "Listopad", "Grudzień",
]
_DNI_PL = ["Pn", "Wt", "Śr", "Cz", "Pt", "Sb", "Nd"]


def rysuj_kalendarz(ctx, W, H, year, month, lw, fg, bg, fill_bg):
    _fill_bg(ctx, W, H, bg, fill_bg)
    year = max(1970, min(2100, int(year)))
    month = max(1, min(12, int(month)))
    weeks = pycal.monthcalendar(year, month)
    n_rows = len(weeks)

    pad_x = W * 0.06
    pad_top = H * 0.06
    pad_bot = H * 0.06
    title_h = H * 0.13
    hdr_h = H * 0.075
    grid_x = pad_x
    grid_y = pad_top + title_h + hdr_h
    grid_w = W - 2 * pad_x
    grid_h = H - grid_y - pad_bot
    col_w = grid_w / 7.0
    row_h = grid_h / float(n_rows)

    fr, fg_c, fb, fa = fg
    br, bg_c, bb, _ba = bg
    # Kolor akcentu dla niedzieli i weekendów (ciepła czerwień)
    accent = (0.78, 0.16, 0.16, fa)
    weekend_tint = (
        br * 0.94 + 0.06 * 0.85,
        bg_c * 0.94 + 0.06 * 0.25,
        bb * 0.94 + 0.06 * 0.25,
        0.55 if fill_bg else 0.12,
    )
    hdr_tint = (
        br * 0.88 + fr * 0.12,
        bg_c * 0.88 + fg_c * 0.12,
        bb * 0.88 + fb * 0.12,
        0.85 if fill_bg else 0.15,
    )

    # Tło paska dni tygodnia
    ctx.set_source_rgba(*hdr_tint)
    ctx.rectangle(grid_x, grid_y - hdr_h, grid_w, hdr_h)
    ctx.fill()

    # Delikatne wyróżnienie kolumn Sb i Nd
    ctx.set_source_rgba(*weekend_tint)
    ctx.rectangle(grid_x + 5 * col_w, grid_y, 2 * col_w, grid_h)
    ctx.fill()

    # Tytuł: Miesiąc Rok
    title = "%s %d" % (_MIESIACE_PL[month], year)
    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    title_sz = max(14.0, min(title_h * 0.62, grid_w / max(8, len(title)) * 1.45))
    ctx.set_font_size(title_sz)
    ctx.set_source_rgba(*fg)
    ext = ctx.text_extents(title)
    ctx.move_to(grid_x + (grid_w - ext.width) * 0.5 - ext.x_bearing,
                pad_top + title_h * 0.68)
    ctx.show_text(title)

    # Nagłówki dni tygodnia (Pn-Nd)
    hdr_sz = max(10.0, min(hdr_h * 0.52, col_w * 0.34))
    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(hdr_sz)
    for col, day_name in enumerate(_DNI_PL):
        ctx.set_source_rgba(*(accent if col == 6 else fg))
        ext = ctx.text_extents(day_name)
        cx = grid_x + (col + 0.5) * col_w - ext.width * 0.5 - ext.x_bearing
        cy = grid_y - hdr_h * 0.5 + ext.height * 0.5
        ctx.move_to(cx, cy)
        ctx.show_text(day_name)

    # Linie siatki
    ctx.set_source_rgba(fr, fg_c, fb, fa * 0.65)
    ctx.set_line_width(max(0.8, lw))
    ctx.rectangle(grid_x, grid_y - hdr_h, grid_w, grid_h + hdr_h)
    for c in range(1, 7):
        x = grid_x + c * col_w
        ctx.move_to(x, grid_y - hdr_h)
        ctx.line_to(x, grid_y + grid_h)
    for r in range(n_rows):
        y = grid_y + r * row_h
        ctx.move_to(grid_x, y)
        ctx.line_to(grid_x + grid_w, y)
    ctx.stroke()

    # Numery dni
    num_sz = max(10.0, min(row_h * 0.42, col_w * 0.36))
    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(num_sz)
    for r, wk in enumerate(weeks):
        for c, day in enumerate(wk):
            if day == 0:
                continue
            s = str(day)
            if c == 6:
                ctx.set_source_rgba(*accent)
            elif c == 5:
                ctx.set_source_rgba(fr * 0.6 + accent[0] * 0.4,
                                    fg_c * 0.6 + accent[1] * 0.4,
                                    fb * 0.6 + accent[2] * 0.4, fa)
            else:
                ctx.set_source_rgba(*fg)
            ext = ctx.text_extents(s)
            tx = grid_x + (c + 0.14) * col_w - ext.x_bearing
            ty = grid_y + r * row_h + num_sz * 1.15
            ctx.move_to(tx, ty)
            ctx.show_text(s)


# ==========================================================================
#  6. Wzór geometryczny (gilosz / rozeta)
# ==========================================================================

def rysuj_gilosz(ctx, W, H, param1, param2, step, lw, fg, bg, fill_bg):
    _fill_bg(ctx, W, H, bg, fill_bg)
    cx = W * 0.5
    cy = H * 0.5
    radius = min(W, H) * 0.44

    p = max(1, int(param1))
    q = max(1, int(param2))
    if p == q:
        p += 1
    g = math.gcd(p, q)
    p_red = p // g
    q_red = q // g
    # Ogranicz liczbę obrotów, aby krzywa była czytelna i szybka
    if q_red > 18:
        q_red = 18

    # Liczba warstw wstęgi gilosza zależy od step (mniejszy step = gęstszy gilosz)
    layers = max(3, min(20, int(round(160.0 / max(8.0, float(step))))))
    total_t = TAU * q_red
    n_pts = max(360, min(4000, int(q_red * max(p_red, 8) * 28)))
    dt = total_t / float(n_pts)

    fr, fg_c, fb, fa = fg
    ctx.set_line_width(max(0.4, lw))

    ratio = float(p_red) / float(q_red)
    for k in range(layers):
        frac = k / float(max(1, layers - 1))
        # Modulacja promienia i fazy tworzy efekt wstęgi banknotowej (gilosz)
        R = radius * (0.62 + 0.16 * frac)
        r_small = R / (ratio + 1.0)
        d = r_small * (0.55 + 1.15 * frac)
        phase = frac * (TAU / max(3, p_red)) * 0.65
        alpha = fa * (0.35 + 0.65 * (1.0 - abs(frac - 0.5) * 1.6))
        ctx.set_source_rgba(fr, fg_c, fb, max(0.2, min(1.0, alpha)))

        Rm = R - r_small
        k_ang = Rm / r_small
        for i in range(n_pts + 1):
            t = i * dt
            x = cx + Rm * math.cos(t + phase) + d * math.cos(k_ang * t - phase)
            y = cy + Rm * math.sin(t + phase) - d * math.sin(k_ang * t - phase)
            if i == 0:
                ctx.move_to(x, y)
            else:
                ctx.line_to(x, y)
        ctx.close_path()
        ctx.stroke()


# ==========================================================================
#  Dyspozytor rysowania i wtyczka GIMP
# ==========================================================================

_NAZWY_WARSTW = {
    "qr": "Kod QR",
    "code128": "Code 128B",
    "ean13": "EAN-13",
    "grid-square": "Siatka kwadratowa",
    "grid-iso": "Siatka izometryczna",
    "grid-hex": "Siatka sześciokątna",
    "grid-dots": "Siatka kropkowa",
    "calendar": "Kalendarz",
    "guilloche": "Gilosz",
}


def wykonaj_rysunek(ctx, W, H, typ, text, qr_ec, step, lw, year, month,
                    param1, param2, fg, bg, fill_bg):
    if typ == "qr":
        rysuj_qr(ctx, W, H, text, qr_ec, fg, bg, fill_bg)
    elif typ == "code128":
        rysuj_code128(ctx, W, H, text, fg, bg, fill_bg)
    elif typ == "ean13":
        rysuj_ean13(ctx, W, H, text, fg, bg, fill_bg)
    elif typ == "grid-square":
        rysuj_siatka_kwadrat(ctx, W, H, step, lw, fg, bg, fill_bg)
    elif typ == "grid-iso":
        rysuj_siatka_iso(ctx, W, H, step, lw, fg, bg, fill_bg)
    elif typ == "grid-hex":
        rysuj_siatka_hex(ctx, W, H, step, lw, fg, bg, fill_bg)
    elif typ == "grid-dots":
        rysuj_siatka_kropki(ctx, W, H, step, lw, fg, bg, fill_bg)
    elif typ == "calendar":
        rysuj_kalendarz(ctx, W, H, year, month, lw, fg, bg, fill_bg)
    elif typ == "guilloche":
        rysuj_gilosz(ctx, W, H, param1, param2, step, lw, fg, bg, fill_bg)
    else:
        raise ValueError("Nieznany typ generatora: %s" % typ)


class Generatory(Gimp.PlugIn):

    def do_query_procedures(self):
        return [PROC_NAME]

    def do_set_i18n(self, name):
        return False

    def do_create_procedure(self, name):
        p = Gimp.ImageProcedure.new(self, name, Gimp.PDBProcType.PLUGIN, self.run, None)
        p.set_image_types("*")
        p.set_sensitivity_mask(
            Gimp.ProcedureSensitivityMask.DRAWABLE |
            Gimp.ProcedureSensitivityMask.DRAWABLES |
            Gimp.ProcedureSensitivityMask.NO_DRAWABLES |
            Gimp.ProcedureSensitivityMask.NO_IMAGE
        )
        p.set_menu_label("Generatory (QR, kody, siatki, kalendarz)...")
        p.add_menu_path("<Image>/Filters/Render")
        p.set_documentation(
            "Generuje kody QR, kody kreskowe (Code 128, EAN-13), siatki, kalendarz i gilosze",
            "Uniwersalny generator wektorowy: kod QR (wersje 1-10, UTF-8, L/M/Q/H), "
            "Code 128B, EAN-13, siatki (kwadratowa/milimetrowa, izometryczna, sześciokątna, "
            "kropkowa), polski kalendarz miesięczny oraz wzory geometryczne (gilosz/rozeta). "
            "Działa na otwartym obrazie (nowa warstwa) lub tworzy nowy obraz. "
            "Obsługuje eksport wektorowy do SVG i PDF.",
            name)
        p.set_attribution("Wtyczki GIMP PL", "Wtyczki GIMP PL", "2026")
        f = GObject.ParamFlags.READWRITE

        typ = Gimp.Choice.new()
        typ.add("qr", 0, "Kod QR", "")
        typ.add("code128", 1, "Kod kreskowy Code 128B", "")
        typ.add("ean13", 2, "Kod kreskowy EAN-13", "")
        typ.add("grid-square", 3, "Siatka kwadratowa / papier milimetrowy", "")
        typ.add("grid-iso", 4, "Siatka izometryczna (30°/150°)", "")
        typ.add("grid-hex", 5, "Siatka sześciokątna", "")
        typ.add("grid-dots", 6, "Siatka kropkowa (bullet journal)", "")
        typ.add("calendar", 7, "Kalendarz miesięczny (PL)", "")
        typ.add("guilloche", 8, "Wzór geometryczny (gilosz / rozeta)", "")
        p.add_choice_argument("type", "_Typ generatora", "Co wygenerować", typ, "qr", f)

        p.add_string_argument("text", "_Treść (QR / kod kreskowy)",
                              "Tekst dla kodu QR/Code 128B albo 12-13 cyfr dla EAN-13",
                              "https://gimp.org", f)

        ec = Gimp.Choice.new()
        ec.add("L", 0, "L — niska (7%)", "")
        ec.add("M", 1, "M — średnia (15%)", "")
        ec.add("Q", 2, "Q — wysoka (25%)", "")
        ec.add("H", 3, "H — maksymalna (30%)", "")
        p.add_choice_argument("qr-ec", "Korekcja błędów _QR", "Poziom korekcji błędów kodu QR",
                              ec, "M", f)

        p.add_double_argument("step", "_Oczko siatki / gęstość [px]",
                              "Rozmiar komórki siatki lub gęstość wstęg gilosza",
                              4.0, 500.0, 32.0, f)
        p.add_double_argument("line-width", "_Grubość linii [px]",
                              "Grubość linii dla siatek, kalendarza i gilosza",
                              0.2, 20.0, 1.0, f)

        p.add_int_argument("year", "_Rok (kalendarz)", "Rok kalendarza (1970-2100)",
                           1970, 2100, 2026, f)
        p.add_int_argument("month", "_Miesiąc (kalendarz)", "Numer miesiąca (1-12)",
                           1, 12, 12, f)

        p.add_int_argument("param1", "Gilosz — parametr _1",
                           "Liczba płatków / parametr R krzywej hipotrochoidy",
                           1, 100, 7, f)
        p.add_int_argument("param2", "Gilosz — parametr _2",
                           "Drugi parametr r krzywej hipotrochoidy",
                           1, 100, 3, f)

        p.add_int_argument("width", "_Szerokość nowego obrazu [px]",
                           "Używana, gdy nie ma otwartego obrazu", 64, 8192, 800, f)
        p.add_int_argument("height", "_Wysokość nowego obrazu [px]",
                           "Używana, gdy nie ma otwartego obrazu", 64, 8192, 800, f)

        p.add_color_argument("fg-color", "Kolor _rysunku",
                             "Główny kolor kodu, siatki, tekstu lub wzoru", False,
                             gp.nowy_kolor(0, 0, 0), f)
        p.add_color_argument("bg-color", "Kolor _tła", "Kolor tła warstwy", False,
                             gp.nowy_kolor(1, 1, 1), f)
        p.add_boolean_argument("fill-bg", "Wypełnij _tło",
                               "Wyłączone — rysunek na przezroczystej warstwie", True, f)

        exp = Gimp.Choice.new()
        exp.add("none", 0, "Nie zapisuj", "")
        exp.add("svg", 1, "SVG", "")
        exp.add("pdf", 2, "PDF", "")
        p.add_choice_argument("export", "_Eksport wektorowy",
                              "Zapis wygenerowanego rysunku do pliku wektorowego", exp, "none", f)
        p.add_file_argument("export-file", "_Plik eksportu", "Plik SVG lub PDF",
                            Gimp.FileChooserAction.SAVE, True, None, f)
        return p

    # ----------------------------------------------------------------------

    def run(self, procedure, run_mode, image, drawables, config, run_data):
        Gegl.init(None)
        if run_mode == Gimp.RunMode.INTERACTIVE:
            if gp.sciezka_pliku(config.get_property("export-file")) is None:
                config.set_property("export-file",
                                    gp.plik_domyslny(image, None, "-generator", "svg"))
        if not gp.okno(procedure, config, run_mode, PLUGIN_BINARY,
                       "Generatory (QR, kody, siatki, kalendarz)"):
            return gp.anuluj(procedure)

        typ = config.get_property("type")
        text = config.get_property("text") or ""
        qr_ec = config.get_property("qr-ec")
        step = float(config.get_property("step"))
        lw = float(config.get_property("line-width"))
        year = int(config.get_property("year"))
        month = int(config.get_property("month"))
        param1 = int(config.get_property("param1"))
        param2 = int(config.get_property("param2"))
        new_w = int(config.get_property("width"))
        new_h = int(config.get_property("height"))
        fg = gp.kolor_rgba(config.get_property("fg-color"), (0.0, 0.0, 0.0, 1.0))
        bg = gp.kolor_rgba(config.get_property("bg-color"), (1.0, 1.0, 1.0, 1.0))
        fill_bg = bool(config.get_property("fill-bg"))
        eksport = config.get_property("export")
        plik = gp.sciezka_pliku(config.get_property("export-file"))

        nowy = (image is None)
        W = new_w if nowy else image.get_width()
        H = new_h if nowy else image.get_height()
        nazwa = _NAZWY_WARSTW.get(typ, "Generator")
        if typ == "calendar":
            nazwa = "Kalendarz %s %d" % (_MIESIACE_PL[max(1, min(12, month))], year)

        Gimp.progress_init("Generowanie: %s..." % nazwa)
        try:
            surf = gp.surface(W, H)
            ctx = cairo.Context(surf)
            wykonaj_rysunek(ctx, W, H, typ, text, qr_ec, step, lw,
                            year, month, param1, param2, fg, bg, fill_bg)
            Gimp.progress_update(0.70)

            if nowy:
                image, layer = gp.nowy_obraz(
                    W, H, nazwa_warstwy=nazwa,
                    pokaz=(run_mode == Gimp.RunMode.INTERACTIVE),
                )
                gp.surface_do_warstwy(layer, surf, undo=False)
            else:
                image.undo_group_start()
                try:
                    gp.warstwa_z_surface(image, surf, nazwa)
                finally:
                    image.undo_group_end()

            info = ""
            if eksport != "none":
                if not plik:
                    raise RuntimeError("Nie wybrano pliku eksportu.")
                Gimp.progress_set_text("Zapis %s..." % eksport.upper())

                def rysuj_eksport(c):
                    wykonaj_rysunek(c, W, H, typ, text, qr_ec, step, lw,
                                    year, month, param1, param2, fg, bg, fill_bg)

                plik = gp.eksportuj_rysunek(plik, W, H, rysuj_eksport, eksport,
                                            gp.dpi_obrazu(image))
                info = "Zapisano: %s" % plik
            Gimp.progress_update(1.0)
        except Exception as e:
            traceback.print_exc()
            return gp.blad(procedure, "Błąd generatora: %s" % e)
        finally:
            Gimp.progress_end()

        Gimp.displays_flush()
        if info:
            gp.komunikat(run_mode, info)
        return gp.sukces(procedure)


Gimp.main(Generatory.__gtype__, sys.argv)
