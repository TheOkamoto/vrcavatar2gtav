"""The blood and wounds of the game's ped shader reach an avatar: the overlay lights from the colour of the mask and the replay writes the colour of
the atlas, so the game's own albedo (where the damage lived) was never on screen. The function that puts the damage on the atlas colour is the
game's block, the passes that need it call it before the colour is used, and a draw whose vertex shader has no damage input keeps the old shaders."""
import re
import unittest
from pathlib import Path

VTOON = Path(__file__).resolve().parent / "vtoon"


def read(name):
    return (VTOON / name).read_text(encoding="utf-8")


class DamageOnAvatarTest(unittest.TestCase):
    def test_the_function_is_the_damage_block_of_the_game_shader(self):
        damage = read("vtoon_damage_gen9.hlsli")
        native = read("vtoon_ped_native_a.hlsli")
        # the same lines of maths as NativePedA (checked on WARP by vtoon_damage_diff_test.cpp when the game's DXIL is dumped)
        for line in ("(config.x * damageUv.z) == 0.0f", "abs(damageUv.z) * v + abs(damageUv.w)", "gSamplers[gDynSamp[1].y]",
                     "albedo = bruised * damage.b + bloodConfig.rgb * damage.r;", "const float bruiseWeight = skin ? 0.0f : damage.g;",
                     "saturate(1.0f - (gU * gU + gV * gV))", "const bool bigZ = damageUv.z > 0.15f;"):
            self.assertIn(line, damage, line)
        self.assertIn("const float bloodV = abs(i.damage.z) * v + abs(i.damage.w);", native)
        self.assertIn("albedo = bruised * damage.b + bloodConfig.rgb * damage.r;", native)
        self.assertIn("VTOON_DAMAGE_PED[6]", damage)   # blood colour
        self.assertIn("VTOON_DAMAGE_PED[7]", damage)   # bruise tint
        self.assertIn("VTOON_DAMAGE_PED[16]", damage)  # weight, relief strength, layout, step
        self.assertIn("(skin || damage.b < 1.0f)", damage)  # the relief taps are skipped on clean cloth
        self.assertIn("if (isfinite(bentSquared) && bentSquared > 1e-12f) normal = bent * rsqrt(bentSquared);", damage)  # a degenerate tangent frame never makes a NaN normal
        self.assertNotIn("gTattoo", damage)            # the atlas of an avatar has its own tattoos

    def test_the_resources_are_declared_once(self):
        damage = read("vtoon_damage_gen9.hlsli")
        native = read("vtoon_ped_native_a.hlsli")
        self.assertIn("#ifndef VTOON_PED_NATIVE_RESOURCES", damage)
        self.assertIn("#define VTOON_PED_NATIVE_RESOURCES", native)
        for declaration in ("b3, space0", "s0, space2", "t8, space0"):
            self.assertIn(f"register({declaration})", damage, declaration)

    def test_the_mask_and_the_parity_pass_blend_before_the_colour_is_used(self):
        mask = read("vtoon_mask.hlsl")
        call = mask.index("VToonPedDamage(damageUv, tangent, bitangent, skin || face, base, n);")
        self.assertLess(call, mask.index("uint packedBase"))
        self.assertGreater(call, mask.index("n = ApplyVToonNormalMapsBank"))
        self.assertIn("#define VTOON_DAMAGE_PED g9PedWater", mask)
        material = read("vtoon_material.hlsl")
        call = material.index("VToonPedDamage(damageUv, tangent, bitangent,")
        self.assertGreater(call, material.index("n = ApplyVToonNormalMapsBank"))
        self.assertLess(call, material.index("EvaluateLilToonSurface(base*base"))
        # the avatar G-buffer shader takes the damage of its own interpolant
        self.assertIn("PedAvatarBody(i.pos, i.uvWet.xy, i.normalTat.xyz, i.tangent, i.bitangent, i.damage, avatar);", material)
        self.assertIn("#if defined(VTOON_PARITY) && defined(VTOON_USE_TBN) && !defined(VTOON_FORWARD) && (defined(VTOON_DAMAGE) || defined(VTOON_PED_GBUFFER))\n#define VTOON_DAMAGE_ON", material)
        self.assertIn("VToonPedDamage(damageUv, tangent, bitangent, abs(m.flagsMisc.x - 1.0) < 0.5 || abs(m.flagsMisc.x - 2.0) < 0.5, base, n);", material)
        self.assertIn("float4 damageUv : TEXCOORD7", material)
        self.assertIn("float4 damageUv : TEXCOORD7", mask)

    def test_the_damage_input_follows_the_tangent_frame_and_not_the_fins(self):
        # the variants link by register: TEXCOORD7 is register 7 of the game's vertex shader, right after TEXCOORD6
        for name in ("vtoon_mask.hlsl", "vtoon_material.hlsl"):
            text = read(name)
            self.assertIn("VTOON_TBN_INPUTS VTOON_FUR_INPUT VTOON_DAMAGE_INPUT" if name == "vtoon_mask.hlsl" else "VTOON_TBN_INPUTS VTOON_DAMAGE_INPUT", text)
            self.assertIn("#error VTOON_DAMAGE", text)
        self.assertIn("b9, space0) { float4 g9PedWater[18]; }", read("vtoon_wet_gen9.hlsli"))  # index 16 must be inside the declared buffer

    def test_the_build_compiles_the_variants_and_the_differential_check(self):
        batch = read("build_trace.bat")
        self.assertIn("-D VTOON_PARITY=1 -D VTOON_USE_TBN=1 -D VTOON_DAMAGE=1 -E MainMaterial", batch)
        self.assertIn("-Vn g_parityTbnDamage", batch)
        self.assertIn("-D VTOON_USE_TBN=1 -D VTOON_DAMAGE=1 -E MainMaskOnly", batch)
        self.assertIn("-Vn g_maskOnlyTbnDamage", batch)
        self.assertIn("vtoon_damage_diff_test.exe || goto failed", batch)
        self.assertIn("-E MainDamageProbe", batch)

    def test_draw_without_the_damage_input_keeps_the_old_shaders(self):
        live = read("vtoon_live.hpp")
        self.assertIn("const bool useWounds = useTbn && vtoon_gen9::HasDamageInput(entry.inputs) &&", live)
        self.assertIn("p.pixelKey == 0x8569A4BA5A0C9DEEull;", live[live.index("const bool useWounds"):live.index("const bool useWounds") + 400])  # pair A only: the cutscene pair has no t8
        self.assertIn("if (useWounds) copy.PS = {g_parityTbnDamage, sizeof(g_parityTbnDamage)};", live)
        # a refusal of the wounds variant falls back to the one with the normal maps (never to none of them)
        self.assertIn("copy.PS = {g_parityTbn, sizeof(g_parityTbn)};", live[live.index('"opaque-nowounds"'):])
        pipeline = read("vtoon_mask_pipeline.hpp")
        self.assertIn("CreateMaskOnly(device, maskCopy, copy.PS.pShaderBytecode, entry.maskOnly)", live)
        self.assertIn("maskCopy.PS = {g_maskOnlyTbn, sizeof(g_maskOnlyTbn)};", pipeline[pipeline.index("FAILED(status) && wounds"):])
        self.assertIn("p.vertexKey == 0x65358D10FECB8982ull && p.pixelKey == 0x8569A4BA5A0C9DEEull;", live[live.index("const bool useWounds"):live.index("const bool useWounds") + 400])
        self.assertIn("if (copy.PS.pShaderBytecode == g_parityTbnDamage) woundPipelines.fetch_add", live)  # the replay that carries the blood is counted, overlay or not
        self.assertIn("const bool tbn = wounds || replacement == g_parityTbn;", read("vtoon_mask_pipeline.hpp"))  # two refusals in a row still reach the plain mask
        self.assertIn("inline bool HasDamageInput", read("vtoon_bump_gen9.hpp"))
        self.assertIn('"TEXCOORD7@7/"', read("vtoon_bump_gen9.hpp"))
        fur = read("vtoon_fur_draw.hpp")
        self.assertIn("g_maskOnlyTbnDamage", fur)  # the fins of a draw with wounds still use the tangent-frame fur mask

    def test_the_differential_has_degenerate_tangent_frame_cases(self):
        diff = read("vtoon_damage_diff_test.cpp")
        self.assertIn("kDegenerate = 64", diff)
        self.assertIn("if (degenerate) for (int idx = 20; idx < 28; ++idx) v[idx] = 0.0f;", diff)  # tangent and bitangent of length 0
        self.assertIn("degenerate tangent frame: %llu pixels without the normal that came in", diff)

    def test_the_link_test_covers_the_new_variants(self):
        link = read("vtoon_link_test.hpp")
        self.assertIn("g_parityTbnDamage", link)
        self.assertIn("g_maskOnlyTbnDamage", link)
        self.assertIn("UINT_MAX, 0, 2", link)  # the bindless sampler array of the game, space 2
        # the mask with the wounds is DRAWN: the blood of a one-texel damage texture reaches the packed colour of the overlay mask
        self.assertIn("overlay mask carries the blood of the game's damage texture", link)
        self.assertIn("list->SetPipelineState(maskWounds.Get());", link)
        # the replay with the wounds is drawn too, with the control of a ped without wounds, and the mask has its own control pixel
        self.assertIn("replay with the wounds writes the blood", link)
        self.assertIn("list->SetPipelineState(parityWoundsDraw.Get());", link)
        self.assertIn("cleanColour == 0x808080u && replayOk", link)
        self.assertIn("o.extra7 = float4(0.5, 0.5, 0.2, 0.0);", read("vtoon_link_test_vs.hlsl"))

    def test_the_plugin_log_counts_the_wounds_pipelines(self):
        self.assertIn("wounds=%u woundsRefused=%u", read("vtoon_asi.cpp"))
        self.assertTrue(re.search(r"woundPipelines\{\}, woundFallbacks\{\}", read("vtoon_live.hpp")))


if __name__ == "__main__":
    unittest.main()
