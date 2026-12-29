"""The hidden swap chain of the M2 waits for NVIDIA Streamline (vtoon_sl_gate.hpp): the crash of 26/12 and 28-29/12/2026 in sl.pcl.dll (0xC0000409 +0x17759).

The present hook of the M2 needs the entries of IDXGISwapChain, so the plugin creates a hidden 64x64 swap chain (`AttachM2Present`). The Streamline interposer of the game
hooks the DXGI factory of every caller, and its `initializePlugins` reads its state before its mutex and never again: our call, made while the game's thread was still
starting the plugins, started them a second time and `sl.pcl` died on its "provider already registered" guard (eight minidumps, the same stack). Now, with Streamline loaded,
the attach runs on a thread that waits until the state of the interposer is "every plugin started" (or, for another build, until the game executed a list and 3 s passed).

This module keeps the code wired to that rule, checks the constants of the gate against the real sl.interposer.dll of the game when it is installed, and runs
`vtoon_sl_gate_test.cpp` (the decision table, the wait with a fake clock, the reader of the state and a model of the crash with real threads) with Visual Studio when the
machine has it (tools/handoff/enhanced/test_sl_gate.bat and mutar_sl_gate.bat run the same test and its mutants in a window).
"""

import os
import re
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
VTOON = REPO / "enhanced" / "vtoon"
GATE = (VTOON / "vtoon_sl_gate.hpp").read_text(encoding="utf-8")
LIVE = (VTOON / "vtoon_live.hpp").read_text(encoding="utf-8")
LIVE_M2 = (VTOON / "vtoon_live_m2.hpp").read_text(encoding="utf-8")
CPP_TEST = (VTOON / "vtoon_sl_gate_test.cpp").read_text(encoding="utf-8")
BUILD_TRACE = (VTOON / "build_trace.bat").read_text(encoding="utf-8", errors="replace")


def squeeze(text):
    return re.sub(r"\s+", " ", text)


def constant(name):
    return int(re.search(rf"{name} = (0x[0-9A-Fa-f]+|[0-9]+)u;", GATE).group(1), 0)  # hexadecimal (the build numbers) or decimal (the states)


class GateWiringTest(unittest.TestCase):
    def test_the_decision_is_pure_and_the_wait_is_a_template(self):
        text = squeeze(GATE)
        self.assertIn("inline Verdict Decide(const GateInput& in) {", text)
        self.assertIn("template <class Probe, class Pause> inline Verdict WaitUntilSafe(", text)
        self.assertIn("if (!in.interposerLoaded) return Verdict::AttachNow;", text)  # no Streamline, nothing to race
        self.assertIn("if (in.state == kStateReady) return Verdict::AttachNow;", text)  # only "every plugin started" attaches at once
        self.assertIn("kGiveUpMs = 60000;", text)
        self.assertIn("kGraceAfterFirstListMs = 3000;", text)
        self.assertIn("kStateStarting = 1u;", text)
        self.assertIn("kStateReady = 2u;", text)
        self.assertIn("__except (EXCEPTION_EXECUTE_HANDLER)", text)  # the module can be unloaded under the reader
        self.assertIn("nt->FileHeader.TimeDateStamp != kBuildStamp || nt->OptionalHeader.SizeOfImage != kBuildImageSize", text)  # the address is only trusted for the known build

    def test_with_streamline_loaded_the_attach_is_deferred_and_the_execute_hook_goes_first(self):
        start = squeeze(LIVE[LIVE.index("inline bool Start("):])
        self.assertIn("if (!StreamlineLoaded()) {", start)
        branch = start[start.index("} else { // Streamline is loaded") if "} else { // Streamline is loaded" in start else start.index("Streamline is loaded: its interposer"):]
        self.assertIn("m2GateQueue = dummyQueue;", branch)
        self.assertIn("m2SlGateActive.store(true, std::memory_order_release);", branch)
        self.assertLess(branch.index("methods[19].Attach(dummyQueue.Get(), 10, M2Execute, originalM2Execute);"), branch.index("CreateThread(nullptr, 0, DeferredPresentAttach"))
        self.assertIn("m2PresentAttachDone.store(true, std::memory_order_release); m2GateQueue.Reset(); } }", branch)  # no thread: no present hook, the count chooses the queue
        old_path = start[start.index("if (!StreamlineLoaded()) {"):start.index("Streamline is loaded: its interposer")]
        self.assertLess(old_path.index("AttachM2Present(dummyQueue.Get(), methods[20], methods[21])"), old_path.index("methods[19].Attach(dummyQueue.Get(), 10, M2Execute"))  # the old order is kept without Streamline

    def test_the_hidden_swap_chain_is_only_created_by_the_old_path_and_by_the_waiting_thread(self):
        calls = re.findall(r"AttachM2Present\(", LIVE) + re.findall(r"AttachM2Present\(", LIVE_M2)
        self.assertEqual(len(calls), 3)  # the definition, the path without Streamline and the thread
        thread = squeeze(LIVE[LIVE.index("inline DWORD WINAPI DeferredPresentAttach"):LIVE.index("inline bool Start(")])
        self.assertIn("AttachM2Present(m2GateQueue.Get(), methods[20], methods[21])", thread)
        execute = LIVE_M2[LIVE_M2.index("inline void STDMETHODCALLTYPE M2Execute"):]
        for forbidden in ("AttachM2Present", "CreateThread", "Sleep(", "CreateDXGIFactory", "CreateSwapChain"):
            self.assertNotIn(forbidden, execute)  # never inside a hook of the game's threads

    def test_the_waiting_thread_ends_every_way_with_the_attach_marked_done(self):
        thread = squeeze(LIVE[LIVE.index("inline DWORD WINAPI DeferredPresentAttach"):LIVE.index("inline bool Start(")])
        self.assertIn("vtoon_sl::WaitUntilSafe(probe, [] { Sleep(vtoon_sl::kPollMs); }, m2SlGateCancel, &last)", thread)
        self.assertIn("vtoon_sl::ReadState(interposer, &input.state)", thread)
        self.assertIn('GetModuleHandleW(L"sl.interposer.dll")', thread)
        end = thread[thread.index("if (verdict == vtoon_sl::Verdict::AttachNow)"):]
        # after the verdict (attached, gave up or cancelled) the same three lines run: ChooseMainQueue waits for the attach to be done, so it must always end
        self.assertIn("m2PresentAttachDone.store(true, std::memory_order_release);", end)
        self.assertIn("m2SlGateActive.store(false, std::memory_order_release);", end)
        self.assertIn("m2GateQueue.Reset();", end)
        self.assertLess(end.index("AttachM2Present(m2GateQueue.Get()"), end.index("m2PresentAttachDone.store(true"))  # the queue is only released after the swap chain
        self.assertIn("Verdict::GiveUp", end)
        self.assertIn("the count of executed lists chooses the queue", end)  # the way for "no present hook" says so in the log
        self.assertEqual(thread.count("NoteQueueNote"), 1)  # one line in the log, not one per poll

    def test_stop_cancels_the_waiting_thread(self):
        stop = squeeze(LIVE[LIVE.index("inline void Stop() {"):LIVE.index("inline DWORD WINAPI DeferredPresentAttach")])
        self.assertIn("m2SlGateCancel.store(true, std::memory_order_release);", stop)
        self.assertIn("method.Detach();", stop)

    def test_the_hot_path_only_stamps_the_first_list_while_the_attach_waits(self):
        text = squeeze(LIVE_M2)
        execute = text[text.index("inline void STDMETHODCALLTYPE M2Execute"):]
        self.assertIn("if (m2SlGateActive.load(std::memory_order_relaxed)) NoteFirstList();", execute)
        self.assertLess(execute.index("NoteFirstList();"), execute.index("NoteExecuteSeen(queue, GetCurrentThreadId());"))
        self.assertIn("ID3D12CommandQueue* const main = m2Main.load(std::memory_order_acquire); if (queue == main) {", execute)  # the hot path of the lists is unchanged
        note = text[text.index("inline void NoteFirstList() {"):text.index("inline bool StreamlineLoaded()")]
        self.assertIn("m2FirstListTick.compare_exchange_strong(none, GetTickCount64(), std::memory_order_acq_rel);", note)  # stamped once, by whoever gets there first
        for declaration in ("inline std::atomic<bool> m2SlGateActive{false};", "inline std::atomic<bool> m2SlGateCancel{false};", "inline std::atomic<uint64_t> m2FirstListTick{0};"):
            self.assertIn(declaration, text)

    def test_the_queue_is_not_chosen_while_the_present_attach_is_pending(self):
        choose = squeeze(LIVE_M2[LIVE_M2.index("inline void ChooseMainQueue"):LIVE_M2.index("inline void STDMETHODCALLTYPE M2Execute")])
        self.assertIn("m2PresentHooked.load(std::memory_order_acquire) || !m2PresentAttachDone.load(std::memory_order_acquire)", choose)
        self.assertLess(choose.index("m2PresentAttachDone.load"), choose.index("m2Calls++ < 900"))  # the count of lists (which can pick the overlay's queue) is the last way

    def test_the_gate_is_included_and_its_test_runs_before_the_plugin_is_built(self):
        self.assertIn('#include "vtoon_sl_gate.hpp"', LIVE)
        self.assertIn('cl.exe %flags% "%src%vtoon_sl_gate_test.cpp" user32.lib || goto failed', BUILD_TRACE)
        self.assertIn("vtoon_sl_gate_test.exe || goto failed", BUILD_TRACE)
        self.assertLess(BUILD_TRACE.index("vtoon_sl_gate_test.exe"), BUILD_TRACE.index("/Fe:VToonTrace.asi"))  # a plugin is not built when the test of its gate fails

    def test_the_cpp_test_keeps_the_cases_that_matter(self):
        for text in (
            "model: the OLD flow does start the plugins twice in a good part of the runs (the model reproduces the crash)",
            "model: the NEW flow never starts the plugins twice",
            "model: a slow start (80 ms) of the game is waited for in full",
            "reader: an unreadable state page is caught, not a crash",
            "state 1 (starting): wait",
            "state 1 at the limit: give up, never attach inside the start",
            "state 0 for 20 s: Streamline is not being started, it is safe",
            "unknown build, grace over: attach",
            "loop: a cancelled wait leaves without polling",
            "real interposer: the state `initializePlugins` compares with 1 is at kStateRva",
            "real interposer: kStateRva is set to 2 (kStateReady) after the plugins started",
        ):
            self.assertIn(text, CPP_TEST)

    def test_the_log_keeps_one_line_per_start_and_nothing_per_poll(self):
        thread = LIVE[LIVE.index("inline DWORD WINAPI DeferredPresentAttach"):LIVE.index("inline bool Start(")]
        self.assertEqual(len(re.findall(r"snprintf\(", thread)), 2)  # attached / gave up
        self.assertNotIn("printf(", thread.replace("snprintf(", ""))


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
        if os.environ.get("VRC2GTAV_MUTATIONS_RUNNING") == "1":  # every case of the mutation check would compile the same file again: the texts pinned above carry the mutations
            self.skipTest("the mutation check does not compile the C++ test again and again")
        if os.name != "nt":
            self.skipTest("the gate is Windows code (windows.h, SEH): it is built with Visual Studio")
        vcvars = None
        for root in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
            if root:
                found = sorted(Path(root, "Microsoft Visual Studio").glob("*/*/VC/Auxiliary/Build/vcvars64.bat"))
                if found:
                    vcvars = found[-1]
                    break
        if vcvars is None:
            self.skipTest("no Visual Studio on this machine: the wiring tests above still run")
        with tempfile.TemporaryDirectory() as folder:
            script = Path(folder) / "build.bat"
            script.write_text(f'@echo off\r\ncall "{vcvars}" > NUL\r\ncl.exe /nologo /O2 /EHsc /std:c++17 /MT /W4 /utf-8 /I"{VTOON}" "{VTOON / "vtoon_sl_gate_test.cpp"}" '
                              f'user32.lib /Fe:"{folder}\\gate.exe" /Fo:"{folder}\\\\"\r\n', encoding="utf-8")
            built = subprocess.run(["cmd", "/c", str(script)], stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", timeout=300)
            self.assertEqual(built.returncode, 0, built.stdout[-3000:])
            self.assertNotIn("warning C", built.stdout)  # /W4 stays clean
            done = subprocess.run([str(Path(folder) / "gate.exe")], capture_output=True, text=True, errors="replace", timeout=300)
        self.assertEqual(done.returncode, 0, done.stdout[-3000:])
        self.assertRegex(done.stdout, r"vtoon_sl_gate_test: \d+ checks, 0 failures")
        self.assertNotIn("FAIL", done.stdout)


if __name__ == "__main__":
    unittest.main()
