"""A material joins the slot of its own metal state when the free slots run out (CS-17, Enhanced): a non-metal material in a metal slot loses its colour."""

from pathlib import Path
import os
import sys
import unittest
from unittest.mock import patch


COMMON = Path(__file__).resolve().parents[1] / "scripts" / "common_tools"
with patch.object(sys, "path", [str(COMMON), *sys.path]):
    import vtoon_slot_variants as variants


def entry(area, metallic, smoothness, reflection_alpha):
    fields = {"reflection_metallic": metallic, "reflection_smoothness": smoothness, "reflection_color": (1.0, 1.0, 1.0, reflection_alpha),
              "reflection_reflectance": 0.04, "shadow_strength": 1.0}
    return {"slot_type": 0, "area": area, "fields": fields}


class SlotMetallicTest(unittest.TestCase):
    def setUp(self):
        # one free slot only (9): the third material must join the closest of the two slots that exist
        self.entries = [entry(100.0, 1.0, 0.85, 1.0), entry(50.0, 0.0, 0.20, 0.0), entry(10.0, 0.0, 0.85, 1.0)]
        self.reserved = tuple(range(10, 16))

    def test_enhanced_keeps_a_plain_material_out_of_the_metal_slot(self):
        with patch.dict(os.environ, {"VRC2GTAV_BUILD_GEN9": "1"}):
            slots = variants.assign_variant_slots(self.entries, self.reserved)
        self.assertNotEqual(slots[2], slots[0], "the non-metal material took the slot of the metal one")
        self.assertEqual(slots[2], slots[1])

    def test_legacy_assignment_is_unchanged(self):
        with patch.dict(os.environ, {"VRC2GTAV_BUILD_GEN9": "0"}):
            slots = variants.assign_variant_slots(self.entries, self.reserved)
        self.assertEqual(slots[2], slots[0])

    def test_metal_material_is_not_pushed_into_a_metal_slot(self):
        # one way only: a metal material joining a plain slot costs nothing extra (the tights of Wade turned glossy when it was pushed the other way)
        plain, metal = entry(100.0, 0.0, 0.40, 0.0), entry(50.0, 1.0, 0.40, 0.0)
        with patch.dict(os.environ, {"VRC2GTAV_BUILD_GEN9": "1"}):
            enhanced = variants.slot_settings_distance(plain["fields"], metal["fields"])
        with patch.dict(os.environ, {"VRC2GTAV_BUILD_GEN9": "0"}):
            legacy = variants.slot_settings_distance(plain["fields"], metal["fields"])
        self.assertEqual(enhanced, legacy)


if __name__ == "__main__":
    unittest.main()
