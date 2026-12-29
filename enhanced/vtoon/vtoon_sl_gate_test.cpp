// Offline test of vtoon_sl_gate.hpp (no GPU): the decision table, the wait with a fake clock, the reader of the interposer state (a fake image, an unreadable address
// and, when the game is installed, the real sl.interposer.dll), and a model of the crash of 26/12 and 28-29/12/2026 with real threads: the OLD flow (the hidden swap chain
// is created at once) starts the plugins of Streamline twice in a good part of the runs, the NEW flow (wait for the state) never does.
#include "vtoon_sl_gate.hpp"

#include <chrono>
#include <cstdio>
#include <cstring>
#include <mutex>
#include <random>
#include <string>
#include <thread>
#include <vector>

namespace {
int checks = 0;
int failures = 0;

void Expect(bool condition, const char* what) {
    ++checks;
    if (!condition) {
        std::printf("FAIL %s\n", what);
        ++failures;
    }
}

using vtoon_sl::GateInput;
using vtoon_sl::Verdict;

GateInput Loaded(bool known, uint32_t state, uint64_t waited, bool list = false, uint64_t sinceList = 0) {
    GateInput in;
    in.interposerLoaded = true;
    in.stateKnown = known;
    in.state = state;
    in.listSeen = list;
    in.msSinceFirstList = sinceList;
    in.msWaited = waited;
    return in;
}

void DecisionTable() {
    // Streamline not loaded: nothing to race
    GateInput none;
    Expect(vtoon_sl::Decide(none) == Verdict::AttachNow, "no Streamline: attach now");
    none.msWaited = 999999;
    Expect(vtoon_sl::Decide(none) == Verdict::AttachNow, "no Streamline: attach now at any time");
    // the known build: only state 2 attaches at once
    Expect(vtoon_sl::Decide(Loaded(true, 2, 0)) == Verdict::AttachNow, "state 2 (every plugin started): attach");
    Expect(vtoon_sl::Decide(Loaded(true, 1, 0)) == Verdict::Wait, "state 1 (starting): wait");
    Expect(vtoon_sl::Decide(Loaded(true, 1, 59999)) == Verdict::Wait, "state 1 just before the limit: still wait");
    Expect(vtoon_sl::Decide(Loaded(true, 1, 60000)) == Verdict::GiveUp, "state 1 at the limit: give up, never attach inside the start");
    Expect(vtoon_sl::Decide(Loaded(true, 1, 600000)) == Verdict::GiveUp, "state 1 long after the limit: give up");
    Expect(vtoon_sl::Decide(Loaded(true, 2, 600000)) == Verdict::AttachNow, "state 2 wins over the limit");
    Expect(vtoon_sl::Decide(Loaded(true, 0, 0)) == Verdict::Wait, "state 0 (slInit not called yet): wait a while");
    Expect(vtoon_sl::Decide(Loaded(true, 0, 19999)) == Verdict::Wait, "state 0 just before the idle limit: wait");
    Expect(vtoon_sl::Decide(Loaded(true, 0, 20000)) == Verdict::AttachNow, "state 0 for 20 s: Streamline is not being started, it is safe");
    Expect(vtoon_sl::Decide(Loaded(true, 3, 70000)) == Verdict::GiveUp, "an unknown state (3) is never safe to enter: give up at the limit");
    Expect(vtoon_sl::Decide(Loaded(true, 3, 20000)) == Verdict::Wait, "an unknown state (3) does not use the idle rule of state 0");
    // another build: the state is unreadable; the game's first list plus a grace
    Expect(vtoon_sl::Decide(Loaded(false, 0, 0)) == Verdict::Wait, "unknown build, no list yet: wait");
    Expect(vtoon_sl::Decide(Loaded(false, 0, 5000, true, 0)) == Verdict::Wait, "unknown build, list just seen: wait for the grace");
    Expect(vtoon_sl::Decide(Loaded(false, 0, 5000, true, 2999)) == Verdict::Wait, "unknown build, 1 ms before the grace: wait");
    Expect(vtoon_sl::Decide(Loaded(false, 0, 6000, true, 3000)) == Verdict::AttachNow, "unknown build, grace over: attach");
    Expect(vtoon_sl::Decide(Loaded(false, 0, 60000)) == Verdict::GiveUp, "unknown build and no list at the limit: give up");
    Expect(vtoon_sl::Decide(Loaded(false, 0, 61000, true, 100)) == Verdict::GiveUp, "unknown build, list too fresh at the limit: give up");
    Expect(vtoon_sl::Decide(Loaded(false, 0, 61000, true, 3000)) == Verdict::AttachNow, "unknown build, grace over beats the limit");
    // a first list seen means nothing for the known build: only the state counts
    Expect(vtoon_sl::Decide(Loaded(true, 1, 10000, true, 50000)) == Verdict::Wait, "known build, state 1, an old list: still wait for the state");
}

void WaitLoopWithFakeClock() {
    // a fake clock that moves 20 ms per poll; the state turns 2 at 5000 ms
    uint64_t now = 0;
    int polls = 0, pauses = 0;
    std::atomic<bool> cancel{false};
    GateInput last;
    auto probe = [&]() {
        ++polls;
        GateInput in = Loaded(true, now >= 5000 ? 2u : 1u, now);
        now += vtoon_sl::kPollMs;
        return in;
    };
    auto pause = [&]() { ++pauses; };
    Expect(vtoon_sl::WaitUntilSafe(probe, pause, cancel, &last) == Verdict::AttachNow, "loop: attaches when the state turns 2");
    Expect(last.state == 2 && last.msWaited >= 5000 && last.msWaited < 5100, "loop: the attach was at about 5000 ms, not before");
    Expect(pauses == polls - 1, "loop: it sleeps between polls, not after the last one");

    // never ready: gives up at the limit
    now = 0;
    polls = 0;
    auto stuck = [&]() { ++polls; GateInput in = Loaded(true, 1, now); now += vtoon_sl::kPollMs; return in; };
    Expect(vtoon_sl::WaitUntilSafe(stuck, pause, cancel, &last) == Verdict::GiveUp, "loop: state 1 forever gives up");
    Expect(last.msWaited >= vtoon_sl::kGiveUpMs && last.msWaited < vtoon_sl::kGiveUpMs + 100, "loop: it gave up at the limit, not before");

    // unknown build: the game executes a list at 8000 ms
    now = 0;
    auto unknown = [&]() { GateInput in = Loaded(false, 0, now, now >= 8000, now >= 8000 ? now - 8000 : 0); now += vtoon_sl::kPollMs; return in; };
    Expect(vtoon_sl::WaitUntilSafe(unknown, pause, cancel, &last) == Verdict::AttachNow, "loop: unknown build attaches after the first list and the grace");
    Expect(last.msWaited >= 8000 + vtoon_sl::kGraceAfterFirstListMs && last.msWaited < 8000 + vtoon_sl::kGraceAfterFirstListMs + 100, "loop: the grace is 3 s after the first list");

    // cancelled from outside (Stop()) before anything: no probe at all
    cancel.store(true);
    polls = 0;
    Expect(vtoon_sl::WaitUntilSafe(probe, pause, cancel, &last) == Verdict::Cancelled && polls == 0, "loop: a cancelled wait leaves without polling");
    // cancelled while waiting
    cancel.store(false);
    int calls = 0;
    auto cancelling = [&]() { if (++calls == 3) cancel.store(true); return Loaded(true, 1, 0); };
    Expect(vtoon_sl::WaitUntilSafe(cancelling, pause, cancel, &last) == Verdict::Cancelled, "loop: cancelled while waiting");
}

// A fake image of the interposer: headers and the state DWORD at kStateRva
uint8_t* MakeImage(uint32_t stamp, uint32_t imageSize, uint32_t state, bool commitAll) {
    const size_t span = 0x100000;
    auto* base = static_cast<uint8_t*>(VirtualAlloc(nullptr, span, MEM_RESERVE, PAGE_READWRITE));
    if (!base) return nullptr;
    VirtualAlloc(base, commitAll ? span : 0x1000, MEM_COMMIT, PAGE_READWRITE);
    auto* dos = reinterpret_cast<IMAGE_DOS_HEADER*>(base);
    dos->e_magic = IMAGE_DOS_SIGNATURE;
    dos->e_lfanew = 0x80;
    auto* nt = reinterpret_cast<IMAGE_NT_HEADERS64*>(base + 0x80);
    nt->Signature = IMAGE_NT_SIGNATURE;
    nt->FileHeader.TimeDateStamp = stamp;
    nt->OptionalHeader.Magic = IMAGE_NT_OPTIONAL_HDR64_MAGIC;
    nt->OptionalHeader.SizeOfImage = imageSize;
    if (commitAll) *reinterpret_cast<uint32_t*>(base + vtoon_sl::kStateRva) = state;
    return base;
}

void StateReader() {
    uint32_t state = 77;
    Expect(!vtoon_sl::ReadState(nullptr, &state), "reader: null module");
    uint8_t* image = MakeImage(vtoon_sl::kBuildStamp, vtoon_sl::kBuildImageSize, 2, true);
    Expect(image && vtoon_sl::ReadState(image, &state) && state == 2, "reader: the known build gives its state (2)");
    *reinterpret_cast<uint32_t*>(image + vtoon_sl::kStateRva) = 1;
    Expect(vtoon_sl::ReadState(image, &state) && state == 1, "reader: it sees the change to 1 (read at every call, not cached)");
    Expect(!vtoon_sl::ReadState(image, nullptr), "reader: null output");
    VirtualFree(image, 0, MEM_RELEASE);

    image = MakeImage(vtoon_sl::kBuildStamp + 1, vtoon_sl::kBuildImageSize, 2, true);
    state = 77;
    Expect(!vtoon_sl::ReadState(image, &state) && state == 77, "reader: another time stamp is another build: unreadable, output untouched");
    VirtualFree(image, 0, MEM_RELEASE);
    image = MakeImage(vtoon_sl::kBuildStamp, vtoon_sl::kBuildImageSize + 0x1000, 2, true);
    Expect(!vtoon_sl::ReadState(image, &state), "reader: another image size is another build");
    VirtualFree(image, 0, MEM_RELEASE);

    image = MakeImage(vtoon_sl::kBuildStamp, vtoon_sl::kBuildImageSize, 2, true);
    reinterpret_cast<IMAGE_DOS_HEADER*>(image)->e_magic = 0;
    Expect(!vtoon_sl::ReadState(image, &state), "reader: not an image (no MZ)");
    reinterpret_cast<IMAGE_DOS_HEADER*>(image)->e_magic = IMAGE_DOS_SIGNATURE;
    reinterpret_cast<IMAGE_NT_HEADERS64*>(image + 0x80)->Signature = 0;
    Expect(!vtoon_sl::ReadState(image, &state), "reader: no PE signature");
    reinterpret_cast<IMAGE_NT_HEADERS64*>(image + 0x80)->Signature = IMAGE_NT_SIGNATURE;
    reinterpret_cast<IMAGE_DOS_HEADER*>(image)->e_lfanew = 0x7fffffff;
    Expect(!vtoon_sl::ReadState(image, &state), "reader: a header offset out of range");
    VirtualFree(image, 0, MEM_RELEASE);

    // the headers are fine but the page of the state is not committed (the module went away, or a smaller image): an access violation, answered with false, no crash
    image = MakeImage(vtoon_sl::kBuildStamp, vtoon_sl::kBuildImageSize, 0, false);
    state = 77;
    Expect(image && !vtoon_sl::ReadState(image, &state) && state == 77, "reader: an unreadable state page is caught, not a crash");
    VirtualFree(image, 0, MEM_RELEASE);
}

// The real sl.interposer.dll of the game, when it is installed: the constants of the gate must be the ones of THIS file. Mapped without running its code.
void RealInterposer() {
    wchar_t env[MAX_PATH]{};
    std::wstring path = L"E:\\GTAVEnhanced\\sl.interposer.dll";
    if (GetEnvironmentVariableW(L"VTOON_SL_INTERPOSER", env, MAX_PATH) > 0) path = env;
    if (GetFileAttributesW(path.c_str()) == INVALID_FILE_ATTRIBUTES) {
        std::printf("SKIP the real sl.interposer.dll is not installed here (set VTOON_SL_INTERPOSER to test it)\n");
        return;
    }
    const HMODULE module = LoadLibraryExW(path.c_str(), nullptr, DONT_RESOLVE_DLL_REFERENCES);
    if (!module) {
        std::printf("SKIP the real sl.interposer.dll could not be mapped (%lu)\n", GetLastError());
        return;
    }
    uint32_t state = 77;
    const bool read = vtoon_sl::ReadState(module, &state);
    Expect(read, "real interposer: its time stamp and image size are the ones of the gate (the game changed Streamline? update vtoon_sl_gate.hpp)");
    Expect(read && state == 0, "real interposer: freshly mapped, never initialised: state 0");
    // A fresh state is 0 at any address, so the address itself is proved by the code that uses it: `initializePlugins` reads it at 0x522BB (mov eax, [rip+rel32]) and
    // writes 2 at 0x53221 (mov dword ptr [rip+rel32], 2), after every `slOnPluginStartup`.
    const auto* image = static_cast<const uint8_t*>(static_cast<const void*>(module));
    auto target = [&](uint32_t at, uint32_t length) {
        int32_t rel = 0;
        std::memcpy(&rel, image + at + length - 4 - (length == 10 ? 4 : 0), 4);
        return static_cast<uint32_t>(static_cast<int64_t>(at) + length + rel);
    };
    Expect(image[0x522BB] == 0x8B && image[0x522BC] == 0x05 && target(0x522BB, 6) == vtoon_sl::kStateRva, "real interposer: the state `initializePlugins` compares with 1 is at kStateRva");
    uint32_t written = 0;
    std::memcpy(&written, image + 0x53221 + 6, 4);
    Expect(image[0x53221] == 0xC7 && image[0x53222] == 0x05 && target(0x53221, 10) == vtoon_sl::kStateRva && written == vtoon_sl::kStateReady, "real interposer: kStateRva is set to 2 (kStateReady) after the plugins started");
    // and the compare of 1: `cmp eax, 1 ; jne` right after the read
    Expect(image[0x522C1] == 0x83 && image[0x522C2] == 0xF8 && image[0x522C3] == vtoon_sl::kStateStarting, "real interposer: the state is compared with kStateStarting (1) before the lock");
    FreeLibrary(module);
}

// ---- the model of the crash -------------------------------------------------------------------------------------------------------------------------------------
// FakeStreamline copies the defect of `initializePlugins` of the interposer 2.9.1: the state is read BEFORE the mutex and never again; the plugin (sl.pcl) dies when it is
// started while its provider is registered (`__fastfail` in the real one, a counter here).
struct FakeStreamline {
    std::atomic<uint32_t> state{0};
    std::mutex mutex;
    bool providerRegistered{false};  // only touched under the mutex
    std::atomic<int> started{0};
    std::atomic<int> doubleStarts{0};
    int startMs{15};
    void InitializePlugins() {
        if (state.load(std::memory_order_acquire) != 1) return;  // read before the lock: the defect
        std::lock_guard<std::mutex> hold(mutex);
        if (providerRegistered) {
            doubleStarts.fetch_add(1);  // sl.pcl: "provider already registered": __fastfail
            return;
        }
        providerRegistered = true;
        std::this_thread::sleep_for(std::chrono::milliseconds(startMs));
        started.fetch_add(1);
        state.store(2, std::memory_order_release);
    }
    void HookedDxgiCall() { InitializePlugins(); }  // getBeforeHooks: lazy start on any hooked DXGI call
};

struct ModelResult {
    int doubleStarts{};
    int attaches{};
    int runs{};
};

ModelResult RunModel(bool useGate, int runs, uint32_t seed) {
    std::mt19937 rng(seed);
    ModelResult result;
    for (int run = 0; run < runs; ++run) {
        FakeStreamline streamline;
        streamline.state.store(1);  // slInit loaded the plugins: they are to be started
        const int gameDelay = static_cast<int>(rng() % 6);   // the game's thread reaches the first hooked call
        const int ourDelay = static_cast<int>(rng() % 40);   // our thread reaches AttachM2Present
        std::atomic<int> attached{0};
        std::thread game([&] {
            std::this_thread::sleep_for(std::chrono::milliseconds(gameDelay));
            streamline.HookedDxgiCall();
        });
        std::thread ours([&] {
            std::this_thread::sleep_for(std::chrono::milliseconds(ourDelay));
            if (useGate) {
                const auto begin = std::chrono::steady_clock::now();
                std::atomic<bool> cancel{false};
                auto probe = [&]() {
                    GateInput in;
                    in.interposerLoaded = true;
                    in.stateKnown = true;
                    in.state = streamline.state.load(std::memory_order_acquire);
                    in.msWaited = static_cast<uint64_t>(std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now() - begin).count());
                    return in;
                };
                auto pause = [] { std::this_thread::sleep_for(std::chrono::milliseconds(1)); };
                if (vtoon_sl::WaitUntilSafe(probe, pause, cancel) != Verdict::AttachNow) return;
            }
            streamline.HookedDxgiCall();  // CreateSwapChainForHwnd of the hidden swap chain
            attached.fetch_add(1);
        });
        game.join();
        ours.join();
        result.doubleStarts += streamline.doubleStarts.load();
        result.attaches += attached.load();
        ++result.runs;
        Expect(streamline.started.load() == 1, "model: the plugins are started exactly once in every run");
    }
    return result;
}

void CrashModel() {
    const ModelResult old = RunModel(false, 150, 1234);
    const ModelResult fixed = RunModel(true, 150, 1234);
    std::printf("model: old flow %d double starts in %d runs; new flow %d double starts in %d runs (%d attaches)\n", old.doubleStarts, old.runs, fixed.doubleStarts, fixed.runs, fixed.attaches);
    Expect(old.doubleStarts > 10, "model: the OLD flow does start the plugins twice in a good part of the runs (the model reproduces the crash)");
    Expect(fixed.doubleStarts == 0, "model: the NEW flow never starts the plugins twice");
    Expect(fixed.attaches == fixed.runs, "model: the NEW flow always ends up attaching the present hook");
    // the same seeds, a game thread that is slow to start: the gate must still wait for it, whatever the order
    FakeStreamline slow;
    slow.startMs = 80;
    slow.state.store(1);
    std::thread game([&] { std::this_thread::sleep_for(std::chrono::milliseconds(5)); slow.HookedDxgiCall(); });
    std::atomic<bool> cancel{false};
    const auto begin = std::chrono::steady_clock::now();
    auto probe = [&]() {
        GateInput in;
        in.interposerLoaded = true;
        in.stateKnown = true;
        in.state = slow.state.load(std::memory_order_acquire);
        in.msWaited = static_cast<uint64_t>(std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now() - begin).count());
        return in;
    };
    const Verdict verdict = vtoon_sl::WaitUntilSafe(probe, [] { std::this_thread::sleep_for(std::chrono::milliseconds(1)); }, cancel);
    slow.HookedDxgiCall();
    game.join();
    Expect(verdict == Verdict::AttachNow && slow.doubleStarts.load() == 0 && slow.started.load() == 1, "model: a slow start (80 ms) of the game is waited for in full");
}
}  // namespace

int main() {
    DecisionTable();
    WaitLoopWithFakeClock();
    StateReader();
    RealInterposer();
    CrashModel();
    std::printf("vtoon_sl_gate_test: %d checks, %d failures\n", checks, failures);
    return failures ? 1 : 0;
}
