"""An avatar without shadow-mask textures (the Shinra of ig_amandatownley) still gets a VToon profile."""

import unittest as _unittest_guard

try:
    import PIL  # noqa: F401
except ImportError:  # the data files of the VToon need Pillow; a machine without it skips these tests instead of failing the suite
    raise _unittest_guard.SkipTest("Pillow is not installed")

from pathlib import Path
import sys
import tempfile
import unittest

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent / "vtoon"))
import vtoon_gen9_profiles as profiles  # noqa: E402


class MissingShadowTest(unittest.TestCase):
    def test_missing_shadow_png_becomes_white_map(self):
        with tempfile.TemporaryDirectory() as folder:
            image = profiles.shadow_image(Path(folder), "ig_nobody")
            self.assertEqual(image.mode, "RGBA")
            self.assertEqual(image.getpixel((0, 0)), (255, 255, 255, 255))
            big = profiles.shadow_image(Path(folder), "ig_nobody", (2048, 2048))
            self.assertEqual(big.size, (2048, 2048))

    def test_existing_shadow_png_is_used_unchanged(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "vtoon_shadow_player_one.png"
            Image.new("RGBA", (8, 8), (10, 20, 30, 255)).save(path)
            self.assertEqual(profiles.shadow_image(Path(folder), "player_one").getpixel((3, 3)), (10, 20, 30, 255))

    def test_panel_bank_writes_neutral_shadow_panel_when_png_is_missing(self):
        import io
        with tempfile.TemporaryDirectory() as folder:
            package = Path(folder)
            panels = package / "vtoon_profiles"
            panels.mkdir()
            Image.new("RGBA", (1536, 512), (1, 2, 3, 255)).save(panels / "vtoon_lut_ig_nobody.png")
            Image.new("RGBA", (1024, 512), (4, 5, 6, 255)).save(panels / "vtoon_matcap_ig_nobody.png")
            stream = io.BytesIO()
            profiles._append_panel_bank(stream, package, "ig_nobody")
            data = stream.getvalue()
            lut_bytes, shadow_bytes = 1536 * 512 * 4, 2048 * 2048 * 4
            self.assertEqual(len(data), lut_bytes + shadow_bytes + 1024 * 512 * 4)
            self.assertEqual(data[lut_bytes:lut_bytes + 4], bytes([255, 255, 255, 255]))
            self.assertEqual(data[lut_bytes + shadow_bytes - 4:lut_bytes + shadow_bytes], bytes([255, 255, 255, 255]))



class LutPanelsTest(unittest.TestCase):
    """The Legacy writes the LUT alone for an avatar with no feature masks (the Mafuyu of ig_davenorton, whose slot was refused with "expected two or three panels")."""

    def test_lut_alone_gets_white_mask_and_glitter_panels(self):
        bank = profiles.full_lut_bank(Image.new("RGBA", (512, 512), (9, 8, 7, 255)))
        self.assertEqual(bank.size, (1536, 512))
        self.assertEqual(bank.getpixel((10, 10)), (9, 8, 7, 255))
        self.assertEqual(bank.getpixel((512 + 10, 10)), (255, 255, 255, 255))
        self.assertEqual(bank.getpixel((1024 + 10, 10)), (255, 255, 255, 255))

    def test_missing_panels_are_what_the_legacy_shader_reads_for_them(self):
        # The Legacy reads a LUT without a mask half as featureMask = glitterMask = (1, 1, 1, 1): white. Read from its source so the two cannot drift.
        legacy = (Path(__file__).resolve().parent.parent / "scripts" / "vtoon_asi" / "vtoon_feature_mask_hlsl.hpp").read_text(encoding="utf-8")
        flat = " ".join(legacy.split())
        self.assertIn("featureMask = hasMaskHalf ? maskTap : float4(1.0, 1.0, 1.0, 1.0);", flat)
        self.assertIn("glitterMask = float4(1.0, 1.0, 1.0, 1.0);", flat)
        self.assertEqual(profiles.WHITE_PIXEL, (255, 255, 255, 255))

    def test_two_panels_keep_their_mask_and_get_white_third(self):
        two = Image.new("RGBA", (1024, 512), (1, 2, 3, 255))
        two.paste(Image.new("RGBA", (512, 512), (50, 60, 70, 255)), (512, 0))
        bank = profiles.full_lut_bank(two)
        self.assertEqual(bank.getpixel((600, 100)), (50, 60, 70, 255))
        self.assertEqual(bank.getpixel((1100, 100)), (255, 255, 255, 255))

    def test_three_panels_are_returned_as_they_are(self):
        three = Image.new("RGBA", (1536, 512), (4, 5, 6, 255))
        self.assertIs(profiles.full_lut_bank(three), three)

    def test_width_off_the_panel_grid_is_refused(self):
        for width in (700, 1536 + 512):
            with self.assertRaises(ValueError):
                profiles.full_lut_bank(Image.new("RGBA", (width, 512)))

    def test_panel_bank_takes_the_lut_alone(self):
        import io
        with tempfile.TemporaryDirectory() as folder:
            package = Path(folder)
            panels = package / "vtoon_profiles"
            panels.mkdir()
            Image.new("RGBA", (512, 512), (1, 2, 3, 255)).save(panels / "vtoon_lut_ig_nobody.png")
            Image.new("RGBA", (1024, 512), (4, 5, 6, 255)).save(panels / "vtoon_matcap_ig_nobody.png")
            stream = io.BytesIO()
            profiles._append_panel_bank(stream, package, "ig_nobody")
            data = stream.getvalue()
            self.assertEqual(len(data), 1536 * 512 * 4 + 2048 * 2048 * 4 + 1024 * 512 * 4)
            mask_start = (512 * 4)  # first pixel of the second panel, row 0
            self.assertEqual(data[mask_start:mask_start + 4], bytes([255, 255, 255, 255]))


class MatcapPanelsTest(unittest.TestCase):
    """The same avatar has no MatCap 2nd either: the Legacy writes the matcap alone (512 x 512) and the bank always carries the grid half."""

    def test_matcap_alone_gets_black_grid_half(self):
        bank = profiles.full_matcap_bank(Image.new("RGBA", (512, 512), (7, 8, 9, 255)))
        self.assertEqual(bank.size, (1024, 512))
        self.assertEqual(bank.getpixel((20, 20)), (7, 8, 9, 255))
        self.assertEqual(bank.getpixel((512 + 20, 20)), (0, 0, 0, 255))

    def test_matcap_with_grid_is_returned_whole(self):
        both = Image.new("RGBA", (1024, 512), (4, 5, 6, 255))
        self.assertIs(profiles.full_matcap_bank(both), both)

    def test_matcap_width_off_the_panel_grid_is_refused(self):
        with self.assertRaises(ValueError):
            profiles.full_matcap_bank(Image.new("RGBA", (700, 512)))

    def test_panel_bank_takes_lut_and_matcap_alone(self):
        import io
        with tempfile.TemporaryDirectory() as folder:
            package = Path(folder)
            panels = package / "vtoon_profiles"
            panels.mkdir()
            Image.new("RGBA", (512, 512), (1, 2, 3, 255)).save(panels / "vtoon_lut_ig_nobody.png")
            Image.new("RGBA", (512, 512), (4, 5, 6, 255)).save(panels / "vtoon_matcap_ig_nobody.png")
            stream = io.BytesIO()
            profiles._append_panel_bank(stream, package, "ig_nobody")
            data = stream.getvalue()
            self.assertEqual(len(data), 1536 * 512 * 4 + 2048 * 2048 * 4 + 1024 * 512 * 4)
            matcap_start = 1536 * 512 * 4 + 2048 * 2048 * 4
            self.assertEqual(data[matcap_start:matcap_start + 4], bytes([4, 5, 6, 255]))
            self.assertEqual(data[matcap_start + 512 * 4:matcap_start + 512 * 4 + 4], bytes([0, 0, 0, 255]))


class CharSectionTest(unittest.TestCase):
    def test_ped_built_twice_uses_last_char_section(self):
        import configparser
        ini = configparser.ConfigParser(interpolation=None)
        ini.read_string("[Char_4]\nname = ig_denise\n[Char_5]\nname = ig_denise\n[Char_6]\nname = ig_other\n")
        self.assertEqual(profiles.resolve_char_section(ini, "ig_denise"), ("Char_5", 5))
        self.assertEqual(profiles.resolve_char_section(ini, "ig_other"), ("Char_6", 6))
        with self.assertRaises(ValueError):
            profiles.resolve_char_section(ini, "ig_nobody")


if __name__ == "__main__":
    unittest.main()
