#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Wektoryzacja i eksport - wtyczka do GIMP 3.x

Zamienia widoczny obraz (grafikę rastrową) na grafikę wektorową i od razu
zapisuje ją do pliku SVG, PDF, EPS lub DXF. Opcjonalnie wczytuje wynik
z powrotem do GIMP-a jako ścieżki.

Menu:  Plik > Wektoryzuj i eksportuj...

Instalacja: cały folder "wektoryzacja-eksport" (z plikami
wektoryzacja-eksport.py i vektoryzator.py) skopiuj do katalogu wtyczek GIMP-a,
np. na Windows:  %APPDATA%\\GIMP\\3.0\\plug-ins\\wektoryzacja-eksport\\
"""

import os
import sys
import tempfile
import traceback

import gi
gi.require_version("Gimp", "3.0")
gi.require_version("Gegl", "0.4")
from gi.repository import Gimp, Gegl, GObject, GLib, Gio  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vektoryzator as vk  # noqa: E402

PROC_NAME = "plug-in-wektoryzacja-eksport"
PLUGIN_BINARY = "wektoryzacja-eksport"


# --------------------------------------------------------------------------
#  Pomocnicze
# --------------------------------------------------------------------------

def _error(procedure, msg):
    try:
        err = GLib.Error.new_literal(Gimp.PlugIn.error_quark(), msg, 0)
    except Exception:
        err = GLib.Error(msg)
    return procedure.new_return_values(Gimp.PDBStatusType.EXECUTION_ERROR, err)


def _lin_to_srgb(c):
    c = max(0.0, min(1.0, c))
    if c <= 0.0031308:
        v = 12.92 * c
    else:
        v = 1.055 * (c ** (1 / 2.4)) - 0.055
    return int(round(max(0.0, min(1.0, v)) * 255))


def _color_to_rgb(color):
    """Gegl.Color -> (r, g, b) 0-255 w sRGB."""
    if color is None:
        return (0, 0, 0)
    try:
        rgba = color.get_rgba()          # GEGL zwraca RGB liniowe
        if len(rgba) == 5:               # (ok, r, g, b, a) w części wiązań
            rgba = rgba[1:]
        return tuple(_lin_to_srgb(v) for v in rgba[:3])
    except Exception:
        return (0, 0, 0)


def _image_resolution(image):
    try:
        res = image.get_resolution()
        vals = [v for v in res if isinstance(v, float)]
        if vals and vals[0] > 0:
            return float(vals[0])
    except Exception:
        pass
    return 72.0


def _default_output(image, previous, ext):
    """Domyślna nazwa: nazwa obrazu + rozszerzenie formatu, w folderze
    poprzedniego eksportu albo w folderze obrazu."""
    folder = None
    stem = "wektor"
    try:
        f = image.get_file() or image.get_imported_file()
        if f is not None and f.get_path():
            folder = os.path.dirname(f.get_path())
            stem = os.path.splitext(os.path.basename(f.get_path()))[0]
    except Exception:
        pass
    try:
        if previous is not None and previous.get_path():
            pdir = os.path.dirname(previous.get_path())
            if os.path.isdir(pdir):
                folder = pdir
    except Exception:
        pass
    if not folder:
        folder = os.path.expanduser("~")
    return Gio.File.new_for_path(os.path.join(folder, stem + "." + ext))


def _resolve_path_and_format(path, fmt):
    base, ext = os.path.splitext(path)
    ext = ext.lower().lstrip(".")
    if fmt == "auto":
        if ext in vk.FORMATS:
            return path, ext
        fmt = "svg"
    if ext == fmt:
        return path, fmt
    # inne rozszerzenie (np. .png wybrane przez pomyłkę) zastępujemy właściwym
    return (base if ext else path) + "." + fmt, fmt


def _read_pixels(image, denoise, max_size):
    """Zwraca (rgba_bytes, w, h, skala_powrotna, ostrzeżenia).
    Pracuje na kopii obrazu - oryginał nie jest zmieniany."""
    warnings = []
    dup = image.duplicate()
    try:
        try:
            dup.undo_disable()
        except Exception:
            pass
        if dup.get_base_type() != Gimp.ImageBaseType.RGB:
            dup.convert_rgb()
        layer = dup.merge_visible_layers(Gimp.MergeType.CLIP_TO_IMAGE)
        if layer is None:
            raise RuntimeError("Obraz nie ma widocznych warstw.")
        try:
            layer.resize_to_image_size()
        except Exception:
            pass

        if denoise > 0:
            try:
                flt = Gimp.DrawableFilter.new(layer, "gegl:median-blur", "Odszumianie")
                cfg = flt.get_config()
                cfg.set_property("radius", int(denoise))
                flt.update()
                layer.merge_filter(flt)
            except Exception as e:  # starsza wersja GIMP-a
                warnings.append("Odszumianie niedostępne w tej wersji GIMP-a (%s)." % e)

        w0, h0 = dup.get_width(), dup.get_height()
        scale_back = 1.0
        if max_size and max(w0, h0) > max_size:
            k = float(max_size) / max(w0, h0)
            nw, nh = max(1, int(round(w0 * k))), max(1, int(round(h0 * k)))
            dup.scale(nw, nh)
            scale_back = (float(w0) / nw, float(h0) / nh)
        w, h = layer.get_width(), layer.get_height()

        buf = layer.get_buffer()
        rect = Gegl.Rectangle.new(0, 0, w, h)
        data = buf.get(rect, 1.0, "R'G'B'A u8", Gegl.AbyssPolicy.CLAMP)
        return bytes(data), w, h, scale_back, (w0, h0), warnings
    finally:
        dup.delete()


def _import_paths(image, vec, merge):
    """Wczytuje wynik do obrazu jako ścieżki (przez tymczasowy SVG w px)."""
    svg = vk.to_svg(vec, unit="px")
    fd, tmp = tempfile.mkstemp(suffix=".svg", prefix="wektor_")
    os.close(fd)
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(svg)
        gfile = Gio.File.new_for_path(tmp)
        image.undo_group_start()
        try:
            if hasattr(image, "import_paths_from_file"):
                image.import_paths_from_file(gfile, merge, False)
            else:  # bardzo wczesne wydania 3.0
                Gimp.Vectors.import_from_file(image, gfile, merge, False)
        finally:
            image.undo_group_end()
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


# --------------------------------------------------------------------------
#  Wtyczka
# --------------------------------------------------------------------------

class WektoryzacjaEksport(Gimp.PlugIn):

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
        p.set_menu_label("Wektoryzuj i eksportuj...")
        p.add_menu_path("<Image>/File")
        p.set_documentation(
            "Zamienia grafikę rastrową na wektorową i zapisuje ją do SVG, PDF, EPS lub DXF",
            "Wektoryzuje widoczny obraz (wszystkie widoczne warstwy). Tryb czarno-biały "
            "śledzi kształty po progowaniu jasności, tryb kolorowy redukuje kolory metodą "
            "k-means i tworzy warstwy bez szczelin. Kontury są wygładzane krzywymi Béziera. "
            "Wynik jest od razu zapisywany do wybranego formatu wektorowego.",
            name)
        p.set_attribution("Wektoryzacja i eksport", "Wektoryzacja i eksport", "2026")

        flags = GObject.ParamFlags.READWRITE

        p.add_file_argument("output-file", "_Plik wyjściowy",
                            "Plik, do którego zostanie zapisana grafika wektorowa",
                            Gimp.FileChooserAction.SAVE, False, None, flags)

        fmt = Gimp.Choice.new()
        fmt.add("auto", 0, "Według rozszerzenia pliku", "")
        fmt.add("svg", 1, "SVG (Inkscape, przeglądarki, Illustrator)", "")
        fmt.add("pdf", 2, "PDF (druk, Illustrator, CorelDRAW)", "")
        fmt.add("eps", 3, "EPS (DTP, starsze programy)", "")
        fmt.add("dxf", 4, "DXF (CAD, plotery, lasery, CNC)", "")
        p.add_choice_argument("format", "_Format", "Format pliku wynikowego",
                              fmt, "auto", flags)

        mode = Gimp.Choice.new()
        mode.add("color", 0, "Kolorowy", "")
        mode.add("bw", 1, "Czarno-biały (jeden kolor)", "")
        p.add_choice_argument("mode", "_Tryb", "Tryb wektoryzacji", mode, "color", flags)

        p.add_int_argument("colors", "Liczba _kolorów",
                           "Tryb kolorowy: do ilu kolorów zredukować obraz",
                           2, 32, 8, flags)
        p.add_boolean_argument("skip-background", "Pomiń _tło",
                               "Tryb kolorowy: nie zapisuj koloru tła (najczęstszego na brzegach obrazu)",
                               False, flags)
        p.add_boolean_argument("remove-thin", "Usuń obwódki z _antyaliasingu",
                               "Tryb kolorowy: usuń paski węższe niż ok. 1,5 px",
                               True, flags)

        p.add_int_argument("threshold", "_Próg jasności",
                           "Tryb czarno-biały: piksele ciemniejsze od progu są wektoryzowane",
                           0, 255, 128, flags)
        p.add_boolean_argument("invert", "_Odwróć (wektoryzuj jasne)",
                               "Tryb czarno-biały: wektoryzuj jasne obszary zamiast ciemnych",
                               False, flags)
        black = Gegl.Color.new("black")
        p.add_color_argument("fill-color", "Kolor _wypełnienia",
                             "Tryb czarno-biały: kolor kształtów w pliku wynikowym",
                             False, black, flags)

        curves = Gimp.Choice.new()
        curves.add("curves", 0, "Gładkie krzywe Béziera", "")
        curves.add("polygons", 1, "Wielokąty (odcinki proste)", "")
        p.add_choice_argument("curve-mode", "_Kształt konturów", "Sposób odwzorowania konturów",
                              curves, "curves", flags)
        p.add_double_argument("tolerance", "_Dokładność [px]",
                              "Maksymalne odchylenie konturu od pikseli. Mniej = wierniej, "
                              "więcej = gładziej i mniejszy plik",
                              0.1, 10.0, 1.0, flags)
        p.add_double_argument("corner-angle", "Kąt _narożnika [°]",
                              "Załamania ostrzejsze niż ten kąt pozostają ostrymi narożnikami",
                              10.0, 170.0, 60.0, flags)
        p.add_int_argument("despeckle", "Usuń _plamki mniejsze niż [px²]",
                           "Pomija drobne obszary (szum, kurz)", 0, 100000, 4, flags)
        p.add_int_argument("denoise", "Odszumianie przed wektoryzacją (_mediana, promień)",
                           "0 = wyłączone. Pomaga przy zdjęciach i skanach", 0, 20, 0, flags)
        p.add_int_argument("max-size", "Maks. rozmiar przetwarzania [px]",
                           "Większe obrazy są na czas obliczeń zmniejszane (wynik ma "
                           "oryginalne wymiary). 0 = bez limitu", 0, 20000, 2500, flags)
        p.add_boolean_argument("import-paths", "Wczytaj wynik jako ś_cieżki w GIMP-ie",
                               "Dodaje kontury do obrazu jako ścieżki (panel Ścieżki)",
                               False, flags)
        return p

    # ----------------------------------------------------------------------

    def run(self, procedure, run_mode, image, drawables, config, run_data):
        Gegl.init(None)

        if run_mode == Gimp.RunMode.INTERACTIVE:
            gi.require_version("GimpUi", "3.0")
            from gi.repository import GimpUi
            GimpUi.init(PLUGIN_BINARY)

            fmt = config.get_property("format")
            ext = fmt if fmt in vk.FORMATS else "svg"
            prev = config.get_property("output-file")
            if prev is not None and prev.get_path():
                pext = os.path.splitext(prev.get_path())[1].lower().lstrip(".")
                if fmt == "auto" and pext in vk.FORMATS:
                    ext = pext
            config.set_property("output-file", _default_output(image, prev, ext))

            dialog = GimpUi.ProcedureDialog(procedure=procedure, config=config,
                                            title="Wektoryzacja i eksport")
            dialog.fill(None)
            ok = dialog.run()
            dialog.destroy()
            if not ok:
                return procedure.new_return_values(Gimp.PDBStatusType.CANCEL, GLib.Error())

        gfile = config.get_property("output-file")
        if gfile is None or not gfile.get_path():
            return _error(procedure, "Nie wybrano pliku wyjściowego.")
        path, fmt = _resolve_path_and_format(gfile.get_path(), config.get_property("format"))

        opt = vk.Options(
            mode=config.get_property("mode"),
            colors=config.get_property("colors"),
            skip_background=config.get_property("skip-background"),
            remove_thin=config.get_property("remove-thin"),
            threshold=config.get_property("threshold"),
            invert=config.get_property("invert"),
            fill_color=_color_to_rgb(config.get_property("fill-color")),
            curves=(config.get_property("curve-mode") != "polygons"),
            tolerance=config.get_property("tolerance"),
            corner_angle=config.get_property("corner-angle"),
            despeckle=config.get_property("despeckle"),
        )

        Gimp.progress_init("Wektoryzacja...")
        try:
            rgba, w, h, scale_back, (w0, h0), warnings = _read_pixels(
                image, config.get_property("denoise"), config.get_property("max-size"))

            def progress(f):
                Gimp.progress_update(0.95 * f)

            vec = vk.vectorize(rgba, w, h, opt, progress)
            if scale_back != 1.0:
                vec.scale(scale_back[0], scale_back[1])
                vec.width, vec.height = w0, h0

            if not vec.layers:
                return _error(procedure,
                              "Nie znaleziono żadnych kształtów do wektoryzacji. "
                              "Zmień próg jasności, liczbę kolorów lub próg plamek.")

            Gimp.progress_set_text("Zapis: %s" % os.path.basename(path))
            vk.save(vec, path, fmt, dpi=_image_resolution(image))

            if config.get_property("import-paths"):
                try:
                    _import_paths(image, vec, merge=False)
                    Gimp.displays_flush()
                except Exception as e:
                    warnings.append("Nie udało się wczytać ścieżek: %s" % e)

            Gimp.progress_update(1.0)
            st = vec.stats()
            msg = ("Zapisano %s: %d kolor(y), %d ścieżek, %d segmentów.\n%s"
                   % (fmt.upper(), st["layers"], st["paths"], st["segments"], path))
            if warnings:
                msg += "\n\n" + "\n".join(warnings)
            if run_mode == Gimp.RunMode.INTERACTIVE:
                Gimp.message(msg)
        except Exception as e:
            traceback.print_exc()
            return _error(procedure, "Błąd wektoryzacji: %s" % e)
        finally:
            Gimp.progress_end()

        return procedure.new_return_values(Gimp.PDBStatusType.SUCCESS, GLib.Error())


Gimp.main(WektoryzacjaEksport.__gtype__, sys.argv)
