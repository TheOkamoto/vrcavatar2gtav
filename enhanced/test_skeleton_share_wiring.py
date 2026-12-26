"""GTAVPhysBones.asi publishes the skeleton of the player ped for the cloth of VToonTrace.asi, and changes nothing else."""

from pathlib import Path
import re
import unittest

REPO = Path(__file__).resolve().parent.parent
PHYSBONES = (REPO / "scripts" / "physbones_asi" / "gtav_physbones.cpp").read_text(encoding="utf-8")
SHARE = (REPO / "scripts" / "physbones_asi" / "u2r_skeleton_share.hpp").read_text(encoding="utf-8")
RUNTIME = (REPO / "enhanced" / "vtoon" / "u2r_morph_gen9_runtime.hpp").read_text(encoding="utf-8")


def squeeze(text):
    return re.sub(r"\s+", " ", text)


class PublishTest(unittest.TestCase):
    def test_physbones_publishes_only_for_the_player_ped_right_after_its_view_update(self):
        text = squeeze(PHYSBONES)
        self.assertIn('#include "u2r_skeleton_share.hpp"', text)
        marker = "if (slot.pedHandle == playerPedHandle) { viewCamOnScreen = UpdateFirstPersonView(slot, entMtx);"
        self.assertIn(marker, text)
        block = text[text.index(marker):]
        block = block[:block.index("if (nextSyncList.slotCount")]
        self.assertIn("skeletonShare.Publish(slot.modelHash, slot.skel.numBones,", block)
        self.assertIn("reinterpret_cast<uint64_t>(slot.skel.objectMatrices)", block)
        self.assertIn("reinterpret_cast<uint64_t>(slot.skel.parentEntityMtx)", block)
        self.assertEqual(text.count("skeletonShare.Publish("), 1)

    def test_the_block_is_the_contract_between_the_two_plugins(self):
        self.assertIn("static_assert(sizeof(Block) == 48", SHARE)
        self.assertIn('L"Local\\\\VRC2GTAV_PedSkeleton_"', SHARE)
        self.assertIn("kMaxBones = 1024", SHARE)

    def test_cloth_reads_the_block_first_and_keeps_the_legacy_locator_as_fallback(self):
        text = squeeze(RUNTIME)
        self.assertIn('#include "../../scripts/physbones_asi/u2r_skeleton_share.hpp"', text)
        self.assertIn("share_.Read(published, GetTickCount64())", text)
        self.assertLess(text.index("published.model == context.model"), text.index("else if (context.fallbackValid)"))  # the block first, the Legacy locator only as the fallback
        self.assertIn("skeleton_.LocatePedSkeleton(natives, context.ped,", text)  # the locator needs natives: it runs on the script thread

    def test_cloth_step_uses_the_high_resolution_counter_not_the_coarse_tick_count(self):
        text = squeeze(RUNTIME)
        present = text[text.index("void OnPresent() {"):text.index("void EnableCloth(")]
        self.assertIn("QueryPerformanceCounter(&counter);", present)
        self.assertIn("FeedCloth(avatar, local_.cloth, clothOffsets, counter.QuadPart, static_cast<double>(frequency.QuadPart))", present)
        feed = text[text.index("bool FeedCloth("):text.index("static std::string ReadFile(")]
        self.assertIn("avatar.cloth.Advance(avatar.set.cloths, hidden, context.model, pose, ticks, ticksPerSecond,", feed)
        self.assertNotIn("GetTickCount64(), 1000.0", feed)  # a 15.6 ms clock made the cloth step irregular at 144 frames per second

    def test_evaluation_and_cloth_step_run_once_per_presented_frame_not_on_the_script_thread(self):
        text = squeeze(RUNTIME)
        asi = squeeze((REPO / "enhanced" / "vtoon" / "vtoon_asi.cpp").read_text(encoding="utf-8"))
        self.assertIn("void Publish(const std::string& activePed", text)
        self.assertIn("void OnPresent() {", text)
        publish = text[text.index("void Publish("):text.index("void SetPresentDriven")]
        self.assertNotIn("Evaluate(", publish)  # the script thread evaluates nothing when the present callback is there
        self.assertIn("if (!presentDriven_.load()) OnPresent();", publish)
        self.assertIn('GetProcAddress(shv, "?presentCallbackRegister@@YAXP6AXPEAX@Z@Z")', asi)
        self.assertIn("m2Runtime.SetPresentDriven(true);", asi)
        self.assertIn("m2Runtime.Publish(ped, values, natives)", asi)

    def test_script_thread_takes_over_when_the_present_callback_never_fires(self):
        text = squeeze(RUNTIME)
        publish = text[text.index("void Publish("):text.index("void SetPresentDriven")]
        self.assertIn("presentCalls_.load() == 0 && published_ >= 240", publish)  # about two seconds of frames without one present call
        self.assertIn("presentDriven_.store(false);", publish)
        self.assertIn("if (!presentDriven_.load()) OnPresent();", publish)
        self.assertIn("presentCalls_.fetch_add(1);", text[text.index("void OnPresent() {"):])

    def test_own_present_hook_drives_the_frame_step_with_the_other_drivers_as_fallbacks(self):
        live = squeeze((REPO / "enhanced" / "vtoon" / "vtoon_live_m2.hpp").read_text(encoding="utf-8") + (REPO / "enhanced" / "vtoon" / "vtoon_live.hpp").read_text(encoding="utf-8"))
        text = squeeze(RUNTIME)
        self.assertIn("presentSlot.Attach(chain.Get(), 8, M2Present, originalM2Present)", live)
        self.assertIn("present1Slot.Attach(chain.Get(), 22, M2Present1, originalM2Present1)", live)
        self.assertIn("const bool counted = g_m2 && !(flags & DXGI_PRESENT_TEST) && IsGameSwapChain(chain); if (counted) m2GameThread.store(GetCurrentThreadId(), std::memory_order_relaxed); if (counted) g_m2->OnPresentHook();", live)
        self.assertIn("m2PresentHooked.store(AttachM2Present(dummyQueue.Get(), methods[20], methods[21]), std::memory_order_release);", live)
        hook = text[text.index("void OnPresentHook() {"):text.index("// ---- once per presented frame")]
        self.assertIn("if (!presentDriven_.load()) return;", hook)  # the watchdog can still hand the work back to the script thread
        self.assertIn("* 1000 < frequency.QuadPart * 2", hook)  # two presents within 2 ms are one frame
        self.assertIn("EvaluateFrame();", hook)

    def test_only_one_thread_evaluates_each_frame_at_one_time(self):
        # the game crashed at its start (heap corruption, 3 times in about 35 starts on 26/12/2026) while the avatars were evaluated from the presents of the loading
        # screen: two threads inside the evaluation write the same vectors. Both entries take the mutex with try_lock (a busy one leaves) and count who left.
        text = squeeze(RUNTIME)
        hook = text[text.index("void OnPresentHook() {"):text.index("// ---- once per presented frame")]
        entry = text[text.index("void OnPresent() {"):text.index("void EvaluateFrame() {")]
        for body in (hook, entry):
            self.assertIn("std::unique_lock<std::mutex> turn(presentMutex_, std::try_to_lock);", body)
            self.assertIn("if (!turn.owns_lock()) {", body)
            self.assertIn("presentContended_.fetch_add(1, std::memory_order_relaxed);", body)
        frame = text[text.index("void EvaluateFrame() {"):]
        self.assertNotIn("presentMutex_", frame[:frame.index("public:")])  # the body does not lock again: the caller holds the mutex
        self.assertIn("presents found another thread inside the evaluation and left", text)
        # the one thing the hook keeps outside the body is the two-millisecond rule, and it too runs under the mutex
        self.assertLess(hook.index("presentMutex_"), hook.index("lastHookQpc_ = counter.QuadPart;"))

    def test_physbones_gets_no_other_new_lines_than_the_include_and_the_publication(self):
        text = squeeze(PHYSBONES)
        for fragment in ("u2r_share::", "skeletonShare"):
            self.assertGreaterEqual(text.count(fragment), 1)
        self.assertNotIn("u2r_share::Share share_", text)  # no reader inside PhysBones


if __name__ == "__main__":
    unittest.main()
