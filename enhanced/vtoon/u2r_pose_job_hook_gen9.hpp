#pragma once
// Where the avatar's body pose is written in the Enhanced (M3, the dances). The Legacy writes it right after one pass of the game on the main thread (u2r_pose_hook.hpp finds the
// pass by its prologue). The Enhanced poses the ped in jobs on worker threads: the function at exe+22D6C00 is the last one that writes the matrices of the skeleton, once per frame
// and per ped (found by the write watch of 27/12/2026; its argument holds a pointer to the matrices of the ped, 27233 of 27233 frames of a run were matched). The hook runs the
// original, and when the ped is the player it calls U2RPoseHook::RunAfterPass(false): the body pose of VToonAnimatorSkeleton (the very class of the Legacy, with its calibration to
// the Unity pose) is written on top of what the game just made, before anything draws it. PhysBones keep their own threads; they read the dance from the pose block the skeleton publishes.
//
// A game build that is not this one has other bytes at that address: nothing is patched, the hook says so and the dance is not applied (the Legacy's fallback of a thread that writes
// every millisecond is a race with these jobs and makes the avatar tremble).
#include <windows.h>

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
inline std::atomic<unsigned> g_calls{0};          // every call of the pass (all peds)
inline std::atomic<unsigned> g_playerRuns{0};     // the calls whose argument holds the player's matrices: the body pose was applied after each
inline std::atomic<bool> g_installed{false};
// While a dance plays the chains of PhysBones are written right after the body pose, as the Legacy's hook does always: the job of the game leaves the bones of the chains where its own
// (idle) pose has them, and until the PhysBones thread overwrites them the ears, the hair and the face parts that hang from the moved head are stretched between the two poses.
// Outside a dance nothing changes: the PhysBones threads keep writing the chains as they were validated.
inline std::atomic<bool> g_chainsAfterPose{false};

// The finished pose of a frame of dance, for the cloth (u2r_morph_gen9_runtime.hpp reads it instead of the live matrices): three copies in turn, so a reader never sees one being written.
constexpr uint32_t kSnapshotBones = 1024;
inline float g_snapshot[3][kSnapshotBones * 16];
inline std::atomic<uint32_t> g_snapshotLatest{0};  // the copy that was finished last
inline std::atomic<uint32_t> g_snapshotCount{0};   // how many copies were made (the next one goes to count % 3)
inline std::atomic<uint32_t> g_snapshotBoneCount{0};
inline std::atomic<ULONGLONG> g_snapshotTick{0};

inline void CopyPlayerMatrices() {
    const uint64_t low = g_matricesLow.load(std::memory_order_acquire), size = g_matricesBytes.load(std::memory_order_acquire);
    if (!low || size == 0u || size > sizeof(g_snapshot[0])) return;
    const uint32_t slot = (g_snapshotCount.load(std::memory_order_relaxed) + 1u) % 3u;
    __try {
        std::memcpy(g_snapshot[slot], reinterpret_cast<const void*>(low), static_cast<size_t>(size));
    } __except (EXCEPTION_EXECUTE_HANDLER) {
        return;
    }
    g_snapshotBoneCount.store(static_cast<uint32_t>(size / 64u), std::memory_order_relaxed);
    g_snapshotLatest.store(slot, std::memory_order_release);
    g_snapshotCount.fetch_add(1u, std::memory_order_relaxed);
    g_snapshotTick.store(GetTickCount64(), std::memory_order_release);
}

// The reader (the cloth, on the thread that presents): the latest finished copy while a dance is being written, nothing otherwise.
inline bool ClothPoseSnapshot(uint64_t& address, uint32_t& bones) {
    if (!g_chainsAfterPose.load(std::memory_order_relaxed)) return false;
    const ULONGLONG tick = g_snapshotTick.load(std::memory_order_acquire);
    if (tick == 0u || GetTickCount64() - tick > 100u) return false;  // the hook has not run for a while (paused, another ped): the live matrices are the truth
    address = reinterpret_cast<uint64_t>(g_snapshot[g_snapshotLatest.load(std::memory_order_acquire)]);
    bones = g_snapshotBoneCount.load(std::memory_order_relaxed);
    return bones != 0u;
}

using PassFn = uint64_t (*)(uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t);
inline PassFn g_original = nullptr;

inline void SetPlayerMatrices(uint64_t address, uint32_t boneCount) {
    g_matricesBytes.store(static_cast<uint64_t>(boneCount) * 64ull, std::memory_order_release);
    g_matricesLow.store(address, std::memory_order_release);
}

// Does one of the first words of the argument point into the player's matrices?
inline bool HoldsPlayerMatrices(uint64_t arg) {
    const uint64_t low = g_matricesLow.load(std::memory_order_acquire), size = g_matricesBytes.load(std::memory_order_acquire);
    if (!low || !size || arg < 0x10000ull || arg > 0x00007FFFFFFFFFFFull) return false;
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
    if (HoldsPlayerMatrices(one)) {
        g_playerRuns.fetch_add(1, std::memory_order_relaxed);
        const bool dancing = g_chainsAfterPose.load(std::memory_order_relaxed);
        gtav_vtoon::U2RPoseHook::Instance().RunAfterPass(dancing);
        if (dancing) CopyPlayerMatrices();
    }
    return result;
}

inline bool PrologueMatches(const unsigned char* target) {
    __try {
        return std::memcmp(target, kPrologue, sizeof(kPrologue)) == 0;
    } __except (EXCEPTION_EXECUTE_HANDLER) {
        return false;
    }
}

// Installs the hook once; the answer says what happened (for the log). Called on the script thread of the host.
inline std::string Install() {
    if (g_installed.load()) return "already installed";
    unsigned char* base = reinterpret_cast<unsigned char*>(GetModuleHandleW(nullptr));
    if (!base) return "no module";
    unsigned char* target = base + kPassOffset;
    if (!PrologueMatches(target)) return "refused: the bytes at exe+22D6C00 are not the pass of the game this was found in (another build, or unreadable): the dance is not applied";
    static const unsigned char kJump[6] = {0xFF, 0x25, 0x00, 0x00, 0x00, 0x00};  // jmp qword ptr [rip]
    constexpr size_t kMoved = sizeof(kPrologue);
    unsigned char* trampoline = static_cast<unsigned char*>(VirtualAlloc(nullptr, 64u, MEM_COMMIT | MEM_RESERVE, PAGE_EXECUTE_READWRITE));
    if (!trampoline) return "no memory for the trampoline";
    const uint64_t resume = reinterpret_cast<uint64_t>(target + kMoved);
    std::memcpy(trampoline, target, kMoved);
    std::memcpy(trampoline + kMoved, kJump, sizeof(kJump));
    std::memcpy(trampoline + kMoved + sizeof(kJump), &resume, sizeof(resume));
    DWORD oldProtect = 0;
    if (!VirtualProtect(target, kMoved, PAGE_EXECUTE_READWRITE, &oldProtect)) {
        VirtualFree(trampoline, 0u, MEM_RELEASE);
        return "VirtualProtect refused";
    }
    g_original = reinterpret_cast<PassFn>(trampoline);
    unsigned char patch[kMoved];
    std::memset(patch, 0x90, sizeof(patch));
    std::memcpy(patch, kJump, sizeof(kJump));
    const uint64_t detour = reinterpret_cast<uint64_t>(&Detour);
    std::memcpy(patch + sizeof(kJump), &detour, sizeof(detour));
    // other threads may be entering the pass: its first two bytes become a spin (`jmp $`, one atomic store) while the rest is written, and the real jump goes in last
    *reinterpret_cast<volatile uint16_t*>(target) = 0xFEEBu;
    std::memcpy(target + 2, patch + 2, kMoved - 2);
    MemoryBarrier();
    *reinterpret_cast<volatile uint16_t*>(target) = static_cast<uint16_t>(patch[0] | (patch[1] << 8));
    VirtualProtect(target, kMoved, oldProtect, &oldProtect);
    FlushInstructionCache(GetCurrentProcess(), target, kMoved);
    gtav_vtoon::U2RPoseHook::Instance().UseExternalHook();
    g_installed.store(true, std::memory_order_release);
    return "installed at exe+22D6C00";
}

}  // namespace u2r_pose_job
