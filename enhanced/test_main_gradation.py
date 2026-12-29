"""lilToon Main Gradation (lilGradationMap) in the atlas bake: every channel looks itself up in its own channel of the gradient, mixed by the strength."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import numpy

COMMON = Path(__file__).resolve().parents[1] / "scripts" / "common_tools"
with patch.object(sys, "path", [str(COMMON), *sys.path]):
    import vtoon_main_layers as layers


def ramp(width=256, invert_red=False):
    index = numpy.arange(width, dtype=numpy.float32)
    row = numpy.stack([index, index, index, numpy.full(width, 255.0, dtype=numpy.float32)], axis=-1)
    if invert_red:
        row[:, 0] = width - 1 - index
    return row


class MainGradationTest(unittest.TestCase):
    def test_straight_gradient_keeps_the_colours(self):
        colours = numpy.array([[[0.0, 64.0, 255.0], [200.0, 120.0, 30.0]]], dtype=numpy.float32)
        mapped = layers.apply_gradation_map(colours, ramp(), 1.0)
        self.assertLess(float(numpy.abs(mapped - colours).max()), 1.0)

    def test_zero_strength_changes_nothing(self):
        colours = numpy.array([[[10.0, 20.0, 30.0]]], dtype=numpy.float32)
        self.assertTrue(numpy.array_equal(layers.apply_gradation_map(colours, ramp(invert_red=True), 0.0), colours))

    def test_channels_look_up_their_own_column(self):
        mapped = layers.apply_gradation_map(numpy.zeros((1, 1, 3), dtype=numpy.float32), ramp(invert_red=True), 1.0)
        self.assertAlmostEqual(float(mapped[0, 0, 0]), 255.0, delta=1.0)
        self.assertAlmostEqual(float(mapped[0, 0, 1]), 0.0, delta=1.0)
        self.assertAlmostEqual(float(mapped[0, 0, 2]), 0.0, delta=1.0)

    def test_half_strength_mixes_halfway(self):
        mapped = layers.apply_gradation_map(numpy.zeros((1, 1, 3), dtype=numpy.float32), ramp(invert_red=True), 0.5)
        self.assertAlmostEqual(float(mapped[0, 0, 0]), 127.5, delta=1.0)

    def test_tile_signature_carries_the_gradation(self):
        plain = {"floats": {}, "colors": {}, "tex_envs": {}}
        graded = {"floats": {"_MainGradationStrength": 0.8}, "colors": {}, "tex_envs": {"_MainGradationTex": {"path": "gradient.png"}}}
        self.assertEqual(layers.layers_signature(plain), ())
        self.assertNotEqual(layers.layers_signature(graded), layers.layers_signature(plain))



class GradationIsEnhancedOnlyTest(unittest.TestCase):
    def test_the_bake_applies_the_gradation_only_when_the_build_is_the_enhanced_one(self):
        # CS-16: layers_signature (the key that tells the tiles apart) only runs on the Enhanced, so the Legacy must not draw the gradation (audits of 29/12/2026: Codex, agy)
        source = (COMMON / "unity_hair_bake_layer.py").read_text(encoding="utf-8")
        gate = source[source.index("gradation_entry = tex_envs.get(\"_MainGradationTex\")"):source.index("adj_entry = tex_envs.get(\"_MainColorAdjustMask\")")]
        self.assertIn('if os.environ.get("VRC2GTAV_BUILD_GEN9") == "1" and float(floats.get("_MainGradationStrength", 0.0)) > 0.0', gate)
        self.assertIn("vtoon_main_layers.apply_gradation_map(", gate)
        # and the parser does not even look the gradient texture up there (audit round 3, Codex #11)
        parser = source[source.index("if prop_name not in _USED_MATERIAL_TEX_PROPS:"):]
        parser = parser[:parser.index("tex_guid = _extract_ref_guid")]
        self.assertIn('if prop_name == "_MainGradationTex" and os.environ.get("VRC2GTAV_BUILD_GEN9") != "1":', parser)
        # the parse of a material is cached per file: the key tells the editions apart, or the second edition in a process would get the parse of the first (Codex R6, agy 1)
        cache = source[source.index("root_sig = str(unity_assets_root.resolve())"):source.index("mat_cache_key = (mat_key,")]
        self.assertIn('if os.environ.get("VRC2GTAV_BUILD_GEN9") == "1":', cache)
        self.assertIn('root_sig += "|enhanced"', cache)


if __name__ == "__main__":
    unittest.main()
