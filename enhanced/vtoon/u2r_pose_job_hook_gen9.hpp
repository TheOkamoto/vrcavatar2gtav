#pragma once
// Where the avatar's body pose is written in the Enhanced (M3, the animations). The Legacy writes it right after one pass of the game on the main thread (u2r_pose_hook.hpp finds the
// pass by its prologue). The Enhanced poses the ped in jobs on worker threads: the function at exe+22D6C00 is the last one that writes the matrices of the skeleton, once per frame
// and per ped (found by the write watch of 27/12/2026; its argument holds a pointer to the matrices of the ped, 27233 of 27233 frames of a run were matched). The hook runs the
// original, and when the ped is the player it calls U2RPoseHook::RunAfterPass(playing): the body pose of VToonAnimatorSkeleton (the very class of the Legacy, with its calibration to
// the Unity pose) is written on top of what the game just made, before anything draws it. PhysBones keep their own threads; they read the animation from the pose block the skeleton publishes.
//
// The hook is NOT the only place where the pose is written: VToonAnimatorSkeleton::PushPoseToSkeleton writes it on the thread of the script too, and that write must stay (GTAVPhysBones.asi
// reads the skeleton memory on the thread of the script; without the pose there the chains and the face tremble and deform). See the comment in PushPoseToSkeleton before "fixing" the race.
//
// A game build that is not this one has other bytes at that address: nothing is patched, the hook says so and the animation is not applied (the Legacy's fallback of a thread that writes
// every millisecond is a race with these jobs and makes the avatar tremble).
#include <windows.h>
#include <tlhelp32.h>

#include <atomic>
#include <cstdint>
#include <cstring>
#include <string>

#include "../../scripts/vtoon_asi/u2r/u2r_pose_hook.hpp"

namespace u2r_pose_job {

constexpr uint64_t kPassOffset = 0x22D6C00ull;
// push r15,r14,r13,r12,rsi,rdi,rbp,rbx; sub rsp,0x1A8: whole instructions with no relative operand, they move to the trampoline unchanged
inline const unsigned char kPrologue[19] = {0x41, 0x57, 0x41, 0x56, 0x41, 0x55, 0x41, 0x54, 0x56, 0x57, 0x55, 0x53, 0x48, 0x81, 0xEC, 0xA8, 0x01, 0x00, 0x00};

inline std::atomic<uint64_t> g_matricesLow{0};    // the player's object matrices (the skeleton block that GTAVPhysBones.asi publishes)
inline std::atomic<uint64_t> g_matricesBytes{0};
inline std::atomic<uint32_t> g_matricesSeq{0};    // odd while the pair above is being rewritten: the address and the size are read as one
inline std::atomic<unsigned> g_calls{0};          // every call of the pass (all peds)
inline std::atomic<unsigned> g_playerRuns{0};     // the calls whose argument holds the player's matrices: the body pose was applied after each
inline std::atomic<bool> g_installed{false};
// While an animation plays the chains of PhysBones are written right after the body pose, as the Legacy's hook does always: the job of the game leaves the bones of the chains where its own
// (idle) pose has them, and until the PhysBones thread overwrites them the ears, the hair and the face parts that hang from the moved head are stretched between the two poses.
// Outside an animation the chains of each ped are written after ITS job: see g_chainsAlways below.
inline std::atomic<bool> g_chainsAfterPose{false};
// GTAVPhysBones.asi's thread sleeps for two seconds after every apply from the hook: when an animation stops the hook hands the writing back (U2RReleasePhysBonesHook) on every player job for
// 2.5 s (a job that was already running can write the mark once more).
inline std::atomic<ULONGLONG> g_releaseUntil{0};
inline std::atomic<void (*)()> g_releaseFn{nullptr};  // read by every job thread: published once, with release
inline void ReleasePhysBonesHook() {
    void (*release)() = g_releaseFn.load(std::memory_order_acquire);
    if (!release) {  // not resolved yet (the plugin may load after this one): tried again on the next call
        HMODULE physModule = nullptr;
        if (!GetModuleHandleExA(GET_MODULE_HANDLE_EX_FLAG_PIN, "GTAVPhysBones.asi", &physModule) || !physModule) return;  // pinned: the address below stays valid
        release = reinterpret_cast<void (*)()>(GetProcAddress(physModule, "U2RReleasePhysBonesHook"));
        if (!release) return;  // an older plugin without the export: nothing to hand back
        g_releaseFn.store(release, std::memory_order_release);
    }
    release();
}
// Whenever no animation plays on the player, the chains of PhysBones of the ped of EACH pose job are written right after that job (VToonTrace.ini `u2r_chains_always`, on by default), as the
// Legacy's hook does always: the job and the foot IK of the game leave the bones of the chains at the idle pose until somebody writes them, and the ribbons of the feet alternated between that
// and the pose of the 1 ms thread (30/12/2026, video at 144 fps: 0.072 -> 0.021 px per frame, the level of a rigid piece). The ped is told by the address of its matrices in the first words of
// the argument of the job, so the chains of any ped with an avatar are written after ITS job and of nobody else; the thread of GTAVPhysBones.asi keeps the peds that no job follows.
inline std::atomic<bool> g_chainsAlways{true};
inline std::atomic<void (*)(uint64_t)> g_applyJobFn{nullptr};  // read by every job thread: published once, with release
inline std::atomic<bool> g_applyJobMissing{false};             // the plugin is loaded (and pinned) but is an older one without the export: nothing more to look for
inline std::atomic<ULONGLONG> g_applyJobNextProbeMs{0u};      // the loader of Windows is asked at most once a second while the plugin is not there yet
inline void ApplyJobChains(uint64_t argument) {
    void (*apply)(uint64_t) = g_applyJobFn.load(std::memory_order_acquire);
    if (!apply) {  // not resolved yet (the plugin may load after this one, or be an older one without the export)
        if (g_applyJobMissing.load(std::memory_order_acquire)) return;
        const ULONGLONG nowMs = GetTickCount64();
        ULONGLONG nextMs = g_applyJobNextProbeMs.load(std::memory_order_relaxed);
        if (nowMs < nextMs || !g_applyJobNextProbeMs.compare_exchange_strong(nextMs, nowMs + 1000u, std::memory_order_relaxed)) return;
        HMODULE physModule = nullptr;
        if (!GetModuleHandleExA(GET_MODULE_HANDLE_EX_FLAG_PIN, "GTAVPhysBones.asi", &physModule) || !physModule) return;  // pinned: the address below stays valid
        apply = reinterpret_cast<void (*)(uint64_t)>(GetProcAddress(physModule, "U2RApplyPhysBonesForJob"));
        if (!apply) {
            g_applyJobMissing.store(true, std::memory_order_release);
            return;
        }
        g_applyJobFn.store(apply, std::memory_order_release);
    }
    apply(argument);
}

// The script thread says the animation stopped (the jobs also hand the chains back for 2.5 s, but only the ones that match the player: a ped that vanished leaves none)
inline void NoteActionStopped() {
    g_releaseUntil.store(GetTickCount64() + 2500u, std::memory_order_relaxed);
    ReleasePhysBonesHook();
}

// The address and the size of the player's matrices as one pair (a ped swap rewrites both; a reader must not mix the old size with the new address).
inline bool ReadPlayerMatrices(uint64_t& low, uint64_t& size) {
    for (int attempt = 0; attempt < 4; ++attempt) {
        const uint32_t before = g_matricesSeq.load(std::memory_order_acquire);
        if (before & 1u) continue;
        low = g_matricesLow.load(std::memory_order_acquire);
        size = g_matricesBytes.load(std::memory_order_acquire);
        if (g_matricesSeq.load(std::memory_order_acquire) == before) return low != 0u && size != 0u;
    }
    return false;
}

// The finished pose of a frame of animation, for the cloth (u2r_morph_gen9_runtime.hpp reads it instead of the live matrices): six copies in turn, each reserved before it is written, with
// its own bone count; the cloth solver keeps reading the copy it was given for about 7 ms, and a copy is written again only six frames later (40 ms at 144 fps).
constexpr uint32_t kSnapshotBones = 1024;
constexpr uint32_t kSnapshotSlots = 6;
inline float g_snapshot[kSnapshotSlots][kSnapshotBones * 16];
inline std::atomic<uint32_t> g_snapshotBones[kSnapshotSlots];
inline std::atomic<uint32_t> g_snapshotLatest{0};  // the copy that was finished last
inline std::atomic<uint32_t> g_snapshotCount{0};   // how many copies were reserved (the next one goes to count % kSnapshotSlots)
inline std::atomic<ULONGLONG> g_snapshotTick{0};

inline void CopyPlayerMatrices() {
    uint64_t low = 0u, size = 0u;
    if (!ReadPlayerMatrices(low, size) || size > sizeof(g_snapshot[0])) return;
    const uint32_t slot = g_snapshotCount.fetch_add(1u, std::memory_order_acq_rel) % kSnapshotSlots;
    __try {
        std::memcpy(g_snapshot[slot], reinterpret_cast<const void*>(low), static_cast<size_t>(size));
    } __except (EXCEPTION_EXECUTE_HANDLER) {
        return;
    }
    g_snapshotBones[slot].store(static_cast<uint32_t>(size / 64u), std::memory_order_relaxed);
    g_snapshotLatest.store(slot, std::memory_order_release);
    g_snapshotTick.store(GetTickCount64(), std::memory_order_release);
}

// The reader (the cloth, on the thread that presents): the latest finished copy while an animation is being written, nothing otherwise.
inline bool ClothPoseSnapshot(uint64_t& address, uint32_t& bones) {
    if (!g_chainsAfterPose.load(std::memory_order_relaxed)) return false;
    const ULONGLONG tick = g_snapshotTick.load(std::memory_order_acquire);
    if (tick == 0u || GetTickCount64() - tick > 100u) return false;  // the hook has not run for a while (paused, another ped): the live matrices are the truth
    const uint32_t slot = g_snapshotLatest.load(std::memory_order_acquire) % kSnapshotSlots;
    address = reinterpret_cast<uint64_t>(g_snapshot[slot]);
    bones = g_snapshotBones[slot].load(std::memory_order_relaxed);
    return bones != 0u;
}

using PassFn = uint64_t (*)(uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t);
inline PassFn g_original = nullptr;

// Only the script thread writes the pair (0, 0 clears it: the player is gone, an old address must not make another ped pass for the player).
inline void SetPlayerMatrices(uint64_t address, uint32_t boneCount) {
    g_matricesSeq.fetch_add(1u, std::memory_order_acq_rel);
    g_matricesBytes.store(static_cast<uint64_t>(boneCount) * 64ull, std::memory_order_release);
    g_matricesLow.store(address, std::memory_order_release);
    g_matricesSeq.fetch_add(1u, std::memory_order_acq_rel);
}

// Does one of the first words of the argument point into the player's matrices?
inline bool HoldsPlayerMatrices(uint64_t arg) {
    uint64_t low = 0u, size = 0u;
    if (arg < 0x10000ull || arg > 0x00007FFFFFFFFFFFull || !ReadPlayerMatrices(low, size)) return false;
    __try {
        const uint64_t* words = reinterpret_cast<const uint64_t*>(arg);
        for (uint32_t index = 0; index < 32; ++index)
            if (words[index] >= low && words[index] < low + size) return true;
    } __except (EXCEPTION_EXECUTE_HANDLER) {
    }
    return false;
}

// Nothing is done before the original: the float arguments of the pass sit in registers that must reach it untouched.
inline uint64_t Detour(uint64_t one, uint64_t two, uint64_t three, uint64_t four, uint64_t five, uint64_t six, uint64_t seven, uint64_t eight) {
    const uint64_t result = g_original(one, two, three, four, five, six, seven, eight);
    g_calls.fetch_add(1, std::memory_order_relaxed);
    bool playerPlaying = false;  // an animation plays on the player: its job writes the chains in the old way below
    if (HoldsPlayerMatrices(one)) {
        g_playerRuns.fetch_add(1, std::memory_order_relaxed);
        const bool playing = g_chainsAfterPose.load(std::memory_order_relaxed);
        playerPlaying = playing;
        if (playing) g_releaseUntil.store(GetTickCount64() + 2500u, std::memory_order_relaxed);
        else if (GetTickCount64() < g_releaseUntil.load(std::memory_order_relaxed)) ReleasePhysBonesHook();
        gtav_vtoon::U2RPoseHook::Instance().RunAfterPass(playing);
        if (playing) CopyPlayerMatrices();
    }
    if (!playerPlaying && g_chainsAlways.load(std::memory_order_relaxed)) ApplyJobChains(one);  // the ped of this job, whoever it is
    return result;
}

inline bool PrologueMatches(const unsigned char* target) {
    __try {
        return std::memcmp(target, kPrologue, sizeof(kPrologue)) == 0;
    } __except (EXCEPTION_EXECUTE_HANDLER) {
        return false;
    }
}

// The pass must lie inside the image of the game (a short or different executable has nothing meaningful there).
inline bool InsideImage(const unsigned char* base, uint64_t offset, size_t length) {
    __try {
        const IMAGE_DOS_HEADER* dos = reinterpret_cast<const IMAGE_DOS_HEADER*>(base);
        if (dos->e_magic != IMAGE_DOS_SIGNATURE) return false;
        const IMAGE_NT_HEADERS* nt = reinterpret_cast<const IMAGE_NT_HEADERS*>(base + dos->e_lfanew);
        return nt->Signature == IMAGE_NT_SIGNATURE && offset + length <= nt->OptionalHeader.SizeOfImage;
    } __except (EXCEPTION_EXECUTE_HANDLER) {
        return false;
    }
}

// The jobs run on worker threads, so the prologue is rewritten with every other thread of the process stopped, and only when none of them stopped inside the bytes that change (a thread
// that had already run the first push would go on through half a jump). The handles are taken before anything is suspended and nothing is allocated, logged or locked while they are stopped.
// An attempt is clear only when the list of threads is complete (the snapshot worked and ended with ERROR_NO_MORE_FILES, no thread was left out for lack of room or of access, every one of
// them stopped) and none sits in the bytes. An attempt with an incomplete list stops nothing at all. Returns false, with nothing written, when no attempt was clear after many tries (or
// twenty incomplete ones in a row); `why` says which. A thread seen after the snapshot is not covered: it would have to start inside these 19 bytes in the microseconds between the two.
constexpr size_t kMaxThreads = 1024;
inline bool WriteWhileOthersAreStopped(unsigned char* target, const unsigned char* patch, size_t length, const char*& why) {
    static HANDLE handles[kMaxThreads];
    static bool stopped[kMaxThreads];
    static bool stuck[kMaxThreads];
    why = "a thread of the game was always inside the first bytes of the pass";
    int incompleteInARow = 0;
    for (int attempt = 0; attempt < 400; ++attempt) {
        size_t count = 0u;
        bool complete = true;
        const DWORD self = GetCurrentThreadId(), pid = GetCurrentProcessId();
        HANDLE snapshot = CreateToolhelp32Snapshot(TH32CS_SNAPTHREAD, 0u);
        if (snapshot == INVALID_HANDLE_VALUE) {
            why = "the threads of the game could not be listed";
            return false;
        }
        THREADENTRY32 entry;
        entry.dwSize = sizeof(entry);
        bool more = Thread32First(snapshot, &entry) != FALSE;
        if (!more) complete = false;
        while (more) {
            if (entry.th32OwnerProcessID == pid && entry.th32ThreadID != self) {
                if (count >= kMaxThreads) {
                    complete = false;
                    break;
                }
                HANDLE thread = OpenThread(THREAD_SUSPEND_RESUME | THREAD_GET_CONTEXT, FALSE, entry.th32ThreadID);
                if (thread) {
                    handles[count] = thread;
                    stopped[count] = false;
                    stuck[count] = false;
                    ++count;
                } else {  // it cannot be stopped (or it just ended): this attempt is not clear, the next one lists again
                    complete = false;
                }
            }
            SetLastError(0);
            more = Thread32Next(snapshot, &entry) != FALSE;
            if (!more && GetLastError() != ERROR_NO_MORE_FILES) complete = false;  // a failure, not the end of the list
        }
        CloseHandle(snapshot);
        if (!complete) {  // nothing is stopped for an attempt that cannot be clear
            for (size_t index = 0u; index < count; ++index) CloseHandle(handles[index]);
            why = "the list of the threads of the game was incomplete";
            if (++incompleteInARow >= 20) return false;
            Sleep(1);
            continue;
        }
        incompleteInARow = 0;
        bool clear = true;
        for (size_t index = 0u; index < count; ++index) {
            if (SuspendThread(handles[index]) == static_cast<DWORD>(-1)) {
                clear = false;
                continue;
            }
            stopped[index] = true;
            CONTEXT context;
            context.ContextFlags = CONTEXT_CONTROL;
            if (!GetThreadContext(handles[index], &context) || (context.Rip >= reinterpret_cast<DWORD64>(target) && context.Rip < reinterpret_cast<DWORD64>(target) + length)) clear = false;
        }
        bool flushed = true;
        if (clear) {
            *reinterpret_cast<volatile uint16_t*>(target) = 0xFEEBu;  // `jmp $` first: a thread the list did not have that enters the pass now waits here until the jump is whole
            MemoryBarrier();
            std::memcpy(target + 2, patch + 2, length - 2u);
            MemoryBarrier();
            *reinterpret_cast<volatile uint16_t*>(target) = static_cast<uint16_t>(patch[0] | (patch[1] << 8));
            flushed = FlushInstructionCache(GetCurrentProcess(), target, length) != FALSE;  // before they run again
        }
        bool anyStuck = false;  // every thread that was stopped is resumed first; the handles are closed after, and one that could not be resumed is kept
        for (size_t index = 0u; index < count; ++index) {
            if (!stopped[index]) continue;
            for (int tries = 0; tries < 3 && ResumeThread(handles[index]) == static_cast<DWORD>(-1); ++tries) {
                if (tries == 2) stuck[index] = true;
            }
            anyStuck = anyStuck || stuck[index];
        }
        for (size_t index = 0u; index < count; ++index)
            if (!stuck[index]) CloseHandle(handles[index]);
        if (!clear && anyStuck) {  // the handle of the thread that would not resume stays open (the next attempt would overwrite it): no more attempts
            why = "a thread of the game could not be resumed after an attempt (nothing was written)";
            return false;
        }
        if (clear) {
            why = anyStuck ? "installed, but a thread could not be resumed" : (flushed ? "" : "installed, but the instruction cache could not be flushed");
            return true;
        }
        why = "a thread of the game was inside the first bytes of the pass";
        Sleep(1);
    }
    return false;
}

// Installs the hook once; the answer says what happened (for the log). Called on the script thread of the host.
inline std::string Install() {
    if (g_installed.load()) return "already installed";
    unsigned char* base = reinterpret_cast<unsigned char*>(GetModuleHandleW(nullptr));
    if (!base) return "no module";
    unsigned char* target = base + kPassOffset;
    if (!InsideImage(base, kPassOffset, sizeof(kPrologue)) || !PrologueMatches(target))
        return "refused: the bytes at exe+22D6C00 are not the pass of the game this was found in (another build, or unreadable): the animation is not applied";
    HMODULE pinned = nullptr;  // the patched pass jumps into this module: it stays loaded (checked before anything is written)
    if (!GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_PIN, reinterpret_cast<LPCWSTR>(&Detour), &pinned) || !pinned)
        return "refused: this plugin could not be pinned in memory: the animation is not applied";
    static const unsigned char kJump[6] = {0xFF, 0x25, 0x00, 0x00, 0x00, 0x00};  // jmp qword ptr [rip]
    constexpr size_t kMoved = sizeof(kPrologue);
    unsigned char* trampoline = static_cast<unsigned char*>(VirtualAlloc(nullptr, 64u, MEM_COMMIT | MEM_RESERVE, PAGE_EXECUTE_READWRITE));
    if (!trampoline) return "no memory for the trampoline";
    const auto refuse = [&](const char* message) {
        VirtualFree(trampoline, 0u, MEM_RELEASE);
        g_original = nullptr;
        return std::string(message);
    };
    const uint64_t resume = reinterpret_cast<uint64_t>(target + kMoved);
    std::memcpy(trampoline, target, kMoved);
    std::memcpy(trampoline + kMoved, kJump, sizeof(kJump));
    std::memcpy(trampoline + kMoved + sizeof(kJump), &resume, sizeof(resume));
    DWORD trampolineProtect = 0;
    if (!VirtualProtect(trampoline, 64u, PAGE_EXECUTE_READ, &trampolineProtect))  // written once, only run from now on
        return refuse("refused: the trampoline could not be made executable");
    FlushInstructionCache(GetCurrentProcess(), trampoline, 64u);
    DWORD oldProtect = 0;
    if (!VirtualProtect(target, kMoved, PAGE_EXECUTE_READWRITE, &oldProtect)) return refuse("VirtualProtect refused");
    g_original = reinterpret_cast<PassFn>(trampoline);
    unsigned char patch[kMoved];
    std::memset(patch, 0x90, sizeof(patch));
    std::memcpy(patch, kJump, sizeof(kJump));
    const uint64_t detour = reinterpret_cast<uint64_t>(&Detour);
    std::memcpy(patch + sizeof(kJump), &detour, sizeof(detour));
    const char* why = "";
    const bool written = WriteWhileOthersAreStopped(target, patch, kMoved, why);
    DWORD ignored = 0;
    const bool restored = VirtualProtect(target, kMoved, oldProtect, &ignored) != FALSE;
    if (!written) return refuse((std::string("refused: ") + why + " (nothing was written)" + (restored ? "" : " (the page could not be put back to its protection)") + ": the animation is not applied").c_str());
    gtav_vtoon::U2RPoseHook::Instance().UseExternalHook();
    g_installed.store(true, std::memory_order_release);
    std::string answer = "installed at exe+22D6C00";
    if (why[0]) answer += std::string(" (") + why + ")";
    if (!restored) answer += " (the page could not be put back to its protection)";
    return answer;
}

}  // namespace u2r_pose_job
