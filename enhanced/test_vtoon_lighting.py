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
        self.assertIn("intAmb * (artOcc * artOcc)", overlay)
        self.assertIn("lerp(natScale, natScale * natScale, isIndoors)", overlay)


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
