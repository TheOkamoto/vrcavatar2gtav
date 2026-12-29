#pragma once
// The deferred attach of the M2 (included by vtoon_live.hpp, inside namespace vtoon_live: it uses `methods`, the globals of vtoon_live_m2.hpp and Stop()'s cancel flag).
// The deferred attach of the present hook of the M2 (vtoon_sl_gate.hpp): waits until Streamline has started its plugins, then creates the hidden swap chain, so the DXGI call
// never runs inside the interposer while the game's own thread is in it (the crash in sl.pcl.dll of 26/12 and 28-29/12/2026). Runs on a thread of its own, never inside a hook.
// It never gives up: until it attaches, ChooseMainQueue waits for m2PresentAttachDone (a queue chosen by the count of lists is the way the overlay of the Social Club was elected).
inline DWORD WINAPI DeferredPresentAttach(void*) {
    const uint64_t began = GetTickCount64();
    uint64_t readySince = 0;
    const bool onDisk = StreamlineOnDisk() || m2SlOnDiskAtStart.load(std::memory_order_acquire);  // the evidence of Start() is kept: a failed query later does not take it back
    // The module is held with ONE reference from the moment it is seen until the thread ends: the reading of its state, the decision and the swap chain all happen with it mapped,
    // and a reference that could not be taken is not "unloaded" while the file is there (audit round 3: Codex #8 and N1)
    HMODULE held{};
    const auto probe = [&]() {
        vtoon_sl::GateInput input{};
        input.interposerOnDisk = onDisk;
        if (!held) GetModuleHandleExW(0, L"sl.interposer.dll", &held);
        input.interposerLoaded = held != nullptr;
        const uint64_t listsAt = m2ListsTick.load(std::memory_order_acquire);  // before the clock: the clock is never behind it
        if (input.interposerLoaded) input.read = vtoon_sl::ReadState(held, &input.state);
        const uint64_t now = GetTickCount64();
        if (input.read == vtoon_sl::StateRead::Known && input.state == vtoon_sl::kStateReady) {
            if (!readySince) readySince = now;  // the clock is read AFTER the state: the settle time never counts a moment before the first sight of state 2 (Codex N2)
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
        // ONE try: a failed one leaves no hook behind, and RunDeferredAttach makes the next one only after the whole decision was taken again (the pause between two tries is a stretch
        // in which the game can load the interposer or start Streamline: audit round 3b, Codex R1)
        ID3D12CommandQueue* const queue = m2GateQueue.load(std::memory_order_acquire);
        const bool attached = queue && AttachM2Present(queue, methods[20], methods[21]);
        m2PresentHooked.store(attached, std::memory_order_release);
        return attached;
    };
    const auto report = [&](const vtoon_sl::GateInput& input) {
        char text[160]{};
        std::snprintf(text, sizeof(text), "still waiting for Streamline after %llu ms (module %s, state %s%u, direct lists %s): the queue is not chosen and nothing is injected until it has started",
                      static_cast<unsigned long long>(input.msWaited), input.interposerLoaded ? "loaded" : "not loaded", input.read == vtoon_sl::StateRead::Known ? "" : "unreadable, last ", input.state,
                      input.listsSeen ? "seen" : "not yet");
        if (g_m2) g_m2->NoteQueueNote(text);
    };
    const vtoon_sl::RunResult result = vtoon_sl::RunDeferredAttach(probe, [] { Sleep(vtoon_sl::kPollMs); }, attach, report, m2SlGateCancel);
    if (held) FreeLibrary(held);  // the reference of the whole wait
    m2PresentAttachDone.store(true, std::memory_order_release);  // ChooseMainQueue waits for this: the queue is only chosen once the present can tell
    m2SlGateActive.store(false, std::memory_order_release);
    if (ID3D12CommandQueue* const queue = m2GateQueue.exchange(nullptr, std::memory_order_acq_rel)) queue->Release();
    if (result.verdict == vtoon_sl::Verdict::AttachNow && g_m2) {
        char text[160]{};
        std::snprintf(text, sizeof(text), "present hook %s after %llu ms waiting for Streamline, %u try(ies) (%s)",
                      result.attached ? "attached" : "NOT attached", static_cast<unsigned long long>(result.waitedMs), static_cast<unsigned>(result.tries),
                      !result.last.interposerLoaded ? (onDisk ? "interposer never loaded: lists of the game" : "no interposer") : (result.last.read == vtoon_sl::StateRead::Known ? "interposer state read" : "lists of the game"));
        g_m2->NoteQueueNote(text);
    }
    // The LAST thing the thread does: if Stop() asked for the end while the swap chain was made, or while the lines above ran, the hooks of the present come down here, by the only
    // owner they have. Stop() skips them when this thread did not end in 5 s, and a cancel that came after this line finds the thread over (audit round 3b: Codex R3).
    if (result.attached && m2SlGateCancel.load(std::memory_order_acquire)) {
        m2PresentHooked.store(false, std::memory_order_release);  // first: nothing counts on the present while its hooks come down
        methods[20].Detach();
        methods[21].Detach();
    }
    return 0;
}
