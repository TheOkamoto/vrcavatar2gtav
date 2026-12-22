"""Rain and water wetness of the Enhanced avatar: where the data comes from and how it reaches the pixels."""
from pathlib import Path
import re
import unittest

VTOON = Path(__file__).resolve().parent / "vtoon"
LEGACY = VTOON.parent.parent / "scripts" / "vtoon_asi" / "vtoon_wet_hlsl.hpp"


def code_without_comments(name):
    return re.sub(r"//[^\n]*", "", (VTOON / name).read_text(encoding="utf-8"))


class WetnessTest(unittest.TestCase):
    def test_mask_pass_reads_the_constant_buffers_found_in_the_game(self):
        # Found by diffing the buffers of a dry and a soaked ped: rain in b7[3].z, water in b9[0], projection rows in b2.
        wet = code_without_comments("vtoon_wet_gen9.hlsli")
        for register in ("b2", "b5", "b7", "b9"):
            self.assertIn(f"register({register}, space0)", wet)
        self.assertIn("VToonHeightFromScreen(g9DrawMtx[11], g9DrawMtx[10], pixelY, g9DrawMisc[15].y)", wet)
        self.assertIn("VToonWetFrom(g9PedConst[3].z, g9PedWater[0], feet, strength)", wet)

    def test_formulas_match_the_legacy_and_keep_the_range_to_one_point_five(self):
        core = code_without_comments("vtoon_wet_core_gen9.hlsli")
        legacy = LEGACY.read_text(encoding="utf-8")
        for line in ("1.0 + 0.20 * wet", "1.0 - 0.14 * wet", "kVToonPedOriginAboveFeet = 0.9"):
            self.assertIn(line, core)
            self.assertIn(line, legacy)
        # the Legacy lets rain_wetness 1.5 make a ped 1.5 wet: no saturate on the product
        self.assertIn("max(saturate(rain), VToonWaterWet(gameWater, heightAboveFeet)) * clamp(strength, 0.0, 1.5)", core)
        self.assertNotIn("cbuffer", core)

    def test_mask_pass_wets_the_albedo_without_wetness_gloss(self):
        # The Legacy adds the wetness to the ped's original specular mask, which the Enhanced overlay does not have: feeding the wetness
        # alone as the whole mask made rain REDUCE the specular of cloth with reflection (the core reads a zero mask as "no modulation").
        mask = code_without_comments("vtoon_mask.hlsl")
        self.assertIn('#include "vtoon_wet_gen9.hlsli"', mask)
        self.assertIn("VToonPedWetness(pos.y, alphaBoost)", mask)
        self.assertIn("VToonWetAlbedo(texel.rgb, wet)", mask)
        overlay = code_without_comments("vtoon_deferred.hlsl")
        self.assertNotIn("pedWet", overlay)
        # the overlay binds other buffers at b2, b5, b7 and b9: it must not pull the draw-time declarations in
        self.assertNotIn("vtoon_wet", overlay)

    def test_translucent_pass_is_wet_too(self):
        material = code_without_comments("vtoon_material.hlsl")
        self.assertIn('#include "vtoon_wet_core_gen9.hlsli"', material)
        self.assertIn("float((reservedTwo >> 11) & 31u) * (1.5 / 31.0)", material)
        self.assertIn("VToonWetFrom(g9PedConst[3].z, g9PedWater[0], worldPos.z - g9DrawMtx[3].z + kVToonPedOriginAboveFeet, rainStrength)", material)
        self.assertIn("base = VToonWetAlbedo(base, wet);", material)

    def test_opaque_material_pass_is_wet_too(self):
        # The albedo that the game's local lights read is written by the opaque MainMaterial: it was dry under rain while the mask was wet
        material = code_without_comments("vtoon_material.hlsl")
        self.assertIn("#if defined(VTOON_FORWARD) || defined(VTOON_PARITY)", material)
        self.assertIn("VToonHeightFromScreen(g9DrawMtx[11], g9DrawMtx[10], pos.y, g9Misc[15].y) + kVToonPedOriginAboveFeet, alphaBoost));", material)

    def test_rain_strength_reaches_both_passes(self):
        live = code_without_comments("vtoon_live.hpp")
        self.assertIn("lighting.alphaBoost = preview->forward ? cfg.boost : cfg.rainWetness;", live)
        self.assertIn("lighting.reservedTwo |= UINT(std::lround(rain * (31.f / 1.5f))) << 11;", live)
        opacity = code_without_comments("vtoon_opacity.hpp")
        self.assertIn('L"rain_wetness"', opacity)
        self.assertIn("ParseClamped(rainBuf, 1.f, 0.f, 1.5f)", opacity)

    def test_long_remark_after_value_does_not_drop_the_key(self):
        opacity = code_without_comments("vtoon_opacity.hpp")
        self.assertNotIn("Len < 255", opacity)
        self.assertNotIn("len < 255", opacity)
        text = code_without_comments("vtoon_trace_test.cpp")
        self.assertIn("return 74;", text)
        self.assertIn("std::string longRemark(400, 'x')", text)


if __name__ == "__main__":
    unittest.main()
