"""Light under the water of the Enhanced avatar: the camera depth reaches both passes and fades the lit colour."""
from pathlib import Path
import re
import unittest

VTOON = Path(__file__).resolve().parent / "vtoon"


def code_without_comments(name):
    return re.sub(r"//[^\n]*", "", (VTOON / name).read_text(encoding="utf-8"))


class UnderwaterTest(unittest.TestCase):
    def test_depth_comes_from_the_water_height_under_the_rendered_camera(self):
        scene = code_without_comments("vtoon_scene.hpp")
        self.assertIn("0xA200EB1EE790F448ull", scene)   # GET_FINAL_RENDERED_CAM_COORD
        self.assertIn("0xF6829842C06AE524ull", scene)   # GET_WATER_HEIGHT
        self.assertIn("UnderwaterDepth(", scene)
        self.assertIn("SampleWater();", scene)
        header = code_without_comments("vtoon_gen9.hpp")
        self.assertIn("inline std::atomic<float> cameraDepth{};", header)

    def test_both_passes_fade_the_lit_colour_with_the_same_function(self):
        shared = code_without_comments("vtoon_underwater_gen9.hlsli")
        self.assertIn("float VToonUnderwaterLight(float depthMetres)", shared)
        self.assertIn("exp(-kVToonUnderwaterPerMetre", shared)
        overlay = code_without_comments("vtoon_deferred.hlsl")
        self.assertIn('#include "vtoon_underwater_gen9.hlsli"', overlay)
        self.assertIn("shaded *= VToonUnderwaterLight(asfloat(cameraDepthBits));", overlay)
        material = code_without_comments("vtoon_material.hlsl")
        self.assertIn('#include "vtoon_underwater_gen9.hlsli"', material)
        self.assertIn("lit *= VToonUnderwaterLight(f16tof32((layer >> 8) & 0x7FFFu));", material)

    def test_emission_stays_after_the_fade(self):
        # emission is the avatar's own light: it must not be dimmed by the water
        overlay = code_without_comments("vtoon_deferred.hlsl")
        self.assertLess(overlay.index("shaded *= VToonUnderwaterLight"), overlay.index("shaded += VToonAnimEmission"))
        material = code_without_comments("vtoon_material.hlsl")
        self.assertLess(material.index("lit *= VToonUnderwaterLight"), material.index("lit += VToonAnimEmission"))

    def test_depth_rides_in_fields_nothing_else_reads(self):
        live = code_without_comments("vtoon_live.hpp") + code_without_comments("vtoon_deferred_draw.hpp")
        # the overlay never reads a bump mode: the field carries the depth as float bits
        self.assertIn("std::memcpy(&lighting.bumpMode, &underwater, sizeof(lighting.bumpMode));", live)
        # the translucent pass keeps the hair layer in bits 0..7 and takes the depth as half bits in bits 8..22
        self.assertIn("lighting.layer |= (vtoon_gen9::HalfBitsFromFloat(underwater) & 0x7FFFu) << 8;", live)
        self.assertIn("(lighting.layer & ~0xFFu) | 2u", live)          # the second hair pass keeps the depth bits
        material = code_without_comments("vtoon_material.hlsl")
        self.assertIn("const uint layerId = layer & 0xFFu;", material)
        self.assertIn("layerId == 1 && !hair", material)
        deferred = code_without_comments("vtoon_deferred.hlsl")
        self.assertNotIn("bumpMode", deferred)

    def test_the_translucent_light_never_fades_to_black_under_water(self):
        # measured in the game (NiS, 2.2 m): a 1% floor made the bangs black (luminance 60 against 134 in the Legacy), no fade made
        # them 165, and a floor of 0.55 gave 137; the face is lit through the bangs, so a low floor also darkens the face
        shared = code_without_comments("vtoon_underwater_gen9.hlsli")
        floor = float(re.search(r"kVToonUnderwaterFloor = ([0-9.]+)f?;", shared).group(1))
        self.assertGreaterEqual(floor, 0.4)
        self.assertLessEqual(floor, 0.8)
        # the function really uses the declared constants (a lerp with a literal floor would pass the check above)
        body = re.search(r"float VToonUnderwaterLight\(float depthMetres\) \{(.*?)\}", shared, re.S).group(1)
        self.assertIn("lerp(kVToonUnderwaterFloor, 1.0, exp(-kVToonUnderwaterPerMetre * max(depthMetres, 0.0)))", body)
        per_metre = float(re.search(r"kVToonUnderwaterPerMetre = ([0-9.]+)f?;", shared).group(1))
        self.assertLessEqual(per_metre, 2.0)   # at 4.5 per metre the floor is reached within a metre, as in the black bangs
        # nothing in the opaque pass scales the albedo with the depth: that fixed the NiS arms and turned the Milltina's chest brown
        self.assertNotIn("VToonUnderwaterAlbedo", code_without_comments("vtoon_material.hlsl"))

    def test_offline_test_covers_the_depth_numbers(self):
        text = code_without_comments("vtoon_trace_test.cpp")
        for code in ("return 75;", "return 76;", "return 77;", "return 78;", "return 79;"):
            self.assertIn(code, text)


if __name__ == "__main__":
    unittest.main()
