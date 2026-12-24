"""MatCap by surface role in the Enhanced: the shared builder decides per slot whether a role draws a MatCap (only where the original
material turns it on) and writes use_matcap; the Enhanced profile packs it where the shared core reads it, like the Legacy."""

import unittest as _unittest_guard

try:
    import PIL  # noqa: F401
except ImportError:  # the data files of the VToon need Pillow; a machine without it skips these tests instead of failing the suite
    raise _unittest_guard.SkipTest("Pillow is not installed")

import configparser
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent / "vtoon"))
import vtoon_gen9_profiles as profiles  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
SLOTS = """[Mat_2_0]
color = 1, 1, 1
use_rim = 0
use_matcap = 1
rim_main_strength = 0.25
specular_intensity = 0.5

[Mat_2_1]
color = 1, 1, 1
use_rim = 0
use_matcap = 0
rim_main_strength = 0.25
specular_intensity = 0.5
"""


class MatcapRoleTest(unittest.TestCase):
    def test_use_matcap_of_each_slot_reaches_the_tuning_row_third_value(self):
        ini = configparser.ConfigParser(defaults=profiles.INI_DEFAULTS, interpolation=None)
        ini.read_string(SLOTS)
        lit = profiles.vector_values(ini["Mat_2_0"], profiles.FIELDS["tuningC"])
        dark = profiles.vector_values(ini["Mat_2_1"], profiles.FIELDS["tuningC"])
        self.assertEqual(lit, [0.25, 0.0, 1.0, 0.5])
        self.assertEqual(dark, [0.25, 0.0, 0.0, 0.5])  # a role the original material left without MatCap stays off

    def test_the_legacy_reads_the_same_component(self):
        legacy = (REPO / "scripts" / "vtoon_asi" / "vtoon_config.hpp").read_text(encoding="utf-8")
        self.assertIn('keyStr == "use_matcap") curMatPtr->tuningC[2]', legacy)
        self.assertEqual(profiles.FIELDS["tuningC"].split()[2], "use_matcap")

    def test_the_shared_builder_gates_the_role_by_the_original_material(self):
        helper = (REPO / "scripts" / "common_tools" / "vtoon_profile_helper.py").read_text(encoding="utf-8")
        self.assertIn('matcap_on = floats.get("_UseMatCap", 0.0) >= 0.5 or floats.get("_MatcapEnable", 0.0) >= 0.5', helper)
        self.assertIn("role_draws_matcap = slot_type in (SLOT_HAIR, SLOT_HAIR_ALPHA, SLOT_NAILS, SLOT_EYES, SLOT_METAL) and matcap_on", helper)
        self.assertIn("(slot_type == SLOT_TRANSPARENT and matcap_on)", helper)


if __name__ == "__main__":
    unittest.main()
