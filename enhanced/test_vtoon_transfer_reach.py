"""The reach of the light transfer of the translucent pass: wide where it brightens, short where it would darken a sheer garment."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
MATERIAL = (ROOT / "enhanced" / "vtoon" / "vtoon_material.hlsl").read_text(encoding="utf-8")
LEGACY = (ROOT / "scripts" / "vtoon_asi" / "vtoon_light_transfer_hlsl.hpp").read_text(encoding="utf-8")


def constant(text, name):
    found = re.search(r"static const float %s\s*=\s*([0-9.]+);" % re.escape(name), text)
    assert found, name
    return float(found.group(1))


def squeeze(text):
    return re.sub(r"\s+", " ", text)


class TransferReachTest(unittest.TestCase):
    def test_darkening_reach_is_shorter_than_the_brightening_reach_and_than_the_legacy_one(self):
        # the Miltina's sheer dress: opaque patches in the shade of the cleavage 2 cm from the cups made the transfer take 17% of the light the translucent pass had
        # computed itself (a flat grey patch where the Legacy and the Unity show soft white); brightening keeps the wide reach (the bangs at 18h)
        full, none = constant(MATERIAL, "kXferDarkFullM"), constant(MATERIAL, "kXferDarkNoneM")
        self.assertLess(full, constant(MATERIAL, "kXferReachFullM"))
        self.assertLess(none, constant(MATERIAL, "kXferReachNoneM"))
        self.assertLess(full, none)
        self.assertLessEqual(full, constant(LEGACY, "kVToonXferReachFull"))
        self.assertLessEqual(none, constant(LEGACY, "kVToonXferReachNone"))
        self.assertLess(constant(MATERIAL, "kXferDarkFullPx"), constant(MATERIAL, "kXferReachFullPx"))
        self.assertLess(constant(MATERIAL, "kXferDarkFadePx"), constant(MATERIAL, "kXferReachFadePx"))

    def test_the_short_reach_is_used_only_where_garments_are_darkened(self):
        text = squeeze(MATERIAL)
        self.assertIn("const bool darkens = dot(matched, kLum) < dot(ownGbufLit, kLum);", text)
        self.assertIn("float conf = saturate(confidence) * ((sheerCloth && darkens) ? min(reachFade, reachDark) : reachFade);", text)
        # cloth only (slot kind 0): the bangs, the face and the skin keep their reach, which was measured at 13h, 18h and 23h
        self.assertIn("xferW, xferH, xferPitch, xferTag, xferDebug, m.flagsMisc.x < 0.5);", text)
        self.assertIn("bool xferDebug, bool sheerCloth) {", text)

    def test_the_two_reaches_use_the_same_world_scale_and_the_same_pixel_fallback(self):
        text = squeeze(MATERIAL)
        self.assertIn("(1.0 - smoothstep(kXferDarkFullM, kXferDarkNoneM, nearestDist * worldPerPx))", text)
        self.assertIn("max(nearestDist - kXferDarkFullPx * pixelScale, 0.0) / max(kXferDarkFadePx * pixelScale, 1.0)", text)

    def test_no_probe_of_the_investigation_is_left_in_the_shader(self):
        for fragment in ("gXferDbg", "litPreXfer", "xferOut", "alphaProbe == 6u", "alphaProbe == 16u", "TEMPORARY"):
            self.assertNotIn(fragment, MATERIAL)
        self.assertIn("alphaProbe == 5u", MATERIAL)  # the probes of the translucent pass that stay are 1 .. 5


if __name__ == "__main__":
    unittest.main()
