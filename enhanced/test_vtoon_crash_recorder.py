"""The recorder of the heap corruption that killed the Enhanced while it loaded (26/12/2026), and the log of a failed present."""
from pathlib import Path
import re
import unittest

VTOON = Path(__file__).resolve().parent / "vtoon"
RECORDER = (VTOON / "vtoon_crash_recorder.hpp").read_text(encoding="utf-8")
ASI = (VTOON / "vtoon_asi.cpp").read_text(encoding="utf-8")
LIVE_M2 = (VTOON / "vtoon_live_m2.hpp").read_text(encoding="utf-8")
RUNTIME = (VTOON / "u2r_morph_gen9_runtime.hpp").read_text(encoding="utf-8")


def squeeze(text):
    return re.sub(r"\s+", " ", text)


class CrashRecorderTest(unittest.TestCase):
    def test_only_the_heap_corruption_is_recorded_and_the_handler_runs_first(self):
        text = squeeze(RECORDER)
        self.assertIn("if (info->ExceptionRecord->ExceptionCode != 0xC0000374u) return EXCEPTION_CONTINUE_SEARCH;", text)
        self.assertIn("AddVectoredExceptionHandler(1, Handler)", text)
        self.assertIn("if (InterlockedExchange(&g_written, 1)) return EXCEPTION_CONTINUE_SEARCH;", text)  # one report, whatever the threads do
        self.assertTrue(text.count("return EXCEPTION_CONTINUE_SEARCH;") >= 3)  # it never swallows the exception: the game dies as it did

    def test_nothing_is_allocated_while_the_heap_is_broken(self):
        # a std::string, a vector or a new here would walk the heap that just failed its own check
        body = RECORDER[RECORDER.index("inline void WriteStack"):RECORDER.index("// `folder`")]
        for fragment in ("std::string", "std::wstring", "std::vector", "new ", "malloc(", "std::make_"):
            self.assertNotIn(fragment, body)
        self.assertIn("CaptureStackBackTrace(0, 62, frames, nullptr)", body)
        self.assertIn("MiniDumpWriteDump", RECORDER)
        self.assertIn('LoadLibraryW(L"dbghelp.dll")', RECORDER)  # no import library to add to the build
        # audit 66 (Opus 6, agy 8, Codex 17): the library is loaded when the plugin installs, never inside the handler, and the dump holds no memory the stacks point to
        handler_part = RECORDER[RECORDER.index("inline void WriteDump"):RECORDER.index("// `folder`")]
        self.assertNotIn("LoadLibrary", handler_part)
        self.assertLess(RECORDER.index("inline bool Install"), RECORDER.index('LoadLibraryW(L"dbghelp.dll")'))
        self.assertNotIn("IndirectlyReferencedMemory", RECORDER)

    def test_the_text_never_reads_past_the_line_buffer(self):
        text = squeeze(RECORDER)
        self.assertIn("inline DWORD Written(int result, size_t size)", text)  # snprintf returns the size it WANTED: a long module name must not make WriteFile read past `line`
        self.assertEqual(text.count("Written(first, sizeof(line))") + text.count("Written(length, sizeof(line))"), 2)
        self.assertNotIn("static_cast<DWORD>(length)", text)

    def test_the_plugin_installs_unless_the_ini_says_no(self):
        text = squeeze(ASI)
        self.assertIn('#include "vtoon_crash_recorder.hpp"', text)
        self.assertIn('GetPrivateProfileIntW(L"Global", L"crash_report", 1, (folder + L"VToonTrace.ini").c_str()) != 0', text)
        self.assertIn("vtoon_crash::Install(folder.c_str())", text)

    def test_failed_present_says_why_the_device_went_away(self):
        text = squeeze(LIVE_M2)
        self.assertIn("if (SUCCEEDED(result) || !g_m2) return;", text)
        self.assertIn("device->GetDeviceRemovedReason()", text)
        self.assertIn("if (counted) NotePresentResult(chain, result);", text)
        self.assertGreaterEqual(text.count("NotePresentResult(chain, result);"), 2)  # Present and Present1
        runtime = squeeze(RUNTIME)
        self.assertIn("void OnPresentFailed(HRESULT result, HRESULT removedReason) {", runtime)
        self.assertIn("presentFailures_.fetch_add(1, std::memory_order_relaxed) < 20u", runtime)  # the log must not grow with the play time


class QueueChoiceTest(unittest.TestCase):
    """The crash of 26/12/2026: the Social Club overlay thread ran the injection (SocialClubD3D12Renderer -> M2Execute -> Inject -> free)."""

    def test_only_the_swap_chain_of_the_game_window_drives_the_evaluation(self):
        text = squeeze(LIVE_M2)
        self.assertIn('!wcscmp(text, L"grcWindow")', text)
        self.assertIn('!wcsncmp(text, L"Grand Theft Auto", 16)', text)
        self.assertGreaterEqual(text.count("&& IsGameSwapChain(chain);"), 2)  # Present and Present1
        self.assertIn("if (game && !m2GameQueue.load(std::memory_order_acquire) && SUCCEEDED(chain->GetDevice(IID_PPV_ARGS(&queue))) && queue) {", text)
        self.assertIn("m2GameQueue.compare_exchange_strong(none, queue.Get(), std::memory_order_acq_rel);", text)  # stored once, whoever gets there first

    def test_the_main_queue_is_the_queue_of_that_swap_chain_and_never_count_while_the_present_hook_works(self):
        text = squeeze(LIVE_M2)
        choose = text[text.index("inline void ChooseMainQueue"):text.index("inline void STDMETHODCALLTYPE M2Execute")]
        self.assertIn('settle(gameQueue, "the swap chain of the game window");', choose)
        self.assertIn("m2PresentHooked.load(std::memory_order_acquire) || !m2PresentAttachDone.load(std::memory_order_acquire)", choose)
        self.assertLess(choose.index("m2PresentHooked.load"), choose.index("m2Calls++ < 900"))  # the count only runs when there is no present hook (and the attach is over): it names a leader, it elects nothing
        self.assertIn("else m2MainRefused.store(true, std::memory_order_release);", choose)  # a queue of another device is refused, once
        self.assertIn("std::lock_guard<std::mutex> hold(m2ChooseMutex);", choose)  # one thread at a time chooses
        self.assertIn("if (m2Main.load(std::memory_order_acquire) || m2MainRefused.load(std::memory_order_acquire)) return;", choose)

    def test_queue_of_another_device_is_refused(self):
        text = squeeze(RUNTIME)
        self.assertIn("owner.Get() == device_", text)
        self.assertIn("ANOTHER device than the copies: nothing is injected", text)

    def test_one_thread_at_time_from_the_record_to_the_fence_signal(self):
        text = squeeze(RUNTIME)
        inject = text[text.index("ID3D12CommandList* Inject() {"):text.index("void Submitted(")]
        self.assertIn("std::unique_lock<std::mutex> turn(injectMutex_, std::try_to_lock);", inject)
        self.assertIn("if (!turn.owns_lock()) return nullptr;", inject)
        self.assertIn("turn.release();", inject)  # locked until Submitted
        self.assertIn("if (!writer_.Submitted(queue))", text)
        self.assertIn("injectMutex_.unlock();", text)

    def test_when_the_swap_chain_gives_no_queue_the_thread_that_presents_the_game_window_decides(self):
        # 26/12/2026: the swap chain of the game answered no queue to GetDevice, so no main queue was ever chosen and the injection never ran
        text = squeeze(LIVE_M2)
        self.assertIn("inline std::atomic<DWORD> m2GameThread{0};", text)
        self.assertGreaterEqual(text.count("if (counted) m2GameThread.store(GetCurrentThreadId(), std::memory_order_relaxed);"), 2)  # Present and Present1
        choose = text[text.index("inline void ChooseMainQueue"):text.index("inline void STDMETHODCALLTYPE M2Execute")]
        self.assertIn("thread == gameThread && queue->GetDesc().Type == D3D12_COMMAND_LIST_TYPE_DIRECT", choose)
        self.assertIn("the queue that executes lists on the thread that presents the game window", choose)
        self.assertIn("NoteExecuteSeen(queue, GetCurrentThreadId());", text)  # the log says who submits where, once per pair
        self.assertIn("if (count >= 16) return;", text)  # and never more than sixteen lines

    def test_audit_no_shared_global_of_the_queue_choice_is_plain_variable(self):
        # Opus 11, agy 2, Codex 4/5: the globals that several threads read and write are atomic or under a mutex; the hot path of every executed list is one atomic read
        text = squeeze(LIVE_M2)
        for declaration in ("inline std::atomic<ID3D12CommandQueue*> m2Main{nullptr};", "inline std::atomic<bool> m2MainRefused{false};",
                            "inline std::atomic<bool> m2PresentHooked{false};", "inline std::atomic<bool> m2PresentAttachDone{false};", "std::atomic<unsigned> known{0};"):
            self.assertIn(declaration, text)
        self.assertNotIn("volatile", text)
        execute = text[text.index("inline void STDMETHODCALLTYPE M2Execute"):]
        self.assertIn("ID3D12CommandQueue* const main = m2Main.load(std::memory_order_acquire); if (queue == main) {", execute)
        live = (VTOON / "vtoon_live.hpp").read_text(encoding="utf-8")
        self.assertLess(live.index("m2PresentAttachDone.store(true"), live.index("methods[19].Attach(dummyQueue.Get(), 10, M2Execute"))  # the present is hooked before the execute

    def test_audit_66_swap_chain_table_renews_its_oldest_entry_and_asks_again(self):
        text = squeeze(LIVE_M2)
        self.assertIn("constexpr unsigned kM2Chains = 8;", text)
        self.assertIn("slot = &m2Chains[m2ChainNext++ % kM2Chains];", text)  # full: the oldest goes, no more asking the window at every present
        self.assertIn("if ((++entry.hits & 63u) != 0u && entry.window && IsWindow(entry.window)) return entry.isGame;", text)  # every 64th time (or a gone window) it asks again
        self.assertIn("m2ChainLogs < 16u", text)
        self.assertIn('g_m2->DisableInjection("m2: the device was removed or reset: injection stopped");', text)


if __name__ == "__main__":
    unittest.main()
