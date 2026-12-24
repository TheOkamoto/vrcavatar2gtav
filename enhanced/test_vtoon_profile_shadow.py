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
