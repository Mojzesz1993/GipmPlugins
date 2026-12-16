#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Skrypt pomocniczy dla wtyczki GIMP „Automatyczne zaznaczanie obiektu (SAM)”.
Uruchamiany przez zewnętrzny interpreter Pythona z zainstalowaną biblioteką
`ultralytics` (SAM 2 / MobileSAM / FastSAM / SAM) albo `segment_anything`.

Użycie:
    python worker_sam.py --input wejscie.png --output maska.png --model sam2_t.pt \
        [--weights plik.pt] [--points "[[200,150]]"] [--box "50,40,300,250"]
"""

import argparse
import json
import os
import sys


def _parse_box(box_str):
    if not box_str:
        return None
    parts = [float(v.strip()) for v in box_str.split(",")]
    if len(parts) != 4:
        raise ValueError("Nieprawidłowy format ramki --box (oczekiwano x1,y1,x2,y2).")
    return parts


def _parse_points(points_str):
    if not points_str:
        return None
    pts = json.loads(points_str)
    if not isinstance(pts, list) or not pts:
        return None
    return [[float(p[0]), float(p[1])] for p in pts]


def _zapisz_maske(mask_bool_or_u8, size, output_path):
    import numpy as np
    from PIL import Image

    arr = np.asarray(mask_bool_or_u8)
    if arr.ndim == 3:
        arr = arr[0]
    if arr.dtype == np.bool_:
        arr = arr.astype(np.uint8) * 255
    elif arr.max() <= 1.0:
        arr = (arr * 255.0).clip(0, 255).astype(np.uint8)
    else:
        arr = arr.clip(0, 255).astype(np.uint8)

    img = Image.fromarray(arr, mode="L")
    if img.size != size:
        img = img.resize(size, Image.Resampling.BILINEAR)
    img.convert("RGB").save(output_path, format="PNG")


def _uruchom_ultralytics(input_path, output_path, model_source, points, box, size):
    import numpy as np
    from ultralytics import SAM

    nazwa = os.path.basename(model_source).lower()
    if "fastsam" in nazwa:
        from ultralytics import FastSAM
        model = FastSAM(model_source)
    else:
        model = SAM(model_source)

    kwargs = {"verbose": False}
    if box is not None:
        kwargs["bboxes"] = [box]
    if points:
        kwargs["points"] = points
        kwargs["labels"] = [1] * len(points)

    results = model(input_path, **kwargs)
    if not results or results[0].masks is None or len(results[0].masks.data) == 0:
        raise RuntimeError("Model SAM nie zwrócił żadnej maski dla podanego wskazania.")

    data = results[0].masks.data.cpu().numpy()
    # Jeśli zwrócono kilka masek, bierzemy ich sumę logiczną (maksimum)
    combined = np.max(data, axis=0)
    _zapisz_maske(combined, size, output_path)


def _uruchom_segment_anything(input_path, output_path, weights_path, points, box, size):
    import numpy as np
    from PIL import Image
    import torch
    from segment_anything import sam_model_registry, SamPredictor

    if not weights_path or not os.path.isfile(weights_path):
        raise RuntimeError(
            "Biblioteka segment_anything wymaga wskazania lokalnego pliku wag (.pth) "
            "w polu „Plik wag modelu SAM”."
        )

    nazwa = os.path.basename(weights_path).lower()
    if "vit_h" in nazwa:
        model_type = "vit_h"
    elif "vit_l" in nazwa:
        model_type = "vit_l"
    else:
        model_type = "vit_b"

    device = "cuda" if torch.cuda.is_available() else "cpu"
    sam = sam_model_registry[model_type](checkpoint=weights_path)
    sam.to(device=device)
    predictor = SamPredictor(sam)

    img_rgb = np.array(Image.open(input_path).convert("RGB"))
    predictor.set_image(img_rgb)

    kwargs = {"multimask_output": True}
    if points:
        kwargs["point_coords"] = np.array(points, dtype=np.float32)
        kwargs["point_labels"] = np.ones(len(points), dtype=np.int32)
    if box is not None:
        kwargs["box"] = np.array(box, dtype=np.float32)

    masks, scores, _logits = predictor.predict(**kwargs)
    best_idx = int(np.argmax(scores))
    _zapisz_maske(masks[best_idx], size, output_path)


def main():
    parser = argparse.ArgumentParser(description="Segmentacja obiektu za pomocą SAM (zapisuje maskę PNG).")
    parser.add_argument("--input", required=True, help="Ścieżka do obrazu wejściowego PNG")
    parser.add_argument("--output", required=True, help="Ścieżka do wyjściowej maski PNG")
    parser.add_argument("--model", default="sam2_t.pt", help="Model SAM (np. sam2_t.pt, mobile_sam.pt, FastSAM-s.pt)")
    parser.add_argument("--weights", default="", help="Opcjonalna ścieżka do lokalnego pliku wag")
    parser.add_argument("--points", default="", help="Punkty pozytywne jako JSON [[x, y], ...]")
    parser.add_argument("--box", default="", help="Ramka obiektu jako x1,y1,x2,y2")
    args = parser.parse_args()

    try:
        from PIL import Image
        import numpy as np  # noqa: F401
    except ImportError as exc:
        sys.stderr.write("MISSING_SAM: Brak wymaganej biblioteki (%s)\n" % exc)
        return 2

    try:
        points = _parse_points(args.points)
        box = _parse_box(args.box)
        if not points and box is None:
            raise ValueError("Nie przekazano ani punktów, ani ramki obiektu.")

        with Image.open(args.input) as im:
            size = im.size

        model_source = args.weights if args.weights else args.model
        use_classic = bool(args.weights and args.weights.lower().endswith(".pth"))

        has_ultralytics = False
        has_sam = False
        try:
            import ultralytics  # noqa: F401
            has_ultralytics = True
        except ImportError:
            pass
        try:
            import segment_anything  # noqa: F401
            has_sam = True
        except ImportError:
            pass

        if not has_ultralytics and not has_sam:
            sys.stderr.write(
                "MISSING_SAM: Nie znaleziono ani pakietu ultralytics, ani segment_anything.\n"
            )
            return 2

        if use_classic and has_sam:
            _uruchom_segment_anything(args.input, args.output, args.weights, points, box, size)
        elif has_ultralytics:
            _uruchom_ultralytics(args.input, args.output, model_source, points, box, size)
        else:
            _uruchom_segment_anything(args.input, args.output, model_source, points, box, size)
    except Exception as exc:
        sys.stderr.write("Błąd przetwarzania SAM: %s\n" % exc)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
