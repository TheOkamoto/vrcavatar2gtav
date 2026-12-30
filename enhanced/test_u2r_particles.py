"""M4 of the parity plan: the particle effects of the avatar (the staff of the Milltina) drawn in D3D12 over the game, wired as the Legacy does (on by default since the natives ran in the Enhanced, 29/12/2026)."""

from pathlib import Path
import re
import unittest

REPO = Path(__file__).resolve().parent.parent
HOST = (REPO / "enhanced" / "vtoon" / "u2r_host_gen9.hpp").read_text(encoding="utf-8")
PLUGIN = (REPO / "enhanced" / "vtoon" / "vtoon_asi.cpp").read_text(encoding="utf-8")
BUILD = (REPO / "enhanced" / "vtoon" / "build_trace.bat").read_text(encoding="utf-8")
INI = (REPO / "enhanced" / "asi" / "VToonTrace.ini").read_text(encoding="utf-8")
OVERLAY = (REPO / "enhanced" / "vtoon" / "u2r_particle_overlay_gen9.hpp").read_text(encoding="utf-8")
SHADER = (REPO / "enhanced" / "vtoon" / "vtoon_particle_overlay.hlsl").read_text(encoding="utf-8")
RUNTIME = (REPO / "scripts" / "vtoon_asi" / "u2r" / "u2r_particle_runtime.hpp").read_text(encoding="utf-8")

# The natives of the particle runtime. PLAYER_PED_ID ran in the Enhanced already (test_u2r_host.py); the other four (the bone of the hand and the camera of the game, from the Legacy's code)
# ran on 29/12/2026 with the staff of the Miltina (log "[Particles] first sprite"). ScriptHookV ends the game on a hash its build does not know: a native that is added later goes in
# NATIVES_NOT_PROVED_YET and, while that set is not empty, the ini key must be off by default.
NATIVES_PROVED_IN_THE_ENHANCED = {"0xD80958FC74E988A6", "0x17C07FC640E86B4E", "0xA200EB1EE790F448", "0x5B4E4C817FCC2DFB", "0x80EC114669DAEFF4"}  # the four of 29/12/2026: [Particles] first sprite 0.69 m from its bone, 4.86 m from the camera
NATIVES_NOT_PROVED_YET = set()


class WiringTest(unittest.TestCase):
    def test_the_key_is_on_by_default_in_the_ini_and_in_the_plugin_once_the_natives_ran(self):
        self.assertEqual(NATIVES_NOT_PROVED_YET, set())
        self.assertRegex(INI, r"(?m)^u2r_particles = 1\s*$")
        self.assertIn('GetPrivateProfileIntW(L"Global", L"u2r_particles", 1,', PLUGIN)

    def test_while_any_native_is_not_proved_the_key_stays_off(self):
        used = {value.upper().replace("0X", "0x") for value in re.findall(r"kNative\w+ = (0x[0-9A-Fa-f]{16})ull", RUNTIME)}
        known = {value.upper().replace("0X", "0x") for value in NATIVES_PROVED_IN_THE_ENHANCED | NATIVES_NOT_PROVED_YET}
        self.assertEqual(used - known, set(), "the particle runtime uses a native that this test does not know")
        self.assertEqual(known - used, set(), "this test lists a native the particle runtime stopped using")
        if NATIVES_NOT_PROVED_YET:
            self.assertRegex(INI, r"(?m)^u2r_particles = 0\s*$")
            self.assertIn('GetPrivateProfileIntW(L"Global", L"u2r_particles", 0,', PLUGIN)

    def test_the_host_ticks_the_particles_only_when_the_flag_is_on(self):
        self.assertIn("if (g_particlesOn.load(std::memory_order_relaxed)) gtav_vtoon::U2RParticleRuntime::Instance().Tick(g_natives, seconds);", HOST)
        self.assertIn("inline std::atomic<bool> g_particlesOn{false};", HOST)

    def test_the_particles_are_drawn_before_the_wheel_in_the_present_hook(self):
        self.assertLess(PLUGIN.index("u2r_particle12::OnPresent(chain, queue);"), PLUGIN.index("u2r_radial12::OnGamePresent(chain, queue);"))
        self.assertEqual(PLUGIN.count("g_overlayPresent.store(&OnOverlayPresent, std::memory_order_release);"), 2)
        self.assertIn("u2r_particle12::g_frameSource.store(&ParticleFrameSource, std::memory_order_release);", PLUGIN)

    def test_the_shaders_and_the_offline_test_are_built_with_the_plugin(self):
        self.assertIn("-E MainParticleVs", BUILD)
        self.assertIn("-E MainParticlePs", BUILD)
        self.assertIn("u2r_particle_overlay_gen9_test.exe", BUILD)
        self.assertIn("MainParticleVs", SHADER)
        self.assertIn("MainParticlePs", SHADER)


class OverlayTest(unittest.TestCase):
    def test_the_thread_that_presents_never_calls_natives_or_opens_files(self):
        for forbidden in ("CallInt(", "CallVec3(", "CallFloat(", "fopen", "ifstream", "CreateFile"):
            self.assertNotIn(forbidden, OVERLAY)
        # the pictures are decoded by a worker thread, never by the one that presents
        self.assertEqual(OVERLAY.count("LoadPng("), 1)
        self.assertLess(OVERLAY.index("std::thread([state = state_"), OVERLAY.index("class Renderer"))

    def test_the_back_buffer_is_left_in_the_state_the_game_gave(self):
        self.assertIn("D3D12_RESOURCE_STATE_RENDER_TARGET};", OVERLAY)
        self.assertIn("back.Transition.StateAfter = state;", OVERLAY)

    def test_the_alpha_channel_of_the_game_is_kept(self):
        self.assertIn("SrcBlendAlpha = D3D12_BLEND_ZERO;", OVERLAY)
        self.assertIn("DestBlendAlpha = D3D12_BLEND_ONE;", OVERLAY)
        self.assertIn("DestBlend = additive ? D3D12_BLEND_ONE : D3D12_BLEND_INV_SRC_ALPHA;", OVERLAY)

    def test_there_is_no_depth_test_as_in_the_legacy(self):
        self.assertNotIn("DepthEnable = TRUE", OVERLAY)
        self.assertIn("OMSetRenderTargets(1, &rtvHandle, FALSE, nullptr)", OVERLAY)

    def test_busy_slot_skips_the_frame_and_never_waits(self):
        self.assertIn("if (completed < slot.fenceValue) { ++skipped_; return false; }", OVERLAY)
        self.assertNotIn("WaitForSingleObject(event_, INFINITE)", OVERLAY)

    def test_the_sprites_are_cut_to_the_ring_and_the_pictures_to_the_descriptors(self):
        self.assertIn("verts_.size() + 6u > kMaxVertices", OVERLAY)
        self.assertIn("set->pictures.size() + (dotIndex < 0 ? 1u : 0u) < kMaxPictures", OVERLAY)  # a place of the heap is kept for the soft dot
        self.assertIn("if (picture >= kMaxPictures || picture >= textures_.size()) continue;", OVERLAY)

    def test_the_decoding_thread_starts_com_and_bad_emitter_skips_only_its_sprite(self):
        self.assertIn("CoInitializeEx(nullptr, COINIT_MULTITHREADED)", OVERLAY)
        self.assertIn("if (SUCCEEDED(com)) CoUninitialize();", OVERLAY)
        self.assertIn("if (verts_.size() + 6u > kMaxVertices) break;", OVERLAY)
        self.assertIn("emitter >= pictures->pictureOfEmitter.size()) continue;", OVERLAY)

    def test_fault_in_the_particles_does_not_stop_the_wheel_and_the_failure_is_logged(self):
        text = re.sub(r"\s+", " ", PLUGIN)
        self.assertIn("__try { u2r_particle12::OnPresent(chain, queue); } __except (EXCEPTION_EXECUTE_HANDLER) {", text)
        self.assertIn("ParticlesGuarded(chain, queue); u2r_radial12::OnGamePresent(chain, queue);", text)
        self.assertIn("u2r_particle12::g_failureSink.store(&ParticleFailure, std::memory_order_release);", text)
        self.assertIn('particle overlay gave up: %s', text)

    def test_the_particles_are_off_without_the_m2_that_draws_them(self):
        text = re.sub(r"\s+", " ", PLUGIN)
        self.assertIn("if (particlesWanted && vtoon_live::g_m2 && device && hooksIn) {", text)  # the M2 and the hook of Present that draws the sprites
        self.assertIn("vtoon_u2r_host::g_particlesOn.store(true); } else if (particlesWanted) {", text)  # turned on only inside the branch with the M2
        self.assertIn("vtoon_u2r_host::g_particlesOn.store(false); // the simulation (and its natives) stops too", text)  # and off by a fault
        self.assertIn("} else if (particlesWanted) {", text)
        self.assertIn("particlesWanted = true;", text)
        self.assertNotIn("g_particlesOn.store(true);\n            u2r_particle12::g_frameSource", PLUGIN)  # not turned on before the M2 is known
        self.assertIn("vtoon_u2r_host::g_particlesOn.store(false);  // the renderer will not draw again", PLUGIN)

    def test_the_pictures_keep_their_mip_chain(self):
        self.assertIn("U2RHalveImage(picture.levels.back()", OVERLAY)
        self.assertIn("view.Texture2D.MipLevels = UINT_MAX;", OVERLAY)


if __name__ == "__main__":
    unittest.main()
