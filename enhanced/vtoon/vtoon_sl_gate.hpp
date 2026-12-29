#pragma once
// When the M2 may create its hidden swap chain without racing the start of NVIDIA Streamline.
//
// The crash of 26/12 and 28-29/12/2026 (sl.pcl.dll 0xC0000409 +0x17759, `__fastfail(FAST_FAIL_INVALID_ARG)` in `slOnPluginStartup`): the present hook of the M2 needs the
// entries of IDXGISwapChain, so the plugin created a hidden 64x64 swap chain from its own thread (`AttachM2Present`). The Streamline interposer of the game
// (sl.interposer.dll 2.9.1.0) replaces slots of the native IDXGIFactory vtable of dxgi.dll, so that call enters `getBeforeHooks` -> `initializePlugins`, which reads its
// state (DWORD, RVA 0x82ED8) BEFORE taking its mutex and never reads it again: when the game's own thread is still starting the plugins (state 1) ours waits for the mutex and
// then starts them AGAIN, and sl.pcl dies on its "provider already registered" guard. Eight minidumps carry the same stack (VToonTrace.asi -> sl.interposer -> sl.pcl).
// The state only turns 2 after every plugin started; `initializePlugins` then returns at once for every caller. So the hidden swap chain waits for state 2.
//
// - Streamline not loaded: nothing to race, attach now (the old behaviour).
// - The interposer is the build above (checked by its PE time stamp and image size): wait for the state to be 2. State 0 (the game never called slInit) is only waited
//   for a while, then it is safe too (`initializePlugins` ignores every state but 1).
// - Another build: the state cannot be read, so wait for the game to execute a command list (it does that after it set its device up, Streamline included) and a grace
//   time after it.
// - It never takes more than kGiveUpMs: then the hook is not attached and the M2 chooses its queue by the count of executed lists (the way for "no present hook").
// The decision is a pure function and the wait is a template, so the unit test (vtoon_sl_gate_test.cpp) drives them with a fake clock, a fake interposer and real threads.
#include <atomic>
#include <cstdint>
#include <windows.h>

namespace vtoon_sl {
constexpr uint32_t kBuildStamp = 0x68CA9706u;      // sl.interposer.dll 2.9.1.0 (the one the game ships on 29/12/2026): IMAGE_FILE_HEADER.TimeDateStamp
constexpr uint32_t kBuildImageSize = 0x89000u;     // and IMAGE_OPTIONAL_HEADER.SizeOfImage
constexpr uint32_t kStateRva = 0x82ED8u;           // the DWORD `initializePlugins` compares with 1: 0 not started, 1 starting, 2 every plugin started
constexpr uint32_t kStateStarting = 1u;
constexpr uint32_t kStateReady = 2u;
constexpr uint64_t kGraceAfterFirstListMs = 3000;  // another build: time after the first list the game executed
constexpr uint64_t kIdleStateMs = 20000;           // this build, state 0: the game may be about to call slInit, so it is only waited for this long
constexpr uint64_t kGiveUpMs = 60000;
constexpr uint32_t kPollMs = 20;

enum class Verdict { Wait, AttachNow, GiveUp, Cancelled };

struct GateInput {
    bool interposerLoaded{};
    bool stateKnown{};            // the build is the known one and the state could be read
    uint32_t state{};
    bool listSeen{};              // the game executed a command list (another build only)
    uint64_t msSinceFirstList{};
    uint64_t msWaited{};
};

inline Verdict Decide(const GateInput& in) {
    if (!in.interposerLoaded) return Verdict::AttachNow;
    if (in.stateKnown) {
        if (in.state == kStateReady) return Verdict::AttachNow;
        if (in.state == 0u && in.msWaited >= kIdleStateMs) return Verdict::AttachNow;  // slInit was never called: `initializePlugins` ignores every state but 1
        return in.msWaited >= kGiveUpMs ? Verdict::GiveUp : Verdict::Wait;
    }
    if (in.listSeen && in.msSinceFirstList >= kGraceAfterFirstListMs) return Verdict::AttachNow;
    return in.msWaited >= kGiveUpMs ? Verdict::GiveUp : Verdict::Wait;
}

// The state of the interposer loaded at `module`, only when it is the known build. Plain memory reads under SEH: the module can be unloaded under the caller.
inline bool ReadState(const void* module, uint32_t* state) {
    if (!module || !state) return false;
    __try {
        const auto* base = static_cast<const uint8_t*>(module);
        const auto* dos = reinterpret_cast<const IMAGE_DOS_HEADER*>(base);
        if (dos->e_magic != IMAGE_DOS_SIGNATURE || dos->e_lfanew <= 0 || dos->e_lfanew > 0x1000) return false;
        const auto* nt = reinterpret_cast<const IMAGE_NT_HEADERS64*>(base + dos->e_lfanew);
        if (nt->Signature != IMAGE_NT_SIGNATURE || nt->OptionalHeader.Magic != IMAGE_NT_OPTIONAL_HDR64_MAGIC) return false;
        if (nt->FileHeader.TimeDateStamp != kBuildStamp || nt->OptionalHeader.SizeOfImage != kBuildImageSize) return false;
        *state = *reinterpret_cast<const volatile uint32_t*>(base + kStateRva);
        return true;
    } __except (EXCEPTION_EXECUTE_HANDLER) {
        return false;
    }
}

// Polls `probe()` (a GateInput) until the verdict is not Wait or `cancel` is set. `pause()` sleeps between two polls. `last` (optional) gets the input of the last poll.
template <class Probe, class Pause>
inline Verdict WaitUntilSafe(Probe&& probe, Pause&& pause, const std::atomic<bool>& cancel, GateInput* last = nullptr) {
    for (;;) {
        if (cancel.load(std::memory_order_acquire)) return Verdict::Cancelled;
        const GateInput input = probe();
        if (last) *last = input;
        const Verdict verdict = Decide(input);
        if (verdict != Verdict::Wait) return verdict;
        pause();
    }
}
}  // namespace vtoon_sl
