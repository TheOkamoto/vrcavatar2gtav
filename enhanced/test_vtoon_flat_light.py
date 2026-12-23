"""flat_light: the ambient and occlusion of an avatar come from one direction per view (lilToon) or from each pixel's normal (the game);
the ini value rides in bits 8..15 of the unityHair constant, and the overlay and the translucent pass read it the same way."""
import unittest
from pathlib import Path

VTOON = Path(__file__).resolve().parent / "vtoon"


class FlatLightTest(unittest.TestCase):
    def read(self, name):
        return (VTOON / name).read_text(encoding="utf-8")

    def test_ini_key_default_and_range(self):
        opacity = self.read("vtoon_opacity.hpp")
        self.assertIn("float flatLight{1.f};", opacity)
        self.assertIn('L"flat_light",L"1"', opacity.replace(" ", ""))
        self.assertIn("ParseClamped(flatBuf, 1.f, 0.f, 1.f)", opacity)

    def test_value_rides_in_the_high_bits_of_unity_hair_on_both_paths(self):
        live = self.read("vtoon_live.hpp")
        both = live + self.read("vtoon_deferred_draw.hpp")  # the overlay draw lives in its own header
        self.assertEqual(both.count("(UINT(std::round(cfg.flatLight * 255.f)) << 8)"), 2)
        self.assertLess(len(live.splitlines()), 1000)
        material = self.read("vtoon_material.hlsl")
        self.assertIn("(unityHair & 1u) != 0u", material)  # the hair flag is bit 0 only
        self.assertNotIn("unityHair != 0", material)
        for name in ("vtoon_material.hlsl", "vtoon_deferred.hlsl"):
            self.assertIn("float((unityHair >> 8) & 255u) * (1.0 / 255.0)", self.read(name))

    def test_light_normal_blends_between_the_pixel_normal_and_the_flat_direction(self):
        for name in ("vtoon_material.hlsl", "vtoon_deferred.hlsl"):
            self.assertIn("normalize(lerp(n, normalize(float3(view.xy, length(view.xy) * 0.5 + 1e-4)), flatLight)", self.read(name))

    def test_overlay_swaps_the_normal_dependent_occlusion_for_the_flat_one(self):
        deferred = self.read("vtoon_deferred.hlsl")
        self.assertIn("const float worldNormalZ = n.z;", deferred)  # taken before the hair tweak
        self.assertIn("natScale = lerp(natScale, saturate(natScale * hemiFlat / max(hemiPixel, 0.2)), flatLight);", deferred)
        self.assertIn("artOcc = lerp(artOcc, artFlat, flatLight);", deferred)
        self.assertLess(deferred.index("const float worldNormalZ"), deferred.index("if (isHair) n = normalize"))


if __name__ == "__main__":
    unittest.main()
