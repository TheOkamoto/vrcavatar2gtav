#pragma once
/*
 * u2r_cloth_runtime.hpp
 * =======================
 * Feeds u2r_cloth_sim.hpp from the live game. The script thread publishes where the player ped's skeleton is
 * (U2RClothFrame); the render thread reads the posed bone matrices and the ped's place there, advances each cloth of
 * that ped's avatar once per frame and hands the vertex offsets to u2r_morph_runtime.hpp.
 */

#include <windows.h>

#include <cstdint>
#include <cstring>
#include <mutex>
#include <string>
#include <unordered_map>
#include <vector>

#include "u2r_cloth_sim.hpp"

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

// The cloth of one avatar file (`animator_profiles/<ped>/u2r_morph.bin`)
class U2RClothPlayer {
public:
    // Advances the cloths once for the frame stamped `ticks`; false when this avatar is not the player's
    bool Advance(const std::vector<u2r_cloth::Sheet>& sheets, uint32_t model, const U2RClothPose& pose, long long ticks,
                 double ticksPerSecond, uint32_t vertexCount) {
        if (sheets.empty() || pose.model == 0u || pose.model != model) {
            states_.clear();
            last_ = 0;
            return false;
        }
        if (ticks == last_) return !offsets_.empty();
        const float seconds = last_ ? static_cast<float>(static_cast<double>(ticks - last_) / ticksPerSecond) : 0.0f;
        last_ = ticks;
        u2r_cloth::Mat34 ped;
        if (!U2RReadClothMatrix(pose.pedMatrix, ped)) return false;
        states_.resize(sheets.size());
        offsets_.assign(static_cast<size_t>(vertexCount) * 3u, 0.0f);
        for (size_t index = 0; index < sheets.size(); ++index) {
            const u2r_cloth::Sheet& sheet = sheets[index];
            bones_.assign(sheet.bones.size(), u2r_cloth::Mat34{});
            bool complete = true;
            for (size_t bone = 0; bone < sheet.bones.size() && complete; ++bone) {
                const auto found = pose.boneByTag.find(sheet.bones[bone].tag);
                complete = found != pose.boneByTag.end() && found->second >= 0 && static_cast<uint32_t>(found->second) < pose.boneCount &&
                           U2RReadClothMatrix(pose.objectMats + static_cast<uint64_t>(found->second) * 64u, bones_[bone]);
            }
            if (!complete) continue;
            u2r_cloth::Advance(sheet, states_[index], bones_.data(), ped, seconds);
            u2r_cloth::AddOffsets(sheet, states_[index], offsets_);
        }
        return true;
    }
    const std::vector<float>& Offsets() const { return offsets_; }

private:
    std::vector<u2r_cloth::State> states_;
    std::vector<u2r_cloth::Mat34> bones_;
    std::vector<float> offsets_;
    long long last_ = 0;
};

}  // namespace gtav_vtoon
