"""The sun shadow of the translucent pass: the Legacy's function on the resources the game's own shader reads, on by default like the Legacy."""

from pathlib import Path
import re
import unittest

VTOON = Path(__file__).resolve().parent / "vtoon"
INI_TEMPLATE = Path(__file__).resolve().parent / "asi" / "VToonTrace.ini"


def squeeze(name):
    return re.sub(r"\s+", " ", (VTOON / name).read_text(encoding="utf-8"))


class FormulaTest(unittest.TestCase):
    """The rows come from the dump of the game's pixel shaders PS_PedTextured_Four_*, the filter from the Legacy's SampleForwardCsmShadow."""

    def test_the_resources_are_the_ones_the_game_shader_reads(self):
        text = squeeze("vtoon_sunshadow_gen9.hlsli")
        self.assertIn("cbuffer Gen9ShadowGlobals : register(b16, space0) { float4 g9Shadow[36]; };", text)
        self.assertIn("Texture2D<float> g9SunShadowMap : register(t14, space0);", text)
        self.assertIn("SamplerComparisonState g9SunShadowCmp : register(s10, space1);", text)

    def test_the_cascades_and_their_constants(self):
        text = squeeze("vtoon_sunshadow_gen9.hlsli")
        for fragment in ("g9Shadow[8].xyz + g9Shadow[12].xyz", "g9Shadow[9].xyz + g9Shadow[13].xyz", "g9Shadow[10].xyz + g9Shadow[14].xyz",
                         "g9Shadow[11].xyz + g9Shadow[15].xyz", "int(g9Shadow[3].w) == 3", "g9Shadow[18].zw", "g9Shadow[16].x", "g9Shadow[17].x",
                         "chosenCoord.y * 0.25", "tapStep.x * 1.5", "* 15.0 - 6.3", "pcfSum * 0.125", "g9DrawMtx[15].xyz", "g9DrawMtx[14].xyz"):
            self.assertIn(fragment, text)

    def test_eight_taps_and_bias_that_follows_the_slope(self):
        text = squeeze("vtoon_sunshadow_gen9.hlsli")
        self.assertEqual(text.count("SampleCmpLevelZero("), 8)
        for fragment in ("ddx(chosenCoord.x)", "ddy(chosenCoord.z)", "slopeTerm = slopeBiasVal * (dZdU + dZdV)",
                         "cmpDepth = chosenCoord.z - biasVal - slopeTerm", "rawShadow = pcfVal * pcfVal"):
            self.assertIn(fragment, text)


class WiringTest(unittest.TestCase):
    def test_the_translucent_shader_reads_the_shadow_behind_bit_one_of_unity_hair(self):
        material = squeeze("vtoon_material.hlsl")
        self.assertIn('#include "vtoon_sunshadow_gen9.hlsli"', material)
        self.assertIn("const float sunShadowRaw = VToonSunShadowTranslucent(worldPos.xyz);", material)  # every pixel: it takes derivatives
        self.assertIn("(hasWorldPos && (unityHair & 2u) != 0u) ? sunShadowRaw : 1.0", material)
        self.assertIn("sunShadowFwd,natAo", material.replace(", ", ","))
        self.assertIn("alphaProbe == 5u", material)

    def test_both_draw_paths_pack_the_switch(self):
        for name in ("vtoon_live.hpp", "vtoon_deferred_draw.hpp"):
            self.assertIn("(cfg.translucentSunShadow ? 2u : 0u)", squeeze(name), name)

    def test_the_switch_is_on_like_the_legacy_unless_the_ini_says_zero(self):
        header = squeeze("vtoon_opacity.hpp")
        self.assertIn("bool translucentSunShadow{true};", header)
        self.assertIn('L"translucent_sun_shadow", 1, ini.c_str()) != 0', header)
        self.assertRegex(INI_TEMPLATE.read_text(encoding="utf-8"), r"(?m)^translucent_sun_shadow = 1\s*$")

    def test_the_test_root_signature_has_the_three_tables_the_game_has(self):
        text = squeeze("vtoon_link_test.hpp")
        self.assertIn("D3D12_ROOT_PARAMETER params[3]{};", text)
        self.assertIn("{D3D12_DESCRIPTOR_RANGE_TYPE_SRV, 1, 14, 0,", text)
        self.assertIn("{D3D12_DESCRIPTOR_RANGE_TYPE_CBV, 1, 16, 0,", text)
        self.assertIn("{D3D12_DESCRIPTOR_RANGE_TYPE_SAMPLER, 1, 10, 1, 0}", text)

    def test_the_capture_keeps_the_three_translucent_pairs(self):
        text = squeeze("vtoon_overlay_pipelines.hpp")
        for pixel_key in ("0x56445B75354D20ECull", "0x322AC1288BDB5DF8ull", "0x808E8A2D050CFF87ull"):
            self.assertIn(pixel_key, text)
        self.assertIn("nativeShaders[24]", text)


if __name__ == "__main__":
    unittest.main()
