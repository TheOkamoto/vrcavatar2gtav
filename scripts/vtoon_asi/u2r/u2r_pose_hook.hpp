#pragma once
/*
 * u2r_pose_hook.hpp
 * =================
 * Writes the VRChat pose at the right moment of the game frame instead of racing the game for the skeleton.
 *
 * GTA V poses a ped on worker threads and then runs one last adjustment pass on the main thread (it also moves
 * the pelvis). This hook runs right after that pass: first the animator's body pose, then GTAVPhysBones.asi's
 * chains (exported `U2RApplyPhysBonesNow`), so nothing overwrites them before the frame is drawn.
 * The function is found by its prologue; when it is missing or not unique (another game build) nothing is
 * patched and the 1 ms sync threads keep doing the job.
 */

#include <windows.h>

#include <atomic>
#include <cstdint>
#include <cstring>

namespace gtav_vtoon {


class U2RPoseHook {
public:
    using ApplyBodyFn = void (*)(void*);

    static U2RPoseHook& Instance() {
        static U2RPoseHook hookInst;
        return hookInst;
    }

    // Script thread (the game's main thread, so the target is not executing while it is patched)
    void EnsureInstalled(ApplyBodyFn applyBody, void* owner) {
        owner_.store(owner);
        applyBody_.store(applyBody);
        if (tried_) return;
        tried_ = true;
        unsigned char* target = FindTarget();
        if (target) Patch(target);
    }

    // The owner is going away: the hooked pass must stop calling into it (the patch itself stays, it only forwards)
    void Detach(void* owner) {
        if (owner_.load() != owner) return;
        applyBody_.store(nullptr);
        owner_.store(nullptr);
    }

    // True while the game keeps calling the hooked pass: the sync threads must stay out of the way.
    // The window outlasts ordinary hitches (screenshots, streaming): waking the threads during one made them
    // race the game for a frame or two when it resumed.
    bool Active() const {
        const ULONGLONG lastCall = lastCallMs_.load(std::memory_order_acquire);
        return lastCall != 0u && GetTickCount64() - lastCall < 2000u;
    }

    bool Installed() const { return original_ != nullptr || externalHook_.load(std::memory_order_acquire); }

    // True when the host hooks the pass itself (the Enhanced): then the periodic fallback of the sync thread (1 ms) never writes (it would race the jobs). The pose is still written by the hook
    // AND by the thread of the script (see PushPoseToSkeleton: PhysBones reads the skeleton memory on that thread, that write must stay).
    bool UsesExternalHook() const { return externalHook_.load(std::memory_order_acquire); }

    // A game build that is not the Legacy's (the Enhanced) has its own place for the hook: it calls RunAfterPass() when its pass is done, from any thread.
    // Declaring it keeps EnsureInstalled from scanning the executable for the Legacy's prologue and tells Active() the game is being followed.
    void UseExternalHook() {
        tried_ = true;
        externalHook_.store(true, std::memory_order_release);
    }

    // What follows the game's last pose pass of a frame: the avatar's body pose, and (the Legacy) the chains of GTAVPhysBones.asi right after it.
    // The Enhanced passes false outside a dance: its PhysBones threads keep writing the chains as they always did, against the matrices the body pose published.
    void RunAfterPass(bool alsoPhysBones) {
        lastCallMs_.store(GetTickCount64(), std::memory_order_release);
        const ApplyBodyFn applyBody = applyBody_.load();
        if (applyBody) applyBody(owner_.load());
        if (!alsoPhysBones) return;
        void (*applyPhys)() = applyPhys_.load(std::memory_order_acquire);
        if (!applyPhys) {
            HMODULE physModule = GetModuleHandleA("GTAVPhysBones.asi");
            if (physModule) applyPhys = reinterpret_cast<void (*)()>(GetProcAddress(physModule, "U2RApplyPhysBonesNow"));
            applyPhys_.store(applyPhys, std::memory_order_release);
        }
        if (applyPhys) applyPhys();
    }

private:
    // Register arguments pass straight through (the float ones are untouched before the call), plus four stack slots
    using PassFn = uint64_t (*)(uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t);

    static uint64_t Detour(uint64_t argOne, uint64_t argTwo, uint64_t argThree, uint64_t argFour,
                           uint64_t argFive, uint64_t argSix, uint64_t argSeven, uint64_t argEight) {
        U2RPoseHook& self = Instance();
        const uint64_t result = self.original_(argOne, argTwo, argThree, argFour, argFive, argSix, argSeven, argEight);
        self.RunAfterPass(true);
        return result;
    }

    // The first 18 bytes are stack setup with no relative operand (checked by FindTarget): they move to a
    // trampoline unchanged and are replaced by an absolute jump to the detour
    void Patch(unsigned char* target) {
        static constexpr size_t kMoved = 18u;
        static const unsigned char kJump[6] = {0xFF, 0x25, 0x00, 0x00, 0x00, 0x00};  // jmp qword ptr [rip]
        unsigned char* trampoline = static_cast<unsigned char*>(VirtualAlloc(nullptr, 64u, MEM_COMMIT | MEM_RESERVE, PAGE_EXECUTE_READWRITE));
        if (!trampoline) return;
        const uint64_t resume = reinterpret_cast<uint64_t>(target + kMoved);
        std::memcpy(trampoline, target, kMoved);
        std::memcpy(trampoline + kMoved, kJump, sizeof(kJump));
        std::memcpy(trampoline + kMoved + sizeof(kJump), &resume, sizeof(resume));
        DWORD oldProtect = 0;
        if (!VirtualProtect(target, kMoved, PAGE_EXECUTE_READWRITE, &oldProtect)) {
            VirtualFree(trampoline, 0u, MEM_RELEASE);
            return;
        }
        original_ = reinterpret_cast<PassFn>(trampoline);
        const uint64_t detour = reinterpret_cast<uint64_t>(&U2RPoseHook::Detour);
        unsigned char patch[kMoved];
        std::memset(patch, 0x90, sizeof(patch));
        std::memcpy(patch, kJump, sizeof(kJump));
        std::memcpy(patch + sizeof(kJump), &detour, sizeof(detour));
        std::memcpy(target, patch, kMoved);
        VirtualProtect(target, kMoved, oldProtect, &oldProtect);
        FlushInstructionCache(GetCurrentProcess(), target, kMoved);
    }

    static unsigned char* FindTarget() {
        static const unsigned char kPrologue[] = {
            0x48, 0x8B, 0xC4, 0x48, 0x89, 0x58, 0x10, 0x55, 0x56, 0x57, 0x41, 0x54, 0x41, 0x55, 0x41, 0x56,
            0x41, 0x57, 0x48, 0x8D, 0xA8, 0xE8, 0xFC, 0xFF, 0xFF, 0x48, 0x81, 0xEC, 0xE0, 0x03, 0x00, 0x00,
            0x48, 0x8B, 0xB9, 0x00, 0x01, 0x00, 0x00};
        unsigned char* base = reinterpret_cast<unsigned char*>(GetModuleHandleA(nullptr));
        if (!base) return nullptr;
        const IMAGE_DOS_HEADER* dosHeader = reinterpret_cast<const IMAGE_DOS_HEADER*>(base);
        const IMAGE_NT_HEADERS* ntHeader = reinterpret_cast<const IMAGE_NT_HEADERS*>(base + dosHeader->e_lfanew);
        const IMAGE_SECTION_HEADER* section = IMAGE_FIRST_SECTION(ntHeader);
        unsigned char* found = nullptr;
        for (WORD index = 0; index < ntHeader->FileHeader.NumberOfSections; ++index, ++section) {
            if ((section->Characteristics & IMAGE_SCN_MEM_EXECUTE) == 0u) continue;
            unsigned char* start = base + section->VirtualAddress;
            unsigned char* end = start + section->Misc.VirtualSize;
            MEMORY_BASIC_INFORMATION region{};
            for (unsigned char* cursor = start; cursor < end && VirtualQuery(cursor, &region, sizeof(region)) != 0u;) {
                unsigned char* regionEnd = static_cast<unsigned char*>(region.BaseAddress) + region.RegionSize;
                const DWORD readable = PAGE_EXECUTE_READ | PAGE_EXECUTE_READWRITE | PAGE_EXECUTE_WRITECOPY | PAGE_READONLY;
                if (region.State == MEM_COMMIT && (region.Protect & readable) != 0u) {
                    unsigned char* limit = (regionEnd < end ? regionEnd : end);
                    // functions start on 16-byte boundaries
                    unsigned char* probe = reinterpret_cast<unsigned char*>((reinterpret_cast<uintptr_t>(cursor) + 15u) & ~uintptr_t(15u));
                    for (; probe + sizeof(kPrologue) <= limit; probe += 16) {
                        if (std::memcmp(probe, kPrologue, sizeof(kPrologue)) != 0) continue;
                        if (found) return nullptr;  // ambiguous: patch nothing
                        found = probe;
                    }
                }
                cursor = regionEnd;
            }
        }
        return found;
    }

    bool tried_ = false;
    PassFn original_ = nullptr;
    std::atomic<ApplyBodyFn> applyBody_{nullptr};
    std::atomic<void*> owner_{nullptr};
    std::atomic<ULONGLONG> lastCallMs_{0u};
    std::atomic<bool> externalHook_{false};
    std::atomic<void (*)()> applyPhys_{nullptr};  // read by every job thread in the Enhanced
};

}  // namespace gtav_vtoon
