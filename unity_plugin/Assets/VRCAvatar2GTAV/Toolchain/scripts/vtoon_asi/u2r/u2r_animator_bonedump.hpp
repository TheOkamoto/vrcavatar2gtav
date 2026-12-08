#pragma once
/*
 * u2r_animator_bonedump.hpp
 * ===========================
 * Optional diagnostics: while the file `GTAVAnimBoneDump.flag` exists next to the ASI, every frame of a played
 * VRChat humanoid pose appends the live object-space transform of the driven bones (body, fingers) and of the PhysBones chains
 * to `GTAVAnimBoneDump.csv`, so the in-game skeleton can be compared with Unity frame by frame
 * (tools/compare_pose_unity_gta.py). Costs one file-attribute check per 120 frames when the flag is absent.
 */

#include <windows.h>

#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>

#include "u2r_animator_pose_pack.hpp"

namespace gtav_vtoon {

// Own SEH-guarded read (the skeleton header that includes this one defines its helpers after the include)
inline bool DumpReadMat34(uint64_t memAddr, AnimMat34& outMat) {
    if (memAddr <= 0x10000ull || memAddr >= 0x00007FFFFFFFFFFFull) return false;
    __try {
        std::memcpy(&outMat, reinterpret_cast<const void*>(memAddr), sizeof(AnimMat34));
        return true;
    } __except (EXCEPTION_EXECUTE_HANDLER) {
        return false;
    }
}

inline bool DumpReadPointer(uint64_t memAddr, uint64_t& outPtr) {
    if (memAddr <= 0x10000ull || memAddr >= 0x00007FFFFFFFFFFFull) return false;
    __try {
        outPtr = *reinterpret_cast<const uint64_t*>(memAddr);
        return true;
    } __except (EXCEPTION_EXECUTE_HANDLER) {
        return false;
    }
}

class VToonBoneDump {
public:
    static VToonBoneDump& Instance() {
        static VToonBoneDump dumpInst;
        return dumpInst;
    }

    ~VToonBoneDump() { CloseFile(); }

    // One call per rendered frame with the live skeleton arrays; `objectPtr` points at the RAGE object matrices
    void Record(
        uint64_t objectPtr,
        uint32_t numBones,
        const int coreSkelIdx[kAnimPoseSlotCount],
        const uint8_t skipBone[kAnimMaxSkelBones],
        const int16_t parentIndices[kAnimMaxSkelBones],
        bool hasParents,
        const std::string& clipName,
        float sampleSec,
        float blendWeight,
        uint64_t crSkeleton
    ) {
        if (!IsEnabled() || objectPtr == 0u) return;
        if (!file_) {
            file_ = std::fopen(csvPath_.c_str(), "wb");
            if (!file_) return;
            std::fprintf(file_, "frame,ms,clip,sample_sec,weight,bone,parent,core_slot,px,py,pz,qx,qy,qz,qw\n");
        }
        const unsigned long long nowMs = GetTickCount64();
        const uint32_t limBones = (numBones < static_cast<uint32_t>(kAnimMaxSkelBones)) ? numBones : static_cast<uint32_t>(kAnimMaxSkelBones);
        for (uint32_t boneIdx = 0u; boneIdx < limBones; ++boneIdx) {
            int coreSlot = -1;
            for (int slotIdx = 0; slotIdx < kAnimPoseSlotCount; ++slotIdx) {
                if (coreSkelIdx[slotIdx] == static_cast<int>(boneIdx)) coreSlot = slotIdx;
            }
            if (boneIdx != 0u && coreSlot < 0 && skipBone[boneIdx] == 0u) continue;  // 0: the game's root bone
            AnimMat34 objMat{};
            if (!DumpReadMat34(objectPtr + static_cast<uint64_t>(boneIdx) * sizeof(AnimMat34), objMat)) continue;
            const AnimQuat boneQuat = AnimQuatFromMat34(objMat);
            std::fprintf(
                file_, "%u,%llu,%s,%.4f,%.3f,%u,%d,%d,%.5f,%.5f,%.5f,%.5f,%.5f,%.5f,%.5f\n",
                frameCounter_, nowMs, clipName.c_str(), sampleSec, blendWeight, boneIdx,
                hasParents ? static_cast<int>(parentIndices[boneIdx]) : -1, coreSlot,
                objMat.col3[0], objMat.col3[1], objMat.col3[2],
                boneQuat.quatX, boneQuat.quatY, boneQuat.quatZ, boneQuat.quatW);
        }
        // row -1: where the whole ped stands (the skeleton's parent matrix), to tell its movement from bone movement
        uint64_t pedMatPtr = 0u;
        AnimMat34 pedMat{};
        if (DumpReadPointer(crSkeleton + 0x08u, pedMatPtr) && DumpReadMat34(pedMatPtr, pedMat)) {
            const AnimQuat pedQuat = AnimQuatFromMat34(pedMat);
            std::fprintf(file_, "%u,%llu,%s,%.4f,%.3f,-1,-1,-1,%.5f,%.5f,%.5f,%.5f,%.5f,%.5f,%.5f\n",
                         frameCounter_, nowMs, clipName.c_str(), sampleSec, blendWeight,
                         pedMat.col3[0], pedMat.col3[1], pedMat.col3[2],
                         pedQuat.quatX, pedQuat.quatY, pedQuat.quatZ, pedQuat.quatW);
        }
        ++frameCounter_;
        if ((frameCounter_ % 30u) == 0u) std::fflush(file_);
    }

private:
    bool IsEnabled() {
        if (!checked_) {  // once per session, never every few frames on the game's thread
            checked_ = true;
            if (flagPath_.empty()) {
                const std::string iniPath = ResolvePhysBonesIniPath();
                const size_t slashPos = iniPath.find_last_of("\\/");
                const std::string gameDir = (slashPos == std::string::npos) ? "" : iniPath.substr(0, slashPos + 1);
                flagPath_ = gameDir + "GTAVAnimBoneDump.flag";
                csvPath_ = gameDir + "GTAVAnimBoneDump.csv";
            }
            enabled_ = GetFileAttributesA(flagPath_.c_str()) != INVALID_FILE_ATTRIBUTES;
        }
        return enabled_;
    }

    void CloseFile() {
        if (file_) {
            std::fclose(file_);
            file_ = nullptr;
        }
    }

    std::string flagPath_;
    std::string csvPath_;
    FILE* file_ = nullptr;
    bool enabled_ = false;
    bool checked_ = false;
    uint32_t frameCounter_ = 0u;
};

}  // namespace gtav_vtoon
