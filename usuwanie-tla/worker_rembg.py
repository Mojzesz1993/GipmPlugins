#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Skrypt pomocniczy dla wtyczki GIMP „Usuń tło (AI / rembg)”.
Uruchamiany przez zewnętrzny interpreter Pythona (nie wbudowany Python GIMP-a),
w którym zainstalowano pakiet `rembg` oraz `Pillow`.

Użycie:
    python worker_rembg.py --input wejscie.png --output maska.png --model u2net [--alpha-matting]
"""

import argparse
import sys


def main():
    parser = argparse.ArgumentParser(description="Usuwanie tła za pomocą rembg (zapisuje maskę PNG).")
    parser.add_argument("--input", required=True, help="Ścieżka do obrazu wejściowego PNG")
    parser.add_argument("--output", required=True, help="Ścieżka do wyjściowej maski PNG (odcienie szarości)")
    parser.add_argument("--model", default="u2net", help="Nazwa modelu rembg (np. u2net, u2netp, isnet-general-use)")
    parser.add_argument("--alpha-matting", action="store_true", help="Włącz dokładniejsze krawędzie (alpha matting)")
    args = parser.parse_args()

    try:
        from PIL import Image
    except ImportError as exc:
        sys.stderr.write("MISSING_REMBG: Brak biblioteki Pillow (%s)\n" % exc)
        return 2

    try:
        from rembg import new_session, remove
    except ImportError as exc:
        sys.stderr.write("MISSING_REMBG: Brak biblioteki rembg (%s)\n" % exc)
        return 2

    try:
        img = Image.open(args.input).convert("RGBA")
        session = new_session(args.model)
        mask = remove(
            img,
            session=session,
            only_mask=True,
            alpha_matting=bool(args.alpha_matting),
        )
        if mask.mode != "L":
            mask = mask.convert("L")
        if mask.size != img.size:
            mask = mask.resize(img.size, Image.Resampling.BILINEAR)
        # Zapis jako RGB w odcieniach szarości (bez alfy) - pełna zgodność z cairo.create_from_png
        mask.convert("RGB").save(args.output, format="PNG")
    except Exception as exc:
        sys.stderr.write("Błąd przetwarzania rembg: %s\n" % exc)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
