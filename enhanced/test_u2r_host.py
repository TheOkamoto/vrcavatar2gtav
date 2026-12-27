"""M1 of the parity plan: the Legacy's animator runtime hosted in the Enhanced plugin (off unless the ini asks)."""

from pathlib import Path
import re
import unittest

REPO = Path(__file__).resolve().parent.parent
HOST = (REPO / "enhanced" / "vtoon" / "u2r_host_gen9.hpp").read_text(encoding="utf-8")
PLUGIN = (REPO / "enhanced" / "vtoon" / "vtoon_asi.cpp").read_text(encoding="utf-8")
BUILD = (REPO / "enhanced" / "vtoon" / "build_trace.bat").read_text(encoding="utf-8")
INI = (REPO / "enhanced" / "asi" / "VToonTrace.ini").read_text(encoding="utf-8")
RUNTIME = (REPO / "scripts" / "vtoon_asi" / "u2r" / "u2r_animator_runtime.hpp").read_text(encoding="utf-8")

# The natives the animator runtime calls. ScriptHookV ends the game on a hash its build does not know, so each one was proved in the Enhanced game:
# the in-game run of 25/12/2026 (VToonTrace_u2r.log) evaluated the layers of two avatars with all of them. A native that is not in this set was never
# run in the Enhanced: check it in the game first, then add it here.
NATIVES_PROVED_IN_THE_ENHANCED = {
    "0x4F8644AF03D0E0D6", "0xD80958FC74E988A6", "0x7239B21A38F536BA", "0x9F47B058362C84B5", "0xD5037BA82E12416F", "0x9A8D700A51CB7B0D",
    "0x997ABD671D25CA0B", "0x47E4E977581C5B55", "0x2E397FD2ECD37C87", "0x4859F1FC66A6278E", "0x9DE327631295B4C2", "0x53E8CB4F48BFE623",
    "0xFB92A102F1C4DFA3",
}


class HostWiringTest(unittest.TestCase):
    def test_the_host_ticks_the_legacy_runtime_from_one_scripthookv_script(self):
        self.assertIn('#include "../../scripts/vtoon_asi/u2r/u2r_animator_runtime.hpp"', HOST)
        self.assertIn("runtime.Tick(g_natives, seconds);", HOST)
        self.assertIn("runtime.Initialize(g_self, false);", HOST)  # the Enhanced reads the morph files in its own runtime (M2)
        for export in ("?scriptRegisterAdditionalThread@@YAXPEAUHINSTANCE__@@P6AXXZ@Z", "?scriptWait@@YAXK@Z"):
            self.assertIn(export, HOST)
        self.assertIn("additional(self, ScriptMain);", HOST)

    def test_host_never_takes_the_place_of_the_scene_script(self):
        # the plugin's scene script (camera, water, hour) holds the one scriptRegister of the module: the host is an additional thread and has no
        # fallback to scriptRegister, which would replace the scene script
        self.assertNotIn("registerScript(self, ScriptMain)", HOST)
        self.assertIn("// no fallback to scriptRegister", HOST)
        self.assertIn("vtoon_gen9::frame.load()", HOST)  # the host says in its log whether the scene script is alive

    def test_host_logs_to_its_own_file_and_only_on_change(self):
        self.assertIn("if (summary != lastSummary && logged < kMaxLayerLines)", HOST)
        self.assertIn("if (shapes != lastShapes && logged < kMaxLayerLines)", HOST)
        self.assertIn('folder + L"VToonTrace_u2r.log"', PLUGIN)

    def test_long_frames_do_not_advance_the_layers_by_that_much(self):
        self.assertIn("if (seconds > 0.25f) seconds = 1.0f / 60.0f;", HOST)

    def test_host_is_on_unless_the_ini_says_zero(self):
        self.assertIn('GetPrivateProfileIntW(L"Global", L"u2r_host", 1,', PLUGIN)
        self.assertRegex(INI, r"(?m)^u2r_host = 1\s*$")

    def test_host_registers_after_scripthookv_is_there_and_after_the_scene_script(self):
        self.assertLess(PLUGIN.index("vtoon_gen9::Subscribe(shv,self)"), PLUGIN.index("vtoon_u2r_host::Register(shv, self"))
        self.assertLess(PLUGIN.index('GetModuleHandleW(L"ScriptHookV.dll")'), PLUGIN.index("vtoon_u2r_host::Register(shv, self"))

    def test_the_plugin_links_the_audio_library_the_runtime_pulls_in(self):
        self.assertIn("winmm.lib", BUILD)


class NativeListTest(unittest.TestCase):
    def test_every_native_of_the_runtime_was_proved_in_the_enhanced_game(self):
        used = {value.upper().replace("0X", "0x") for value in re.findall(r"kNative\w+ = (0x[0-9A-Fa-f]{16})ull", RUNTIME)}
        proved = {value.upper().replace("0X", "0x") for value in NATIVES_PROVED_IN_THE_ENHANCED}
        self.assertEqual(used - proved, set(), "the runtime uses a native that was never run in the Enhanced: prove it in the game, then add it to this test")

    def test_the_list_has_no_native_the_runtime_stopped_using(self):
        used = {value.upper().replace("0X", "0x") for value in re.findall(r"kNative\w+ = (0x[0-9A-Fa-f]{16})ull", RUNTIME)}
        proved = {value.upper().replace("0X", "0x") for value in NATIVES_PROVED_IN_THE_ENHANCED}
        self.assertEqual(proved - used, set())


class HostRaceTest(unittest.TestCase):
    """Audit 66 (agy 9, Codex 14): the log lines of three threads and the hook the plugin thread sets while the script thread reads it."""

    def test_log_lines_of_every_thread_are_written_one_at_time(self):
        text = re.sub(r"\s+", " ", HOST)
        self.assertIn("inline std::mutex g_logMutex;", text)
        self.assertIn("inline void Log(const char* format, ...) { std::lock_guard<std::mutex> hold(g_logMutex);", text)

    def test_frame_hook_is_atomic_and_read_once_per_tick(self):
        text = re.sub(r"\s+", " ", HOST)
        self.assertIn("inline std::atomic<FrameHook> g_frameHook{nullptr};", text)
        self.assertIn("const FrameHook frameHook = g_frameHook.load(std::memory_order_acquire); if (frameHook) {", text)
        self.assertNotIn("g_frameHook(", text)

    def test_the_m2_starts_only_when_the_host_script_was_registered(self):
        text = re.sub(r"\s+", " ", PLUGIN)
        self.assertIn("hostRegistered = vtoon_u2r_host::Register(", text)
        self.assertIn("if (!hostRegistered) { std::fprintf(log, \"m2_morph=1 needs the animator host", text)


class MenuWiringTest(unittest.TestCase):
    """M3: the radial menu of the Legacy in the Enhanced host, driven without a screen by a script (u2r_menu_test_gen9.hpp)."""

    def test_menu_is_on_by_default_and_the_test_script_needs_the_second_key(self):
        self.assertIn('L"u2r_menu", 1,', PLUGIN)  # on by default since M3 (27/12/2026): the wheel is drawn and the toggles and animations were tried in the game
        self.assertIn('L"u2r_menu_test", 0,', PLUGIN)
        self.assertIn('folder + L"VToonTrace_menu_test.txt"', PLUGIN)
        self.assertRegex(INI, r"(?m)^u2r_menu = 1\s*$")
        self.assertRegex(INI, r"(?m)^u2r_menu_test = 0\s*$")

    def test_wheel_ignores_the_real_keys_while_the_script_drives_the_wheel(self):
        text = re.sub(r"\s+", " ", HOST)
        self.assertIn('#include "../../scripts/vtoon_asi/u2r/u2r_radial_menu.hpp"', HOST)
        self.assertIn("radial.Initialize(g_self);", text)
        self.assertLess(text.index("menuScript.Tick(now, menuBridge)"), text.index("radial.Tick(g_natives, !menuScript.Active() && wheelUsable);"))

    def test_script_that_drives_the_wheel_never_rewrites_the_saved_state(self):
        text = re.sub(r"\s+", " ", HOST)
        self.assertIn("runtime.SetPersistenceEnabled(!menuScript.Active());", text)
        self.assertLess(text.index("runtime.SetPersistenceEnabled(!menuScript.Active());"), text.index("menuScript.Tick(now, menuBridge)"))

    def test_script_verbs_of_the_header_are_the_ones_the_runner_knows(self):
        header = (REPO / "enhanced" / "vtoon" / "u2r_menu_test_gen9.hpp").read_text(encoding="utf-8")
        documented = set(re.findall(r"(?m)^//   ([a-z]+)\b", header))
        known = set(re.findall(r'verb == "([a-z]+)"', header))
        self.assertEqual(documented, known)
        self.assertGreaterEqual(len(known), 10)

    def test_the_bridge_of_the_host_gives_the_runner_every_function_the_runner_calls(self):
        text = re.sub(r"\s+", " ", HOST)
        for name in ("parameter", "open", "sector", "puppet", "close", "wheelState", "sectorCount", "label", "tree", "log"):
            self.assertIn(f"bridge.{name} =", text)

    def test_the_menu_script_program_and_its_batch_exist(self):
        self.assertTrue((REPO / "enhanced" / "vtoon" / "u2r_menu_test_gen9_test.cpp").is_file())
        handoff = REPO.parent / "tools" / "handoff" / "enhanced"
        if handoff.is_dir():  # the batches live outside the repository
            self.assertTrue((handoff / "menu_script_test.bat").is_file())


if __name__ == "__main__":
    unittest.main()
