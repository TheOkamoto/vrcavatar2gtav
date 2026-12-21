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


if __name__ == "__main__":
    unittest.main()
