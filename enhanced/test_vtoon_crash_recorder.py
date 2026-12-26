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
        self.assertIn("if (game && !m2GameQueue && SUCCEEDED(chain->GetDevice(IID_PPV_ARGS(&queue)))) m2GameQueue = queue.Get();", text)

    def test_the_main_queue_is_the_queue_of_that_swap_chain_and_never_count_while_the_present_hook_works(self):
        text = squeeze(LIVE_M2)
        execute = text[text.index("inline void STDMETHODCALLTYPE M2Execute"):]
        self.assertIn('g_m2->NoteMainQueue(m2GameQueue, "the swap chain of the game window")', execute)
        self.assertIn("if (m2PresentHooked) { // wait for the present of the game window to tell }", execute)
        self.assertLess(execute.index("m2PresentHooked"), execute.index("m2Calls++ < 900"))  # the count is only the way when there is no present hook
        self.assertIn("else m2MainRefused = true;", execute)  # a queue of another device is refused, once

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
        self.assertIn("writer_.Submitted(queue); injectMutex_.unlock();", text)

    def test_when_the_swap_chain_gives_no_queue_the_thread_that_presents_the_game_window_decides(self):
        # 26/12/2026: the swap chain of the game answered no queue to GetDevice, so no main queue was ever chosen and the injection never ran
        text = squeeze(LIVE_M2)
        self.assertIn("inline volatile DWORD m2GameThread{};", text)
        self.assertGreaterEqual(text.count("if (counted) m2GameThread = GetCurrentThreadId();"), 2)  # Present and Present1
        execute = text[text.index("inline void STDMETHODCALLTYPE M2Execute"):]
        self.assertIn("thread == m2GameThread && queue->GetDesc().Type == D3D12_COMMAND_LIST_TYPE_DIRECT", execute)
        self.assertIn("the queue that executes lists on the thread that presents the game window", execute)
        self.assertIn("NoteExecuteSeen(queue, thread);", execute)  # the log says who submits where, once per pair
        self.assertIn("if (known >= 16) return;", text)  # and never more than sixteen lines


if __name__ == "__main__":
    unittest.main()
