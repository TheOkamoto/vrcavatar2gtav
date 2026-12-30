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
        self.assertIn("} else if (!active && (avatar.clothApplied || avatar.clothStarted)) {", text)
        self.assertIn("clothOffsets = &avatar.restCloth; clothMoved = true; avatar.clothApplied = false; }", text)
        self.assertIn("if (clothOffsets) avatar.clothApplied = true;", text)

    def test_logs_do_not_grow_with_the_play_time(self):
        text = squeeze(RUNTIME)
        self.assertIn('if (perfLog_.load(std::memory_order_relaxed)) Say("m2 perf:', text)  # the line every 600 frames is behind `m2_perf = 1`
        self.assertIn("if (why != clothWhy_) {", text)  # the cloth reason is said when it changes, not every five seconds
        asi = (VTOON / "vtoon_asi.cpp").read_text(encoding="utf-8")
        self.assertIn('L"m2_perf", 0,', asi)
        ini = (Path(__file__).resolve().parent / "asi" / "VToonTrace.ini").read_text(encoding="utf-8")
        for key in ("m2_morph = 1", "m2_cloth = 1", "m2_perf = 0", "crash_report = 1"):
            self.assertIn(key, ini)

    def test_round_two_mesh_is_gone_by_time_too_and_binds_in_the_right_order(self):
        text = squeeze(RUNTIME)
        self.assertIn("kGoneMillis = 100;", text)  # frame generation presents a drawn frame several times (Opus 4)
        self.assertIn("bool SlotVisible(const Slot& slot, uint64_t frameStamp) const {", text)
        bind = text[text.index("slot.address.store(address, std::memory_order_release);"):text.index("foundPoolAddress = pool.address;")]
        self.assertLess(bind.index("slot.generation.fetch_add(1u"), bind.index("RequestResync(slot, 2u);"))  # the generation first: who reads the request reads it too (agy 1)
        self.assertIn("const bool takeRequest = slot.usable && genBefore != 0u && SlotWritable(slot, frameStamp);", text)  # no request is taken before the mesh is bound and written to
        self.assertLess(text.index("slot.resync.exchange(0u, std::memory_order_acq_rel) : 0u;"), text.index("avatar.evalGenerations[mesh] = resyncMode == 2u ? slot.generation.load("))  # a whole rewrite is stamped with the generation read after the request (agy 6, round 4 agy 2)
        self.assertIn("slot.address.store(0u, std::memory_order_release);", text)  # an address no buffer contains is looked up again on the next draw (agy 2)
        self.assertIn("announce = slot.saidAddress != address || slot.saidBound != bound;", text)  # one log line per address, not one per return (Opus 2)

    def test_round_two_only_buffers_nobody_else_holds_are_evicted(self):
        text = squeeze(RUNTIME)
        self.assertIn("static bool OnlyOurs(ID3D12Resource* resource) { resource->AddRef(); return resource->Release() == 1u; }", text)
        self.assertIn("(pass == 1 || !pools_[index].hosted)", text)  # first the pool that never held an avatar mesh

    def test_round_two_failures_of_the_writer_and_refused_queue_stop_the_injection(self):
        runtime = squeeze(RUNTIME)
        writer = squeeze(WRITER)
        self.assertIn("failed_ = true; // a slot that cannot be reset", writer)
        self.assertIn("if (!closed) failed_ = true;", writer)
        self.assertIn("if (!same) DisableInjection(nullptr);", runtime)
        self.assertIn("MirrorCarry(); // before pendingBytes_ goes to 0", runtime)  # Backlog() never reads less than what waits
        self.assertIn("if (data.size() + got > kMaxFileBytes) {", runtime)

    def test_round_two_the_window_of_the_game_is_read_without_sending_message(self):
        live = squeeze((VTOON / "vtoon_live_m2.hpp").read_text(encoding="utf-8"))
        self.assertNotIn("GetWindowTextW(window", live)  # it sends WM_GETTEXT to the thread of the window, from inside the present of the game
        self.assertIn("InternalGetWindowText(window, text, 96)", live)
        self.assertIn('!wcscmp(text, L"sgaWindow")', live)
        # no unsynchronised global: the runtime is read once into a local (it is wired while the game runs) and only its own device is compared; before it is there the early recorder compares its own atomic
        self.assertIn("u2r_morph_rt::Runtime* const m2 = g_m2;", live)
        self.assertIn("if (m2->MatchesDevice(device)) {", live)
        self.assertIn("ID3D12Device* const early = m2EarlyDevice.load(std::memory_order_acquire);", live)
        self.assertIn("if (early && device != early) return;", live)
        self.assertIn("attached = present || present1;", live)
        host = squeeze((VTOON / "u2r_host_gen9.hpp").read_text(encoding="utf-8"))
        self.assertIn("if (frameHook) {", host)  # also with no avatar of ours loaded

    def test_round_three_writing_has_its_own_shorter_window_and_needs_bound_mesh(self):
        text = squeeze(RUNTIME)
        self.assertIn("kWriteMillis = 50;", text)
        self.assertIn("bool SlotWritable(const Slot& slot, uint64_t frameStamp) const { if (slot.address.load(std::memory_order_acquire) == 0u) return false;", text)
        self.assertIn("static bool Within(uint64_t now, uint64_t then, uint64_t window) { return now < then || now - then <= window; }", text)  # the clock subtraction never wraps
        self.assertNotIn("GetTickCount64() - slot.seenTick", text)
        for writing in ("if (!SlotWritable(slot, frameStamp)) { // the host believes it wrote this", "slots_[index].usable && SlotWritable(slots_[index], frameStamp);"):
            self.assertIn(writing, text)  # what is written and what is evaluated use the writing window, the binding keeps the long one
        self.assertIn("announce = slot.saidAddress != address || slot.saidBound != bound;", text)  # said again when an unknown address becomes a bound one

    def test_round_three_early_mark_claims_only_names_that_are_not_in_the_folder_yet(self):
        sync = squeeze((Path(__file__).resolve().parent / "runtime_sync.py").read_text(encoding="utf-8"))
        self.assertIn("fresh = {name for name in files if name not in old and not (target / name).exists()}", sync)
        self.assertIn("write_mark({**{name: old_digests.get(name) for name in old}, **{name: new_digests[name] for name in fresh}}, {**{name: value for name, value in state.pending.items() if name in old}, **changing})", sync)

    def test_round_four_update_dropped_because_the_mesh_is_not_written_to_asks_for_the_whole_image(self):
        text = squeeze(RUNTIME)
        self.assertIn("if (!SlotWritable(slot, frameStamp)) { // the host believes it wrote this", text)
        self.assertIn("if (slot.address.load(std::memory_order_acquire) != 0u) RequestResync(slot, 2u);", text)  # EvaluateFrame
        self.assertIn("if (bound[mesh]) RequestResync(slots_[mesh], 2u);", text)  # Inject: the window between writing (50 ms) and binding (100 ms) lost updates for good (Opus 1, agy 1)

    def test_final_round_overlapping_bindings_and_coming_back_after_the_writing_window(self):
        text = squeeze(RUNTIME)
        self.assertIn("slots_.back().rangeBytes = key.bytes;", text)
        self.assertIn("if (otherStart < offset + bytes && offset < otherEnd) {", text)  # a mesh whose bytes another mesh now holds stops writing there (Codex 4)
        self.assertIn("released.push_back(std::move(other.target.pool));", text)
        self.assertIn("Within(nowTick, previousTick, kWriteMillis)));", text)  # back after the WRITING window: the whole image even with no update dropped

    def test_final_round_queue_candidate_is_only_used_while_executing_now(self):
        live = squeeze((VTOON / "vtoon_live_m2.hpp").read_text(encoding="utf-8"))
        self.assertIn("if (gameQueue && queue == gameQueue) {", live)  # the queue the swap chain gave may be gone: it is trusted when it runs a list now (Codex 5)
        # the count of executed lists has no authority any more (audit round 3b: Codex #4): it only names its leader in the log, and nothing is injected without a positive identification
        choose = live[live.index("inline void ChooseMainQueue"):live.index("inline void STDMETHODCALLTYPE M2Execute")]
        self.assertNotIn('settle(m2Seen[best]', choose)
        self.assertNotIn("the count of executed lists\")", choose)
        self.assertIn("nothing identified the queue of the game: no main queue, nothing is injected", choose)
        self.assertIn("m2MainRefused.store(true, std::memory_order_release);", choose[choose.index("nothing identified the queue"):])

    def test_confirmation_mesh_that_is_not_written_still_frees_the_bytes_where_the_mesh_is_drawn(self):
        text = squeeze(RUNTIME)
        self.assertIn("if (slot.address.exchange(address, std::memory_order_relaxed) != address) ReleaseRange(address, bytes);", text)  # Codex 4: an ambiguous mesh over a bound one
        self.assertIn("UnbindOverlappingLocked(pool.resource.Get(), foundOffset, bytes, found->second, overlapped);", text)
        self.assertIn("byKey_[key] = slots_.size(); // still known by its key", text)  # a mesh too large for the upload slot is known too

    def test_confirmation_list_recorded_before_the_rebind_is_not_executed(self):
        text = squeeze(RUNTIME)
        self.assertIn("slots_[mesh].generation.load(std::memory_order_acquire) != generations[mesh]", text)  # Codex 5: the copy chosen before the rebind
        self.assertEqual(text.count("writer_.Abandon();"), 2)  # when Inject finds a target rebound while it recorded, and when a bind cancelled the list in flight
        self.assertIn("void Abandon() {", squeeze(WRITER))

    def test_confirmation_swap_chain_queue_gets_time_before_another_direct_queue_may_win(self):
        live = squeeze((VTOON / "vtoon_live_m2.hpp").read_text(encoding="utf-8"))
        self.assertIn("} else if (gameQueue && m2SwapWaits++ < 600u) {", live)  # Codex 6, Opus 3

    def test_confirmation_cloth_of_the_avatar_that_stops_being_active_is_restarted(self):
        text = squeeze(RUNTIME)
        self.assertEqual(text.count("avatar.cloth.Advance(avatar.set.cloths, std::vector<char>(), avatar.model, gtav_vtoon::U2RClothPose{}, 0, 1.0, avatar.set.vertexCount);"), 2)  # agy 4: the avatar that is drawn and the one that is not

    def test_confirmation_shared_code_changes_do_not_change_the_legacy(self):
        root = Path(__file__).resolve().parents[1]
        animator = (root / "scripts" / "vtoon_asi" / "u2r" / "u2r_animator_runtime.hpp").read_text(encoding="utf-8")
        self.assertIn("void Initialize(HMODULE ownModule, bool loadLegacyMorphs = true) {", animator)  # the default keeps what the Legacy does
        self.assertIn("if (loadLegacyMorphs) U2RMorphRuntime::Instance().StartLoading(gameRootDir_);", animator)
        host = (VTOON / "u2r_host_gen9.hpp").read_text(encoding="utf-8")
        self.assertIn("runtime.Initialize(g_self, false);", host)  # the Enhanced reads the morph files in its own runtime (agy 7)
        physbones = (root / "scripts" / "physbones_asi" / "gtav_physbones.cpp").read_text(encoding="utf-8")
        self.assertIn("g_skeletonShare.Clear(GetTickCount64());", physbones)  # agy 13, Codex 16: nothing stale stays published
        self.assertEqual(physbones.count("ClearSkeletonShare();"), 2)  # the two calls: no ped at all, and the matrix of the player is gone

    def test_final_batch_unwritten_mesh_forgets_its_address_and_binds_wait_for_the_list_in_flight(self):
        text = squeeze(RUNTIME)
        self.assertIn("ForgetUnwrittenOverlappingLocked(address, bytes, found->second);", text)  # Codex 2, Opus 3
        self.assertIn("slots_.back().rangeBytes = key.bytes; // known by its key and its size", text)
        self.assertEqual(text.count("WaitForSubmission(hold);"), 2)  # the bind of OnDraw and ReleaseRange (Codex 3)
        self.assertIn("listState_.store(kListInFlight, std::memory_order_release);", text)
        self.assertIn("listState_.store(kListIdle, std::memory_order_release);", text)

    def test_third_round_the_bind_that_runs_out_of_time_cancels_the_list_and_the_submitter_claims_first(self):
        text = squeeze(RUNTIME)
        self.assertIn("if (listState_.compare_exchange_strong(expected, kListCancelled, std::memory_order_acq_rel)) return;", text)  # Codex 1: the deadline cancels, it does not go on beside the list
        self.assertIn("bool ClaimSubmission() {", text)
        self.assertIn("void Cancelled() {", text)
        live = squeeze((VTOON / "vtoon_live_m2.hpp").read_text(encoding="utf-8"))
        self.assertIn("if (g_m2->ClaimSubmission()) {", live)
        self.assertIn("} else { g_m2->Cancelled();", live)

    def test_third_round_pool_pushed_out_at_the_hard_limit_takes_its_bound_meshes_along(self):
        text = squeeze(RUNTIME)
        self.assertIn("for (Slot& slot : slots_) { // the meshes bound in the pool that goes lose their target", text)  # Codex 5

    def test_final_batch_cloth_restarts_when_the_avatar_stops_being_active_even_if_not_drawn(self):
        text = squeeze(RUNTIME)
        self.assertIn("if (avatar.clothStarted && avatar.ped != local_.activePed) {", text)  # Codex 7
        self.assertIn("avatar.clothStarted = true;", text)

    def test_final_batch_log_of_the_host_is_one_per_game_start_and_has_the_ceiling(self):
        host = (VTOON / "u2r_host_gen9.hpp").read_text(encoding="utf-8")
        self.assertIn('_wfopen_s(&fresh, logPath.c_str(), L"w")', host)  # Opus 2
        self.assertIn("logged < kMaxLayerLines", host)

    def test_final_batch_missing_script_hook_is_said_in_the_log(self):
        asi = (VTOON / "vtoon_asi.cpp").read_text(encoding="utf-8")
        self.assertIn("ScriptHookV.dll was not found: the animator host (u2r_host) and the M2 do not start", asi)  # Codex 9

    def test_final_batch_player_skeleton_block_is_cleared_when_the_frame_did_not_publish(self):
        physbones = (Path(__file__).resolve().parents[1] / "scripts" / "physbones_asi" / "gtav_physbones.cpp").read_text(encoding="utf-8")
        self.assertIn("if (!playerPublished) ClearSkeletonShare();", physbones)  # Opus 7, Codex 6
        self.assertIn("playerPublished = true;", physbones)

    def test_the_cpp_programs_exist_and_have_batch_each(self):
        for name in ("u2r_morph_runtime_test.cpp", "u2r_pool_writer_safety_test.cpp"):
            self.assertTrue((VTOON / name).is_file(), name)
        handoff = Path(__file__).resolve().parents[2] / "tools" / "handoff" / "enhanced"
        if handoff.is_dir():  # the batches live outside the repository
            for name in ("morph_runtime_test.bat", "pool_writer_safety_test.bat"):
                self.assertTrue((handoff / name).is_file(), name)


if __name__ == "__main__":
    unittest.main()
