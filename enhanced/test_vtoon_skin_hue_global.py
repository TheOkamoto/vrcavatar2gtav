"""skin_hue_restore (VToonTrace.ini, F10, default 0.5): a global factor, multiplied into the weight of each avatar, of the colour ratios the skin and the face get
back at the end of the deferred overlay. 1 = as calibrated against the Unity, lower = paler and less orange; the setting of an avatar (Karin: 0) is multiplied by it."""
import unittest
from pathlib import Path

ENHANCED = Path(__file__).resolve().parent
VTOON = ENHANCED / "vtoon"


class SkinHueGlobalTest(unittest.TestCase):
    def read(self, name):
        return (VTOON / name).read_text(encoding="utf-8")

    def test_ini_key_default_and_range(self):
        opacity = self.read("vtoon_opacity.hpp")
        self.assertIn("float skinHueRestore{0.5f};", opacity)
        self.assertIn('L"skin_hue_restore",L"0.5"', opacity.replace(" ", ""))
        self.assertIn("ParseClamped(skinBuf, 0.5f, 0.f, 1.f)", opacity)
        # the field is the LAST of the struct and the last value of the positional initialiser (a field in the middle shifts all that follow)
        declarations = [line.strip() for line in opacity.splitlines() if line.strip()]
        last = next(index for index, line in enumerate(declarations) if line.startswith("float skinHueRestore{0.5f};"))
        self.assertTrue(declarations[last - 1].startswith("UINT overlayProbe{0u};"))  # right after the previous last field...
        self.assertTrue(declarations[last + 1].startswith("static float ParseBoost"))  # ...and before the first function: nothing else was added in between
        self.assertTrue(opacity.split("ParseClamped(skinBuf, 0.5f, 0.f, 1.f)")[1].lstrip().startswith("};"))

    def test_value_rides_in_bits_16_to_23_of_unity_hair_without_touching_the_other_bits(self):
        draw = self.read("vtoon_deferred_draw.hpp")
        self.assertIn("((UINT(std::round(cfg.skinHueRestore * 255.f)) & 255u) << 16)", draw)  # masked: a value out of range can never spill over the bits of the overlay probe
        self.assertIn("(UINT(std::round(cfg.flatLight * 255.f)) << 8)", draw)  # bits 8..15 stay flat_light
        self.assertIn("((cfg.overlayProbe & 31u) << 24)", draw)  # bits 24..28 stay the overlay probe
        shader = self.read("vtoon_deferred.hlsl")
        self.assertIn("const float skinRestore = float((unityHair >> 16) & 255u) * (1.0 / 255.0);", shader)
        self.assertIn("float((unityHair >> 8) & 255u) * (1.0 / 255.0)", shader)  # flat_light is read where it was
        self.assertIn("(unityHair >> 24) & 31u", shader)

    def test_the_global_factor_multiplies_the_weight_of_the_avatar(self):
        shader = self.read("vtoon_deferred.hlsl")
        self.assertIn("written = lerp(written, kept, saturate(1.0 - charLight1.z) * skinRestore);", shader)
        self.assertEqual(shader.count("skinRestore"), 2)  # read once, used once, in the skin block only

    def test_the_default_ini_of_the_plugin_has_the_key_and_the_reload_log_names_the_value(self):
        ini = (ENHANCED / "asi" / "VToonTrace.ini").read_text(encoding="utf-8")
        self.assertEqual(ini.count("skin_hue_restore = 0.5"), 1)
        asi = self.read("vtoon_asi.cpp")
        self.assertEqual(asi.count("skin_hue_restore=%.2f"), 2)  # the line of the start and the line of the F10 reload
        self.assertIn("fresh.skinHueRestore", asi)
        self.assertIn("startup.outlineScale,startup.skinHueRestore);", asi)
        test_cpp = self.read("vtoon_trace_test.cpp")  # the C++ test of the parser (it runs in the build of the plugin)
        self.assertIn("skinZero.skinHueRestore != 0.f", test_cpp)
        self.assertIn("skinHigh.skinHueRestore != 1.f", test_cpp)

    def test_the_ini_value_is_quantised_to_eight_bits_like_the_draw_does(self):
        def packed(value):
            return int(value * 255.0 + 0.5) & 255   # std::round of a positive float, then the mask
        self.assertEqual(packed(0.0), 0)
        self.assertEqual(packed(1.0), 255)          # 1 stays exactly 1: the calibrated look when the user asks for it
        self.assertEqual(packed(0.5), 128)
        self.assertLess(abs(packed(0.5) / 255.0 - 0.5), 1.0 / 255.0)  # the default is not exactly 0.5: it is 128/255

    def test_the_weight_the_shader_ends_with(self):
        """The arithmetic of the shader line: weight = saturate(1 - lane) * global, for every combination that matters."""
        def weight(lane, scale):
            return min(max(1.0 - lane, 0.0), 1.0) * scale
        self.assertEqual(weight(0.0, 1.0), 1.0)   # an avatar without the setting, global 1: the calibrated look of 29/12
        self.assertEqual(weight(0.0, 0.5), 0.5)   # the default: half of the restoration
        self.assertEqual(weight(1.0, 1.0), 0.0)   # Karin (lane 1): porcelain whatever the global says
        self.assertEqual(weight(1.0, 0.5), 0.0)
        self.assertEqual(weight(0.0, 0.0), 0.0)   # global 0: nobody gets the restoration


if __name__ == "__main__":
    unittest.main()
