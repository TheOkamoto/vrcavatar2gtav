"""Regression checks for Enhanced Normal Map and Normal Map 2nd asset packing."""

import unittest as _unittest_guard

try:
    import PIL  # noqa: F401
except ImportError:  # the data files of the VToon need Pillow; a machine without it skips these tests instead of failing the suite
    raise _unittest_guard.SkipTest("Pillow is not installed")

import configparser
import importlib.util
import json
import struct
import tempfile
import unittest
from pathlib import Path

from PIL import Image


def load_profiles_module():
    mod_path = Path(__file__).resolve().parent / "vtoon" / "vtoon_gen9_profiles.py"
    spec = importlib.util.spec_from_file_location("vtoon_gen9_profiles", mod_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class EnhancedBumpPackingTest(unittest.TestCase):
    def setUp(self):
        self.profiles = load_profiles_module()

    def test_flat_normal_and_missing_bump2nd_pack_neutral(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            tex_dir = root / "3_textures_gtav" / "textures"
            tex_dir.mkdir(parents=True)
            flat_png = tex_dir / "player_zero_flat_normal.png"
            Image.new("RGBA", (16, 16), (128, 128, 255, 255)).save(flat_png)
            manifest = {"normal_png": str(flat_png), "shader_bumpiness": 1.0}
            out_normal = root / "vtoon_normal.bin"
            self.profiles.write_normal_bin(out_normal, root, manifest)
            width, height = struct.unpack("<II", out_normal.read_bytes()[:8])
            self.assertEqual((width, height), (4, 4))
            self.assertEqual(out_normal.read_bytes()[8:12], bytes((128, 128, 255, 255)))
            self.assertFalse(self.profiles.is_non_flat_normal(flat_png))

            ini = configparser.ConfigParser()
            ini["Char_1"] = {"name": "player_zero"}
            out_second = root / "vtoon_bump2nd.bin"
            self.profiles.write_bump2nd_bin(out_second, root / "3_textures_gtav", ini)
            size_val, slices = struct.unpack("<II", out_second.read_bytes()[:8])
            self.assertEqual((size_val, slices), (4, 1))
            self.assertEqual(out_second.read_bytes()[8:], bytes(4 * 4 * 4))

    def test_real_normal_and_bump2nd_strip_preserve_data(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            tex_dir = root / "3_textures_gtav" / "textures"
            prof_dir = root / "3_textures_gtav" / "vtoon_profiles"
            tex_dir.mkdir(parents=True)
            prof_dir.mkdir(parents=True)
            normal_img = Image.new("RGBA", (8, 8), (128, 128, 255, 255))
            normal_img.putpixel((2, 3), (200, 90, 240, 255))
            normal_path = tex_dir / "player_zero_flat_normal.png"
            normal_img.save(normal_path)
            manifest = {"normal_png": str(normal_path), "shader_bumpiness": 0.75}
            out_normal = root / "vtoon_normal.bin"
            self.profiles.write_normal_bin(out_normal, root, manifest)
            raw_main = out_normal.read_bytes()
            self.assertEqual(struct.unpack("<II", raw_main[:8]), (8, 8))
            pix_off = 8 + (3 * 8 + 2) * 4
            self.assertEqual(raw_main[pix_off:pix_off + 4], bytes((200, 90, 240, 255)))
            self.assertTrue(self.profiles.is_non_flat_normal(normal_path))

            strip_img = Image.new("RGBA", (8, 16), (0, 0, 0, 0))
            strip_img.putpixel((1, 1), (1, 120, 128, 120))
            strip_img.putpixel((2, 8 + 3), (180, 110, 250, 255))
            strip_path = prof_dir / "vtoon_bump2nd_player_zero.png"
            strip_img.save(strip_path)
            ini = configparser.ConfigParser()
            ini["Char_1"] = {"name": "player_zero", "bump2nd_png": r"vtoon_profiles\vtoon_bump2nd_player_zero.png"}
            out_second = root / "vtoon_bump2nd.bin"
            self.profiles.write_bump2nd_bin(out_second, root / "3_textures_gtav", ini)
            raw_second = out_second.read_bytes()
            self.assertEqual(struct.unpack("<II", raw_second[:8]), (8, 2))
            self.assertEqual(raw_second[8 + (1 * 8 + 1) * 4:8 + (1 * 8 + 1) * 4 + 4], bytes((1, 120, 128, 120)))
            self.assertEqual(raw_second[8 + (11 * 8 + 2) * 4:8 + (11 * 8 + 2) * 4 + 4], bytes((180, 110, 250, 255)))

    def test_zero_bumpiness_packs_neutral_even_with_real_normal(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            tex_dir = root / "3_textures_gtav" / "textures"
            tex_dir.mkdir(parents=True)
            normal_img = Image.new("RGBA", (8, 8), (128, 128, 255, 255))
            normal_img.putpixel((0, 0), (220, 40, 230, 255))
            normal_path = tex_dir / "player_zero_flat_normal.png"
            normal_img.save(normal_path)
            manifest = {"normal_png": str(normal_path), "shader_bumpiness": 0.0}
            out_normal = root / "vtoon_normal.bin"
            self.profiles.write_normal_bin(out_normal, root, manifest)
            self.assertEqual(struct.unpack("<II", out_normal.read_bytes()[:8]), (4, 4))
            self.assertFalse(self.profiles.resolve_normal_path(root, {}) is not None)
            manifest_path = root / "3_textures_gtav" / "atlas_manifest.json"
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")


class EnhancedOutlineProfileTest(unittest.TestCase):
    def test_outline_colour_and_width_reach_the_material_profile(self):
        # The overlay only draws the outline where outlineColor.w (the lilToon width) is above zero. outline_color was
        # not read, so the outline never drew in the Enhanced game.
        profiles = load_profiles_module()
        self.assertEqual(profiles.FIELDS["outlineColor"], "outline_color outline_width")
        section = {"outline_color": "0.4270, 0.1432, 0.1723", "outline_width": "0.0600"}
        literal = profiles.vector(section, profiles.FIELDS["outlineColor"])
        self.assertEqual(literal, "float4(0.4270000, 0.1432000, 0.1723000, 0.0600000)")


class EnhancedProfileFolderTest(unittest.TestCase):
    def test_profile_folder_prefers_the_newest_export(self):
        # A full build wrote the new INI to 5_rpf_package while 3_textures_gtav still held the previous avatar of the
        # same ped slot; the profile of Lolly Dolly was compiled for the Milltina Eresia.
        import os
        profiles = load_profiles_module()
        with tempfile.TemporaryDirectory() as raw:
            ped = Path(raw)
            for name, stamp in (("3_textures_gtav", 1_000_000_000), ("5_rpf_package", 2_000_000_000)):
                (ped / name / "vtoon_profiles").mkdir(parents=True)
                ini = ped / name / "GTAVVToon.ini"
                ini.write_text("[Char_1]\n", encoding="utf-8")
                os.utime(ini, (stamp, stamp))
            self.assertEqual(profiles.profile_folder(ped).name, "5_rpf_package")
            os.utime(ped / "3_textures_gtav" / "GTAVVToon.ini", (3_000_000_000, 3_000_000_000))
            self.assertEqual(profiles.profile_folder(ped).name, "3_textures_gtav")

    def test_export_without_outline_keys_means_outline_disabled(self):
        # An export made before the outline keys existed gave a KeyError that stopped the whole profile build
        profiles = load_profiles_module()
        ini = configparser.ConfigParser(defaults=profiles.INI_DEFAULTS, interpolation=None)
        ini.read_string("[Char_1]\nmatcap_tile = 1\n")
        literal = profiles.vector(ini["Char_1"], profiles.FIELDS["outlineColor"])
        self.assertEqual(literal, "float4(0.0000000, 0.0000000, 0.0000000, 0.0000000)")

    def test_profile_folder_without_export_raises(self):
        profiles = load_profiles_module()
        with tempfile.TemporaryDirectory() as raw:
            with self.assertRaises(FileNotFoundError):
                profiles.profile_folder(Path(raw))


if __name__ == "__main__":
    unittest.main()
