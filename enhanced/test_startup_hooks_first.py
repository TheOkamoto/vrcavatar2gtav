"""The hooks of D3D12 go in BEFORE the plugin reads its files (29/12/2026).

The Enhanced lives on a 5400 rpm disk on purpose (the code is tested against a slow disk). `RunBody` used to read about 2 GB (the M2 of 28 avatars and 625 MB of VToonTrace_*.bin) and only then
install its hooks; with a cold file cache that took more than the game needs to create its ~7000 pipelines, and the plugin stayed blind for the whole session (cached=0, roots=3, alpha=0: no
VToon, no M2 vertices, sometimes a load that stalled). The order now is: device, buffers of the light transfer (GPU only), hooks, THEN the files, THEN the gate g_assetsReady, THEN the M2.
These tests read the text of the sources: the order is what protects the start of the game."""

from pathlib import Path
import re
import unittest

REPO = Path(__file__).resolve().parent.parent
VTOON = REPO / "enhanced" / "vtoon"
ASI = (VTOON / "vtoon_asi.cpp").read_text(encoding="utf-8")
LIVE = (VTOON / "vtoon_live.hpp").read_text(encoding="utf-8")
LIVE_M2 = (VTOON / "vtoon_live_m2.hpp").read_text(encoding="utf-8")
DEFERRED = (VTOON / "vtoon_deferred_draw.hpp").read_text(encoding="utf-8")
GEN9 = (VTOON / "vtoon_gen9.hpp").read_text(encoding="utf-8")
FUR = (VTOON / "vtoon_fur_draw.hpp").read_text(encoding="utf-8")

BODY = ASI[ASI.index("DWORD WINAPI RunBody(void* module) {"):]


def span_of(text, opening):
    """The text of a lambda (or block) that starts at `opening`, up to its matching closing brace."""
    start = text.index(opening)
    depth = 0
    for position in range(text.index("{", start), len(text)):
        if text[position] == "{":
            depth += 1
        elif text[position] == "}":
            depth -= 1
            if depth == 0:
                return start, position
    raise AssertionError("unbalanced braces after " + opening)


class HooksFirstTest(unittest.TestCase):
    def test_the_hooks_are_installed_before_the_files_are_read(self):
        start = BODY.index("Start(device.Get(), true, true)")
        self.assertLess(start, BODY.index("if (!loadAssets()) {"))
        self.assertLess(start, BODY.index("wireM2();"))

    def test_the_load_and_the_wiring_are_called_only_after_the_hooks(self):
        start = BODY.index("Start(device.Get(), true, true)")
        self.assertEqual(1, BODY.count("loadAssets()"))
        self.assertGreater(BODY.index("loadAssets()"), start)
        for call in re.finditer(r"wireM2\(\);", BODY):
            self.assertGreater(call.start(), start, "the M2 would be loaded before the hooks")

    def test_the_files_of_the_plugin_are_read_only_inside_the_load_lambda(self):
        first, last = span_of(BODY, "auto loadAssets = [&]() -> bool {")
        calls = [match.start() for match in re.finditer(r"ReadSidecar\(", BODY)]
        self.assertTrue(calls)
        for call in calls:
            self.assertTrue(first < call < last, "ReadSidecar outside loadAssets: the files would delay the hooks again")

    def test_the_m2_is_loaded_only_inside_the_wiring_lambda_that_runs_after_the_hooks(self):
        first, last = span_of(BODY, "auto wireM2 = [&]() {")
        calls = [match.start() for match in re.finditer(r"m2Runtime\.Load\(", BODY)]
        self.assertEqual(1, len(calls))
        self.assertTrue(first < calls[0] < last)
        self.assertGreater(first, BODY.index("auto loadAssets"))

    def test_the_buffers_the_rtv_hook_needs_are_made_before_the_hooks_and_need_no_file(self):
        self.assertLess(BODY.index("vtoon_gen9::InitTransferBuffers("), BODY.index("Start(device.Get(), true, true)"))
        self.assertLess(BODY.index("vtoon_gen9::InitTransferBuffers("), BODY.index("auto loadAssets"))

    def test_the_gate_opens_after_the_files_are_in_the_gpu_and_before_the_m2_is_wired(self):
        opened = BODY.index("vtoon_gen9::g_assetsReady.store(true, std::memory_order_release);")
        self.assertGreater(opened, BODY.index("if (!loadAssets()) {"))
        self.assertLess(opened, BODY.index("        wireM2();"))

    def test_refused_files_leave_the_hooks_inert(self):
        refused = BODY[BODY.index("if (!loadAssets()) {"):BODY.index("vtoon_gen9::g_assetsReady.store(true")]
        self.assertIn("vtoon_live::enabled.store(false);", refused)
        self.assertIn("return 0;", refused)

    def test_the_draw_hooks_leave_the_game_alone_until_the_gate_is_open(self):
        self.assertIn("inline std::atomic<bool> g_assetsReady{false};", GEN9)
        forward = LIVE[LIVE.index("preview = PreviewFor(info, indices, instances);"):]
        forward = forward[:forward.index("missedTables.fetch_add")]
        self.assertIn("vtoon_gen9::g_assetsReady.load(std::memory_order_acquire)", forward)
        self.assertIn("vtoon_gen9::g_assetsReady.load(std::memory_order_acquire)", DEFERRED[:DEFERRED.index("DeferredPreviewFor(*curD)")])

    def test_the_slow_disk_switch_waits_after_the_hooks(self):
        self.assertGreater(BODY.index('L"startup_load_delay_ms"'), BODY.index("Start(device.Get(), true, true)"))
        self.assertLess(BODY.index('L"startup_load_delay_ms"'), BODY.index("if (!loadAssets()) {"))


class EarlyPoolsTest(unittest.TestCase):
    """The vertex pool of the game is created in the first seconds: the M2 must not lose it because its files are read later."""

    def test_start_keeps_the_pools_when_the_m2_is_not_there_yet(self):
        start = LIVE[LIVE.index("inline bool Start(Device* device"):]
        self.assertIn("else if (m2EarlyWanted.load(std::memory_order_acquire)) {", start)
        self.assertIn("m2EarlyOpen = true;", start)
        self.assertIn("methods[18].Attach(device, 27, M2Committed, originalM2Committed);", start)

    def test_the_hook_records_candidate_pools_while_the_runtime_is_missing(self):
        hook = LIVE_M2[LIVE_M2.index("inline HRESULT STDMETHODCALLTYPE M2Committed("):]
        hook = hook[:hook.index("return hr;\n}")]
        self.assertIn("if (!m2) {", hook)
        self.assertIn("RecordEarlyPool(device, *result, desc->Width);", hook)
        self.assertIn("u2r_morph_rt::Runtime* const m2 = g_m2;", hook)

    def test_the_pools_reach_the_runtime_once_wired_and_none_is_lost_between(self):
        record = LIVE_M2[LIVE_M2.index("inline void RecordEarlyPool("):LIVE_M2.index("struct EarlyPoolReport {")]
        self.assertIn("forward = !m2EarlyOpen;", record)  # handed over meanwhile: straight to the runtime, outside the lock
        self.assertIn("if (forward && g_m2 && g_m2->MatchesDevice(device)) g_m2->OnResource(resource, width", record)
        self.assertIn("g_m2->OnResource(resource, width", record)
        handover = LIVE_M2[LIVE_M2.index("inline EarlyPoolReport TakeEarlyPools(bool hand) {"):LIVE_M2.index("inline HRESULT STDMETHODCALLTYPE M2Committed(")]
        self.assertIn("m2EarlyOpen = false;", handover)
        self.assertIn("moved.swap(m2EarlyPools);", handover)
        self.assertIn("g_m2->OnResource(entry.first.Get(), entry.second", handover)
        self.assertIn("inline EarlyPoolReport HandOverEarlyPools() { return TakeEarlyPools(true); }", handover)
        wired = BODY[BODY.index("vtoon_live::StartM2(device.Get());"):]
        self.assertLess(wired.index("vtoon_live::StartM2(device.Get());"), wired.index("vtoon_live::HandOverEarlyPools();"))

    def test_the_runtime_knows_the_device_before_publication(self):
        wiring = BODY[BODY.index("auto wireM2 = [&]() {"):]
        self.assertLess(wiring.index("m2Runtime.SetDevice(device.Get());"), wiring.index("vtoon_live::g_m2 = &m2Runtime;"))

    def test_the_morph_runtime_asks_for_the_pools_only_when_wired(self):
        self.assertIn('vtoon_live::m2EarlyWanted.store(GetPrivateProfileIntW(L"Global", L"m2_morph", 1,', BODY)
        self.assertIn("&& hostRegistered, std::memory_order_release);", BODY)
        self.assertLess(BODY.index("vtoon_live::m2EarlyWanted.store("), BODY.index("Start(device.Get(), true, true)"))

    def test_the_queue_and_present_hooks_of_the_morph_runtime_come_after_its_load(self):
        self.assertIn("inline void StartM2(Device* device) {", LIVE)
        body = LIVE[LIVE.index("inline void StartM2(Device* device) {"):LIVE.index("inline bool Start(Device* device")]
        self.assertIn("g_m2->SetDevice(device);", body)
        self.assertIn("if (!methods[18].address) methods[18].Attach(device, 27, M2Committed, originalM2Committed);", body)  # not attached twice: the second time it would hook itself
        self.assertIn("methods[19].Attach(dummyQueue.Get(), 10, M2Execute, originalM2Execute)", body)


class AuditSixtyEightTest(unittest.TestCase):
    """What the audit 68 found in the first version of the reorder (Opus): each one is a way the hooks-first order can lose something."""

    def test_the_fur_pipelines_are_built_until_the_files_are_known(self):
        self.assertIn("(vtoon_gen9::g_assetsReady.load(std::memory_order_acquire) && !vtoon_gen9::furBankMask.load())", FUR)
        self.assertNotIn("p.lossy || !vtoon_gen9::furBankMask.load()", FUR)

    def test_the_runtime_pointer_is_published_with_release_and_read_with_acquire(self):
        self.assertIn("inline M2Pointer g_m2;", LIVE)
        self.assertIn("std::atomic<u2r_morph_rt::Runtime*> value{nullptr};", LIVE)
        self.assertIn("value.store(runtime, std::memory_order_release);", LIVE)
        self.assertIn("return value.load(std::memory_order_acquire);", LIVE)

    def test_every_way_out_without_the_morph_runtime_closes_the_collection(self):
        refused = BODY[BODY.index("if (!loadAssets()) {"):BODY.index("vtoon_gen9::g_assetsReady.store(true")]
        self.assertIn("vtoon_live::CloseEarlyPools();", refused)
        wiring = BODY[BODY.index("auto wireM2 = [&]() {"):]
        self.assertRegex(wiring, r"else \{\s*vtoon_live::CloseEarlyPools\(\);")
        thrown = BODY[BODY.index("DWORD WINAPI Run(void* module) {"):]
        self.assertRegex(thrown, r"catch \(\.\.\.\) \{[^}]*vtoon_live::CloseEarlyPools\(\);")
        self.assertIn("vtoon_live::enabled.store(false);", thrown)

    def test_the_collection_drops_the_buffers_the_game_released(self):
        record = LIVE_M2[LIVE_M2.index("inline void RecordEarlyPool("):LIVE_M2.index("struct EarlyPoolReport {")]
        self.assertIn("if (EarlyPoolOnlyOurs(m2EarlyPools[index].first.Get())) {", record)
        self.assertLess(record.index("EarlyPoolOnlyOurs("), record.index("if (m2EarlyPools.size() >= kM2EarlyMax) {"))
        take = LIVE_M2[LIVE_M2.index("inline EarlyPoolReport TakeEarlyPools(bool hand) {"):LIVE_M2.index("inline EarlyPoolReport HandOverEarlyPools()")]
        self.assertIn("if (hand && g_m2 && !EarlyPoolOnlyOurs(entry.first.Get())) {", take)
        self.assertIn("entry.first.Reset();", take)

    def test_the_morph_hooks_are_attached_only_when_the_hooks_went_in(self):
        self.assertIn("bool hooksIn = false;", BODY)
        self.assertIn("Start(device.Get(), true, true)) {\n        hooksIn = true;", BODY.replace("\r\n", "\n"))
        self.assertIn("if (vtoon_live::g_m2 && device && hooksIn) {", BODY)

    def test_the_frame_hook_is_set_after_the_hooks_and_the_watchdog_ignores_the_pending_attach(self):
        wiring = BODY[BODY.index("auto wireM2 = [&]() {"):]
        self.assertEqual(1, wiring.count("vtoon_u2r_host::g_frameHook = "))
        self.assertLess(wiring.index("m2Runtime.WatchPresentAttach(&vtoon_live::m2PresentAttachDone);"), wiring.index("vtoon_live::StartM2(device.Get());"))
        self.assertLess(wiring.index("vtoon_live::StartM2(device.Get());"), wiring.index("vtoon_u2r_host::g_frameHook = "))
        self.assertLess(wiring.index("vtoon_live::StartM2(device.Get());"), wiring.index("vtoon_live::g_m2Ready.store(true, std::memory_order_release);"))
        self.assertNotIn("Sleep(100)", wiring)  # no fixed wait on the init thread: the runtime does not count the frames while the attach is pending
        runtime = (VTOON / "u2r_morph_gen9_runtime.hpp").read_text(encoding="utf-8")
        self.assertIn("void WatchPresentAttach(const std::atomic<bool>* done) { presentAttachDone_.store(done, std::memory_order_release); }", runtime)
        self.assertIn("if (presentDriven_.load() && (!attachDone || attachDone->load(std::memory_order_acquire))) {", runtime)

    def test_the_runtime_is_configured_before_publication(self):
        wiring = BODY[BODY.index("auto wireM2 = [&]() {"):]
        published = wiring.index("vtoon_live::g_m2 = &m2Runtime;")
        for call in ("m2Runtime.SetPresentDriven(true);", "m2Runtime.EnableCloth(", "m2Runtime.EnablePerfLog(", "m2Runtime.SetDevice(device.Get());"):
            self.assertLess(wiring.index(call), published, call)

    def test_the_menu_is_decided_before_the_script_of_the_host_starts(self):
        early = BODY.index('L"m2_morph", 1, (folder + L"VToonTrace.ini").c_str()) == 0 && vtoon_u2r_host::g_menuTestPath.empty())')
        self.assertLess(early, BODY.index("hostRegistered = vtoon_u2r_host::Register("))

    def test_the_callbacks_of_the_overlays_are_published_before_the_present_hook(self):
        wiring = BODY[BODY.index("auto wireM2 = [&]() {"):]
        sink = wiring.index("u2r_particle12::g_failureSink.store(")
        source = wiring.index("u2r_particle12::g_frameSource.store(")
        self.assertLess(sink, source)
        self.assertLess(source, wiring.index("vtoon_live::StartM2(device.Get());"))
        self.assertLess(wiring.index("vtoon_live::g_overlayPresent.store(&OnOverlayPresent"), wiring.index("vtoon_live::StartM2(device.Get());"))

    def test_the_reloader_starts_after_the_files_are_loaded(self):
        self.assertEqual(1, BODY.count("CreateThread(nullptr, 0, HotReloadLoop,"))
        self.assertGreater(BODY.index("CreateThread(nullptr, 0, HotReloadLoop,"), BODY.index("vtoon_gen9::g_assetsReady.store(true"))

    def test_the_success_path_wires_the_morph_runtime_right_after_the_files(self):
        after = BODY[BODY.index("files of the plugin loaded: the draw hooks may bind them now"):BODY.index("bool reported = false;")]
        self.assertIn("        wireM2();", after)

    def test_the_collection_keeps_the_candidate_pools_and_leaves_early_when_closed(self):
        record = LIVE_M2[LIVE_M2.index("inline void RecordEarlyPool("):LIVE_M2.index("struct EarlyPoolReport {")]
        self.assertIn("m2EarlyPools.emplace_back(std::move(hold), width);", record)
        take = LIVE_M2[LIVE_M2.index("inline EarlyPoolReport TakeEarlyPools(bool hand) {"):LIVE_M2.index("inline EarlyPoolReport HandOverEarlyPools()")]
        self.assertIn("m2EarlyDevice.store(nullptr, std::memory_order_release);", take)

    def test_the_present_log_line_tells_the_truth_only_when_the_hooks_went_in(self):
        self.assertIn('if (vtoon_live::g_m2 && hooksIn) std::fprintf(log, "m2_morph: hook of IDXGISwapChain::Present', BODY)

    def test_the_runtime_is_published_only_with_loaded_avatars_and_the_draw_hook_asks_for_meshes(self):
        wiring = BODY[BODY.index("auto wireM2 = [&]() {"):]
        self.assertIn("if (loaded) {", wiring)
        self.assertIn("vtoon_live::g_m2 = &m2Runtime;", wiring)
        self.assertIn("if (g_m2 && g_m2->WantsIndices(indices)) {", LIVE)

    def test_the_early_collection_has_its_limit_and_keeps_only_while_open(self):
        self.assertIn("inline constexpr size_t kM2EarlyMax = 32;", LIVE_M2)
        record = LIVE_M2[LIVE_M2.index("inline void RecordEarlyPool("):LIVE_M2.index("struct EarlyPoolReport {")]
        self.assertIn("if (!forward) {", record)
        self.assertIn("if (m2EarlyPools.size() >= kM2EarlyMax) {", record)


class StrongerGuardsTest(unittest.TestCase):
    """The mutations the auditors showed to pass (audit 68 round 2: Opus 2): the exact text of the lines that carry the logic."""

    def test_the_start_names_the_device_the_collection_waits_for(self):
        self.assertIn("m2EarlyDevice.store(device, std::memory_order_release);", LIVE)

    def test_buffers_are_only_ours_when_one_reference_is_left_and_the_window_is_the_runtime_one(self):
        self.assertIn("resource->AddRef();\n    return resource->Release() == 1;", LIVE_M2)
        record = LIVE_M2[LIVE_M2.index("inline void RecordEarlyPool("):LIVE_M2.index("struct EarlyPoolReport {")]
        self.assertIn("if (width < (4ull << 20) || width > (512ull << 20)) return;", record)
        self.assertIn("if (early && device != early) return;", record)
        self.assertIn("if (!early && !(g_m2 && g_m2->MatchesDevice(device))) return;", record)

    def test_the_direct_hand_over_of_late_buffers_runs_outside_the_lock(self):
        record = LIVE_M2[LIVE_M2.index("inline void RecordEarlyPool("):LIVE_M2.index("struct EarlyPoolReport {")]
        self.assertLess(record.index("// handed over in the meantime: straight to the runtime, outside the lock"), record.index("if (forward && g_m2 && g_m2->MatchesDevice(device)) g_m2->OnResource(resource, width"))
        self.assertIn("std::vector<Microsoft::WRL::ComPtr<ID3D12Resource>> released;  // declared before the lock", record)

    def test_the_hand_over_gives_the_runtime_custom_heap_buffers_and_the_close_only_drops_them(self):
        take = LIVE_M2[LIVE_M2.index("inline EarlyPoolReport TakeEarlyPools(bool hand) {"):LIVE_M2.index("inline EarlyPoolReport HandOverEarlyPools()")]
        self.assertIn("entry.second, static_cast<UINT>(D3D12_HEAP_TYPE_CUSTOM));", take)
        self.assertIn("inline void CloseEarlyPools() { (void)TakeEarlyPools(false); }", LIVE_M2)

    def test_the_particles_and_the_hooks_of_the_m2_need_the_hooks_that_went_in(self):
        wiring = BODY[BODY.index("auto wireM2 = [&]() {"):]
        self.assertIn("if (particlesWanted && vtoon_live::g_m2 && device && hooksIn) {", wiring)
        thrown = BODY[BODY.index("DWORD WINAPI Run(void* module) {"):]
        self.assertIn('vtoon_live::g_m2->DisableInjection("m2: an exception stopped the start of the plugin: injection stopped");', thrown)

    def test_both_reads_of_the_runtime_pointer_are_acquire_and_the_fur_condition_starts_as_before(self):
        self.assertEqual(2, LIVE.count("return value.load(std::memory_order_acquire);"))
        self.assertIn("if (!entry.extended || p.lossy || (vtoon_gen9::g_assetsReady", FUR)

    def test_the_log_of_the_morph_runtime_says_few_lines_about_each_mesh(self):
        runtime = (VTOON / "u2r_morph_gen9_runtime.hpp").read_text(encoding="utf-8")
        self.assertIn("static constexpr uint32_t kMaxSaidPerMesh = 8;", runtime)
        self.assertIn("if (announce && said >= kMaxSaidPerMesh) announce = false;", runtime)

    def test_the_hook_of_the_pools_keeps_its_three_exits_and_the_direct_path(self):
        hook = LIVE_M2[LIVE_M2.index("inline HRESULT STDMETHODCALLTYPE M2Committed("):]
        hook = hook[:hook.index("return hr;\n}")]
        self.assertIn("if (!candidate) return hr;", hook)
        self.assertEqual(2, hook.count("return hr;"))  # the one of the test of the candidate and the one of the branch without runtime: no early exit before them
        self.assertLess(hook.index("if (!m2) {"), hook.index("RecordEarlyPool(device, *result, desc->Width);"))
        self.assertIn("m2->OnResource(resource, desc->Width, static_cast<UINT>(props->Type));", hook)

    def test_the_draw_hook_tells_the_runtime_which_meshes_are_drawn(self):
        self.assertIn("g_m2->OnDraw(indices, meshDraw->stride, meshDraw->bytes, meshDraw->vertexAddress);", LIVE)

    def test_the_watchdog_of_present_waits_for_the_attach_and_gives_up_after_long_silence(self):
        runtime = (VTOON / "u2r_morph_gen9_runtime.hpp").read_text(encoding="utf-8")
        self.assertIn("if (presentCalls_.load() == 0 && published_ >= 240) {\n                presentDriven_.store(false);", runtime)
        self.assertEqual(3, LIVE.count("m2PresentAttachDone.store(true, std::memory_order_release);"))

    def test_the_menu_line_that_precedes_the_script_of_the_host_is_whole(self):
        self.assertIn('if (GetPrivateProfileIntW(L"Global", L"m2_morph", 1, (folder + L"VToonTrace.ini").c_str()) == 0 && vtoon_u2r_host::g_menuTestPath.empty()) vtoon_u2r_host::g_menuOn.store(false);', BODY)

    def test_the_log_counts_the_two_kinds_of_line_apart_and_says_when_the_count_stops(self):
        runtime = (VTOON / "u2r_morph_gen9_runtime.hpp").read_text(encoding="utf-8")
        self.assertIn("uint32_t& said = slot.saidCount[bound ? 1 : 0];", runtime)
        self.assertIn("else if (announce) lastLine = ++said == kMaxSaidPerMesh;", runtime)
        self.assertIn("if (announce && lastLine) Say(", runtime)
        self.assertIn('no more %s lines for it in this session", avatars_[slot.avatar]->ped.c_str(), indices, stride, bytes, bound ? "bound" : "unbound");', runtime)

    def test_exceptions_also_turn_the_particles_off_and_leave_traces(self):
        thrown = BODY[BODY.index("DWORD WINAPI Run(void* module) {"):]
        self.assertIn("vtoon_u2r_host::g_particlesOn.store(false);", thrown)
        self.assertIn("OutputDebugStringA(", thrown)

    def test_no_mesh_is_bound_before_the_clock_of_the_presents_starts(self):
        runtime = (VTOON / "u2r_morph_gen9_runtime.hpp").read_text(encoding="utf-8")
        draw = runtime[runtime.index("    void OnDraw(uint32_t indices"):]
        draw = draw[:draw.index("uint64_t foundPoolAddress = 0;")]
        self.assertIn("const uint64_t presents = presentCalls_.load(std::memory_order_acquire);", draw)
        self.assertIn("if (presents == 0u) return;", draw)
        self.assertIn("const uint64_t frameStamp = presents + 1u;", draw)
        self.assertLess(draw.index("if (presents == 0u) return;"), draw.index("slot.seen.exchange("))  # before any visibility is published
        evaluate = runtime[runtime.index("    void EvaluateFrame() {"):]
        evaluate = evaluate[:evaluate.index("PruneGoneSlots(frameStamp);")]
        self.assertNotIn("slot.seen.store(0u", evaluate)  # nothing to forget: nothing was bound

    def test_the_collection_of_pools_never_throws_into_the_game_thread(self):
        hook = LIVE_M2[LIVE_M2.index("inline HRESULT STDMETHODCALLTYPE M2Committed("):]
        hook = hook[:hook.index("return hr;\n}")]
        self.assertRegex(hook, r"try \{\s*RecordEarlyPool\(device, \*result, desc->Width\);\s*\} catch \(\.\.\.\) \{")

    def test_the_last_guards_of_the_pool_collection_and_of_the_catch_are_whole(self):
        record = LIVE_M2[LIVE_M2.index("inline void RecordEarlyPool("):LIVE_M2.index("struct EarlyPoolReport {")]
        self.assertIn("hold.Attach(resource);", record)
        self.assertIn("if (forward && g_m2 && g_m2->MatchesDevice(device)) g_m2->OnResource(resource, width, static_cast<UINT>(D3D12_HEAP_TYPE_CUSTOM));", record)
        hook = LIVE_M2[LIVE_M2.index("inline HRESULT STDMETHODCALLTYPE M2Committed("):]
        hook = hook[:hook.index("return hr;\n}")]
        self.assertRegex(hook, r"try \{\s*m2->OnResource\(resource, desc->Width, static_cast<UINT>\(props->Type\)\);\s*\} catch \(\.\.\.\) \{")
        runtime = (VTOON / "u2r_morph_gen9_runtime.hpp").read_text(encoding="utf-8")
        self.assertIn("const std::atomic<bool>* const attachDone = presentAttachDone_.load(std::memory_order_acquire);", runtime)
        thrown = BODY[BODY.index("DWORD WINAPI Run(void* module) {"):]
        self.assertIn("if (vtoon_live::g_m2) vtoon_live::g_m2->DisableInjection(", thrown)
        self.assertIn("vtoon_live::g_overlayPresent.store(nullptr, std::memory_order_release);", thrown)

    def test_the_cpp_scenarios_start_the_clock_of_the_presents_before_they_draw(self):
        writer = (VTOON / "u2r_pool_writer_safety_test.cpp").read_text(encoding="utf-8")
        self.assertEqual(2, writer.count("runtime.OnPresent();  // the clock of the presents starts first: a draw before the first present binds nothing (audit 68 round 4)\n            runtime.OnDraw("))
        morph = (VTOON / "u2r_morph_runtime_test.cpp").read_text(encoding="utf-8")
        self.assertEqual(1, morph.count("twins.OnPresent();  // the clock of the presents starts first"))


if __name__ == "__main__":
    unittest.main()
