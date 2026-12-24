"""lilToon Gem in the Enhanced: the gem_* keys of the shared ini reach the material slot the shared core reads."""

import unittest as _unittest_guard

try:
    import PIL  # noqa: F401
except ImportError:  # the data files of the VToon need Pillow; a machine without it skips these tests instead of failing the suite
    raise _unittest_guard.SkipTest("Pillow is not installed")

import configparser
from pathlib import Path
import re
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent / "vtoon"))
import vtoon_gen9_profiles as profiles  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
GEM_INI = """[Mat_3_0]
color = 1, 1, 1, 1
reflection_specular_toon = 1
reflection_specular_border = 0.5
reflection_specular_blur = 0.1
reflection_apply_specular = 1
gem_env_contrast = 2.5
gem_particle_loop = 8
gem_chromatic = 0.02
gem_particle_strength = 4.5

[Mat_3_1]
color = 1, 1, 1, 1
reflection_specular_toon = 1
reflection_specular_border = 0.5
reflection_specular_blur = 0.1
reflection_apply_specular = 1
"""


def section(text):
    ini = configparser.ConfigParser(defaults=profiles.INI_DEFAULTS, interpolation=None)
    ini.read_string(text)
    return ini


def components(vector_text):
    return [float(number) for number in re.findall(r"-?\d+\.\d+", vector_text)]


class GemPackingTest(unittest.TestCase):
    def test_gem_material_fills_the_switch_and_the_three_parameters(self):
        ini = section(GEM_INI)
        toon = components(profiles.vector(ini["Mat_3_0"], profiles.FIELDS["reflectionToon"]))
        apply_ = components(profiles.vector(ini["Mat_3_0"], profiles.FIELDS["reflectionApply"]))
        self.assertEqual(toon, [1.0, 0.5, 0.1, 2.5])               # .w = _GemEnvContrast, the core's gem switch
        self.assertEqual(apply_, [1.0, 8.0, 0.02, 4.5])            # .x specular, .yzw = loop, chromatic aberration, glint strength

    def test_every_other_material_stays_off(self):
        ini = section(GEM_INI)
        toon = components(profiles.vector(ini["Mat_3_1"], profiles.FIELDS["reflectionToon"]))
        apply_ = components(profiles.vector(ini["Mat_3_1"], profiles.FIELDS["reflectionApply"]))
        self.assertEqual(toon[3], 0.0)                              # gemContrast < 0.999: ApplyLilGem returns the lit colour untouched
        self.assertEqual(apply_[1:], [0.0, 0.0, 0.0])

    def test_old_export_without_the_keys_stays_off(self):
        ini = section("[Mat_3_0]\ncolor = 1, 1, 1, 1\nreflection_specular_toon = 1\nreflection_specular_border = 0.5\n"
                      "reflection_specular_blur = 0.1\nreflection_apply_specular = 1\n")
        self.assertEqual(components(profiles.vector(ini["Mat_3_0"], profiles.FIELDS["reflectionToon"]))[3], 0.0)

    def test_the_packing_matches_what_the_legacy_reads(self):
        legacy = (REPO / "scripts" / "vtoon_asi" / "vtoon_config.hpp").read_text(encoding="utf-8")
        self.assertIn('keyStr == "gem_env_contrast") curMatPtr->reflectionToon[3]', legacy)
        self.assertIn('keyStr == "gem_particle_loop") curMatPtr->reflectionApply[1]', legacy)
        self.assertIn('keyStr == "gem_chromatic") curMatPtr->reflectionApply[2]', legacy)
        self.assertIn('keyStr == "gem_particle_strength") curMatPtr->reflectionApply[3]', legacy)
        self.assertEqual(profiles.FIELDS["reflectionToon"].split()[3], "gem_env_contrast")
        self.assertEqual(profiles.FIELDS["reflectionApply"].split()[1:], ["gem_particle_loop", "gem_chromatic", "gem_particle_strength"])

    def test_the_shared_core_the_enhanced_compiles_applies_the_gem(self):
        shaders = (REPO / "scripts" / "vtoon_asi" / "vtoon_shaders_hlsl.hpp").read_text(encoding="utf-8")
        self.assertIn("matSlot.reflectionToon.w, matSlot.reflectionApply.yzw", re.sub(r"\s+", " ", shaders))


if __name__ == "__main__":
    unittest.main()
