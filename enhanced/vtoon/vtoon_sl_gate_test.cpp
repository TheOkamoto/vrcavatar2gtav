// Offline test of vtoon_sl_gate.hpp (no GPU): the decision table, the whole deferred attach (RunDeferredAttach) with a fake clock, the reader of the interposer state (a fake
// image, an unreadable address and, when the game is installed, the real sl.interposer.dll), and a model of the crash of 26/12 and 28-29/12/2026 with real threads: the OLD
// flow (the hidden swap chain is created at once) starts the plugins of Streamline twice in a good part of the runs AND, when it comes first, starts them itself (the inverse
// order: the `slSetD3DDevice` of the game then finds them started); the NEW flow (wait for the state) never does either.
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
using vtoon_sl::StateRead;
using vtoon_sl::Verdict;

GateInput Loaded(StateRead read, uint32_t state, uint64_t ready, uint64_t waited, bool lists = false, uint64_t sinceLists = 0) {
    GateInput in;
    in.interposerLoaded = true;
    in.read = read;
    in.state = state;
    in.msSinceReady = ready;
    in.listsSeen = lists;
    in.msSinceLists = sinceLists;
    in.msWaited = waited;
    return in;
}

void DecisionTable() {
    using vtoon_sl::kGraceAfterListsMs;
    using vtoon_sl::kSettleAfterReadyMs;
    // Streamline not loaded: nothing to race
    GateInput none;
    Expect(vtoon_sl::Decide(none) == Verdict::AttachNow, "no Streamline: attach now");
    none.msWaited = 999999;
    Expect(vtoon_sl::Decide(none) == Verdict::AttachNow, "no Streamline: attach now at any time");
    // the file is there but the module is not loaded (the game has not loaded it yet, or the reference failed): never a permission by itself
    GateInput unloaded;
    unloaded.interposerOnDisk = true;
    Expect(vtoon_sl::Decide(unloaded) == Verdict::Wait, "on disk but not loaded: wait");
    unloaded.msWaited = 999999;
    Expect(vtoon_sl::Decide(unloaded) == Verdict::Wait, "on disk but not loaded, however long: wait (it never gives up without the lists of the game)");
    unloaded.listsSeen = true;
    unloaded.msSinceLists = kGraceAfterListsMs - 1;
    Expect(vtoon_sl::Decide(unloaded) == Verdict::Wait, "on disk, not loaded, 1 ms before the grace after the lists: wait");
    unloaded.msSinceLists = kGraceAfterListsMs;
    Expect(vtoon_sl::Decide(unloaded) == Verdict::AttachNow, "on disk, never loaded although the game renders: attach");
    unloaded.read = StateRead::Failed;
    Expect(vtoon_sl::Decide(unloaded) == Verdict::AttachNow, "the read of a module that is not held does not matter: the lists decide");
    // the known build: only state 2, held long enough, attaches
    Expect(vtoon_sl::Decide(Loaded(StateRead::Known, 2, kSettleAfterReadyMs, 5000)) == Verdict::AttachNow, "state 2 held for the settle time: attach");
    Expect(vtoon_sl::Decide(Loaded(StateRead::Known, 2, kSettleAfterReadyMs - 1, 5000)) == Verdict::Wait, "state 2 for 1 ms less than the settle time: wait");
    Expect(vtoon_sl::Decide(Loaded(StateRead::Known, 2, 0, 5000)) == Verdict::Wait, "state 2 just seen: wait for it to settle");
    Expect(vtoon_sl::Decide(Loaded(StateRead::Known, 1, 0, 0)) == Verdict::Wait, "state 1 (starting): wait");
    Expect(vtoon_sl::Decide(Loaded(StateRead::Known, 1, 0, 59999)) == Verdict::Wait, "state 1 just before the report time: wait");
    Expect(vtoon_sl::Decide(Loaded(StateRead::Known, 1, 0, 6000000)) == Verdict::Wait, "state 1 for ever: it never gives up (a count of lists could elect the queue of the overlay)");
    Expect(vtoon_sl::Decide(Loaded(StateRead::Known, 0, 0, 0)) == Verdict::Wait, "state 0 (slInit not called yet): wait");
    Expect(vtoon_sl::Decide(Loaded(StateRead::Known, 0, 0, 20000)) == Verdict::Wait, "state 0 after 20 s: still wait (the inverse order: our call would start the plugins first)");
    // a state that stays 0 (Streamline never starts in this session: no NVIDIA adapter): only after the game has rendered for a minute on its direct queues
    Expect(vtoon_sl::Decide(Loaded(StateRead::Known, 0, 0, 6000000, true, vtoon_sl::kGraceStateZeroMs - 1)) == Verdict::Wait, "state 0, 1 ms before the long grace after the lists: wait");
    Expect(vtoon_sl::Decide(Loaded(StateRead::Known, 0, 0, 6000000, true, vtoon_sl::kGraceStateZeroMs)) == Verdict::AttachNow, "state 0 still, a minute after the 100 direct lists: Streamline is not coming, attach");
    Expect(vtoon_sl::Decide(Loaded(StateRead::Known, 0, 0, 6000000, false, 0)) == Verdict::Wait, "state 0 and no lists at all: wait (nothing says the game renders)");
    Expect(vtoon_sl::Decide(Loaded(StateRead::Known, 0, 0, 6000000, false, vtoon_sl::kGraceStateZeroMs)) == Verdict::Wait, "state 0, time but no lists seen: wait (the lists are what says the game renders)");
    Expect(vtoon_sl::kGraceStateZeroMs >= 60000 && vtoon_sl::kGraceStateZeroMs > vtoon_sl::kGraceAfterListsMs, "state 0 waits at least a minute after the lists, longer than an unknown build");
    Expect(vtoon_sl::Decide(Loaded(StateRead::Known, 1, 0, 6000000, true, 6000000)) == Verdict::Wait, "state 1 (starting) with lists seen: never a permission");
    // state 3: `unloadPlugins` ran, nothing is going to start the plugins: like state 0, only after the lists and the long grace
    Expect(vtoon_sl::Decide(Loaded(StateRead::Known, 3, 0, 6000000, true, vtoon_sl::kGraceStateZeroMs - 1)) == Verdict::Wait, "state 3, 1 ms before the long grace: wait");
    Expect(vtoon_sl::Decide(Loaded(StateRead::Known, 3, 0, 6000000, true, vtoon_sl::kGraceStateZeroMs)) == Verdict::AttachNow, "state 3 (plugins unloaded), the long grace after the lists: attach");
    Expect(vtoon_sl::Decide(Loaded(StateRead::Known, 3, 0, 70000)) == Verdict::Wait, "state 3 and no lists: wait");
    Expect(vtoon_sl::Decide(Loaded(StateRead::Known, 3, 99999, 70000)) == Verdict::Wait, "state 3 is not state 2, whatever the settle time");
    Expect(vtoon_sl::Decide(Loaded(StateRead::Known, 4, 0, 6000000, true, 6000000)) == Verdict::Wait, "an unknown state (4) with lists seen: never a permission");
    Expect(vtoon_sl::Decide(Loaded(StateRead::Known, 1, 99999, 70000, true, 99999)) == Verdict::Wait, "known build: the lists mean nothing, only the state counts");
    // a read that failed is never a permission
    Expect(vtoon_sl::Decide(Loaded(StateRead::Failed, 2, 99999, 70000, true, 99999)) == Verdict::Wait, "a failed read: wait, however many lists were seen");
    // another build: the state is unreadable; the lists of the direct queues plus a grace
    Expect(vtoon_sl::Decide(Loaded(StateRead::Unknown, 0, 0, 0)) == Verdict::Wait, "other build, no lists yet: wait");
    Expect(vtoon_sl::Decide(Loaded(StateRead::Unknown, 0, 0, 5000, true, 0)) == Verdict::Wait, "other build, lists just counted: wait for the grace");
    Expect(vtoon_sl::Decide(Loaded(StateRead::Unknown, 0, 0, 5000, true, kGraceAfterListsMs - 1)) == Verdict::Wait, "other build, 1 ms before the grace: wait");
    Expect(vtoon_sl::Decide(Loaded(StateRead::Unknown, 0, 0, 20000, true, kGraceAfterListsMs)) == Verdict::AttachNow, "other build, grace over: attach");
    Expect(vtoon_sl::Decide(Loaded(StateRead::Unknown, 0, 0, 6000000)) == Verdict::Wait, "other build and no lists: it never gives up");
}

// A fake clock that moves `kPollMs` per poll and a state that follows `script`: the pieces RunDeferredAttach needs
struct FakeWorld {
    uint64_t now = 0;
    uint64_t stateTwoAt = 5000;       // the known build: the state turns 2 at this time
    uint64_t readySince = 0;
    bool known = true;
    uint64_t listsAt = 0;             // another build: when the 100th direct list was executed (0 = never)
    uint64_t blockUntil = 0;          // the known build: the state is forced back to 1 until this time (the game starts Streamline between two tries)
    int polls = 0, pauses = 0, attaches = 0, reports = 0;
    bool attachResult = true;
    GateInput Probe() {
        ++polls;
        GateInput in;
        in.interposerLoaded = true;
        in.msWaited = now;
        if (known) {
            in.read = StateRead::Known;
            in.state = (now >= stateTwoAt && now >= blockUntil) ? 2u : 1u;
            if (in.state == 2u) {
                if (!readySince) readySince = now;
                in.msSinceReady = now - readySince;
            } else {
                readySince = 0;
            }
        } else {
            in.read = StateRead::Unknown;
            in.listsSeen = listsAt != 0 && now >= listsAt;
            in.msSinceLists = in.listsSeen ? now - listsAt : 0;
        }
        now += vtoon_sl::kPollMs;
        return in;
    }
};

vtoon_sl::RunResult Run(FakeWorld& world, const std::atomic<bool>& cancel) {
    return vtoon_sl::RunDeferredAttach([&] { return world.Probe(); }, [&] { ++world.pauses; world.now += 0; }, [&] { ++world.attaches; return world.attachResult; },
                                       [&](const GateInput&) { ++world.reports; }, cancel);
}

void WholeAttach() {
    std::atomic<bool> cancel{false};
    {
        FakeWorld world;
        const vtoon_sl::RunResult result = Run(world, cancel);
        Expect(result.verdict == Verdict::AttachNow && result.attached && world.attaches == 1, "attach: made once, when the state has been 2 long enough");
        Expect(result.waitedMs >= 5000 + vtoon_sl::kSettleAfterReadyMs && result.waitedMs < 5000 + vtoon_sl::kSettleAfterReadyMs + 100, "attach: at 5000 ms + the settle time, not before");
        Expect(world.reports == 0, "attach: nothing reported when it did not wait for long");
        Expect(world.pauses > 200 && world.pauses < world.polls, "attach: it sleeps between the polls (not a busy loop), and not after the last one");
    }
    {   // it waits for ever: the state turns 2 only at 130 s; it reports once after 60 s and attaches late
        FakeWorld world;
        world.stateTwoAt = 130000;
        const vtoon_sl::RunResult result = Run(world, cancel);
        Expect(result.verdict == Verdict::AttachNow && world.attaches == 1, "late: it never gave up, it attached when the state turned 2 at 130 s");
        Expect(world.reports == 1 && result.reported, "late: the log was told once that it still waits");
    }
    {   // the state 2 does not last: it flips back to 1 before the settle time ends (Streamline restarts), the settle starts over
        FakeWorld world;
        int calls = 0;
        const vtoon_sl::RunResult result = vtoon_sl::RunDeferredAttach(
            [&] {
                GateInput in = Loaded(StateRead::Known, (++calls % 400) < 200 ? 2u : 1u, 0, world.now);
                in.msSinceReady = (calls % 400) < 200 ? static_cast<uint64_t>((calls % 400) * vtoon_sl::kPollMs) : 0;
                world.now += vtoon_sl::kPollMs;
                return in;
            },
            [] {}, [&] { ++world.attaches; return true; }, [&](const GateInput&) {}, cancel);
        Expect(result.verdict == Verdict::AttachNow && world.attaches == 1 && result.last.msSinceReady >= vtoon_sl::kSettleAfterReadyMs, "flip-flop: attached only inside a stretch that held state 2 for the settle time");
    }
    {   // the state is re-read right before the attach: 2 on the first read, 1 on the second -> no attach
        FakeWorld world;
        int calls = 0;
        const vtoon_sl::RunResult result = vtoon_sl::RunDeferredAttach(
            [&] {
                ++calls;
                world.now += vtoon_sl::kPollMs;
                if (calls == 1) return Loaded(StateRead::Known, 2, vtoon_sl::kSettleAfterReadyMs, world.now);
                if (calls == 2) return Loaded(StateRead::Known, 1, 0, world.now);  // the re-read: it went back to starting
                return Loaded(StateRead::Known, 2, vtoon_sl::kSettleAfterReadyMs, world.now);
            },
            [] {}, [&] { ++world.attaches; return true; }, [&](const GateInput&) {}, cancel);
        Expect(result.verdict == Verdict::AttachNow && world.attaches == 1 && calls >= 4, "re-read: the attach waited for the second reading to agree (the first was cancelled by the re-read)");
    }
    {   // another build: 100 direct lists at 8000 ms, attach after the grace
        FakeWorld world;
        world.known = false;
        world.listsAt = 8000;
        const vtoon_sl::RunResult result = Run(world, cancel);
        Expect(result.verdict == Verdict::AttachNow && world.attaches == 1, "other build: attached after the lists and the grace");
        Expect(result.waitedMs >= 8000 + vtoon_sl::kGraceAfterListsMs && result.waitedMs < 8000 + vtoon_sl::kGraceAfterListsMs + 100, "other build: the grace is 10 s after the 100th direct list");
    }
    {   // the attach that failed is reported as not attached (the caller marks the attempt done all the same)
        FakeWorld world;
        world.attachResult = false;
        const vtoon_sl::RunResult result = Run(world, cancel);
        Expect(result.verdict == Verdict::AttachNow && !result.attached && world.attaches == static_cast<int>(vtoon_sl::kMaxAttachTries) && result.tries == vtoon_sl::kMaxAttachTries,
               "failed attach: tried kMaxAttachTries times and then reported as not attached");
    }
    {   // a try that fails and then works: two tries, attached
        FakeWorld world;
        int calls = 0;
        const vtoon_sl::RunResult result = vtoon_sl::RunDeferredAttach([&] { return world.Probe(); }, [&] { ++world.pauses; }, [&] { ++world.attaches; return ++calls == 2; }, [&](const GateInput&) {}, cancel);
        Expect(result.attached && result.tries == 2 && world.attaches == 2, "a failed try is repeated and the second one works");
    }
    {   // between two tries the game starts Streamline: the second try must wait for state 2 to settle again, not reuse the permission of the first
        FakeWorld world;
        uint64_t firstTry = 0, secondTry = 0;
        int calls = 0;
        const vtoon_sl::RunResult result = vtoon_sl::RunDeferredAttach([&] { return world.Probe(); }, [&] { ++world.pauses; },
            [&] {
                if (++calls == 1) { firstTry = world.now; world.blockUntil = world.now + 4000; return false; }  // the state goes back to 1 for 4 s
                secondTry = world.now;
                return true;
            }, [&](const GateInput&) {}, cancel);
        Expect(result.attached && calls == 2, "the second try works once the gate lets it through");
        Expect(secondTry >= firstTry + 4000 + vtoon_sl::kSettleAfterReadyMs, "the second try waited for the state to be 2 again for the settle time: the first permission is not reused");
    }
    {   // a cancel during the pause between two tries: no second try
        FakeWorld world;
        std::atomic<bool> stop{false};
        int pausesAtTheTry = -1;
        const vtoon_sl::RunResult result = vtoon_sl::RunDeferredAttach([&] { return world.Probe(); }, [&] { ++world.pauses; }, [&] { pausesAtTheTry = world.pauses; stop.store(true); return false; }, [&](const GateInput&) {}, stop);
        Expect(result.verdict == Verdict::Cancelled && !result.attached && result.tries == 1, "cancelled between two tries: the second does not happen");
        Expect(pausesAtTheTry >= 0 && world.pauses == pausesAtTheTry, "cancelled between two tries: the pause between them is not even slept");
    }
    {   // no Streamline in this installation (no file): attach at once
        FakeWorld world;
        const vtoon_sl::RunResult result = vtoon_sl::RunDeferredAttach(
            [&] { GateInput in; in.interposerLoaded = false; in.interposerOnDisk = false; return in; }, [] {}, [&] { ++world.attaches; return true; }, [&](const GateInput&) {}, cancel);
        Expect(result.verdict == Verdict::AttachNow && world.attaches == 1 && !result.last.interposerLoaded, "no interposer file: attach at once");
    }
    {   // the file is there and the module is not loaded (yet): it waits for the lists of the game and the grace, and attaches at once if the module shows up in the right state
        FakeWorld world;
        int calls = 0;
        const vtoon_sl::RunResult result = vtoon_sl::RunDeferredAttach(
            [&] { GateInput in; in.interposerOnDisk = true; in.interposerLoaded = false; ++calls; in.listsSeen = calls >= 50; in.msSinceLists = in.listsSeen ? (calls - 50) * 1000ull : 0; return in; },
            [] {}, [&] { ++world.attaches; return true; }, [&](const GateInput&) {}, cancel);
        Expect(result.verdict == Verdict::AttachNow && world.attaches == 1 && calls >= 50 + static_cast<int>(vtoon_sl::kGraceAfterListsMs / 1000), "on disk, not loaded: it waited for the lists and the grace");
    }
    {   // the module shows up while it waits and goes through the state: it attaches only when the state is right
        FakeWorld world;
        int calls = 0;
        const vtoon_sl::RunResult result = vtoon_sl::RunDeferredAttach(
            [&] {
                ++calls;
                GateInput in = Loaded(StateRead::Known, calls < 30 ? 1 : 2, calls < 30 ? 0 : (calls - 29) * 100ull, 0);
                in.interposerLoaded = calls >= 10;
                in.interposerOnDisk = true;
                return in;
            }, [] {}, [&] { ++world.attaches; return true; }, [&](const GateInput&) {}, cancel);
        Expect(result.verdict == Verdict::AttachNow && world.attaches == 1 && calls >= 30 + static_cast<int>(vtoon_sl::kSettleAfterReadyMs / 100) - 1, "loaded late: it waits for state 2 to settle");
    }
    {   // cancelled before anything: no probe, no attach
        FakeWorld world;
        cancel.store(true);
        const vtoon_sl::RunResult result = Run(world, cancel);
        Expect(result.verdict == Verdict::Cancelled && world.polls == 0 && world.attaches == 0, "cancelled before the start: no poll, no attach");
        cancel.store(false);
    }
    {   // cancelled while waiting
        FakeWorld world;
        world.stateTwoAt = 1000000;
        int calls = 0;
        const vtoon_sl::RunResult result = vtoon_sl::RunDeferredAttach([&] { if (++calls == 3) cancel.store(true); return world.Probe(); }, [] {}, [&] { ++world.attaches; return true; }, [&](const GateInput&) {}, cancel);
        Expect(result.verdict == Verdict::Cancelled && world.attaches == 0, "cancelled while waiting: no attach");
        cancel.store(false);
    }
    {   // cancelled in the very poll that said "attach now": the re-read sees the cancel, nothing is attached (Stop() must win)
        FakeWorld world;
        int calls = 0;
        const vtoon_sl::RunResult result = vtoon_sl::RunDeferredAttach(
            [&] { if (++calls == 2) cancel.store(true); return Loaded(StateRead::Known, 2, vtoon_sl::kSettleAfterReadyMs, 9000); }, [] {}, [&] { ++world.attaches; return true; }, [&](const GateInput&) {}, cancel);
        Expect(result.verdict == Verdict::Cancelled && world.attaches == 0, "cancelled between the verdict and the attach: not attached");
        cancel.store(false);
    }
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
    Expect(vtoon_sl::ReadState(nullptr, &state) == StateRead::Failed, "reader: null module is a failed read");
    uint8_t* image = MakeImage(vtoon_sl::kBuildStamp, vtoon_sl::kBuildImageSize, 2, true);
    Expect(image && vtoon_sl::ReadState(image, &state) == StateRead::Known && state == 2, "reader: the known build gives its state (2)");
    *reinterpret_cast<uint32_t*>(image + vtoon_sl::kStateRva) = 1;
    Expect(vtoon_sl::ReadState(image, &state) == StateRead::Known && state == 1, "reader: it sees the change to 1 (read at every call, not cached)");
    Expect(vtoon_sl::ReadState(image, nullptr) == StateRead::Failed, "reader: null output is a failed read");
    VirtualFree(image, 0, MEM_RELEASE);

    image = MakeImage(vtoon_sl::kBuildStamp + 1, vtoon_sl::kBuildImageSize, 2, true);
    state = 77;
    Expect(vtoon_sl::ReadState(image, &state) == StateRead::Unknown && state == 77, "reader: another time stamp is another build (Unknown), output untouched");
    VirtualFree(image, 0, MEM_RELEASE);
    image = MakeImage(vtoon_sl::kBuildStamp, vtoon_sl::kBuildImageSize + 0x1000, 2, true);
    Expect(vtoon_sl::ReadState(image, &state) == StateRead::Unknown, "reader: another image size is another build (Unknown)");
    VirtualFree(image, 0, MEM_RELEASE);

    image = MakeImage(vtoon_sl::kBuildStamp, vtoon_sl::kBuildImageSize, 2, true);
    reinterpret_cast<IMAGE_DOS_HEADER*>(image)->e_magic = 0;
    Expect(vtoon_sl::ReadState(image, &state) == StateRead::Unknown, "reader: not an image (no MZ) is Unknown");
    reinterpret_cast<IMAGE_DOS_HEADER*>(image)->e_magic = IMAGE_DOS_SIGNATURE;
    reinterpret_cast<IMAGE_NT_HEADERS64*>(image + 0x80)->Signature = 0;
    Expect(vtoon_sl::ReadState(image, &state) == StateRead::Unknown, "reader: no PE signature is Unknown");
    reinterpret_cast<IMAGE_NT_HEADERS64*>(image + 0x80)->Signature = IMAGE_NT_SIGNATURE;
    reinterpret_cast<IMAGE_DOS_HEADER*>(image)->e_lfanew = 0x7fffffff;
    Expect(vtoon_sl::ReadState(image, &state) == StateRead::Unknown, "reader: a header offset out of range is Unknown");
    VirtualFree(image, 0, MEM_RELEASE);

    // the headers are fine but the page of the state is not committed (the module went away, or a smaller image): an access violation, answered with Failed, no crash
    image = MakeImage(vtoon_sl::kBuildStamp, vtoon_sl::kBuildImageSize, 0, false);
    state = 77;
    Expect(image && vtoon_sl::ReadState(image, &state) == StateRead::Failed && state == 77, "reader: an unreadable state page is a failed read, caught, not a crash");
    VirtualFree(image, 0, MEM_RELEASE);
    // a page that goes away between two reads is also a failed read, never a permission
    Expect(vtoon_sl::Decide(Loaded(StateRead::Failed, 0, 0, 100)) == Verdict::Wait, "reader: and a failed read does not let the attach through");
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
    const bool read = vtoon_sl::ReadState(module, &state) == StateRead::Known;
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
// started while its provider is registered (`__fastfail` in the real one, a counter here). The game's thread calls slInit (state 0 -> 1) and then `InitializePlugins` through
// slSetD3DDevice; any hooked DXGI call of another thread calls `InitializePlugins` too (getBeforeHooks). `startedBy` says who started the plugins: when the inverse order wins
// (our call between slInit and the game's own) the game's `slSetD3DDevice` finds them started.
struct FakeStreamline {
    std::atomic<uint32_t> state{0};
    std::mutex mutex;
    bool providerRegistered{false};  // only touched under the mutex
    std::atomic<int> started{0};
    std::atomic<int> doubleStarts{0};
    std::atomic<int> startedByUs{0};
    int startMs{15};
    void InitializePlugins(bool ours) {
        if (state.load(std::memory_order_acquire) != 1) return;  // read before the lock: the defect
        std::lock_guard<std::mutex> hold(mutex);
        if (providerRegistered) {
            doubleStarts.fetch_add(1);  // sl.pcl: "provider already registered": __fastfail
            return;
        }
        providerRegistered = true;
        if (ours) startedByUs.fetch_add(1);
        std::this_thread::sleep_for(std::chrono::milliseconds(startMs));
        started.fetch_add(1);
        state.store(2, std::memory_order_release);
    }
    void SlInit() { state.store(1, std::memory_order_release); }
};

struct ModelResult {
    int doubleStarts{};
    int startedByUs{};
    int attaches{};
    int runs{};
};

// `useGate`: our thread waits (the new flow) or calls at once (the old). `slInitFirst`: the game calls slInit before our thread wakes, or after a random delay (the inverse order).
ModelResult RunModel(bool useGate, int runs, uint32_t seed, bool slInitFirst) {
    std::mt19937 rng(seed);
    ModelResult result;
    for (int run = 0; run < runs; ++run) {
        FakeStreamline streamline;
        if (slInitFirst) streamline.SlInit();
        const int slInitDelay = slInitFirst ? 0 : static_cast<int>(rng() % 30);  // slInit later than our thread: the state is 0 when we look
        const int gameDelay = static_cast<int>(rng() % 6);
        const int ourDelay = static_cast<int>(rng() % 40);
        std::atomic<int> attached{0};
        std::thread game([&] {
            std::this_thread::sleep_for(std::chrono::milliseconds(slInitDelay));
            streamline.SlInit();
            std::this_thread::sleep_for(std::chrono::milliseconds(gameDelay));
            streamline.InitializePlugins(false);  // slSetD3DDevice
        });
        std::thread ours([&] {
            std::this_thread::sleep_for(std::chrono::milliseconds(ourDelay));
            if (useGate) {
                const auto begin = std::chrono::steady_clock::now();
                std::atomic<bool> cancel{false};
                // the settle time of the gate is 1.5 s: the clock of the model runs 30 times faster than the real one (50 ms stand for it), so 100 runs take seconds
                constexpr uint64_t kClockScale = 30;
                uint64_t readySinceReal = 0;
                bool readyNow = false;
                auto probe = [&]() {
                    GateInput in;
                    in.interposerLoaded = true;
                    in.read = StateRead::Known;
                    in.state = streamline.state.load(std::memory_order_acquire);
                    const uint64_t real = static_cast<uint64_t>(std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now() - begin).count());
                    in.msWaited = real * kClockScale;
                    if (in.state == 2) {
                        if (!readyNow) { readyNow = true; readySinceReal = real; }
                        in.msSinceReady = (real - readySinceReal) * kClockScale;
                    } else {
                        readyNow = false;
                    }
                    return in;
                };
                auto pause = [] { std::this_thread::sleep_for(std::chrono::milliseconds(1)); };
                auto attach = [&] { streamline.InitializePlugins(true); attached.fetch_add(1); return true; };  // CreateSwapChainForHwnd of the hidden swap chain
                auto report = [](const GateInput&) {};
                vtoon_sl::RunDeferredAttach(probe, pause, attach, report, cancel);
            } else {
                streamline.InitializePlugins(true);  // the old flow: the hidden swap chain at once
                attached.fetch_add(1);
            }
        });
        game.join();
        ours.join();
        result.doubleStarts += streamline.doubleStarts.load();
        result.startedByUs += streamline.startedByUs.load();
        result.attaches += attached.load();
        ++result.runs;
        Expect(streamline.started.load() == 1, "model: the plugins are started exactly once in every run");
    }
    return result;
}

void CrashModel() {
    const ModelResult old = RunModel(false, 150, 1234, true);
    const ModelResult oldInverse = RunModel(false, 150, 4321, false);
    std::printf("model: old flow, slInit first: %d double starts in %d runs; old flow, slInit later (inverse order): %d started by us in %d runs\n", old.doubleStarts, old.runs, oldInverse.startedByUs, oldInverse.runs);
    Expect(old.doubleStarts > 3, "model: the OLD flow does start the plugins twice in a good part of the runs (the model reproduces the crash)");
    Expect(oldInverse.startedByUs > 3, "model: the OLD flow starts the plugins itself, before the game, in a good part of the runs when it comes first (the inverse order)");
    const ModelResult fixedAfter = RunModel(true, 60, 1234, true);
    const ModelResult fixedInverse = RunModel(true, 60, 4321, false);
    std::printf("model: new flow, slInit first: %d double starts, %d started by us in %d runs; new flow, slInit later: %d double starts, %d started by us in %d runs\n", fixedAfter.doubleStarts,
                fixedAfter.startedByUs, fixedAfter.runs, fixedInverse.doubleStarts, fixedInverse.startedByUs, fixedInverse.runs);
    Expect(fixedAfter.doubleStarts == 0 && fixedInverse.doubleStarts == 0, "model: the NEW flow never starts the plugins twice");
    Expect(fixedAfter.startedByUs == 0 && fixedInverse.startedByUs == 0, "model: the NEW flow never starts the plugins itself, in either order: the game's slSetD3DDevice always starts them");
    Expect(fixedAfter.attaches == fixedAfter.runs && fixedInverse.attaches == fixedInverse.runs, "model: the NEW flow always ends up attaching the present hook");
}
}  // namespace

// `--quick` leaves the crash model out (it sleeps 26 s of real time to replay the races: the mutation runner needs a run of about a second so that a test that does not
// end in a few seconds is a real loop, not a slow test)
int main(int argc, char** argv) {
    const bool quick = argc > 1 && std::strcmp(argv[1], "--quick") == 0;
    DecisionTable();
    WholeAttach();
    StateReader();
    RealInterposer();
    if (!quick) CrashModel();
    std::printf("vtoon_sl_gate_test: %d checks, %d failures\n", checks, failures);
    return failures ? 1 : 0;
}
