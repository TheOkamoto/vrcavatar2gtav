"""Rain and water wetness of the Enhanced avatar: where the data comes from and how it reaches the pixels."""
from pathlib import Path
import re
import unittest

VTOON = Path(__file__).resolve().parent / "vtoon"


def code_without_comments(name):
    return re.sub(r"//[^\n]*", "", (VTOON / name).read_text(encoding="utf-8"))


class WetnessTest(unittest.TestCase):
    def test_wetness_reads_the_constant_buffers_found_in_the_game(self):
        # Found by diffing the buffers of a dry and a soaked ped: rain in b7[3].z, water in b9[0], projection rows in b2.
        wet = code_without_comments("vtoon_wet_gen9.hlsli")
        for register in ("b2", "b5", "b7", "b9"):
            self.assertIn(f"register({register}, space0)", wet)
        self.assertIn("saturate(g9PedConst[3].z)", wet)
        self.assertIn("VToonWaterWet(g9PedWater[0], feet)", wet)
        self.assertIn("VToonHeightFromScreen(g9DrawMtx[11], g9DrawMtx[10], pixelY, g9DrawMisc[15].y)", wet)
        self.assertIn("clamp(strength, 0.0, 1.5)", wet)

    def test_formulas_match_the_legacy(self):
        wet = code_without_comments("vtoon_wet_gen9.hlsli")
        legacy = (
            VTOON.parent.parent / "scripts" / "vtoon_asi" / "vtoon_wet_hlsl.hpp").read_text(encoding="utf-8")
        for line in ("1.0 + 0.20 * wet", "1.0 - 0.14 * wet", "specMask + 0.45 * wet", "kVToonPedOriginAboveFeet = 0.9"):
            self.assertIn(line, wet)
            self.assertIn(line, legacy)

    def test_mask_pass_wets_the_albedo_and_hands_the_wetness_to_the_overlay(self):
        mask = code_without_comments("vtoon_mask.hlsl")
        self.assertIn('#include "vtoon_wet_gen9.hlsli"', mask)
        self.assertIn("VToonPedWetness(pos.y, alphaBoost)", mask)
        self.assertIn("VToonWetAlbedo(texel.rgb, wet)", mask)
        self.assertIn("(uint(round(wet * 15.0)) << 28)", mask)
        overlay = code_without_comments("vtoon_deferred.hlsl")
        self.assertIn("float((m0.z >> 28) & 15u)", overlay)
        self.assertIn("saturate(0.45 * pedWet)", overlay)
        # the overlay binds other buffers at b2, b5, b7 and b9: it must not pull the draw-time declarations in
        self.assertNotIn("vtoon_wet_gen9.hlsli", overlay)

    def test_rain_strength_rides_in_the_field_only_the_translucent_pass_reads(self):
        live = code_without_comments("vtoon_live.hpp")
        self.assertIn("lighting.alphaBoost = preview->forward ? cfg.boost : cfg.rainWetness;", live)
        opacity = code_without_comments("vtoon_opacity.hpp")
        self.assertIn('L"rain_wetness"', opacity)
        self.assertIn("ParseClamped(rainBuf, 1.f, 0.f, 1.5f)", opacity)
        self.assertIn("float rainWetness{1.f};", opacity)

    def test_offline_test_checks_the_strength_limits(self):
        self.assertIn("return 72;", code_without_comments("vtoon_trace_test.cpp"))


if __name__ == "__main__":
    unittest.main()
