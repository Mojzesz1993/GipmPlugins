#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Powiększ obraz (AI / Real-ESRGAN) - wtyczka do GIMP 3.x

Powiększa obraz 2×, 3× lub 4× przy użyciu zewnętrznego programu
realesrgan-ncnn-vulkan (GPU Vulkan) albo wbudowanego trybu skalowania
GIMP-a (interpolacja NoHalo + filtr wyostrzający GEGL unsharp-mask).

Menu: Obraz > Powiększ obraz (AI / Real-ESRGAN)...
"""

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

PROC_NAME = "plug-in-pl-upscaling"
PLUGIN_BINARY = "upscaling"

ESRGAN_NAZWY = (
    ("realesrgan-ncnn-vulkan.exe", "realesrgan-ncnn-vulkan")
    if os.name == "nt"
    else ("realesrgan-ncnn-vulkan",)
)

ESRGAN_KANDYDACI = (
    r"%LOCALAPPDATA%\realesrgan*\realesrgan-ncnn-vulkan.exe",
    r"%LOCALAPPDATA%\Programs\realesrgan*\realesrgan-ncnn-vulkan.exe",
    r"C:\Tools\realesrgan*\realesrgan-ncnn-vulkan.exe",
    r"C:\Program Files\realesrgan*\realesrgan-ncnn-vulkan.exe",
    r"C:\Program Files (x86)\realesrgan*\realesrgan-ncnn-vulkan.exe",
    r"%USERPROFILE%\realesrgan*\realesrgan-ncnn-vulkan.exe",
    "/usr/local/bin/realesrgan-ncnn-vulkan",
    "/usr/bin/realesrgan-ncnn-vulkan",
    "/opt/homebrew/bin/realesrgan-ncnn-vulkan",
    "/opt/realesrgan*/realesrgan-ncnn-vulkan",
    "~/realesrgan*/realesrgan-ncnn-vulkan",
)

KOMUNIKAT_BRAK_ESRGAN = (
    "Nie znaleziono programu realesrgan-ncnn-vulkan.\n\n"
    "Aby korzystać z powiększania AI (Real-ESRGAN):\n"
    "1. Pobierz archiwum dla swojego systemu ze strony wydań GitHub:\n"
    "   https://github.com/xinntao/Real-ESRGAN/releases\n"
    "   (szukaj pliku realesrgan-ncnn-vulkan-*-windows.zip / linux.zip / macos.zip)\n"
    "2. Rozpakuj archiwum (np. do C:\\Tools\\realesrgan\\ lub dodaj do PATH)\n"
    "   albo wskaż plik realesrgan-ncnn-vulkan.exe ręcznie w opcji „Plik Real-ESRGAN”.\n\n"
    "Wskazówka: możesz też przełączyć silnik na „Wbudowany (NoHalo + wyostrzanie)”, "
    "który działa od razu bez żadnych dodatkowych programów."
)


# --------------------------------------------------------------------------
#  Pomocnicze operacje skalowania i wyostrzania
# --------------------------------------------------------------------------

def zapisz_warstwe_png(drawable, sciezka):
    """Zapisuje warstwę do PNG przez cairo (omija błąd _bufor w gimp_pomoc)."""
    data, w, h = gp.czytaj(drawable, gp.FMT_CAIRO)
    buf = bytearray(data)
    surf = cairo.ImageSurface.create_for_data(buf, cairo.FORMAT_ARGB32, w, h, w * 4)
    surf.write_to_png(sciezka)
    return sciezka


def skaluj_obraz_nohalo(img, nw, nh):
    """Skaluje obraz metodą NoHalo."""
    Gimp.context_push()
    try:
        Gimp.context_set_interpolation(Gimp.InterpolationType.NOHALO)
        img.scale(int(nw), int(nh))
    finally:
        Gimp.context_pop()


def wyostrz_warstwe(layer, sila, skala):
    """Stosuje filtr gegl:unsharp-mask do warstwy (gdy sila > 0)."""
    if sila <= 0.001:
        return
    std_dev = 0.5 + 0.35 * float(skala)
    flt = Gimp.DrawableFilter.new(layer, "gegl:unsharp-mask", "Wyostrzanie")
    cfg = flt.get_config()
    cfg.set_property("std-dev", float(std_dev))
    cfg.set_property("scale", float(sila))
    cfg.set_property("threshold", 0.0)
    layer.merge_filter(flt)


def pobierz_rozdzielczosc(image):
    """Zwraca (xres, yres) obrazu albo (72.0, 72.0)."""
    try:
        res = image.get_resolution()
        floats = [v for v in res if isinstance(v, float)]
        if len(floats) >= 2 and floats[0] > 0 and floats[1] > 0:
            return floats[0], floats[1]
    except Exception:
        pass
    return 72.0, 72.0


def powieksz_wbudowany(image, scale, sharpen):
    """Powiększa widoczny obraz wbudowanym silnikiem (NoHalo + unsharp-mask).
    Zwraca (tmp_img, tmp_layer) o wymiarach W*scale × H*scale."""
    W, H = image.get_width(), image.get_height()
    NW, NH = W * scale, H * scale

    Gimp.progress_set_text("Przygotowywanie obrazu...")
    tmp, layer, _ = gp.obraz_roboczy(image, warstwa=None, max_rozmiar=0, z_alfa=True)
    Gimp.progress_update(0.25)

    try:
        Gimp.progress_set_text("Skalowanie %d× (NoHalo)..." % scale)
        skaluj_obraz_nohalo(tmp, NW, NH)
        Gimp.progress_update(0.65)

        if sharpen > 0.001:
            Gimp.progress_set_text("Wyostrzanie (unsharp-mask)...")
            wyostrz_warstwe(layer, sharpen, scale)
        Gimp.progress_update(0.85)
        return tmp, layer
    except Exception:
        tmp.delete()
        raise


def powieksz_realesrgan(image, scale, model, tile_size, exe_path):
    """Powiększa widoczny obraz za pomocą realesrgan-ncnn-vulkan.
    Zwraca (tmp_img, tmp_layer) o dokładnych wymiarach W*scale × H*scale."""
    W, H = image.get_width(), image.get_height()
    NW, NH = W * scale, H * scale

    # Modele x4plus obsługują natywnie wyłącznie 4×; animevideov3 obsługuje 2×/3×/4×
    if model == "realesr-animevideov3":
        model_scale = scale
    else:
        model_scale = 4

    with gp.KatalogTymczasowy() as tmpdir:
        in_png = os.path.join(tmpdir, "wejscie.png")
        out_png = os.path.join(tmpdir, "wyjscie.png")

        Gimp.progress_set_text("Eksportowanie obrazu do PNG...")
        tmp_in, layer_in, _ = gp.obraz_roboczy(image, warstwa=None, max_rozmiar=0, z_alfa=True)
        try:
            zapisz_warstwe_png(layer_in, in_png)
        finally:
            tmp_in.delete()
        Gimp.progress_update(0.15)

        cmd = [
            exe_path,
            "-i", in_png,
            "-o", out_png,
            "-n", model,
            "-s", str(model_scale),
            "-f", "png",
        ]
        if tile_size > 0:
            cmd.extend(["-t", str(max(32, int(tile_size)))])

        cwd = os.path.dirname(os.path.abspath(exe_path)) or None
        kod, out, err = gp.uruchom(
            cmd,
            timeout=600,
            cwd=cwd,
            tekst_postepu="Powiększanie AI (%s, %d×)..." % (model, model_scale),
        )

        if kod != 0:
            szczegoly = gp.ostatnie_linie(err or out)
            raise RuntimeError(
                "Real-ESRGAN zakończył się błędem (kod %d):\n%s" % (kod, szczegoly)
            )
        if not os.path.isfile(out_png):
            raise RuntimeError(
                "Real-ESRGAN nie utworzył pliku wynikowego PNG.\n%s"
                % gp.ostatnie_linie(err or out)
            )

        Gimp.progress_set_text("Wczytywanie powiększonego obrazu...")
        Gimp.progress_update(0.75)

        surf = gp.wczytaj_png(out_png)
        rw, rh = surf.get_width(), surf.get_height()

        tmp_out = Gimp.Image.new(rw, rh, Gimp.ImageBaseType.RGB)
        try:
            tmp_out.undo_disable()
        except Exception:
            pass

        try:
            layer_out = gp.warstwa_z_surface(tmp_out, surf, "Powiększony")
            if rw != NW or rh != NH:
                Gimp.progress_set_text("Dopasowywanie rozmiaru do %d×%d..." % (NW, NH))
                skaluj_obraz_nohalo(tmp_out, NW, NH)
            Gimp.progress_update(0.90)
            return tmp_out, layer_out
        except Exception:
            tmp_out.delete()
            raise


# --------------------------------------------------------------------------
#  Wtyczka
# --------------------------------------------------------------------------

class Upscaling(Gimp.PlugIn):

    def do_query_procedures(self):
        return [PROC_NAME]

    def do_set_i18n(self, name):
        return False

    def do_create_procedure(self, name):
        p = Gimp.ImageProcedure.new(self, name, Gimp.PDBProcType.PLUGIN, self.run, None)
        p.set_image_types("*")
        p.set_sensitivity_mask(
            Gimp.ProcedureSensitivityMask.DRAWABLE
            | Gimp.ProcedureSensitivityMask.DRAWABLES
        )
        p.set_menu_label("Powiększ obraz (AI / Real-ESRGAN)...")
        p.add_menu_path("<Image>/Image")
        p.set_documentation(
            "Powiększanie obrazu 2×–4× (Real-ESRGAN AI lub wbudowane NoHalo + wyostrzanie)",
            "Powiększa obraz za pomocą zewnętrznego programu realesrgan-ncnn-vulkan (GPU Vulkan) "
            "albo wbudowanego skalowania NoHalo z filtrem wyostrzającym GEGL unsharp-mask. "
            "Wynik może trafić do nowego obrazu, powiększyć bieżący obraz lub utworzyć nową warstwę.",
            name,
        )
        p.set_attribution("Wtyczki GIMP PL", "Wtyczki GIMP PL", "2026")
        f = GObject.ParamFlags.READWRITE

        eng = Gimp.Choice.new()
        eng.add("realesrgan", 0, "Real-ESRGAN (AI, zewnętrzny program)", "")
        eng.add("builtin", 1, "Wbudowany (NoHalo + wyostrzanie)", "")
        p.add_choice_argument(
            "engine", "_Silnik", "Metoda powiększania obrazu", eng, "realesrgan", f
        )

        sc = Gimp.Choice.new()
        sc.add("2", 0, "2×", "")
        sc.add("3", 1, "3×", "")
        sc.add("4", 2, "4×", "")
        p.add_choice_argument(
            "scale", "_Skala", "Współczynnik powiększenia", sc, "2", f
        )

        mod = Gimp.Choice.new()
        mod.add("realesrgan-x4plus", 0, "realesrgan-x4plus (zdjęcia, ogólny)", "")
        mod.add("realesrgan-x4plus-anime", 1, "realesrgan-x4plus-anime (ilustracje / anime)", "")
        mod.add("realesr-animevideov3", 2, "realesr-animevideov3 (szybki, 2×/3×/4×)", "")
        p.add_choice_argument(
            "model", "_Model AI", "Model sieci neuronowej (tylko dla Real-ESRGAN)",
            mod, "realesrgan-x4plus", f,
        )

        p.add_int_argument(
            "tile-size", "Rozmiar _kafelka [px]",
            "0 = automatycznie, 32–1024 px — zmniejsz przy małej pamięci GPU (tylko Real-ESRGAN)",
            0, 1024, 0, f,
        )

        p.add_double_argument(
            "sharpen", "Siła _wyostrzania",
            "Siła filtra unsharp-mask (tylko tryb wbudowany; 0 = bez wyostrzania)",
            0.0, 2.0, 0.6, f,
        )

        tgt = Gimp.Choice.new()
        tgt.add("new-image", 0, "Nowy obraz (bezpiecznie)", "")
        tgt.add("resize-image", 1, "Powiększ bieżący obraz", "")
        tgt.add("layer", 2, "Nowa warstwa (bez zmiany płótna)", "")
        p.add_choice_argument(
            "target", "_Cel wyniku", "Gdzie umieścić powiększony obraz",
            tgt, "new-image", f,
        )

        p.add_file_argument(
            "esrgan-exe", "Plik _Real-ESRGAN",
            "Ścieżka do realesrgan-ncnn-vulkan.exe (puste = autodetekcja)",
            Gimp.FileChooserAction.OPEN, True, None, f,
        )
        return p

    # ----------------------------------------------------------------------

    def run(self, procedure, run_mode, image, drawables, config, run_data):
        Gegl.init(None)
        if not gp.okno(
            procedure, config, run_mode, PLUGIN_BINARY, "Powiększ obraz (AI / Real-ESRGAN)"
        ):
            return gp.anuluj(procedure)

        engine = config.get_property("engine")
        scale = int(config.get_property("scale"))
        model = config.get_property("model")
        tile_size = int(config.get_property("tile-size"))
        sharpen = float(config.get_property("sharpen"))
        target = config.get_property("target")
        esrgan_file = config.get_property("esrgan-exe")

        exe_path = None
        if engine == "realesrgan":
            reczna = gp.sciezka_pliku(esrgan_file)
            if reczna and not os.path.isfile(reczna):
                return gp.blad(
                    procedure,
                    "Wskazany plik Real-ESRGAN nie istnieje:\n%s" % reczna,
                )
            exe_path = gp.znajdz_program(ESRGAN_NAZWY, esrgan_file, ESRGAN_KANDYDACI)
            if not exe_path:
                return gp.blad(procedure, KOMUNIKAT_BRAK_ESRGAN)

        W, H = image.get_width(), image.get_height()
        NW, NH = W * scale, H * scale
        nazwa_warstwy = (
            "Powiększony %d× (%s)" % (scale, model)
            if engine == "realesrgan"
            else "Powiększony %d× (NoHalo)" % scale
        )

        Gimp.progress_init("Powiększanie obrazu %d×..." % scale)
        tmp_out = None
        try:
            if engine == "realesrgan":
                tmp_out, tmp_layer = powieksz_realesrgan(
                    image, scale, model, tile_size, exe_path
                )
            else:
                tmp_out, tmp_layer = powieksz_wbudowany(image, scale, sharpen)

            Gimp.progress_set_text("Wstawianie wyniku...")

            if target == "new-image":
                new_img = Gimp.Image.new(NW, NH, Gimp.ImageBaseType.RGB)
                xres, yres = pobierz_rozdzielczosc(image)
                try:
                    new_img.set_resolution(xres, yres)
                except Exception:
                    pass
                new_layer = Gimp.Layer.new_from_drawable(tmp_layer, new_img)
                new_layer.set_name(nazwa_warstwy)
                new_img.insert_layer(new_layer, None, 0)
                new_layer.set_offsets(0, 0)
                if run_mode == Gimp.RunMode.INTERACTIVE:
                    try:
                        Gimp.Display.new(new_img)
                    except Exception:
                        pass
            elif target == "resize-image":
                image.undo_group_start()
                try:
                    skaluj_obraz_nohalo(image, NW, NH)
                    new_layer = Gimp.Layer.new_from_drawable(tmp_layer, image)
                    new_layer.set_name(nazwa_warstwy)
                    image.insert_layer(new_layer, None, 0)
                    new_layer.set_offsets(0, 0)
                finally:
                    image.undo_group_end()
            else:  # target == "layer"
                image.undo_group_start()
                try:
                    new_layer = Gimp.Layer.new_from_drawable(tmp_layer, image)
                    new_layer.set_name(nazwa_warstwy)
                    image.insert_layer(new_layer, None, 0)
                    new_layer.set_offsets(0, 0)
                finally:
                    image.undo_group_end()

            Gimp.progress_update(1.0)
        except Exception as e:
            traceback.print_exc()
            return gp.blad(procedure, "Błąd powiększania obrazu: %s" % e)
        finally:
            if tmp_out is not None:
                try:
                    tmp_out.delete()
                except Exception:
                    pass
            Gimp.progress_end()

        Gimp.displays_flush()
        return gp.sukces(procedure)


Gimp.main(Upscaling.__gtype__, sys.argv)
