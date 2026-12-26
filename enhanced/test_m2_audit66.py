"""Audit 66 of the M2 (Opus, agy, Codex): the lifetime of the pool, the duplicate key, the 64 MB backlog, the failed Signal and the cloth of an avatar that stops being active.

The behaviour itself is proved in WARP with the debug layer by `u2r_morph_runtime_test.cpp` and `u2r_pool_writer_safety_test.cpp` (tools/handoff/enhanced/morph_runtime_test.bat and
pool_writer_safety_test.bat, built on demand like the other C++ tests); these checks keep the source that those programs prove from being undone."""
from pathlib import Path
import re
import unittest

VTOON = Path(__file__).resolve().parent / "vtoon"
RUNTIME = (VTOON / "u2r_morph_gen9_runtime.hpp").read_text(encoding="utf-8")
WRITER = (VTOON / "u2r_pool_writer_gen9.hpp").read_text(encoding="utf-8")


def squeeze(text):
    return re.sub(r"\s+", " ", text)


class PoolLifetimeTest(unittest.TestCase):
    def test_target_and_pools_hold_references_and_the_writer_keeps_them_until_the_fence(self):
        self.assertIn("Microsoft::WRL::ComPtr<ID3D12Resource> pool;", WRITER)
        self.assertIn("std::vector<Microsoft::WRL::ComPtr<ID3D12Resource>> keepAlive;", WRITER)
        self.assertIn("slot.keepAlive.clear();", squeeze(WRITER))
        self.assertIn("Microsoft::WRL::ComPtr<ID3D12Resource> resource;", RUNTIME)  # the pool list, not a raw pointer released behind the slots
        self.assertIn("PoolInUseLocked(", RUNTIME)  # an evicted buffer is never one a visible mesh still writes to

    def test_mesh_that_stops_being_drawn_is_not_written_and_comes_back_whole(self):
        text = squeeze(RUNTIME)
        self.assertIn("IsSlotVisible(", text)
        self.assertIn("RequestResync(slot, 2u); // WHOLE", text)  # a returning mesh or a new address is written whole, never compared with the originals
        self.assertIn("in no buffer the plugin knows: it is not written", text)  # an address no known buffer contains drops the old target
        self.assertIn("slot.target = {};", text)

    def test_same_key_in_two_avatars_switches_off_both(self):
        text = squeeze(RUNTIME)
        self.assertIn("slots_[taken->second].usable = false;", text)
        self.assertIn("also in another avatar: neither is written", text)
        self.assertIn("if (source.bytes > kSlotBytes) {", text)  # a mesh larger than the upload slot is refused at load

    def test_backlog_holds_the_evaluation_back_and_nothing_is_thrown_away(self):
        text = squeeze(RUNTIME)
        evaluate = text[text.index("void EvaluateFrame("):text.index("void EnableCloth")] if "void EnableCloth" in text else text
        self.assertIn("if (Backlog() >= kMaxPendingBytes) {", evaluate)
        self.assertNotIn("pending_.clear(); pendingBytes_ = 0; overflowed = true;", text)  # the old drop-and-rewrite could repeat for ever when a whole rewrite passes the cap
        self.assertIn("kHardPendingBytes = 512ull << 20", text)
        self.assertIn('DisableInjection("m2: more than 512 MB of updates are waiting: injection stopped");', text)

    def test_failed_signal_keeps_the_slot_out_for_good_and_stops_the_injection(self):
        text = squeeze(WRITER)
        self.assertIn("slots_[pending_].signal = UINT64_MAX;", text)
        self.assertIn("failed_ = true;", text)
        self.assertIn("const bool closed = SUCCEEDED(slot.list->Close());", text)  # a list is never left recording
        runtime = squeeze(RUNTIME)
        self.assertIn('DisableInjection("m2: queue->Signal failed: injection stopped to protect GPU command allocators");', runtime)

    def test_avatar_that_stops_being_active_gets_its_mesh_without_cloth_once(self):
        text = squeeze(RUNTIME)
        self.assertIn("} else if (!active && avatar.clothApplied) {", text)
        self.assertIn("clothOffsets = &avatar.restCloth; clothMoved = true; avatar.clothApplied = false;", text)
        self.assertIn("if (clothOffsets) avatar.clothApplied = true;", text)

    def test_logs_do_not_grow_with_the_play_time(self):
        text = squeeze(RUNTIME)
        self.assertIn('if (perfLog_.load(std::memory_order_relaxed)) Say("m2 perf:', text)  # the line every 600 frames is behind `m2_perf = 1`
        self.assertIn("if (why != clothWhy_) {", text)  # the cloth reason is said when it changes, not every five seconds
        asi = (VTOON / "vtoon_asi.cpp").read_text(encoding="utf-8")
        self.assertIn('L"m2_perf", 0,', asi)
        ini = (Path(__file__).resolve().parent / "asi" / "VToonTrace.ini").read_text(encoding="utf-8")
        for key in ("m2_morph = 0", "m2_cloth = 1", "m2_perf = 0", "crash_report = 1"):
            self.assertIn(key, ini)

    def test_the_cpp_programs_exist_and_have_batch_each(self):
        for name in ("u2r_morph_runtime_test.cpp", "u2r_pool_writer_safety_test.cpp"):
            self.assertTrue((VTOON / name).is_file(), name)
        handoff = Path(__file__).resolve().parents[2] / "tools" / "handoff" / "enhanced"
        if handoff.is_dir():  # the batches live outside the repository
            for name in ("morph_runtime_test.bat", "pool_writer_safety_test.bat"):
                self.assertTrue((handoff / name).is_file(), name)


if __name__ == "__main__":
    unittest.main()
