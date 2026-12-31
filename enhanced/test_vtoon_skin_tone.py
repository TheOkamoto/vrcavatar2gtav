"""The skin keeps its hue through the tone mapping of the game (29/12/2026).

The game tone-maps every channel of what the deferred overlay writes on its own, about display = 1 - exp(-0.17 * value) (the grey ramp of overlay_probe 17, read from photos at 13h).
A pale skin in the sun is written as 18 12 10, the peak channel is squeezed by the shoulder of the curve and the lower ones are not, and the skin is shown white: 250 240 231 where
the Unity shows 251 208 188 (the belly of the Shinra). The shader keeps the colour ratios of the shading at the brightness the game shows for the PEAK channel and writes each channel
with the inverse of the curve for that target. These tests keep the arithmetic and its conditions."""

import math
from pathlib import Path
import re
import unittest

VTOON = Path(__file__).resolve().parent / "vtoon"
SHADER = (VTOON / "vtoon_deferred.hlsl").read_text(encoding="utf-8")
OPACITY = (VTOON / "vtoon_opacity.hpp").read_text(encoding="utf-8")
RATE = float(re.search(r"const float kToneRate = ([0-9.]+);", SHADER).group(1))


def tone(value):
    """What the game shows of a written value."""
    return 1.0 - math.exp(-RATE * value)


def keep_hue_full(written):
    """The ratios of the shading at the brightness of the peak channel, each channel written with the inverse of the curve for that target."""
    peak = max(max(written), 1e-4)
    shown = tone(peak)
    want = [min(shown * (value / peak), 0.995) for value in written]
    return [min(-math.log(1.0 - value) / RATE, 64.0) for value in want]


def keep_hue(written, lane=0.0):
    """The same arithmetic as the end of vtoon_deferred.hlsl; `lane` is charLight1.z of the avatar (0: the full restoration)."""
    weight = min(max(1.0 - lane, 0.0), 1.0)
    return [value + (kept - value) * weight for value, kept in zip(written, keep_hue_full(written))]


class SkinToneTest(unittest.TestCase):
    def test_the_pale_skin_in_the_sun_keeps_its_peak_and_gets_its_colour_back(self):
        written = [18.0, 12.0, 10.0]
        kept = keep_hue(written)
        self.assertAlmostEqual(kept[0], written[0], places=6)  # the peak channel is the same value as before
        self.assertLess(kept[1], written[1] * 0.55)
        self.assertLess(kept[2], written[2] * 0.5)
        before, after = [tone(value) for value in written], [tone(value) for value in kept]
        self.assertGreater(before[1] / before[0], 0.88)  # shown at 0.95 0.85 0.79: nearly white
        self.assertAlmostEqual(after[1] / after[0], written[1] / written[0], places=3)  # the ratios of the shading are on the screen
        self.assertAlmostEqual(after[2] / after[0], written[2] / written[0], places=3)
        self.assertAlmostEqual(after[0], before[0], places=6)

    def test_every_avatar_without_any_setting_gets_the_full_restoration_and_zero_keeps_the_old_output(self):
        """Karin (31/12/2026): the old output was porcelain, the restoration made the face peach; every other avatar keeps what was calibrated (with the global skin_hue_restore of VToonTrace.ini at 1; its default is 0.5)."""
        for written in ([18.0, 12.0, 10.0], [12.0, 9.5, 8.3], [9.0, 5.0, 4.0]):
            self.assertEqual(keep_hue(written), keep_hue_full(written))  # a profile written before the setting holds 0 in the lane: the full restoration
            self.assertEqual(keep_hue(written, 1.0), list(written))  # skin_hue_restore = 0: what the game wrote, with its own curve
            self.assertEqual(keep_hue(written, -0.5), keep_hue_full(written))  # a lane outside 0..1 is clamped, as the saturate of the shader does
            self.assertEqual(keep_hue(written, 2.0), list(written))
            half = keep_hue(written, 0.5)
            for low, mid, high in zip(keep_hue(written, 1.0), half, keep_hue_full(written)):
                self.assertTrue(min(low, high) - 1e-9 <= mid <= max(low, high) + 1e-9)

    def test_the_setting_is_clamped_and_read_from_the_ini_or_the_table_of_the_converter(self):
        import configparser
        import importlib.util
        spec = importlib.util.spec_from_file_location("vtoon_gen9_profiles", VTOON / "vtoon_gen9_profiles.py")
        module = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(module)
        except ImportError:  # the converter needs Pillow; the suite skips the tests of the converter where it is not installed
            self.skipTest("Pillow is not installed")

        def ini_with(text):
            ini = configparser.ConfigParser(interpolation=None)
            ini.read_string("[Global]\n" + text)
            return ini
        self.assertEqual(module.skin_hue_restore(ini_with(""), "Shinra Urbis Vortex"), 1.0)  # nothing says otherwise: the full restoration
        self.assertEqual(module.skin_hue_restore(ini_with(""), ""), 1.0)  # a package without the name of the avatar
        self.assertEqual(module.skin_hue_restore(ini_with(""), "Karin"), 0.0)  # the table of the converter, by the name of the AVATAR
        self.assertEqual(module.skin_hue_restore(ini_with(""), " karin "), 0.0)  # whatever the case or the spaces
        self.assertEqual(module.skin_hue_restore(ini_with("skin_hue_restore = 0.4 ; a little of it"), "Karin"), 0.4)  # the ini of the avatar wins over the table
        self.assertEqual(module.skin_hue_restore(ini_with("skin_hue_restore = 0.4 # a little of it"), "Karin"), 0.4)  # both kinds of comment
        self.assertEqual(module.skin_hue_restore(configparser.ConfigParser(interpolation=None), "Karin"), 0.0)  # an ini without [Global] at all
        self.assertEqual(module.skin_hue_restore(configparser.ConfigParser(interpolation=None), "Other"), 1.0)
        self.assertEqual(module.skin_hue_restore(ini_with("skin_hue_restore = 7"), "Other"), 1.0)
        self.assertEqual(module.skin_hue_restore(ini_with("skin_hue_restore = -2"), "Other"), 0.0)
        # a text that is not a finite number never changes what the table says (Opus 1 of the audit 73): Karin stays at 0, the others at 1
        for text in ("abc", "nan", "inf", "-inf", "0,4"):
            self.assertEqual(module.skin_hue_restore(ini_with("skin_hue_restore = " + text), "Karin"), 0.0, text)
            self.assertEqual(module.skin_hue_restore(ini_with("skin_hue_restore = " + text), "Other"), 1.0, text)
        self.assertEqual(module.SKIN_HUE_RESTORE, {"karin": 0.0})  # the only avatar that was tuned
        source = (VTOON / "vtoon_gen9_profiles.py").read_text(encoding="utf-8")
        self.assertIn("restore = skin_hue_restore(ini, avatar_name, ped_name)", source)
        self.assertIn("light1_values[2] = 1.0 - restore", source)

    def test_dim_light_is_left_alone(self):
        for written in ([0.5, 0.3, 0.25], [0.05, 0.03, 0.02], [1.0, 0.7, 0.6]):
            kept = keep_hue(written)
            for before, after in zip(written, kept):
                self.assertAlmostEqual(after / before, 1.0, delta=0.07 * max(written))

    def test_grey_stays_grey_and_black_stays_black(self):
        for level in (0.0, 0.3, 5.0, 12.0, 40.0):
            kept = keep_hue([level, level, level])
            self.assertTrue(all(abs(value - kept[0]) < 1e-9 for value in kept))
            self.assertAlmostEqual(kept[0], min(level, -math.log(1.0 - 0.995) / RATE) if level > 0.0 else 0.0, places=6)

    def test_what_is_shown_never_clips_channels_that_were_below_the_peak(self):
        for written in ([60.0, 40.0, 30.0], [64.0, 10.0, 2.0], [20.0, 20.0, 1.0]):
            kept = keep_hue(written)
            self.assertLessEqual(max(kept), 64.0)
            self.assertTrue(all(value >= 0.0 for value in kept))
            self.assertEqual(max(range(3), key=lambda index: kept[index]), max(range(3), key=lambda index: written[index]))  # the same channel stays the peak

    def test_the_shader_applies_the_mapping_to_skin_and_face_with_the_light_of_the_game_and_not_in_probe_18(self):
        end = SHADER[SHADER.index("float3 written = clamp("):]
        self.assertIn("if (hasRealG9Light && (isSkin || isFace) && overlayProbe != 17u && overlayProbe != 18u) {", end)  # not on the grey ramp of the probe 17 (audit 67)
        self.assertIn("const float shown = 1.0 - exp(-kToneRate * peak);", end)
        self.assertIn("const float3 want = min(shown * (written / peak), 0.995);", end)
        self.assertIn("const float3 kept = min(-log(1.0 - want) * (1.0 / kToneRate), 64.0);", end)
        self.assertIn("written = lerp(written, kept, saturate(1.0 - charLight1.z) * skinRestore);", end)  # the weight is a setting of the avatar, 0 in the lane is the full restoration
        self.assertNotIn("smoothstep", end)  # a weight per pixel drew patches on the face of Karin
        self.assertIn("return float4(written, 0.0);", end)
        self.assertAlmostEqual(RATE, 0.17, places=6)

    def test_the_probes_17_and_18_are_selectable_from_the_ini(self):
        self.assertIn("else if (overlayProbe == 17u) {", SHADER)  # the grey ramp that measures the curve
        self.assertIn("GetPrivateProfileIntW(L\"Global\", L\"overlay_probe\", 0, ini.c_str())), 0, 31))", OPACITY)  # 5 bits: the old limit of 16 hid them


if __name__ == "__main__":
    unittest.main()
