"""The hidden swap chain of the M2 waits for NVIDIA Streamline (vtoon_sl_gate.hpp): the crash of 26/12 and 28-29/12/2026 in sl.pcl.dll (0xC0000409 +0x17759).

The present hook of the M2 needs the entries of IDXGISwapChain, so the plugin creates a hidden 64x64 swap chain (`AttachM2Present`). The Streamline interposer of the game
hooks the DXGI factory of every caller, and its `initializePlugins` reads its state before its mutex and never again: our call, made while the game's thread was still
starting the plugins, started them a second time and `sl.pcl` died on its "provider already registered" guard (eight minidumps, the same stack). Now, with Streamline loaded,
the attach runs on a thread that waits until the state of the interposer has been "every plugin started" for 1.5 s (another build: 100 lists of a direct queue plus 10 s). It
never gives up, never lets state 0 through (the inverse order), and `Stop()` waits for it. The audits of 29/12/2026 (Opus, Codex, agy) shaped this second version.

This module keeps the code wired to that rule, checks the constants of the gate against the real sl.interposer.dll of the game when it is installed, and runs
`vtoon_sl_gate_test.cpp` (the decision table, the whole deferred attach on a fake clock, the reader of the state and a model of the crash with real threads) with Visual Studio
when the machine has it (tools/handoff/enhanced/test_sl_gate.bat and mutar_sl_gate.bat run the same test and its mutants in a window).
"""

import os
import re
import struct
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "enhanced"))
import cpp_msvc  # noqa: E402

VTOON = REPO / "enhanced" / "vtoon"
GATE = (VTOON / "vtoon_sl_gate.hpp").read_text(encoding="utf-8")
LIVE = (VTOON / "vtoon_live.hpp").read_text(encoding="utf-8")
LIVE_M2 = (VTOON / "vtoon_live_m2.hpp").read_text(encoding="utf-8")
ATTACH = (VTOON / "vtoon_live_attach.hpp").read_text(encoding="utf-8")  # the thread of the deferred attach (vtoon_live.hpp was over its 1000 lines with it)
ASI = (VTOON / "vtoon_asi.cpp").read_text(encoding="utf-8")
CPP_TEST = (VTOON / "vtoon_sl_gate_test.cpp").read_text(encoding="utf-8")
BUILD_TRACE = (VTOON / "build_trace.bat").read_text(encoding="utf-8", errors="replace")


def squeeze(text):
    return re.sub(r"\s+", " ", text)


def constant(name):
    return int(re.search(rf"{name} = (0x[0-9A-Fa-f]+|[0-9]+)u;", GATE).group(1), 0)  # hexadecimal (the build numbers) or decimal (the states)


def thread_text():
    return squeeze(ATTACH[ATTACH.index("inline DWORD WINAPI DeferredPresentAttach"):])


class GateWiringTest(unittest.TestCase):
    def test_the_decision_only_lets_state_two_through_and_never_gives_up(self):
        text = squeeze(GATE)
        decide = text[text.index("inline Verdict Decide("):text.index("// The state of the interposer loaded at")]
        self.assertIn("if (!in.interposerLoaded) return Verdict::AttachNow;", decide)  # no Streamline, nothing to race
        self.assertIn("(in.state == kStateReady && in.msSinceReady >= kSettleAfterReadyMs) ? Verdict::AttachNow : Verdict::Wait", decide)
        self.assertIn("(in.listsSeen && in.msSinceLists >= kGraceAfterListsMs) ? Verdict::AttachNow : Verdict::Wait", decide)
        self.assertIn("default: return Verdict::Wait;", decide)  # a failed read is never a permission
        self.assertNotIn("GiveUp", text)  # a queue chosen by the count of lists elected the overlay of the Social Club: while Streamline has not finished, nothing is injected
        self.assertNotIn("kIdleStateMs", text)  # state 0 is not a permission: our call would start the plugins before the `slSetD3DDevice` of the game (the inverse order)
        self.assertIn("kSettleAfterReadyMs = 1500;", text)
        self.assertIn("kListsBeforeAttach = 100;", text)
        self.assertIn("kGraceAfterListsMs = 10000;", text)
        self.assertIn("kStateStarting = 1u;", text)
        self.assertIn("kStateReady = 2u;", text)

    def test_the_reader_tells_the_known_build_from_another_and_from_a_failed_read(self):
        text = squeeze(GATE)
        reader = text[text.index("inline StateRead ReadState("):text.index("struct RunResult")]
        self.assertIn("enum class StateRead { Known, Unknown, Failed };", text)
        self.assertIn("nt->FileHeader.TimeDateStamp != kBuildStamp || nt->OptionalHeader.SizeOfImage != kBuildImageSize) return StateRead::Unknown;", reader)  # the address is only trusted for the known build
        self.assertIn("__except (EXCEPTION_EXECUTE_HANDLER) { return StateRead::Failed; }", reader)  # the module can be unloaded under the reader
        self.assertIn("return StateRead::Known;", reader)

    def test_the_wait_is_one_template_that_reads_again_and_checks_the_cancel_before_attaching(self):
        text = squeeze(GATE)
        run = text[text.index("template <class Probe, class Pause, class Attach, class Report>"):]
        self.assertIn("inline RunResult RunDeferredAttach(", run)
        self.assertIn("const GateInput again = probe();", run)  # read once more right before the call
        self.assertIn("if (Decide(again) == Verdict::AttachNow && !cancel.load(std::memory_order_acquire)) {", run)  # and a cancel that came meanwhile wins
        self.assertLess(run.index("const GateInput again = probe();"), run.index("result.attached = attach();"))
        self.assertIn("if (!result.reported && input.msWaited >= kReportWaitMs) {", run)  # the log says once that it still waits
        self.assertIn("Verdict::Cancelled", run)

    def test_with_streamline_loaded_the_attach_is_deferred_and_the_execute_hook_goes_first(self):
        start = squeeze(LIVE[LIVE.index("inline bool Start("):])
        self.assertIn("if (!StreamlineLoaded()) {", start)
        branch = start[start.index("Streamline is loaded: its interposer"):]
        branch = branch[:branch.index("} else { m2PresentAttachDone.store(true, std::memory_order_release); } }")]
        self.assertIn("dummyQueue->AddRef();", branch)  # the thread owns a reference: no ComPtr global that Releases at the detach of the process
        self.assertIn("m2GateQueue.store(dummyQueue.Get(), std::memory_order_release);", branch)
        self.assertIn("m2SlGateActive.store(true, std::memory_order_release);", branch)
        self.assertLess(branch.index("methods[19].Attach(dummyQueue.Get(), 10, M2Execute, originalM2Execute);"), branch.index("m2GateThread = CreateThread(nullptr, 0, DeferredPresentAttach"))
        self.assertIn("if (!m2GateThread) {", branch)  # no thread: no present hook, the count chooses the queue
        old_path = start[start.index("if (!StreamlineLoaded()) {"):start.index("Streamline is loaded: its interposer")]
        self.assertLess(old_path.index("AttachM2Present(dummyQueue.Get(), methods[20], methods[21])"), old_path.index("methods[19].Attach(dummyQueue.Get(), 10, M2Execute"))  # the old order is kept without Streamline

    def test_the_hidden_swap_chain_is_only_created_by_the_old_path_and_by_the_waiting_thread(self):
        calls = re.findall(r"AttachM2Present\(", LIVE) + re.findall(r"AttachM2Present\(", LIVE_M2) + re.findall(r"AttachM2Present\(", ATTACH)
        self.assertEqual(len(calls), 3)  # the definition, the path without Streamline and the thread
        self.assertIn("AttachM2Present(queue, methods[20], methods[21])", thread_text())
        execute = LIVE_M2[LIVE_M2.index("inline void STDMETHODCALLTYPE M2Execute"):]
        for forbidden in ("AttachM2Present", "CreateThread", "Sleep(", "CreateDXGIFactory", "CreateSwapChain"):
            self.assertNotIn(forbidden, execute)  # never inside a hook of the game's threads

    def test_the_waiting_thread_reads_the_module_held_and_ends_every_way_with_the_attach_marked_done(self):
        thread = thread_text()
        self.assertIn("vtoon_sl::RunDeferredAttach(probe, [] { Sleep(vtoon_sl::kPollMs); }, attach, report, m2SlGateCancel)", thread)
        self.assertIn('GetModuleHandleExW(0, L"sl.interposer.dll", &interposer)', thread)  # a reference: the module cannot go away while the state is read
        self.assertIn("FreeLibrary(interposer);", thread)
        self.assertIn("vtoon_sl::ReadState(interposer, &input.state)", thread)
        self.assertLess(thread.index("m2ListsTick.load(std::memory_order_acquire)"), thread.index("const uint64_t now = GetTickCount64();"))  # the lists tick is read before the clock
        self.assertIn("(listsAt != 0 && now >= listsAt) ? now - listsAt : 0", thread)  # never an unsigned subtraction that wraps
        end = thread[thread.index("vtoon_sl::RunResult result"):]
        # the same lines run after the verdict (attached, or cancelled): ChooseMainQueue waits for the attach to be done, so it must always end
        self.assertIn("m2PresentAttachDone.store(true, std::memory_order_release);", end)
        self.assertIn("m2SlGateActive.store(false, std::memory_order_release);", end)
        self.assertIn("m2GateQueue.exchange(nullptr, std::memory_order_acq_rel)) queue->Release();", end)  # only this thread releases the queue
        self.assertLess(end.index("methods[20].Detach();"), end.index("m2PresentAttachDone.store(true"))
        self.assertIn("m2SlGateCancel.load(std::memory_order_acquire)) { methods[20].Detach();", end)  # Stop() came while the swap chain was made: its hooks do not stay
        self.assertEqual(thread.count("NoteQueueNote"), 2)  # the line "still waiting" and the line of the attach: nothing per poll
        self.assertNotIn("GiveUp", thread)

    def test_stop_cancels_waits_for_the_thread_and_only_then_detaches(self):
        stop = squeeze(LIVE[LIVE.index("inline void Stop() {"):LIVE.index('#include "vtoon_live_attach.hpp"')])
        self.assertIn("m2SlGateCancel.store(true, std::memory_order_release);", stop)
        self.assertIn("WaitForSingleObject(m2GateThread, 5000);", stop)
        self.assertLess(stop.index("WaitForSingleObject(m2GateThread, 5000);"), stop.index("method.Detach();"))
        self.assertIn("inline HANDLE m2GateThread{};", LIVE)

    def test_the_plugin_is_pinned_before_anything_starts(self):
        body = ASI[ASI.index("DWORD WINAPI RunBody(void* module) {"):]
        pin = body.index("GET_MODULE_HANDLE_EX_FLAG_PIN | GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS, reinterpret_cast<LPCWSTR>(&RunBody)")
        self.assertLess(pin, body.index("wchar_t path[MAX_PATH]{};"))
        self.assertLess(pin, body.index("Start(device.Get(), true, true)"))  # the hooks and the thread of the deferred attach run code of this module for the whole session

    def test_the_hot_path_counts_direct_lists_only_while_the_attach_waits_and_the_queue_choice_stands_aside(self):
        text = squeeze(LIVE_M2)
        execute = text[text.index("inline void STDMETHODCALLTYPE M2Execute"):]
        self.assertIn("if (m2SlGateActive.load(std::memory_order_relaxed)) NoteDirectLists(queue, count);", execute)
        self.assertLess(execute.index("NoteDirectLists(queue, count);"), execute.index("NoteExecuteSeen(queue, GetCurrentThreadId());"))
        self.assertIn("ID3D12CommandQueue* const main = m2Main.load(std::memory_order_acquire); if (queue == main) {", execute)  # the hot path of the lists is unchanged
        self.assertIn("&& !m2SlGateActive.load(std::memory_order_relaxed)) {", execute)  # no queue is chosen while the present attach waits
        note = text[text.index("inline void NoteDirectLists("):text.index("inline bool StreamlineLoaded()")]
        self.assertIn("queue->GetDesc().Type != D3D12_COMMAND_LIST_TYPE_DIRECT) return;", note)  # a copy queue or the overlay can execute lists early
        self.assertIn("< vtoon_sl::kListsBeforeAttach) return;", note)
        self.assertIn("m2ListsTick.compare_exchange_strong(none, GetTickCount64(), std::memory_order_acq_rel);", note)  # stamped once, by whoever gets there first
        for declaration in ("inline std::atomic<bool> m2SlGateActive{false};", "inline std::atomic<bool> m2SlGateCancel{false};", "inline std::atomic<uint64_t> m2ListsTick{0};",
                            "inline std::atomic<ID3D12CommandQueue*> m2GateQueue{nullptr};"):
            self.assertIn(declaration, text)
        self.assertNotIn("ComPtr<ID3D12CommandQueue> m2GateQueue", text)

    def test_the_queue_is_not_chosen_while_the_present_attach_is_pending(self):
        choose = squeeze(LIVE_M2[LIVE_M2.index("inline void ChooseMainQueue"):LIVE_M2.index("inline void STDMETHODCALLTYPE M2Execute")])
        self.assertIn("m2PresentHooked.load(std::memory_order_acquire) || !m2PresentAttachDone.load(std::memory_order_acquire)", choose)
        self.assertLess(choose.index("m2PresentAttachDone.load"), choose.index("m2Calls++ < 900"))  # the count of lists (which can pick the overlay's queue) is the last way

    def test_the_log_does_not_say_not_attached_while_the_attach_only_waits(self):
        self.assertIn("(!vtoon_live::m2PresentAttachDone.load() ? \"waiting for Streamline to finish starting", ASI)

    def test_the_gate_is_included_and_its_test_runs_before_the_plugin_is_built(self):
        self.assertIn('#include "vtoon_sl_gate.hpp"', LIVE)
        self.assertIn('cl.exe %flags% "%src%vtoon_sl_gate_test.cpp" user32.lib || goto failed', BUILD_TRACE)
        self.assertIn("vtoon_sl_gate_test.exe || goto failed", BUILD_TRACE)
        self.assertLess(BUILD_TRACE.index("vtoon_sl_gate_test.exe"), BUILD_TRACE.index("/Fe:VToonTrace.asi"))  # a plugin is not built when the test of its gate fails

    def test_the_cpp_test_keeps_the_cases_that_matter(self):
        for text in (
            "model: the OLD flow does start the plugins twice in a good part of the runs (the model reproduces the crash)",
            "model: the OLD flow starts the plugins itself, before the game, in a good part of the runs when it comes first (the inverse order)",
            "model: the NEW flow never starts the plugins twice",
            "model: the NEW flow never starts the plugins itself, in either order",
            "state 0 after 20 s: still wait (the inverse order: our call would start the plugins first)",
            "state 1 for ever: it never gives up",
            "a failed read: wait, however many lists were seen",
            "cancelled between the verdict and the attach: not attached",
            "re-read: the attach waited for the second reading to agree",
            "late: it never gave up, it attached when the state turned 2 at 130 s",
            "reader: an unreadable state page is a failed read, caught, not a crash",
            "other build, grace over: attach",
            "real interposer: the state `initializePlugins` compares with 1 is at kStateRva",
            "real interposer: kStateRva is set to 2 (kStateReady) after the plugins started",
        ):
            self.assertIn(text, CPP_TEST)


class RealInterposerTest(unittest.TestCase):
    """The numbers of the gate are the ones of the sl.interposer.dll the game ships; without the game installed this is skipped (the C++ test checks it too)."""

    def setUp(self):
        self.path = Path(os.environ.get("VTOON_SL_INTERPOSER", r"E:\GTAVEnhanced\sl.interposer.dll"))
        if not self.path.is_file():
            self.skipTest("the game is not installed here")
        self.data = self.path.read_bytes()
        pe = struct.unpack_from("<I", self.data, 0x3C)[0]
        self.pe = pe
        sections = struct.unpack_from("<H", self.data, pe + 6)[0]
        optional = struct.unpack_from("<H", self.data, pe + 20)[0]
        first = pe + 24 + optional
        self.sections = [struct.unpack_from("<IIII", self.data, first + 40 * index + 8) for index in range(sections)]

    def offset(self, rva):
        for virtual_size, virtual_address, raw_size, raw_offset in self.sections:
            if virtual_address <= rva < virtual_address + max(virtual_size, raw_size):
                return rva - virtual_address + raw_offset
        self.fail(f"RVA {rva:#x} is in no section")

    def test_the_build_is_the_one_the_gate_knows(self):
        stamp = struct.unpack_from("<I", self.data, self.pe + 8)[0]
        image_size = struct.unpack_from("<I", self.data, self.pe + 24 + 56)[0]
        self.assertEqual(stamp, constant("kBuildStamp"), "the game ships another Streamline: update vtoon_sl_gate.hpp (the state address changes too)")
        self.assertEqual(image_size, constant("kBuildImageSize"))

    def test_the_state_is_read_before_the_lock_and_set_to_two_after_the_plugins_started(self):
        state_rva = constant("kStateRva")
        read_at = self.offset(0x522BB)  # initializePlugins: mov eax, [rip+rel32] ; cmp eax, 1 ; jne
        self.assertEqual(self.data[read_at:read_at + 2], b"\x8B\x05")
        self.assertEqual(0x522BB + 6 + struct.unpack_from("<i", self.data, read_at + 2)[0], state_rva)
        self.assertEqual(self.data[read_at + 6:read_at + 9], b"\x83\xF8\x01")  # compared with 1 (kStateStarting) ...
        lock_at = self.offset(0x522D5)
        self.assertEqual(self.data[lock_at:lock_at + 2], b"\xFF\x15")  # ... and the call of _Mtx_lock comes AFTER it: the state is not read again inside the lock
        write_at = self.offset(0x53221)  # mov dword ptr [rip+rel32], 2
        self.assertEqual(self.data[write_at:write_at + 2], b"\xC7\x05")
        self.assertEqual(0x53221 + 10 + struct.unpack_from("<i", self.data, write_at + 2)[0], state_rva)
        self.assertEqual(struct.unpack_from("<I", self.data, write_at + 6)[0], constant("kStateReady"))


class GateCppTest(unittest.TestCase):
    def test_the_cpp_test_compiles_without_warnings_and_passes(self):
        build, run, code = cpp_msvc.compile_and_run("vtoon_sl_gate_test", libs=("user32.lib",))
        self.assertNotIn("warning C", build)  # /W4 stays clean
        self.assertEqual(code, 0, (build + run)[-3000:])
        self.assertRegex(run, r"vtoon_sl_gate_test: \d+ checks, 0 failures")
        self.assertNotIn("FAIL", run)


if __name__ == "__main__":
    unittest.main()
