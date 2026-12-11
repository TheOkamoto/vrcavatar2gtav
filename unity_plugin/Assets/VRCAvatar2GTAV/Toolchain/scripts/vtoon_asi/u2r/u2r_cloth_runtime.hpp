#pragma once
/*
 * u2r_cloth_runtime.hpp
 * =======================
 * Feeds the cloth solver (u2r_cloth_lane.hpp) from the live game. The script thread publishes where the player ped's skeleton is
 * (U2RClothFrame); the render thread reads the posed bone matrices and the ped's place there, hands them to the solver's
 * own thread once per frame and passes the vertex offsets to u2r_morph_runtime.hpp.
 */

#include <windows.h>

#include <cstdint>
#include <cstring>
#include <mutex>
#include <string>
#include <unordered_map>
#include <vector>

#include "u2r_cloth_lane.hpp"

namespace gtav_vtoon {

inline uint32_t U2RJoaat(const std::string& text) {  // GTA's model hash of a ped name
    uint32_t hash = 0u;
    for (char letter : text) {
        hash += static_cast<uint32_t>(static_cast<unsigned char>(letter >= 'A' && letter <= 'Z' ? letter - 'A' + 'a' : letter));
        hash += hash << 10;
        hash ^= hash >> 6;
    }
    hash += hash << 3;
    hash ^= hash >> 11;
    return hash + (hash << 15);
}

struct U2RClothPose {
    uint32_t model = 0u;      // model hash of the player ped; 0: nothing to simulate
    uint64_t objectMats = 0u;  // the skeleton's bone matrices in ped space
    uint64_t pedMatrix = 0u;   // the ped's matrix in the world
    uint32_t boneCount = 0u;
    std::unordered_map<uint32_t, int> boneByTag;
};

class U2RClothFrame {
public:
    static U2RClothFrame& Instance() {
        static U2RClothFrame instance;
        return instance;
    }
    void Publish(const U2RClothPose& pose) {
        std::lock_guard<std::mutex> lockGuard(mutex_);
        pose_ = pose;
    }
    void Clear() { Publish(U2RClothPose{}); }
    U2RClothPose Read() const {
        std::lock_guard<std::mutex> lockGuard(mutex_);
        return pose_;
    }

private:
    mutable std::mutex mutex_;
    U2RClothPose pose_;
};

// A game matrix is four columns of four floats (the axes, then the position)
inline bool U2RReadClothMatrix(uint64_t address, u2r_cloth::Mat34& out) {
    float raw[16];
    if (address <= 0x10000ull || address >= 0x00007FFFFFFFFFFFull) return false;
    __try {
        std::memcpy(raw, reinterpret_cast<const void*>(address), sizeof(raw));
    } __except (EXCEPTION_EXECUTE_HANDLER) {
        return false;
    }
    for (int row = 0; row < 3; ++row) {
        for (int col = 0; col < 4; ++col) {
            out.cell[row * 4 + col] = raw[col * 4 + row];
            if (!(out.cell[row * 4 + col] > -1e7f && out.cell[row * 4 + col] < 1e7f)) return false;
        }
    }
    return true;
}

// The cloth of one avatar file (`animator_profiles/<ped>/u2r_morph.bin`), solved on its own thread
class U2RClothPlayer {
public:
    // Hands this frame's pose (stamped `ticks`) to the solver and takes what the pose before gave; false when this
    // avatar is not the player's or nothing is solved yet. `hidden`: per sheet, 1 while switched off
    bool Advance(const std::vector<u2r_cloth::Sheet>& sheets, const std::vector<char>& hidden, uint32_t model,
                 const U2RClothPose& pose, long long ticks, double ticksPerSecond, uint32_t vertexCount) {
        if (sheets.empty() || pose.model == 0u || pose.model != model) {
            if (last_) {
                lane_.Finish();
                lane_.Restart();
            }
            offsets_.clear();
            last_ = 0;
            return false;
        }
        if (ticks == last_) return !offsets_.empty();
        u2r_cloth::Mat34 ped;
        if (!U2RReadClothMatrix(pose.pedMatrix, ped)) return false;
        lane_.Finish();  // normally over long ago: the frame in between was drawn meanwhile
        offsets_.swap(lane_.Offsets());
        lastSolve_ = lane_.SolveMillis();
        u2r_cloth::Job& job = lane_.Next();
        job.sheets = &sheets;
        job.hidden = hidden;
        job.ped = ped;
        job.seconds = last_ ? static_cast<float>(static_cast<double>(ticks - last_) / ticksPerSecond) : 0.0f;
        job.vertexCount = vertexCount;
        job.bones.resize(sheets.size());
        for (size_t index = 0; index < sheets.size(); ++index) ReadBones(sheets[index], pose, job.bones[index]);
        last_ = ticks;
        lane_.Start();
        return !offsets_.empty();
    }
    const std::vector<float>& Offsets() const { return offsets_; }
    double SolveMillis() const { return lastSolve_; }

private:
    // The sheet's bone matrices, empty when one of them cannot be read this frame
    static void ReadBones(const u2r_cloth::Sheet& sheet, const U2RClothPose& pose, std::vector<u2r_cloth::Mat34>& out) {
        out.assign(sheet.bones.size(), u2r_cloth::Mat34{});
        for (size_t bone = 0; bone < sheet.bones.size(); ++bone) {
            const auto found = pose.boneByTag.find(sheet.bones[bone].tag);
            if (found == pose.boneByTag.end() || found->second < 0 || static_cast<uint32_t>(found->second) >= pose.boneCount ||
                !U2RReadClothMatrix(pose.objectMats + static_cast<uint64_t>(found->second) * 64u, out[bone])) {
                out.clear();
                return;
            }
        }
    }

    u2r_cloth::Lane lane_;
    std::vector<float> offsets_;
    long long last_ = 0;
    double lastSolve_ = 0.0;
};

}  // namespace gtav_vtoon
