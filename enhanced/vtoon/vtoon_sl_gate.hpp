#pragma once
// When the M2 may create its hidden swap chain without racing the start of NVIDIA Streamline.
//
// The crash of 26/12 and 28-29/12/2026 (sl.pcl.dll 0xC0000409 +0x17759, a `__fastfail` in slOnPluginStartup): the present hook of the M2 needs the entries of
// IDXGISwapChain, so the plugin created a hidden 64x64 swap chain from its own thread (`AttachM2Present`). The Streamline interposer of the game (sl.interposer.dll 2.9.1.0)
// replaces slots of the native IDXGIFactory vtable of dxgi.dll, so that call enters `getBeforeHooks` -> `initializePlugins`, which reads its state (a DWORD, RVA 0x82ED8)
// BEFORE taking its mutex and never again: when the game's own thread is still starting the plugins (state 1) ours waits for the mutex and then starts them AGAIN, and
// sl.pcl dies on its "provider already registered" guard. Eight minidumps carry the same stack (VToonTrace.asi -> sl.interposer -> sl.pcl). The state turns 2 only after every
// plugin started, and `initializePlugins` then returns at once for every caller. So the hidden swap chain waits for state 2.
//
// Rules (audits of 29/12/2026: Opus, Codex and agy found the holes of the first version):
// - Streamline is not in this installation (no sl.interposer.dll beside the game): nothing to race, attach now (the old behaviour).
// - The file is there but the module is not loaded (the game has not loaded it yet, or the reference could not be taken): the order of the game's start is not ours, so it waits
//   like another build (below) until the module shows up, or the game renders and it never does (round 3 of the audits: Opus 1 and Codex N1).
// - The interposer is the known build (its PE time stamp and image size): state 2, held for kSettleAfterReadyMs, lets the attach through. State 0 (slInit not called yet) does
//   not, at first: if our call went in then, ours would start the plugins first and the `slSetD3DDevice` of the game would find them started (the inverse order). Only when the
//   game has rendered for kGraceStateZeroMs after kListsBeforeAttach direct lists and the state is STILL 0 (a machine where Streamline never starts: no NVIDIA adapter) does it
//   attach: slInit comes before the first frame, so by then it is not coming (Opus 2). State 1 (starting) never lets it through.
// - Another build: the state cannot be read, so the attach waits for kListsBeforeAttach lists executed on a DIRECT queue (the game's render queue; a copy queue or the overlay of
//   the Social Club may execute lists early) plus kGraceAfterListsMs.
// - A read that fails (the module is going away) is never a permission. The module is held with a reference while it is read.
// - The wait itself has no time limit: while the rules above say wait, nothing is injected (a queue chosen by the count of executed lists is the way that elected the queue of the
//   Social Club overlay, crash of 26/12, and the count no longer chooses anything); the log says once, after kReportWaitMs, that it still waits. A try of the hidden swap chain that
//   FAILS is repeated up to kMaxAttachTries times, each one only after the whole decision was taken again (the pause between two tries is a stretch in which the game can start
//   Streamline); after the last one the present hook is not there and the M2 stays off.
// - State 3 (`unloadPlugins` ran) is like state 0: nothing is going to start the plugins.
// The decision is a pure function and the whole wait is a template (RunDeferredAttach), so vtoon_sl_gate_test.cpp drives the real flow with a fake clock, a fake interposer and
// real threads.
#include <atomic>
#include <cstdint>
#include <windows.h>

namespace vtoon_sl {
constexpr uint32_t kBuildStamp = 0x68CA9706u;      // sl.interposer.dll 2.9.1.0 (the one the game ships on 29/12/2026): IMAGE_FILE_HEADER.TimeDateStamp
constexpr uint32_t kBuildImageSize = 0x89000u;     // and IMAGE_OPTIONAL_HEADER.SizeOfImage
constexpr uint32_t kStateRva = 0x82ED8u;           // the DWORD `initializePlugins` compares with 1: 0 not started, 1 starting, 2 every plugin started
constexpr uint32_t kStateStarting = 1u;
constexpr uint32_t kStateReady = 2u;
constexpr uint32_t kStateUnloaded = 3u;            // `unloadPlugins` ran (slShutdown): no plugin start is coming, as in state 0 (Opus, round 3b)
constexpr uint32_t kMaxAttachTries = 3;            // the hidden swap chain is tried this many times, each through the gate again
constexpr uint64_t kRetryWaitMs = 300;             // the pause between two tries
constexpr uint64_t kSettleAfterReadyMs = 1500;     // known build: how long the state has to be 2 (the hooks of the plugins settle a moment after the flip)
constexpr uint32_t kListsBeforeAttach = 100;       // another build: lists executed on a direct queue
constexpr uint64_t kGraceAfterListsMs = 10000;     // another build: time after the last of those lists
constexpr uint64_t kGraceStateZeroMs = 60000;      // known build whose state is STILL 0: time after those lists (Streamline never started in this session)
constexpr uint64_t kReportWaitMs = 60000;          // the log says once that it still waits
constexpr uint32_t kPollMs = 20;

enum class StateRead { Known, Unknown, Failed };   // the known build and its state; another build (or not an image); a read that faulted
enum class Verdict { Wait, AttachNow, Cancelled };

struct GateInput {
    bool interposerLoaded{};
    bool interposerOnDisk{};   // sl.interposer.dll is in the folder of the game: a module that is not loaded may still be loaded by the game
    StateRead read{StateRead::Failed};
    uint32_t state{};
    uint64_t msSinceReady{};   // known build: how long the state has been kStateReady (0 when it is not)
    bool listsSeen{};          // another build: kListsBeforeAttach lists executed on a direct queue
    uint64_t msSinceLists{};
    uint64_t msWaited{};
};

inline Verdict Decide(const GateInput& in) {
    if (!in.interposerLoaded) {
        if (!in.interposerOnDisk) return Verdict::AttachNow;
        return (in.listsSeen && in.msSinceLists >= kGraceAfterListsMs) ? Verdict::AttachNow : Verdict::Wait;  // not loaded yet, or the reference failed: never a permission by itself
    }
    switch (in.read) {
        case StateRead::Known:
            if (in.state == kStateReady) return in.msSinceReady >= kSettleAfterReadyMs ? Verdict::AttachNow : Verdict::Wait;
            if (in.state == 0u || in.state == kStateUnloaded) return (in.listsSeen && in.msSinceLists >= kGraceStateZeroMs) ? Verdict::AttachNow : Verdict::Wait;
            return Verdict::Wait;
        case StateRead::Unknown:
            return (in.listsSeen && in.msSinceLists >= kGraceAfterListsMs) ? Verdict::AttachNow : Verdict::Wait;
        default:
            return Verdict::Wait;  // a failed read is never a permission
    }
}

// The state of the interposer loaded at `module`: Known (with `*state`) only for the known build; Unknown for another build or a module that is no image; Failed when the memory
// could not be read. Plain memory reads under SEH: the module can be unloaded under the caller (the plugin holds a reference while it reads).
inline StateRead ReadState(const void* module, uint32_t* state) {
    if (!module || !state) return StateRead::Failed;
    __try {
        const auto* base = static_cast<const uint8_t*>(module);
        const auto* dos = reinterpret_cast<const IMAGE_DOS_HEADER*>(base);
        if (dos->e_magic != IMAGE_DOS_SIGNATURE || dos->e_lfanew <= 0 || dos->e_lfanew > 0x1000) return StateRead::Unknown;
        const auto* nt = reinterpret_cast<const IMAGE_NT_HEADERS64*>(base + dos->e_lfanew);
        if (nt->Signature != IMAGE_NT_SIGNATURE || nt->OptionalHeader.Magic != IMAGE_NT_OPTIONAL_HDR64_MAGIC) return StateRead::Unknown;
        if (nt->FileHeader.TimeDateStamp != kBuildStamp || nt->OptionalHeader.SizeOfImage != kBuildImageSize) return StateRead::Unknown;
        *state = *reinterpret_cast<const volatile uint32_t*>(base + kStateRva);
        return StateRead::Known;
    } __except (EXCEPTION_EXECUTE_HANDLER) {
        return StateRead::Failed;
    }
}

struct RunResult {
    Verdict verdict{Verdict::Wait};   // AttachNow: `attach` was called; Cancelled: it was not
    bool attached{};                  // what the last `attach` answered
    uint32_t tries{};                 // how many times `attach` was called (each one after the gate said yes AGAIN)
    uint64_t waitedMs{};              // until the first try
    GateInput last{};
    bool reported{};                  // `report` was called (it waited kReportWaitMs and more)
};

// The whole deferred attach. `probe()` gives a GateInput, `pause()` sleeps between two polls, `attach()` creates the hidden swap chain and hooks the present (true when hooked),
// `report(input)` says once that it still waits. The input is read AGAIN right before `attach`: the state can have gone back to "starting", and a cancel that came meanwhile
// must win. `cancel` is set by Stop().
template <class Probe, class Pause, class Attach, class Report>
inline RunResult RunDeferredAttach(Probe&& probe, Pause&& pause, Attach&& attach, Report&& report, const std::atomic<bool>& cancel) {
    RunResult result;
    for (;;) {
        if (cancel.load(std::memory_order_acquire)) {
            result.verdict = Verdict::Cancelled;
            return result;
        }
        const GateInput input = probe();
        result.last = input;
        if (Decide(input) == Verdict::AttachNow) {
            const GateInput again = probe();
            result.last = again;
            if (Decide(again) == Verdict::AttachNow && !cancel.load(std::memory_order_acquire)) {
                result.verdict = Verdict::AttachNow;
                if (result.tries == 0) result.waitedMs = again.msWaited;
                ++result.tries;
                result.attached = attach();
                if (result.attached || result.tries >= kMaxAttachTries) return result;
                // a failed try left no hook behind, so it can be tried again, but never on the old permission: the pause is a stretch in which the game can load the interposer or
                // start Streamline, so the loop reads everything again before the next try (audit round 3b: Codex R1)
                for (uint64_t waited = 0; waited < kRetryWaitMs && !cancel.load(std::memory_order_acquire); waited += kPollMs) pause();
                continue;
            }
        } else if (!result.reported && input.msWaited >= kReportWaitMs) {
            result.reported = true;
            report(input);
        }
        pause();
    }
}
}  // namespace vtoon_sl
