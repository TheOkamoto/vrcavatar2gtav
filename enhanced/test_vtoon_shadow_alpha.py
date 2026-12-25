"""lilToon 2nd shadow strength in the Enhanced: the shadow_2nd_alpha key of the shared ini reaches rimShadeParams.w, where the shared core reads it."""

import unittest as _unittest_guard

try:
    import PIL  # noqa: F401
except ImportError:  # the data files of the VToon need Pillow; a machine without it skips these tests instead of failing the suite
    raise _unittest_guard.SkipTest("Pillow is not installed")

import configparser
from pathlib import Path
import re
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent / "vtoon"))
import vtoon_gen9_profiles as profiles  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
RIM_KEYS = "rim_shade_border = 0.4\nrim_shade_blur = 0.2\nrim_shade_fresnel = 3\n"


def section(text):
    ini = configparser.ConfigParser(defaults=profiles.INI_DEFAULTS, interpolation=None)
    ini.read_string(text)
    return ini


def rim_shade_values(text):
    ini = section(text)
    return profiles.vector_values(ini["Mat_3_0"], profiles.FIELDS["rimShadeParams"])


def squeeze(path):
    return re.sub(r"\s+", " ", (REPO / path).read_text(encoding="utf-8"))


class SecondShadowAlphaTest(unittest.TestCase):
    def test_alpha_of_the_second_shadow_fills_the_fourth_value(self):
        values = rim_shade_values("[Mat_3_0]\n" + RIM_KEYS + "shadow_2nd_alpha = 0.35\n")
        self.assertEqual(values, [0.4, 0.2, 3.0, 0.35])

    def test_alpha_zero_stays_zero_and_switches_the_second_shadow_off(self):
        values = rim_shade_values("[Mat_3_0]\n" + RIM_KEYS + "shadow_2nd_alpha = 0\n")
        self.assertEqual(values[3], 0.0)  # a second shadow switched off in Unity must not come back as the default

    def test_export_without_the_key_keeps_the_second_shadow_whole(self):
        values = rim_shade_values("[Mat_3_0]\n" + RIM_KEYS)
        self.assertEqual(values, [0.4, 0.2, 3.0, 1.0])  # an old package: the full 2nd shadow, as the Legacy does
        self.assertEqual(profiles.INI_DEFAULTS["shadow_2nd_alpha"], "1")

    def test_the_other_three_values_are_not_moved(self):
        self.assertEqual(profiles.FIELDS["rimShadeParams"].split(), ["rim_shade_border", "rim_shade_blur", "rim_shade_fresnel", "shadow_2nd_alpha"])

    def test_material_without_rim_shade_still_gets_the_alpha(self):
        values = rim_shade_values("[Mat_3_0]\nrim_shade_border = 0.5\nrim_shade_blur = 1\nrim_shade_fresnel = 1\nshadow_2nd_alpha = 0.6\n")
        self.assertEqual(values[3], 0.6)


class OldPackageWarningTest(unittest.TestCase):
    INI = ("[Global]\nname = x\n[Mat_3_0]\nshadow_2nd_alpha = 0\n[Mat_3_1]\ncolor = 1\n[Mat_3_2]\ncolor = 1\n"
           "[Mat_30_0]\ncolor = 1\n[Mat_4_0]\ncolor = 1\n")

    def count(self, char_id):
        with tempfile.TemporaryDirectory() as folder:
            ini_path = Path(folder) / "GTAVVToon.ini"
            ini_path.write_text(self.INI, encoding="utf-8")
            return profiles.materials_without_second_shadow_alpha(ini_path, char_id)

    def test_only_the_materials_of_that_character_without_the_key_are_counted(self):
        self.assertEqual(self.count(3), 2)  # Mat_3_1 and Mat_3_2; Mat_3_0 has the key (even at 0) and Mat_30_0 is another character
        self.assertEqual(self.count(30), 1)
        self.assertEqual(self.count(4), 1)

    def test_character_with_no_material_counts_none(self):
        self.assertEqual(self.count(9), 0)

    def test_the_generator_warns_for_every_avatar(self):
        text = (REPO / "enhanced" / "vtoon" / "vtoon_gen9_profiles.py").read_text(encoding="utf-8")
        self.assertIn("without_alpha = materials_without_second_shadow_alpha(package / \"GTAVVToon.ini\", char_id)", text)
        self.assertIn("have no shadow_2nd_alpha", text)


class PluginWarningTest(unittest.TestCase):
    def test_the_plugin_counts_and_logs_the_avatars_with_zero_second_shadow(self):
        header = squeeze("enhanced/vtoon/vtoon_bump_gen9.hpp")
        self.assertIn("inline uint32_t CountBanksWithoutSecondShadow(", header)
        self.assertIn("kRimShadeParamsField = 12u", header)  # the field of rimShadeParams in FIELDS
        self.assertEqual(list(profiles.FIELDS).index("rimShadeParams"), 12)
        self.assertIn("vtoon_gen9::CountBanksWithoutSecondShadow(profiles.data(), profiles.size(), info)", squeeze("enhanced/vtoon/vtoon_asi.cpp"))
        self.assertIn("CountBanksWithoutSecondShadow(file.data(), file.size(), info) != banks", squeeze("enhanced/vtoon/vtoon_trace_test.cpp"))


class SharedCoreTest(unittest.TestCase):
    def test_the_packing_matches_what_the_legacy_reads(self):
        legacy = squeeze("scripts/vtoon_asi/vtoon_config.hpp")
        self.assertIn('keyStr == "shadow_2nd_alpha") { curMatPtr->rimShadeParams[3] = std::strtof(valStr.c_str(), nullptr);', legacy)
        self.assertIn("mat.rimShadeParams[3] = 1.0f;", legacy)  # the Legacy default of a key that is absent: the same 1 as INI_DEFAULTS

    def test_the_core_the_enhanced_compiles_reads_the_alpha_from_the_fourth_value(self):
        core = squeeze("scripts/vtoon_asi/vtoon_shaders_hlsl.hpp")
        self.assertIn("saturate(matSlot.rimShadeParams.w) * (1.0 - step2)", core)
        self.assertIn('#include "vtoon_tooning_hlsl.hpp"', core)

    def test_no_enhanced_file_defines_the_tooning_step_again(self):
        for path in (REPO / "enhanced").rglob("*"):
            if path.suffix in (".hlsl", ".hlsli", ".hpp", ".cpp") and path.is_file():
                self.assertNotIn("float ComputeTooningStep", path.read_text(encoding="utf-8", errors="replace"), str(path))

    def test_the_builds_that_compile_the_core_find_the_tooning_header(self):
        header = REPO / "scripts" / "vtoon_asi" / "vtoon_tooning_hlsl.hpp"
        self.assertTrue(header.is_file())
        self.assertIn("ComputeTooningRaw", header.read_text(encoding="utf-8"))
        for name, source in (("build_trace.bat", "vtoon_core_export.cpp"), ("build_test.bat", "vtoon_compile.cpp")):
            lines = (REPO / "enhanced" / "vtoon" / name).read_text(encoding="utf-8", errors="replace").splitlines()
            compile_lines = [line for line in lines if source in line and "cl.exe" in line]
            self.assertTrue(compile_lines, name)
            self.assertTrue(all("scripts\\vtoon_asi" in line for line in compile_lines), name)


if __name__ == "__main__":
    unittest.main()
