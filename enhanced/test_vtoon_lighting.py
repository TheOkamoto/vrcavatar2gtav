"""Regression checks for where the Enhanced deferred overlay takes per-pixel lighting data from."""
import re
import unittest
from pathlib import Path

VTOON_DIR = Path(__file__).resolve().parent / "vtoon"


def shader_code(name):
    """Shader source without // comments, so a remark about a constant does not count as reading it."""
    return re.sub(r"//[^\n]*", "", (VTOON_DIR / name).read_text(encoding="utf-8"))


class DeferredOverlayInputsTest(unittest.TestCase):
    def test_overlay_does_not_read_constants_the_lighting_pass_leaves_stale(self):
        # misc_globals[12] and [13] hold what the last draw left there: the character pulsed for single frames
        for name in ("vtoon_deferred.hlsl", "vtoon_csm_gen9.hlsli", "vtoon_gbuffer_gen9.hlsli"):
            self.assertIsNone(re.search(r"g9Misc\s*\[\s*1[23]\s*\]", shader_code(name)), name)

    def test_natural_occlusion_and_interior_bit_come_from_the_gbuffer(self):
        overlay = shader_code("vtoon_deferred.hlsl")
        self.assertIn("register(t15, space0)", overlay)
        self.assertIn("register(t16, space0)", overlay)
        self.assertIn("VToonNaturalAo(g9Aux.Load(", overlay)
        self.assertIn("VToonIndoors(", overlay)
        helpers = shader_code("vtoon_gbuffer_gen9.hlsli")
        self.assertIn("encoded * encoded * 2.0", helpers)
        self.assertIn("stencil & 8u", helpers)


class FlatLightAmbientTest(unittest.TestCase):
    def test_overlay_ambient_follows_the_flat_light_normal_like_legacy(self):
        # Legacy lights an avatar with one colour (flat_light = 1): the sky ambient comes from the flat light normal.
        # Using each pixel's own normal took ambient off vertical surfaces: the face went darker and orange at low sun.
        overlay = shader_code("vtoon_deferred.hlsl")
        self.assertIn("max(0.0, lightNormal.z + g9NatAmb0.w)", overlay)
        self.assertIn("saturate(dot(dirAxis, lightNormal))", overlay)
        self.assertNotIn("max(0.0, n.z + g9NatAmb0.w)", overlay)
        self.assertNotIn("saturate(dot(dirAxis, n))", overlay)


class InteriorAmbientTest(unittest.TestCase):
    def test_interior_ambient_is_cut_by_the_occlusion_like_legacy(self):
        # Legacy: artificial ambient * artAo^2 and sky ambient * naturalAo^2. Without them an avatar in a closed corridor
        # got the full artificial ambient plus the blue sky term: bright and cold, 50% above Legacy at midday.
        overlay = shader_code("vtoon_deferred.hlsl")
        self.assertIn("VToonNaturalAo(g9Aux.Load(int3(px, 0)).y)", overlay)
        self.assertIn("lerp(extAmb, intAmb, isIndoors) * (artOcc * artOcc)", overlay)
        # a fixed 0.45 of the exterior artificial ambient made night skin warm where Legacy is cold moonlight
        self.assertNotIn("extAmb * 0.45", overlay)
        self.assertIn("lerp(natScale, natScale * natScale, isIndoors)", overlay)


class ArtificialAmbientGateTest(unittest.TestCase):
    def test_outdoor_artificial_ambient_is_gated_like_the_legacy_gbuffer(self):
        # The Legacy writes its own artificial occlusion times max(saturate(indoorFlag + dirAmbientColour.w), 0.25). Without the
        # gate the exterior lamp ambient reached the face in full: at night the cheek had R 116 / B 115 where Legacy has 87 / 133,
        # and at 18h in front of the house it was 6% too dark.
        overlay = shader_code("vtoon_deferred.hlsl")
        gate = "artOcc *= max(saturate((1.0 - saturate(outdoor)) + g9DirAmbColour.w), 0.25);"
        self.assertIn(gate, overlay)
        # the Legacy gate reads the player's interior flag (globalScalars2.z), not the stencil of the pixel
        self.assertNotIn("isIndoors + g9DirAmbColour.w", overlay)
        # the gate acts before the occlusion is squared into the ambient, as in the Legacy
        self.assertLess(overlay.index(gate), overlay.index("lerp(extAmb, intAmb, isIndoors) * (artOcc * artOcc)"))


class FaceSunShadowTest(unittest.TestCase):
    def test_face_gets_half_the_sun_shadow(self):
        # A grey patch around the mouth at noon: measured 0.92 (patch over the cheek above it) against 0.955 in the Legacy; half of the
        # shadow gives 0.965, no shadow 0.98. A wider blur radius (2x to 4x) left it at 0.91 to 0.92.
        overlay = shader_code("vtoon_deferred.hlsl")
        self.assertIn("if (isFace) csmShadow = lerp(1.0, csmShadow, 0.5);", overlay)
        self.assertLess(overlay.index("float csmShadow = SoftVToonCsm("), overlay.index("if (isFace) csmShadow = lerp"))
        # the hair keeps 65% of the sun shadow: all of it left the hair 14% darker than the Legacy at 13h and 8% at 18h, half of it
        # overshot at 18h (+10%); the numbers were measured on the NiS with leaf shadows
        self.assertIn("if (isHair) csmShadow = lerp(1.0, csmShadow, 0.65);", overlay)
        self.assertLess(overlay.index("float csmShadow = SoftVToonCsm("), overlay.index("if (isHair) csmShadow = lerp"))


class GbufferAlbedoTest(unittest.TestCase):
    def test_gbuffer_albedo_is_unscaled_outdoors_for_the_local_lights(self):
        # With the overlay on, the G-buffer albedo only feeds the game's local lights. The Legacy writes it unscaled; the parity scale left
        # the avatar about 25% too dark at night. Indoors the scale stays until the interior ambient is derived like the Legacy.
        material = shader_code("vtoon_material.hlsl")
        self.assertIn("float3 scaledGbuf = ApplyParityGbufScale(gbufSrc, cloth, skin, hair, face, base, n, key, gbufDay);", material)
        self.assertIn("float3 gbufLinear = defOverlayOn ? lerp(scaledGbuf, saturate(gbufSrc), gbufOutdoor) : scaledGbuf;", material)
        # without real light `direct` is a daylight estimate (0 at night): the outdoor flag must carry the weight then
        self.assertIn("const float gbufOutdoor = hasRealG9Light ? direct : saturate(outdoor);", material)
        self.assertIn("xferValid && m.flagsMisc.x <= 7.5", material)  # glass takes no transferred light, like the Legacy


class TranslucentAmbientTest(unittest.TestCase):
    def test_translucent_pass_takes_the_legacy_ambient_from_the_game_constants(self):
        # Outdoors the game's artificial scale (b5[12].y) is 0 and 0.75 in a room; the old fixed factors (0.45 of the exterior ambient,
        # 12 times the interior one) lit bangs with the lamp colour at night while the opaque hair was lit the Legacy way.
        material = shader_code("vtoon_material.hlsl")
        for text in ("g9Misc[12].y * (ambientZ + 0.3) * max(artGate, 0.25)",
                     "saturate(portalFlag + g9DirAmbColour.w)",
                     "smoothstep(0.32, 0.16, natRaw)",
                     "saturate(vertexAo * natScale * hemiNat + g9IntAmb0.w)",
                     "hair ? 0.975 : 0.89",
                     "lerp(extAmb, intAmb, intWeight) * (artRaw * artRaw * occlusionMod) + skyAmb * (naturalAoFwd * occlusionMod)",
                     "float natAo = hasRealG9Light ? naturalAoFwd : 1.0;"):
            self.assertIn(text, material)
        # only the opaque parity pass (deferred overlay off) keeps the old factors; the translucent branch must not have them
        forward = material[material.index("const float ambientZ = saturate(lightNormal.z"):material.index("#else", material.index("const float ambientZ"))]
        self.assertNotIn("0.45", forward)
        self.assertNotIn("12.00", forward)


class LightTransferSmoothingTest(unittest.TestCase):
    def test_translucent_hair_transfer_keeps_the_wide_block_and_no_jitter(self):
        # 12 directions and a 3 px block left blotches in the middle of the bangs at low sun (roughness 11.9 against
        # 8.8 in Legacy at 18h); the 4 px block brought it to 8.7 without changing the mean light. 24 directions were
        # kept for that, but measured in game (23/12/2026) the 4 px block with 12 directions and 5 reads per sample is
        # as smooth at 18h (Laplacian 7.27/7.23 against 7.27/6.99) for a third of the cost; what blotches is per-pixel jitter.
        material = shader_code("vtoon_material.hlsl")
        self.assertIn("dirIdx < VTOON_XFER_DIRS", material)
        self.assertIn("6.28318530718 / float(VTOON_XFER_DIRS)", material)
        self.assertIn("round(4.0 * pixelScale)", material)
        self.assertIn("#define VTOON_XFER_JITTER 0", material)
        self.assertNotIn("dirIdx < 24", material)


class TangentFrameInputsTest(unittest.TestCase):
    def test_tangent_variants_declare_the_registers_before_the_tangent(self):
        # pixel shaders link by register: without TEXCOORD3 and TEXCOORD4 the tangent lands on register 3, the
        # pipeline is refused and the game silently drew with the shader that has no normal maps
        inputs = shader_code("vtoon_tbn_inputs.hlsli")
        order = [inputs.index(semantic) for semantic in ("TEXCOORD3", "TEXCOORD4", "TEXCOORD5", "TEXCOORD6")]
        self.assertEqual(order, sorted(order))
        for name in ("vtoon_material.hlsl", "vtoon_mask.hlsl"):
            self.assertIn("VTOON_TBN_INPUTS", shader_code(name), name)

    def test_overlay_mask_stores_the_normal_after_the_normal_maps(self):
        mask = shader_code("vtoon_mask.hlsl")
        self.assertLess(mask.index("ApplyVToonNormalMapsBank("), mask.index("packedNxy"))


if __name__ == "__main__":
    unittest.main()
