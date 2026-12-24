"""The MatCap the shared core samples is read like the Legacy reads it: through an sRGB view, so the texels are made linear before the filter."""
import math
import os
import unittest

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "vtoon")


def read_source(name):
    with open(os.path.join(HERE, name), encoding="utf-8") as handle:
        return handle.read()


def srgb_to_linear(value):
    return value / 12.92 if value < 0.04045 else ((value + 0.055) / 1.055) ** 2.4


class PackedMatcapTest(unittest.TestCase):
    def test_every_shader_that_runs_the_core_uses_the_linear_reader(self):
        for name in ("vtoon_deferred.hlsl", "vtoon_mask.hlsl", "vtoon_material.hlsl"):
            source = read_source(name)
            self.assertIn('#include "vtoon_packed_matcap.hlsli"', source, name)
            self.assertNotIn("float4 PackedMatcap(", source, name)  # no private copy that reads the raw bytes

    def test_texels_are_linearized_before_the_bilinear_filter(self):
        reader = read_source("vtoon_packed_matcap.hlsli")
        self.assertIn("step(0.04045, encoded)", reader)
        self.assertIn("pow((encoded + 0.055) / 1.055, 2.4)", reader)
        self.assertLess(reader.index("McSrgbToLinear(raw.rgb)"), reader.index("lerp(lerp(McTexel("))

    def test_srgb_curve_matches_the_reference_points(self):
        # mid grey 0.5 encoded is 0.214 linear: the raw read made it 2.3 times brighter
        self.assertAlmostEqual(srgb_to_linear(0.5), 0.2140, places=3)
        self.assertAlmostEqual(srgb_to_linear(1.0), 1.0, places=6)
        self.assertAlmostEqual(srgb_to_linear(0.04), 0.04 / 12.92, places=6)
        self.assertTrue(math.isclose(srgb_to_linear(0.04045), 0.04045 / 12.92, rel_tol=1e-3))


if __name__ == "__main__":
    unittest.main()
