"""M3 of the parity plan: the wheel of the Expression Menu drawn in D3D12 and the body pose of the animations written after the game's pose job.

The wheel (u2r_radial_draw_gen9.hpp + u2r_radial_overlay_gen9.hpp + vtoon_radial_overlay.hlsl) is the Legacy's wheel in D3D12: the geometry and the text are built on the CPU and the
renderer draws them on the back buffer of the game window in the hook of Present. It is proved offline by u2r_radial_overlay_gen9_test.cpp (WARP, debug layer, pixels read back; the
build of the plugin runs it) and here the wiring is pinned. The animations (u2r_action_gen9.hpp, u2r_pose_job_hook_gen9.hpp) reuse the Legacy's VToonAnimatorSkeleton untouched: its calibration
to the Unity pose is what the user asked to keep, so nothing here may carry a copy of that maths.
"""

from pathlib import Path
import re
import unittest

REPO = Path(__file__).resolve().parent.parent
VTOON = REPO / "enhanced" / "vtoon"
LEGACY = REPO / "scripts" / "vtoon_asi" / "u2r"


def read(path):
    return path.read_text(encoding="utf-8")


def squeeze(text):
    return re.sub(r"\s+", " ", text)


def strip_comments(text):
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return re.sub(r"//[^\n]*", "", text)


DRAW = read(VTOON / "u2r_radial_draw_gen9.hpp")
OVERLAY = read(VTOON / "u2r_radial_overlay_gen9.hpp")
SHADER = read(VTOON / "vtoon_radial_overlay.hlsl")
LIVE_M2 = read(VTOON / "vtoon_live_m2.hpp")
PLUGIN = read(VTOON / "vtoon_asi.cpp")
HOST = read(VTOON / "u2r_host_gen9.hpp")
BUILD = read(VTOON / "build_trace.bat")
ANIMATION = read(VTOON / "u2r_action_gen9.hpp")
JOB = read(VTOON / "u2r_pose_job_hook_gen9.hpp")
POSE_HOOK = read(LEGACY / "u2r_pose_hook.hpp")
INI = read(REPO / "enhanced" / "asi" / "VToonTrace.ini")
OVERLAY_TEST = read(VTOON / "u2r_radial_overlay_gen9_test.cpp")


class WheelDrawingTest(unittest.TestCase):
    def test_the_geometry_is_the_legacys_wheel_and_needs_no_gpu(self):
        for number in ("-0.58f", "-0.34f", "0.155f", "0.46f", "0.312f", "0.044f"):  # the place and the radii of the Legacy's overlay
            self.assertIn(number, DRAW)
        self.assertIn("constexpr size_t kMaxVertices = 8192;", DRAW)
        self.assertIn("static_assert(sizeof(Vertex) == 32", DRAW)
        self.assertNotIn("d3d12", re.sub(r"//[^\n]*", "", DRAW).lower())  # the builder is pure: the offline test draws it without a device
        self.assertIn("if (!snapshot.isVisible || aspect <= 0.0f) return;", DRAW)
        self.assertIn("if (out.size() + 6u > kMaxVertices) return;", DRAW)  # a crowded wheel is cut, never written past the ring

    def test_the_labels_are_made_off_the_thread_that_presents(self):
        self.assertIn("std::thread([this] { Loop(); }).detach();", OVERLAY)
        self.assertIn("CoInitializeEx(nullptr, COINIT_MULTITHREADED);", OVERLAY)
        draw = OVERLAY[OVERLAY.index("bool Draw("):OVERLAY.index("bool WaitIdle()")]
        self.assertNotIn("RasterizeLabels", draw)  # GDI never runs where the game presents
        self.assertNotIn("LoadPng", draw)  # nor does a file open there
        self.assertNotIn("WaitForSingleObject", draw)  # a busy GPU skips the frame; the present thread never waits
        self.assertIn("the GPU still uses this slot: this frame is skipped", OVERLAY)

    def test_the_renderer_returns_the_back_buffer_in_the_state_the_game_gave(self):
        text = squeeze(OVERLAY)
        self.assertIn("toTarget.Transition = {target, D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES, state, D3D12_RESOURCE_STATE_RENDER_TARGET};", text)
        self.assertIn("back.Transition.StateBefore = D3D12_RESOURCE_STATE_RENDER_TARGET; back.Transition.StateAfter = state;", text)
        self.assertIn("D3D12_RESOURCE_STATE_PRESENT, batches", text)  # a swap chain buffer is in PRESENT when the game calls Present
        self.assertIn("targetDesc.SampleDesc.Count != 1u", text)
        self.assertIn("if (broken_ || !queue || !target ||", text)  # a failure turns the overlay off for good instead of failing every frame

    def test_alpha_blending_and_the_two_shader_entry_points_match_the_legacy(self):
        text = squeeze(OVERLAY)
        self.assertIn("SrcBlend = D3D12_BLEND_SRC_ALPHA;", text)
        self.assertIn("DestBlend = D3D12_BLEND_INV_SRC_ALPHA;", text)
        self.assertIn("CullMode = D3D12_CULL_MODE_NONE;", text)
        self.assertIn("if (modeParams.x > 0.5) color *= overlayTex.Sample(overlaySampler, input.texUv);", SHADER)
        self.assertIn("MainRadialVs", SHADER)
        self.assertIn("MainRadialPs", SHADER)


class WheelWiringTest(unittest.TestCase):
    def test_the_overlay_is_drawn_in_the_hook_of_present_of_the_game_window_only(self):
        text = squeeze(LIVE_M2)
        self.assertIn("inline std::atomic<void (*)(IDXGISwapChain*, ID3D12CommandQueue*)> g_overlayPresent{nullptr};", text)
        for name in ("M2Present", "M2Present1"):
            body = text[text.index(f"HRESULT STDMETHODCALLTYPE {name}("):]
            body = body[: body.index("return result;")]
            self.assertIn("if (counted && level.outermost) DrawOverlayBeforePresent(chain);", body)  # `counted` is the game's swap chain, not the Social Club overlay's; a nested Present does not draw again
            self.assertIn("const M2PresentLevel level;", body)
            self.assertLess(body.index("OnPresentHook()"), body.index("DrawOverlayBeforePresent(chain)"))
            self.assertLess(body.index("DrawOverlayBeforePresent(chain)"), body.index("original" + name))
        self.assertIn("if (draw && queue) DrawOverlayGuarded(draw, chain, queue);", text)  # nothing is drawn before the main queue is known, and a crash in the drawing turns the wheel off
        self.assertLess(text.index("inline std::atomic<ID3D12CommandQueue*> m2Main"), text.index("inline void DrawOverlayBeforePresent("))

    def test_the_plugin_turns_the_overlay_on_only_with_the_menu_and_logs_the_state(self):
        text = squeeze(PLUGIN)
        self.assertIn('#include "u2r_radial_overlay_gen9.hpp"', PLUGIN)
        self.assertIn("if (vtoon_u2r_host::g_menuOn.load()) {", text)
        self.assertIn("u2r_radial12::g_enabled.store(true);", text)
        # the hook of Present draws the particles of the avatar and then the wheel (M4): the wheel is still the last thing drawn
        self.assertIn("vtoon_live::g_overlayPresent.store(&OnOverlayPresent, std::memory_order_release);", text)
        self.assertIn("u2r_radial12::OnGamePresent(chain, queue);", text)
        self.assertIn("vtoon_u2r_host::g_overlayStatus = &u2r_radial12::Status;", text)
        self.assertIn('Log("wheel overlay: %s", overlay.c_str());', HOST)  # the state change of the overlay goes to the log

    def test_the_build_makes_the_shaders_and_runs_the_warp_test_before_the_plugin(self):
        self.assertIn("-E MainRadialVs", BUILD)
        self.assertIn("-E MainRadialPs", BUILD)
        self.assertIn("-Vn g_radialVs", BUILD)
        self.assertIn("-Vn g_radialPs", BUILD)
        self.assertLess(BUILD.index("u2r_radial_overlay_gen9_test.exe"), BUILD.index("/Fe:VToonTrace.asi"))
        self.assertIn("gdi32.lib ole32.lib windowscodecs.lib", BUILD[BUILD.index("/Fe:VToonTrace.asi"):])  # the labels (GDI) and the icons (WIC) are linked into the plugin

    def test_the_offline_test_checks_what_the_user_sees(self):
        for check in ("the hovered sector is much greener", "the hub in the middle is dark", "the icon of sector 3 is drawn from the atlas", "a closed wheel leaves the picture as it was",
                      "the debug layer found no error in any frame", "twelve frames in a row are all drawn"):
            self.assertIn(check, OVERLAY_TEST)


class ActionPoseTest(unittest.TestCase):
    def test_the_pose_is_the_legacys_skeleton_class_and_no_copy(self):
        self.assertIn('#include "../../scripts/vtoon_asi/u2r/u2r_animator_skeleton.hpp"', ANIMATION)
        self.assertIn("VToonAnimatorSkeleton skeleton_;", ANIMATION)
        for maths in ("AnimQuat", "UnityQuatToGtaObj", "tposeDeltaObj", "AnimMat34", "restLocalPos"):
            self.assertNotIn(maths, ANIMATION)  # the calibration to the Unity pose lives in one place: the Legacy's class
        self.assertIn("skeleton_.ApplyPoseFrame(natives, ped, clipId, clipName, sampleSec, weight, deltaSec, transitionSec)", ANIMATION)
        self.assertIn("skeleton_.TickFadeOut(deltaSec, runtime.GetActionFadeOutDuration())", ANIMATION)

    def test_the_driver_yields_to_the_game_as_the_legacys_does(self):
        legacy = squeeze(read(LEGACY / "u2r_animator_driver.hpp"))
        text = squeeze(ANIMATION)
        for native in ("kIsPedInVehicle", "kIsPedRagdoll", "kIsPlayerAiming", "kIsPedInCombat", "kIsPedSwimming", "kIsPedClimbing"):
            self.assertIn(native, text)
        legacy_table = re.findall(r'case \d: return \{"[^"]+", "[^"]+", \d+\};', legacy)
        self.assertEqual(len(legacy_table), 8)
        for entry in legacy_table:
            self.assertIn(entry, text)  # the vanilla fallback of VRCEmote 1..8 is the Legacy's table

    def test_no_pose_is_applied_without_the_hook_of_the_pass(self):
        text = squeeze(ANIMATION)
        self.assertIn("if (u2r_pose_job::g_installed.load(std::memory_order_acquire) && gtav_vtoon::U2RPoseHook::Instance().Active() && skeleton_.ApplyPoseFrame(", text)

    def test_the_hook_of_the_pass_is_only_installed_on_the_game_where_this_was_found(self):
        self.assertIn("constexpr uint64_t kPassOffset = 0x22D6C00ull;", JOB)
        self.assertIn("0x41, 0x57, 0x41, 0x56, 0x41, 0x55, 0x41, 0x54, 0x56, 0x57, 0x55, 0x53, 0x48, 0x81, 0xEC, 0xA8, 0x01, 0x00, 0x00", JOB)
        install = JOB[JOB.index("inline std::string Install()"):]
        self.assertLess(install.index("PrologueMatches(target)"), install.index("VirtualAlloc"))  # the bytes are checked before anything is allocated or written
        self.assertIn("another build", install)
        self.assertNotIn("std::string", JOB[JOB.index("inline bool PrologueMatches("):JOB.index("// Installs the hook once;")])  # SEH and objects with a destructor do not mix

    def test_the_detour_runs_the_original_first_and_applies_only_for_the_player(self):
        detour = squeeze(JOB[JOB.index("inline uint64_t Detour("):JOB.index("inline bool PrologueMatches(")])
        self.assertLess(detour.index("g_original(one"), detour.index("HoldsPlayerMatrices(one)"))  # the float arguments reach the pass untouched
        self.assertIn("RunAfterPass(playing)", detour)  # chains of PhysBones follow the body pose only while an animation plays; otherwise as validated
        self.assertIn("const bool playing = g_chainsAfterPose.load(std::memory_order_relaxed);", detour)
        self.assertIn("u2r_pose_job::g_chainsAfterPose.store(playingNow, std::memory_order_release);", squeeze(HOST))
        self.assertIn("const bool playingNow = action.PlayingPose();", squeeze(HOST))
        self.assertIn("if (wasPlaying && !playingNow) u2r_pose_job::NoteActionStopped();", squeeze(HOST))  # the script thread hands the chains back too, even if no job of the player comes
        self.assertIn("words[index] >= low && words[index] < low + size", JOB)

    def test_the_patch_is_written_with_every_other_thread_stopped_and_none_inside_the_bytes(self):
        text = squeeze(JOB)
        self.assertIn("SuspendThread(handles[index])", text)
        self.assertIn("context.Rip >= reinterpret_cast<DWORD64>(target) && context.Rip < reinterpret_cast<DWORD64>(target) + length", text)
        self.assertLess(text.index("SuspendThread(handles[index])"), text.index("std::memcpy(target + 2, patch + 2, length - 2u);"))
        self.assertLess(text.index("std::memcpy(target + 2, patch + 2, length - 2u);"), text.index("ResumeThread(handles[index])"))
        self.assertIn("const bool written = WriteWhileOthersAreStopped(target, patch, kMoved, why);", text)
        self.assertIn("if (!more) complete = false;", text)  # a list that could not be taken is not a list of everything
        self.assertIn("if (count >= kMaxThreads) { complete = false; break; }", text)
        self.assertIn("if (!stopped[index]) continue;", text)  # only what this attempt stopped is resumed
        self.assertIn("InsideImage(base, kPassOffset, sizeof(kPrologue))", text)  # the executable has to be long enough
        self.assertIn("if (!VirtualProtect(trampoline, 64u, PAGE_EXECUTE_READ, &trampolineProtect))", text)  # the trampoline is only run, and the call is checked
        self.assertIn("GET_MODULE_HANDLE_EX_FLAG_PIN", text)  # the patched pass jumps into this module

    def test_the_matrices_of_the_player_are_read_as_one_pair_and_the_cloth_ring_reserves_its_slot(self):
        text = squeeze(JOB)
        self.assertIn("inline bool ReadPlayerMatrices(uint64_t& low, uint64_t& size) {", text)
        self.assertIn("if (g_matricesSeq.load(std::memory_order_acquire) == before) return low != 0u && size != 0u;", text)
        self.assertIn("g_snapshotCount.fetch_add(1u, std::memory_order_acq_rel) % kSnapshotSlots", text)
        self.assertIn("constexpr uint32_t kSnapshotSlots = 6;", text)
        self.assertIn("g_snapshotBones[slot].store(", text)  # the bone count belongs to its copy
        self.assertIn("else u2r_pose_job::SetPlayerMatrices(0u, 0u);", squeeze(HOST))

    def test_the_shared_hook_of_the_legacy_behaves_as_before_and_gains_the_external_entry(self):
        text = squeeze(POSE_HOOK)
        detour = text[text.index("static uint64_t Detour("):]
        detour = detour[: detour.index("// The first 18 bytes")]
        self.assertIn("self.RunAfterPass(true);", detour)  # the Legacy still runs the body pose and then the chains of PhysBones
        self.assertIn("void RunAfterPass(bool alsoPhysBones) {", text)
        self.assertIn("if (!alsoPhysBones) return;", text)
        self.assertIn("void UseExternalHook() { tried_ = true;", text)  # no scan of the Enhanced's executable for the Legacy's prologue
        self.assertIn("bool Installed() const { return original_ != nullptr || externalHook_.load(std::memory_order_acquire); }", text)

    def test_physbones_writes_against_the_live_matrices_in_the_enhanced_and_the_legacy_keeps_its_smooth_copy(self):
        skeleton = squeeze(read(LEGACY / "u2r_animator_skeleton.hpp"))
        self.assertIn("bool bridgeFromLive_ = false;", skeleton)  # the Legacy never turns it on
        publish = skeleton[skeleton.index("if (bridgeFromLive_) { if (applied) PublishLiveBridge();"):]
        self.assertLess(publish.index("} else { AnimMat34 smoothLoc[kAnimMaxSkelBones];"), publish.index("sharedPoseWriter_.Publish(resolvedCrSkel_, limBones, skipBone_, smoothObj);"))  # the smooth copy is the Legacy's only
        # the script thread writes the pose in the Enhanced too: PhysBones ticks on a thread of the script and reads the skeleton memory there (without it the chains and the face tremble)
        self.assertIn("const bool applied = SafeApplyAnimSyncState(sharedSync_, gameCache_);", skeleton)
        self.assertIn("Do NOT take this write out for the Enhanced", skeleton)
        self.assertIn("if (applied && selfInst->bridgeFromLive_) selfInst->PublishLiveBridge();", skeleton)  # every time the body pose is written in the hook, and only when it was applied
        self.assertIn("sharedPoseWriter_.Publish(sharedSync_.crSkeleton, limBones, sharedSync_.skipBone, liveBridge_);", skeleton)  # from the snapshot under the lock: the hook runs on a job thread
        self.assertIn("skeleton_.SetBridgeFromLiveMatrices(true);", squeeze(ANIMATION))

    def test_the_script_thread_writes_the_pose_for_the_enhanced_too_and_nothing_can_skip_that(self):
        # 27/12/2026: taking this write out made the avatar tremble in all three, the PhysBones chains glitch and the Airi's face deform. The check is of the STRUCTURE of the method (comments
        # stripped), so a commented line, an early return or a condition before the call fail it, not only the loss of the text.
        raw = read(LEGACY / "u2r_animator_skeleton.hpp")
        self.assertIn("Do NOT take this write out for the Enhanced", raw)  # the warning, with the evidence, stays in the code
        self.assertIn("NEITHER may leave the thread of the script", raw)  # the write AND the publication of the live bridge
        code = strip_comments(raw)
        start = code.index("bool PushPoseToSkeleton(")
        body = code[start: code.index("return true;", start)]
        self.assertEqual(body.count("SafeApplyAnimSyncState("), 1)
        call = body.index("const bool applied = SafeApplyAnimSyncState(sharedSync_, gameCache_);")
        self.assertIn(body[:call].rstrip()[-1], ";}")  # a statement of its own: not the body of an `if`
        # no condition on the Enhanced switches anywhere in the method before the write, not only between the lock and it (an `if (bridgeFromLive_) return false;` before the lock)
        self.assertIsNone(re.search(r"if\s*\([^)]*(bridgeFromLive_|UsesExternalHook|Active\(\))", body[:call]))
        self.assertNotIn("bridgeFromLive_ ?", body[:call])
        self.assertNotIn("UsesExternalHook", body[:call])  # (the regex above stops at the first `)`: `Instance().Active()` would slip through it)
        self.assertNotIn("Active()", body[:call])
        self.assertEqual(body[:call].count("bridgeFromLive_"), 1)  # only the copy into the sync state (`recomputeSkippedBones = bridgeFromLive_`), no variable made of it
        self.assertIn("sharedSync_.recomputeSkippedBones = bridgeFromLive_;", body[:call])
        callers = code[code.index("bool ApplyPoseFrame("): start]
        self.assertNotIn("bridgeFromLive_", callers)  # ApplyPoseFrame and TickFadeOut never look at the Enhanced switch
        self.assertIn("if (!PushPoseToSkeleton(blendedRoot, blendedQuats, lastWeight_)) {", squeeze(code))  # ApplyPoseFrame calls it as it is, unconditionally
        self.assertIn("return PushPoseToSkeleton(lastRootDelta_, lastBoneQuats_, lastWeight_);", squeeze(code))  # and TickFadeOut
        self.assertIsNone(re.search(r"(bridgeFromLive_|UsesExternalHook|Active\(\))[^;{}]*PushPoseToSkeleton\(", code[:start]))
        locked = body[:call][body[:call].rindex("EnterCriticalSection(&syncLock_);"):]
        for word in ("return", "UsesExternalHook", "Active()", "goto"):
            self.assertNotIn(word, locked)  # nothing between the lock and the write can skip it
        self.assertIsNone(re.search(r"if\s*\(\s*!?\s*bridgeFromLive_", locked))  # (the field is copied into the sync state there, that is not a condition)
        after = squeeze(body[call:])
        self.assertLess(after.index("if (applied) PublishLiveBridge();"), after.index("LeaveCriticalSection(&syncLock_);"))
        self.assertGreaterEqual(code[:start].count("PushPoseToSkeleton("), 2)  # ApplyPoseFrame and TickFadeOut both go through it

    def test_the_installer_stops_nothing_with_partial_lists_and_resumes_before_closing(self):
        text = squeeze(JOB)
        self.assertIn("if (!more && GetLastError() != ERROR_NO_MORE_FILES) complete = false;", text)  # a failure is not the end of the list
        self.assertIn("if (!complete) { // nothing is stopped for an attempt that cannot be clear", text)
        self.assertIn("if (++incompleteInARow >= 20) return false;", text)
        self.assertIn("for (int tries = 0; tries < 3 && ResumeThread(handles[index]) == static_cast<DWORD>(-1); ++tries) {", text)
        self.assertIn("if (!stuck[index]) CloseHandle(handles[index]);", text)  # a thread that could not be resumed keeps its handle
        self.assertLess(text.index("for (int tries = 0; tries < 3 && ResumeThread"), text.index("if (!stuck[index]) CloseHandle"))
        self.assertIn("flushed = FlushInstructionCache(GetCurrentProcess(), target, length) != FALSE;", text)
        self.assertIn("if (clear) { *reinterpret_cast<volatile uint16_t*>(target) = 0xFEEBu;", text)  # `jmp $` first, and only when the attempt is clear: an unlisted thread that enters the pass waits
        self.assertLess(text.index("= 0xFEEBu;"), text.index("std::memcpy(target + 2, patch + 2, length - 2u);"))
        self.assertIn("if (!clear && anyStuck) {", text)  # a thread that would not resume ends the attempts: its handle is kept
        self.assertIn("const bool restored = VirtualProtect(target, kMoved, oldProtect, &ignored) != FALSE;", text)

    def test_the_animation_end_is_published_before_the_chains_are_handed_back(self):
        host = squeeze(HOST)
        self.assertIn("u2r_pose_job::g_chainsAfterPose.store(playingNow, std::memory_order_release);", host)
        self.assertLess(host.index("g_chainsAfterPose.store(playingNow"), host.index("if (wasPlaying && !playingNow) u2r_pose_job::NoteActionStopped();"))
        self.assertIn("else if (!playingNow && GetTickCount64() < u2r_pose_job::g_releaseUntil.load(std::memory_order_relaxed)) u2r_pose_job::ReleasePhysBonesHook();", host)  # again every tick for 2.5 s

    def test_the_renderer_and_the_wheel_protections_of_the_audit_rounds_are_pinned_one_by_one(self):
        overlay = squeeze(OVERLAY)
        self.assertIn('std::snprintf(error_, sizeof(error_), "the queue changed");', overlay)  # a new queue stops the wheel: releasing would wait for the GPU on the thread that presents
        self.assertIn("if (completed == UINT64_MAX) {", overlay)  # the fence of a removed device
        self.assertIn("else if (iconTexture_) {", overlay)  # an avatar without icons drops the atlas of the last one
        self.assertIn("slot.hold.push_back(iconTexture_);", overlay)
        self.assertIn("size_t textCount = (std::min)(batches.text.size(), kMaxVertices - geometryCount - iconCount);", overlay)  # cut from the end, not dropped
        self.assertIn("targetDevice.Get() != device_.Get()", overlay)  # the back buffer of another device
        self.assertIn('Check(E_FAIL, "the back buffer belongs to another device (or its device could not be asked)");', overlay)
        self.assertIn("if (FAILED(target->GetDevice(IID_PPV_ARGS(&targetDevice))) || targetDevice.Get() != device_.Get()) {", overlay)  # a failed query stops the wheel too
        self.assertIn("if (broken_.load(std::memory_order_acquire)) return false;", squeeze(strip_comments(OVERLAY)))  # looked at again now that this thread is the only one drawing, not commented out
        self.assertIn("std::atomic<bool> broken_{false};", overlay)
        self.assertIn('failed_.load(std::memory_order_acquire) ? error_ : ""', overlay)
        skeleton = squeeze(read(LEGACY / "u2r_animator_skeleton.hpp"))
        self.assertIn("if (!U2RPoseHook::Instance().Active() && !U2RPoseHook::Instance().UsesExternalHook()) {", skeleton)  # the 1 ms thread never writes when the host hooks the pass
        host = squeeze(HOST)
        self.assertIn("} else { u2r_pose_job::SetPlayerMatrices(0u, 0u); // nothing of ours is loaded", host)  # the last address is not the player's any more
        self.assertIn("const bool wheelUsable = !usableNow || usableNow();", host)
        self.assertIn("if (!wheelUsable && !menuScript.Active()) radial.ForceShutdownCleanup(g_natives);", host)
        plugin = squeeze(PLUGIN)
        for condition in ("vtoon_live::g_m2Ready.load(std::memory_order_acquire)", "vtoon_live::g_overlayPresent.load(std::memory_order_acquire)", "vtoon_live::m2PresentHooked.load(std::memory_order_acquire)",
                          "vtoon_live::m2Main.load(std::memory_order_acquire)", "!vtoon_live::m2MainRefused.load(std::memory_order_acquire)", "u2r_radial12::Usable()"):
            self.assertIn(condition, plugin)  # the wheel is usable only with all of these (the plain pointer of the M2 is never read from the script thread)
        self.assertIn("vtoon_live::g_m2Ready.store(true, std::memory_order_release);", squeeze(strip_comments(PLUGIN)))  # not commented out

    def test_the_bones_nothing_animates_follow_the_head_in_the_enhanced(self):
        # the eyelid bones of an avatar whose blink is off are in the skip mask (PhysBones writes them) and PhysBones writes nothing for them: the eyes of the Shinano and of the
        # Miltina stood still in the air while the head moved (27/12/2026, measured: bones 402 to 405 moved 0.000 m while the head travelled 3 to 5 cm). The Airi, whose blink is on, was fine.
        apply = squeeze(read(LEGACY / "u2r_animator_apply.hpp"))
        skeleton = squeeze(read(LEGACY / "u2r_animator_skeleton.hpp"))
        self.assertIn("bool recomputeSkippedBones = false;", apply)  # the Legacy never turns it on
        self.assertIn("if (syncRef.skipBone[boneIdx] != 0u && !syncRef.recomputeSkippedBones) continue;", apply)
        self.assertIn("sharedSync_.recomputeSkippedBones = bridgeFromLive_;", skeleton)  # the same switch as the live bridge: the Enhanced only

    def test_the_cloth_reads_the_finished_pose_of_one_animation_frame(self):
        runtime = squeeze(read(VTOON / "u2r_morph_gen9_runtime.hpp"))
        self.assertIn("inline std::atomic<bool (*)(uint64_t& address, uint32_t& bones)> g_clothPoseSnapshot{nullptr};", runtime)
        self.assertIn("if (snapshotOf && snapshotOf(copy, copyBones) && copyBones == published.boneCount) pose.objectMats = copy;", runtime)
        job = squeeze(JOB)
        self.assertIn("if (!g_chainsAfterPose.load(std::memory_order_relaxed)) return false;", job)  # outside an animation the live matrices are read as before
        self.assertIn("if (playing) CopyPlayerMatrices();", job)
        self.assertIn("u2r_morph_rt::g_clothPoseSnapshot.store(&u2r_pose_job::ClothPoseSnapshot, std::memory_order_release);", squeeze(PLUGIN))

    def test_the_animator_clock_is_the_performance_counter_not_the_tick_count(self):
        host = squeeze(HOST)
        self.assertIn("QueryPerformanceCounter(&nowCounter);", host)
        self.assertNotIn("float seconds = static_cast<float>(now - last) * 0.001f;", host)  # GetTickCount64 moves in 15.6 ms steps: the runtime ran 2.35 times too fast at 144 fps

    def test_chains_return_to_the_physbones_thread_when_the_animation_stops(self):
        physbones = squeeze(read(REPO / "scripts" / "physbones_asi" / "gtav_physbones.cpp"))
        self.assertIn('extern "C" __declspec(dllexport) void U2RReleasePhysBonesHook() { InterlockedExchange64(&gtav_physbones::g_lastHookApplyMs, 0); }', physbones)
        job = squeeze(JOB)
        self.assertIn("else if (GetTickCount64() < g_releaseUntil.load(std::memory_order_relaxed)) ReleasePhysBonesHook();", job)
        self.assertIn("if (playing) g_releaseUntil.store(GetTickCount64() + 2500u, std::memory_order_relaxed);", job)
        self.assertIn('GetProcAddress(physModule, "U2RReleasePhysBonesHook")', job)

    def test_the_animation_needs_the_hook_to_follow_the_player_and_the_game_animations_are_off(self):
        animation = squeeze(ANIMATION)
        self.assertIn("u2r_pose_job::g_installed.load(std::memory_order_acquire) && gtav_vtoon::U2RPoseHook::Instance().Active() && skeleton_.ApplyPoseFrame(", animation)
        self.assertIn("if (!gameOwnsBody && vanillaFallback_.load(std::memory_order_relaxed)) wanted = ResolveVanillaEmote(runtime);", animation)
        self.assertIn("std::atomic<bool> vanillaFallback_{false};", animation)  # natives never run in the Enhanced: off by default
        self.assertIn("u2r_emote_fallback = 0", INI)
        self.assertIn('L"u2r_emote_fallback", 0,', squeeze(PLUGIN))
        self.assertIn("action.SetVanillaFallback(g_vanillaEmotes.load());", squeeze(HOST))

    def test_the_wheel_is_never_drawn_twice_nor_without_the_morph_nor_on_queues_that_may_leave(self):
        overlay = squeeze(OVERLAY)
        self.assertIn("if (busy_.exchange(true, std::memory_order_acquire)) return false;", overlay)
        self.assertIn("static constexpr UINT kSlots = 5;", overlay)
        self.assertIn("inline Renderer& g_renderer = *new Renderer;", overlay)  # never destroyed with the process
        self.assertIn("candidate->AddRef();", squeeze(LIVE_M2))
        plugin = squeeze(PLUGIN)
        self.assertIn("if (vtoon_u2r_host::g_menuOn.load() && !vtoon_live::g_m2) {", plugin)
        self.assertIn("vtoon_u2r_host::g_menuOn.store(false);", plugin)
        self.assertIn("else u2r_pose_job::SetPlayerMatrices(0u, 0u);", squeeze(HOST))

    def test_the_host_applies_the_pose_only_when_the_ini_asks_and_primes_the_hook_with_the_player(self):
        self.assertIn("u2r_pose = 1", INI)
        text = squeeze(PLUGIN)
        self.assertIn('L"u2r_pose", 1,', text)
        host = squeeze(HOST)
        self.assertIn("const bool poseOn = g_poseOn.load();", host)
        self.assertIn("if (poseOn && menuOn) Log(\"u2r host: animation pose hook: %s\", u2r_pose_job::Install().c_str());", host)  # nothing starts an animation with the menu off: the pass is not touched
        self.assertIn("u2r_pose_job::SetPlayerMatrices(shared.objectMatrices, shared.boneCount);", host)
        self.assertLess(host.index("runtime.Tick(g_natives, seconds);"), host.index("action.Tick(g_natives, seconds,"))  # the Legacy's order: runtime, driver, wheel
        self.assertLess(host.index("action.Tick(g_natives, seconds,"), host.index("radial.Tick(g_natives,"))
        self.assertIn("menuOn ? radial.CurrentTimeScale() : 1.0f", host)  # the avatar does not follow the wheel's slow motion


if __name__ == "__main__":
    unittest.main()
