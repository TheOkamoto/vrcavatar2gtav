#pragma once
// The deferred attach of the M2 (included by vtoon_live.hpp, inside namespace vtoon_live: it uses `methods`, the globals of vtoon_live_m2.hpp and Stop()'s cancel flag).
// The deferred attach of the present hook of the M2 (vtoon_sl_gate.hpp): waits until Streamline has started its plugins, then creates the hidden swap chain, so the DXGI call
// never runs inside the interposer while the game's own thread is in it (the crash in sl.pcl.dll of 26/12 and 28-29/12/2026). Runs on a thread of its own, never inside a hook.
// It never gives up: until it attaches, ChooseMainQueue waits for m2PresentAttachDone (a queue chosen by the count of lists is the way the overlay of the Social Club was elected).
inline DWORD WINAPI DeferredPresentAttach(void*) {
    const uint64_t began = GetTickCount64();
    uint64_t readySince = 0;
    const auto probe = [&]() {
        vtoon_sl::GateInput input{};
        HMODULE interposer{};
        // GetModuleHandleExW takes a reference: the module cannot go away while its state is read (released below)
        input.interposerLoaded = GetModuleHandleExW(0, L"sl.interposer.dll", &interposer) && interposer;
        const uint64_t listsAt = m2ListsTick.load(std::memory_order_acquire);  // before the clock: the clock is never behind it
        const uint64_t now = GetTickCount64();
        if (input.interposerLoaded) {
            input.read = vtoon_sl::ReadState(interposer, &input.state);
            FreeLibrary(interposer);
        }
        if (input.read == vtoon_sl::StateRead::Known && input.state == vtoon_sl::kStateReady) {
            if (!readySince) readySince = now;
            input.msSinceReady = now - readySince;
        } else {
            readySince = 0;
        }
        input.listsSeen = listsAt != 0;
        input.msSinceLists = (listsAt != 0 && now >= listsAt) ? now - listsAt : 0;
        input.msWaited = now - began;
        return input;
    };
    const auto attach = [&]() {
        ID3D12CommandQueue* const queue = m2GateQueue.load(std::memory_order_acquire);
        const bool attached = queue && AttachM2Present(queue, methods[20], methods[21]);
        m2PresentHooked.store(attached, std::memory_order_release);
        return attached;
    };
    const auto report = [&](const vtoon_sl::GateInput& input) {
        char text[160]{};
        std::snprintf(text, sizeof(text), "still waiting for Streamline after %llu ms (state %u): the queue is not chosen and nothing is injected until it has started",
                      static_cast<unsigned long long>(input.msWaited), input.state);
        if (g_m2) g_m2->NoteQueueNote(text);
    };
    const vtoon_sl::RunResult result = vtoon_sl::RunDeferredAttach(probe, [] { Sleep(vtoon_sl::kPollMs); }, attach, report, m2SlGateCancel);
    if (result.verdict == vtoon_sl::Verdict::AttachNow && m2SlGateCancel.load(std::memory_order_acquire)) {
        methods[20].Detach();  // Stop() came while the swap chain was made: its hooks do not stay (Stop() waits for this thread before it detaches the rest)
        methods[21].Detach();
    }
    m2PresentAttachDone.store(true, std::memory_order_release);  // ChooseMainQueue waits for this: the queue is only chosen once the present can tell
    m2SlGateActive.store(false, std::memory_order_release);
    if (ID3D12CommandQueue* const queue = m2GateQueue.exchange(nullptr, std::memory_order_acq_rel)) queue->Release();
    if (result.verdict == vtoon_sl::Verdict::AttachNow && g_m2) {
        char text[160]{};
        std::snprintf(text, sizeof(text), "present hook %s after %llu ms waiting for Streamline (%s)", result.attached ? "attached" : "NOT attached",
                      static_cast<unsigned long long>(result.waitedMs), !result.last.interposerLoaded ? "interposer gone" : (result.last.read == vtoon_sl::StateRead::Known ? "interposer state read" : "lists of the game"));
        g_m2->NoteQueueNote(text);
    }
    return 0;
}
