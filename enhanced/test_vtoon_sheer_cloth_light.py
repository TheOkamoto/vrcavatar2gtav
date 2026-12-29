"""A sheer garment in the translucent pass is lit like the opaque cloth beside it and takes no light from its neighbours (the Miltina's cups, 26/12/2026)."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
MATERIAL = (ROOT / "enhanced" / "vtoon" / "vtoon_material.hlsl").read_text(encoding="utf-8")
LEGACY = (ROOT / "scripts" / "vtoon_asi" / "vtoon_shaders_hlsl.hpp").read_text(encoding="utf-8")


def squeeze(text):
    return re.sub(r"\s+", " ", text)


class SheerClothLightTest(unittest.TestCase):
    def test_the_sun_factor_is_the_one_of_the_legacy_forward_pass(self):
        factor = re.search(r"static const float kFwdSunScale = ([0-9.]+);", MATERIAL)
        self.assertIsNotNone(factor)
        self.assertIn("sunCol = max(gDirectionalColour.xyz, float3(0.0, 0.0, 0.0)) * (%s * sunGate);" % factor.group(1), LEGACY)

    def test_only_cloth_takes_the_sun_factor_the_overlay_ambient_and_the_transfer_only_at_low_sun(self):
        text = squeeze(MATERIAL)
        self.assertIn("static bool SheerCloth(float slotKind) { return slotKind < 0.5; }", text)  # slot kind 0: cloth; hair is 4..5, glass above 7.5
        self.assertIn("sunRgb = max(g9DirColour.xyz, 0.0) * (sunGate * fwdGain * ((SheerCloth(m.flagsMisc.x) || hairAlign) ? kFwdSunScale : 1.0));", text)
        self.assertIn("if (SheerCloth(m.flagsMisc.x) || hairAlign) {", text)
        self.assertIn("skyAmb * lerp(natScale, natScale * natScale, isIndoors), 0.001);", text)  # the natural ambient of MainDeferredOverlay
        # the transfer: never for the sheer cloth with the sun up (13h), fully at night (the grey cups of the Miltina at 22h, 29/12/2026)
        self.assertIn("const float sheerXferWeight = SheerCloth(m.flagsMisc.x) ? (1.0 - smoothstep(1.0, 6.0, dot(sunRgb, lumaWeights) / kFwdSunScale)) : 1.0;", text)
        self.assertIn("if (xferValid && m.flagsMisc.x <= 7.5 && sheerXferWeight > 0.001) {", text)
        self.assertIn("lit = lerp(lit, xfer.rgb, xfer.a * sheerXferWeight);", text)

    def test_the_translucent_hair_is_lit_like_the_opaque_hair_beside_it(self):
        text = squeeze(MATERIAL)
        self.assertIn("const bool hairAlign = hair;", text)
        self.assertIn("if (SheerCloth(m.flagsMisc.x) || hairAlign) {", text)  # the ambient of the opaque overlay
        self.assertIn("((SheerCloth(m.flagsMisc.x) || hairAlign) ? kFwdSunScale : 1.0)", text)  # the sun of the Legacy forward pass
        self.assertIn("if (hairAlign) sunShadowFwd = lerp(1.0, sunShadowFwd, 0.65);", text)  # the weight of the overlay shadow on the hair

    def test_the_bangs_the_face_and_the_skin_keep_their_own_lighting_and_the_transfer(self):
        text = squeeze(MATERIAL)
        transfer = text[text.index("float4 TransferDeferredLightGen9("):text.index("struct MaterialOutput")]
        self.assertNotIn("SheerCloth", transfer)  # the transfer itself is the one of before
        self.assertIn("float conf = saturate(confidence) * reachFade;", transfer)
        self.assertEqual(text.count("SheerCloth(m.flagsMisc.x)"), 3)  # ambient, sun and transfer: nothing else is cloth only

    def test_no_probe_or_variant_of_the_investigation_is_left(self):
        for fragment in ("TEMPORARY", "gXferDbg", "litPreXfer", "xferOut", "alphaProbe == 6u", "alphaProbe == 10u", "(layer >> 30)"):
            self.assertNotIn(fragment, MATERIAL)
        live = (ROOT / "enhanced" / "vtoon" / "vtoon_live.hpp").read_text(encoding="utf-8")
        self.assertIn("lighting.layer |= (cfg.alphaProbe & 15u) << 24;", live)
        self.assertNotIn("<< 30", live)


if __name__ == "__main__":
    unittest.main()
