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
        record = LIVE_M2[LIVE_M2.index("inline void RecordEarlyPool("):LIVE_M2.index("inline void HandOverEarlyPools()")]
        self.assertIn("if (!m2EarlyOpen) {", record)  # handed over meanwhile: straight to the runtime
        self.assertIn("g_m2->OnResource(resource, width", record)
        handover = LIVE_M2[LIVE_M2.index("inline void HandOverEarlyPools()"):LIVE_M2.index("inline HRESULT STDMETHODCALLTYPE M2Committed(")]
        self.assertIn("m2EarlyOpen = false;", handover)
        self.assertIn("moved.swap(m2EarlyPools);", handover)
        self.assertIn("g_m2->OnResource(entry.first.Get(), entry.second", handover)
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


if __name__ == "__main__":
    unittest.main()
