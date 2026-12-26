#pragma once
// Where the cloth gets the skeleton of the player ped in the Enhanced. The Legacy reads it through fixed structure offsets of its own build
// (u2r_animator_skeleton.hpp); GTAVPhysBones.asi already finds the live rage::crSkeleton of a ped on the Enhanced by structural fingerprinting
// (scripts/physbones_asi/gtav_physbones_skeleton.hpp, ResolvedSkeleton). It publishes what the cloth needs in a block of named shared memory, once per frame,
// and the cloth host in VToonTrace.asi reads it. The addresses are in the game's own process, both plugins live in it.
// One writer, any number of readers; a sequence counter (odd while the writer is busy) makes a read consistent without a lock, and a stamp tells how old it is.
#include <windows.h>

#include <cstdint>
#include <cstring>
#include <string>

namespace u2r_share {

constexpr uint32_t kMagic = 0x4B533255u;  // "U2SK"
constexpr uint32_t kVersion = 1;
constexpr uint32_t kMaxBones = 1024;

struct Block {
    uint32_t magic;
    uint32_t version;
    volatile uint32_t sequence;  // odd: being written
    uint32_t model;              // model hash of the ped (0: nothing published)
    uint32_t boneCount;
    uint32_t reserved;
    uint64_t objectMatrices;     // the skeleton's bone matrices in ped space
    uint64_t pedMatrix;          // the ped's matrix in the world
    uint64_t stampMillis;        // GetTickCount64 at the publication
};
static_assert(sizeof(Block) == 48, "the block is part of the contract between two plugins");

struct Snapshot {
    uint32_t model{};
    uint32_t boneCount{};
    uint64_t objectMatrices{}, pedMatrix{}, stampMillis{};
};

// a macro: the wide prefix of the literal is no identifier for the suite's check of short names
#define U2R_SKELETON_BLOCK_PREFIX L"Local\\VRC2GTAV_PedSkeleton_"
inline std::wstring Name() { return std::wstring(U2R_SKELETON_BLOCK_PREFIX) + std::to_wstring(GetCurrentProcessId()); }

class Share {
public:
    ~Share() { Close(); }
    // The writer creates the block (or opens the one that exists). Returns false when the mapping cannot be made.
    bool Open(bool writer, const std::wstring& name = Name()) {
        Close();
        if (writer) mapping_ = CreateFileMappingW(INVALID_HANDLE_VALUE, nullptr, PAGE_READWRITE, 0, sizeof(Block), name.c_str());
        else mapping_ = OpenFileMappingW(FILE_MAP_READ, FALSE, name.c_str());
        if (!mapping_) return false;
        block_ = static_cast<Block*>(MapViewOfFile(mapping_, writer ? FILE_MAP_WRITE : FILE_MAP_READ, 0, 0, sizeof(Block)));
        if (!block_) {
            Close();
            return false;
        }
        if (writer && block_->magic != kMagic) {
            std::memset(block_, 0, sizeof(Block));
            block_->magic = kMagic;
            block_->version = kVersion;
        }
        return true;
    }
    void Close() {
        if (block_) UnmapViewOfFile(block_);
        if (mapping_) CloseHandle(mapping_);
        block_ = nullptr;
        mapping_ = nullptr;
    }
    // writer: once per frame
    void Publish(uint32_t model, uint32_t boneCount, uint64_t objectMatrices, uint64_t pedMatrix, uint64_t nowMillis) {
        if (!block_) return;
        const uint32_t busy = block_->sequence | 1u;
        block_->sequence = busy;  // odd
        MemoryBarrier();
        block_->model = model;
        block_->boneCount = boneCount;
        block_->objectMatrices = objectMatrices;
        block_->pedMatrix = pedMatrix;
        block_->stampMillis = nowMillis;
        MemoryBarrier();
        block_->sequence = busy + 1u;  // even again
    }
    void Clear(uint64_t nowMillis) { Publish(0u, 0u, 0u, 0u, nowMillis); }
    // reader: false when there is nothing usable: no block, a torn read that does not settle, a foreign block, nothing published, data older than `maxAgeMillis`, or
    // addresses and counts that cannot be real
    bool Read(Snapshot& out, uint64_t nowMillis, uint64_t maxAgeMillis = 250) const {
        if (!block_) return false;
        for (int attempt = 0; attempt < 64; ++attempt) {
            const uint32_t before = block_->sequence;
            if (before & 1u) continue;
            MemoryBarrier();
            Snapshot snap{block_->model, block_->boneCount, block_->objectMatrices, block_->pedMatrix, block_->stampMillis};
            const uint32_t magic = block_->magic, version = block_->version;
            MemoryBarrier();
            if (block_->sequence != before) continue;
            if (magic != kMagic || version != kVersion || snap.model == 0u) return false;
            if (snap.boneCount == 0u || snap.boneCount > kMaxBones) return false;
            if (snap.objectMatrices <= 0x10000ull || snap.pedMatrix <= 0x10000ull || snap.objectMatrices >= 0x00007FFFFFFFFFFFull || snap.pedMatrix >= 0x00007FFFFFFFFFFFull) return false;
            if (nowMillis < snap.stampMillis || nowMillis - snap.stampMillis > maxAgeMillis) return false;
            out = snap;
            return true;
        }
        return false;
    }

private:
    HANDLE mapping_ = nullptr;
    Block* block_ = nullptr;
};
}  // namespace u2r_share
