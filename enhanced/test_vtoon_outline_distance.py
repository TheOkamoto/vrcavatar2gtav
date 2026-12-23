"""Distance-scaled outline of the Enhanced overlay: where the lens comes from, how it reaches the shader and what the shader does with it."""
from pathlib import Path
import re
import unittest

VTOON = Path(__file__).resolve().parent / "vtoon"


def code_without_comments(name):
    return re.sub(r"//[^\n]*", "", (VTOON / name).read_text(encoding="utf-8"))


class OutlineDistanceTest(unittest.TestCase):
    def test_script_thread_samples_the_lens_from_the_rendered_camera(self):
        # Same two natives the Legacy reads; a render callback must never call a native.
        scene = code_without_comments("vtoon_scene.hpp")
        self.assertIn("Read(0x80EC114669DAEFF4ull)", scene)  # GET_FINAL_RENDERED_CAM_FOV
        self.assertIn("Read(0xD0082607100D7193ull)", scene)  # GET_FINAL_RENDERED_CAM_NEAR_CLIP
        self.assertIn("0.5f / (std::tan(fov * 0.5f * 0.01745329f) * nearClip)", scene)
        self.assertIn("fov > 1.f && fov < 170.f && nearClip > 0.001f && nearClip < 10.f", scene)
        # sampled every frame inside the loop and BEFORE the rotation native: a native returns a shared buffer, a later call overwrites it
        self.assertGreater(scene.index("SampleLens();"), scene.index("for (;;)"))
        self.assertLess(scene.index("SampleLens();"), scene.index("0x5B4E4C817FCC2DFBull"))
        self.assertIn("std::memcpy(&fov, &fovBits, 4);", scene)
        self.assertIn("std::memcpy(&nearClip, &nearBits, 4);", scene)

    def test_lens_reaches_the_overlay_in_the_free_upper_flag_bits(self):
        live = code_without_comments("vtoon_live.hpp") + code_without_comments("vtoon_deferred_draw.hpp")
        self.assertIn("HalfBitsFromFloat(vtoon_gen9::outlineLens.load(std::memory_order_relaxed) * cfg.outlineScale) & 0x7FFFu", live)
        self.assertIn("(lensBits << 17)", live)
        self.assertIn("const UINT lensBits = cfg.outlineDistance", live)
        # bit 16 is the view_debug flag: the lens must start above it
        self.assertIn("(cfg.tagDebug ? 1u << 16 : 0u)", live)

    def test_shader_uses_the_metre_width_and_falls_back_to_the_fixed_one(self):
        shader = code_without_comments("vtoon_deferred.hlsl")
        self.assertIn("f16tof32((overlayFlags >> 17) & 0x7FFFu)", shader)
        self.assertIn("(outlineLens > 0.0)", shader)
        self.assertIn("matSlot.outlineColor.w * 0.01 * outlineLens * g9Misc[15].y * pxDepth", shader)
        self.assertIn("outlinePx * clamp(matSlot.outlineColor.w / 0.05, 0.5, 1.5) * heightScale", shader)
        # the tap distance stays capped by outline_px like the Legacy
        self.assertIn("round(outlinePx * 2.0 * heightScale)", shader)

    def test_outline_neighbours_use_the_scene_depth(self):
        # A neighbour of another object used to count as depth 0 (background): a pillar in front of the avatar got a dark line.
        shader = code_without_comments("vtoon_deferred.hlsl")
        self.assertIn("float tapDepth = g9Depth.Load(int3(tapAt, 0)).x;", shader)
        self.assertNotIn("sameChar ? asfloat(tapM0.y) : 0.0", shader)
        # the mask is allocated for 4K: a tap past the real screen reads depth 0 (background) and would draw a line along the edge
        self.assertIn("min(int2(int(maskW) - 1, int(maskH) - 1), int2(g9Misc[15].xy) - 1)", shader)

    def test_ini_keys_default_to_distance_mode_and_reload_with_the_hotkey(self):
        opacity = code_without_comments("vtoon_opacity.hpp")
        self.assertIn('L"outline_distance", 1', opacity)
        self.assertIn('L"outline_scale"', opacity)
        self.assertIn("ParseClamped(outScaleBuf, 1.f, 0.1f, 10.f)", opacity)
        self.assertIn("bool outlineDistance{true};", opacity)
        self.assertIn("float outlineScale{1.f};", opacity)
        # a comment after the value must not push the line past the buffer and drop the key
        self.assertNotIn("< 63", opacity)
        self.assertIn("bool outlineDistance{true};", opacity)
        asi = code_without_comments("vtoon_asi.cpp")
        for field in ("outlineDistance", "outlineScale"):
            self.assertNotIn(f"fresh.{field} = paths->startup.{field};", asi)  # both are read at every draw

    def test_offline_test_round_trips_the_half_packing(self):
        text = code_without_comments("vtoon_trace_test.cpp")
        self.assertIn('std::puts("PASS outline lens', text)
        self.assertIn('std::puts("PASS outline keys', text)
        self.assertIn("return 66;", text)
        self.assertIn("return 71;", text)


if __name__ == "__main__":
    unittest.main()
