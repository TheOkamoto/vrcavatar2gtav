"""Source checks for the in-game reload hotkey of the Enhanced trace ASI, which cannot run in the unit tests."""
from pathlib import Path
import re
import unittest

VTOON = Path(__file__).resolve().parent / "vtoon"


def code_without_comments(name):
    """Source without // comments, so a remark does not count as the call."""
    return re.sub(r"//[^\n]*", "", (VTOON / name).read_text(encoding="utf-8"))


class HotReloadTest(unittest.TestCase):
    def test_reload_hotkey_rereads_the_trace_ini_and_writes_the_log(self):
        text = code_without_comments("vtoon_asi.cpp")
        self.assertIn("VK_F10", text)
        self.assertIn("vtoon_gen9::Opacity::Load(paths->ini)", text)
        self.assertIn("VToonTrace_reload.log", text)
        # a worker thread polls the key: the diagnostics loop ends after five minutes, the hotkey must not
        self.assertIn("CreateThread(nullptr, 0, HotReloadLoop", text)

    def test_reload_publishes_snapshot_instead_writing_global(self):
        # The render threads read the settings while the hotkey thread reloads: a plain write of the shared struct was a data
        # race that could mix old and new values inside one draw.
        asi, live = code_without_comments("vtoon_asi.cpp"), code_without_comments("vtoon_live.hpp")
        self.assertIn("PublishOpacity(fresh)", asi)
        self.assertIsNone(re.search(r"\bopacity\s*=", asi))
        self.assertIsNone(re.search(r"\bopacity\.", live + asi + code_without_comments("vtoon_overlay_pipelines.hpp")))
        self.assertIn("opacityRing[4]", live)
        self.assertIn("std::memory_order_release", live)
        self.assertIn("const auto cfg = CurrentOpacity();", live)
        # the copy is checked: a slot is only rewritten after the head moved four steps
        self.assertIn("opacityHead.load(std::memory_order_relaxed) - head < 3u", live)

    def test_reload_ignores_other_windows_and_half_saved_files(self):
        text = code_without_comments("vtoon_asi.cpp")
        self.assertIn("GameHasFocus()", text)
        self.assertIn("GetForegroundWindow()", text)
        self.assertIn("IniReadable(paths->ini)", text)
        self.assertIn("INI unreadable, kept the current values", text)

    def test_values_that_shape_pipelines_keep_their_startup_value(self):
        text = code_without_comments("vtoon_asi.cpp")
        for field in ("writeHair", "deferredOverlay", "deferredPass", "defCbProbe", "dumpNative"):
            self.assertIn(f"fresh.{field} = paths->startup.{field};", text)

    def test_thread_starts_after_the_hooks_and_pins_the_module(self):
        text = code_without_comments("vtoon_asi.cpp")
        self.assertIn("GET_MODULE_HANDLE_EX_FLAG_PIN", text)
        self.assertGreater(text.index("CreateThread(nullptr, 0, HotReloadLoop"), text.index("trace started, VToon root"))
        self.assertIn("CloseHandle(reloader)", text)


if __name__ == "__main__":
    unittest.main()
