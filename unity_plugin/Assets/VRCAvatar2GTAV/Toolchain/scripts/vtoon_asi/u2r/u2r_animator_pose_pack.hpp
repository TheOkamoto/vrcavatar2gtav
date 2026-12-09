#pragma once
/*
 * u2r_animator_pose_pack.hpp
 * ============================
 * Math primitives, `VPOS1` binary humanoid pose pack reader (`animator_poses.bin`),
 * and `GTAVPhysBones.ini` bone-tag reader so `VToonAnimatorSkeleton` never
 * overwrites PhysBone or procedural blink bones managed by `GTAVPhysBones.asi`.
 */

#include <windows.h>

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <vector>

namespace gtav_vtoon {

struct AnimVec3 {
    float posX = 0.0f;
    float posY = 0.0f;
    float posZ = 0.0f;
};

struct AnimQuat {
    float quatX = 0.0f;
    float quatY = 0.0f;
    float quatZ = 0.0f;
    float quatW = 1.0f;
};

struct alignas(16) AnimMat34 {
    float col0[4] = {1.0f, 0.0f, 0.0f, 0.0f};
    float col1[4] = {0.0f, 1.0f, 0.0f, 0.0f};
    float col2[4] = {0.0f, 0.0f, 1.0f, 0.0f};
    float col3[4] = {0.0f, 0.0f, 0.0f, 1.0f};
};

static constexpr int kAnimCoreBoneCount = 21;  // body slots
// body slots, then 30 finger joints (per hand: thumb to little, three joints each) for clips that animate fingers
static constexpr int kAnimPoseSlotCount = kAnimCoreBoneCount + 30;
static constexpr int kAnimMaxSkelBones = 512;
static constexpr uint32_t kAnimSharedPoseMagic = 0x56504F53u;

struct Vrc2GtavAnimPoseShared {
    uint32_t magicVal = 0u;
    volatile LONG seqLock = 0;
    uint32_t activeFlag = 0u;
    uint32_t numBones = 0u;
    uint64_t crSkeleton = 0u;
    float gameTimeScale = 1.0f;
    uint32_t padAlign = 0u;
    uint8_t isBodyBone[kAnimMaxSkelBones] = {};
    AnimMat34 objMats[kAnimMaxSkelBones] = {};
};

class VToonAnimPoseSharedWriter {
public:
    ~VToonAnimPoseSharedWriter() { Close(); }

    void PublishTimeScale(float timeScaleVal) {
        if (!EnsureMapped()) return;
        const float clampedScale = (timeScaleVal > 0.01f && timeScaleVal <= 2.0f) ? timeScaleVal : 1.0f;
        sharedPtr_->gameTimeScale = clampedScale;
    }

    void Publish(
        uint64_t crSkeleton,
        uint32_t numBones,
        const uint8_t skipBone[kAnimMaxSkelBones],
        const AnimMat34 objMats[kAnimMaxSkelBones]
    ) {
        if (!EnsureMapped()) return;
        const uint32_t limBones = (std::min)(numBones, static_cast<uint32_t>(kAnimMaxSkelBones));
        InterlockedIncrement(&sharedPtr_->seqLock);
        sharedPtr_->magicVal = kAnimSharedPoseMagic;
        sharedPtr_->crSkeleton = crSkeleton;
        sharedPtr_->numBones = limBones;
        for (uint32_t idx = 0u; idx < limBones; ++idx) {
            sharedPtr_->isBodyBone[idx] = (skipBone[idx] == 0u) ? 1u : 0u;
            sharedPtr_->objMats[idx] = objMats[idx];
        }
        sharedPtr_->activeFlag = 1u;
        InterlockedIncrement(&sharedPtr_->seqLock);
    }

    void Clear() {
        if (!sharedPtr_) return;
        InterlockedIncrement(&sharedPtr_->seqLock);
        sharedPtr_->activeFlag = 0u;
        sharedPtr_->crSkeleton = 0u;
        InterlockedIncrement(&sharedPtr_->seqLock);
    }

    void Close() {
        Clear();
        if (sharedPtr_) {
            UnmapViewOfFile(sharedPtr_);
            sharedPtr_ = nullptr;
        }
        if (mapHandle_) {
            CloseHandle(mapHandle_);
            mapHandle_ = nullptr;
        }
    }

private:
    bool EnsureMapped() {
        if (sharedPtr_) return true;
        const std::string mapName = "Local\\VRC2GTAV_AnimPoseShared_" + std::to_string(GetCurrentProcessId());
        mapHandle_ = CreateFileMappingA(
            INVALID_HANDLE_VALUE, nullptr, PAGE_READWRITE, 0u,
            static_cast<DWORD>(sizeof(Vrc2GtavAnimPoseShared)), mapName.c_str());
        if (!mapHandle_) return false;
        sharedPtr_ = reinterpret_cast<Vrc2GtavAnimPoseShared*>(
            MapViewOfFile(mapHandle_, FILE_MAP_WRITE, 0u, 0u, sizeof(Vrc2GtavAnimPoseShared)));
        if (!sharedPtr_) {
            CloseHandle(mapHandle_);
            mapHandle_ = nullptr;
            return false;
        }
        std::memset(sharedPtr_, 0, sizeof(Vrc2GtavAnimPoseShared));
        sharedPtr_->magicVal = kAnimSharedPoseMagic;
        sharedPtr_->gameTimeScale = 1.0f;
        return true;
    }

    HANDLE mapHandle_ = nullptr;
    Vrc2GtavAnimPoseShared* sharedPtr_ = nullptr;
};

struct VposClipEntry {
    uint64_t clipHash = 0u;
    uint32_t dataOffset = 0u;
    uint32_t frameCount = 0u;
    float durationSec = 0.0f;
    float sampleFps = 20.0f;
    uint32_t flags = 0u;
    uint32_t boneMask = 0u;
    float rootBaseY = 1.0f;
    uint32_t slotCount = 0u;  // rotations per frame: body only, or body and fingers
};

inline uint64_t ComputeFnv1a64(const std::string& textVal) {
    uint64_t hashVal = 14695981039346656037ull;
    for (unsigned char byteVal : textVal) {
        hashVal ^= static_cast<uint64_t>(byteVal);
        hashVal *= 1099511628211ull;
    }
    return hashVal;
}

inline AnimVec3 AnimVecAdd(const AnimVec3& lhs, const AnimVec3& rhs) {
    return {lhs.posX + rhs.posX, lhs.posY + rhs.posY, lhs.posZ + rhs.posZ};
}

inline AnimVec3 AnimVecSub(const AnimVec3& lhs, const AnimVec3& rhs) {
    return {lhs.posX - rhs.posX, lhs.posY - rhs.posY, lhs.posZ - rhs.posZ};
}

inline AnimVec3 AnimVecScale(const AnimVec3& vec, float scl) {
    return {vec.posX * scl, vec.posY * scl, vec.posZ * scl};
}

inline AnimVec3 AnimVecLerp(const AnimVec3& vecA, const AnimVec3& vecB, float frac) {
    return {
        vecA.posX + (vecB.posX - vecA.posX) * frac,
        vecA.posY + (vecB.posY - vecA.posY) * frac,
        vecA.posZ + (vecB.posZ - vecA.posZ) * frac
    };
}

inline float AnimVecDot(const AnimVec3& lhs, const AnimVec3& rhs) {
    return lhs.posX * rhs.posX + lhs.posY * rhs.posY + lhs.posZ * rhs.posZ;
}

inline AnimVec3 AnimVecCross(const AnimVec3& lhs, const AnimVec3& rhs) {
    return {
        lhs.posY * rhs.posZ - lhs.posZ * rhs.posY,
        lhs.posZ * rhs.posX - lhs.posX * rhs.posZ,
        lhs.posX * rhs.posY - lhs.posY * rhs.posX
    };
}

inline float AnimVecLen(const AnimVec3& vec) {
    return std::sqrt(AnimVecDot(vec, vec));
}

inline AnimVec3 AnimVecNorm(const AnimVec3& vec) {
    const float lenVal = AnimVecLen(vec);
    if (lenVal < 1e-6f) return {0.0f, 0.0f, 1.0f};
    return AnimVecScale(vec, 1.0f / lenVal);
}

inline AnimQuat AnimQuatNorm(const AnimQuat& quatVal) {
    const float lenVal = std::sqrt(
        quatVal.quatX * quatVal.quatX + quatVal.quatY * quatVal.quatY +
        quatVal.quatZ * quatVal.quatZ + quatVal.quatW * quatVal.quatW);
    if (lenVal < 1e-6f) return {0.0f, 0.0f, 0.0f, 1.0f};
    const float invLen = 1.0f / lenVal;
    return {quatVal.quatX * invLen, quatVal.quatY * invLen, quatVal.quatZ * invLen, quatVal.quatW * invLen};
}

inline AnimQuat AnimQuatConj(const AnimQuat& quatVal) {
    return {-quatVal.quatX, -quatVal.quatY, -quatVal.quatZ, quatVal.quatW};
}

inline AnimQuat AnimQuatMul(const AnimQuat& lhs, const AnimQuat& rhs) {
    return {
        lhs.quatW * rhs.quatX + lhs.quatX * rhs.quatW + lhs.quatY * rhs.quatZ - lhs.quatZ * rhs.quatY,
        lhs.quatW * rhs.quatY - lhs.quatX * rhs.quatZ + lhs.quatY * rhs.quatW + lhs.quatZ * rhs.quatX,
        lhs.quatW * rhs.quatZ + lhs.quatX * rhs.quatY - lhs.quatY * rhs.quatX + lhs.quatZ * rhs.quatW,
        lhs.quatW * rhs.quatW - lhs.quatX * rhs.quatX - lhs.quatY * rhs.quatY - lhs.quatZ * rhs.quatZ
    };
}

inline AnimQuat AnimQuatNlerp(const AnimQuat& quatA, const AnimQuat& quatB, float frac) {
    float dotVal = quatA.quatX * quatB.quatX + quatA.quatY * quatB.quatY +
                   quatA.quatZ * quatB.quatZ + quatA.quatW * quatB.quatW;
    AnimQuat endQ = quatB;
    if (dotVal < 0.0f) {
        endQ.quatX = -endQ.quatX;
        endQ.quatY = -endQ.quatY;
        endQ.quatZ = -endQ.quatZ;
        endQ.quatW = -endQ.quatW;
    }
    const float invFrac = 1.0f - frac;
    return AnimQuatNorm({
        quatA.quatX * invFrac + endQ.quatX * frac,
        quatA.quatY * invFrac + endQ.quatY * frac,
        quatA.quatZ * invFrac + endQ.quatZ * frac,
        quatA.quatW * invFrac + endQ.quatW * frac
    });
}

inline AnimQuat AnimQuatAxisAngle(const AnimVec3& axisVec, float radAngle) {
    const AnimVec3 unitAxis = AnimVecNorm(axisVec);
    const float halfAng = radAngle * 0.5f;
    const float sinVal = std::sin(halfAng);
    return AnimQuatNorm({unitAxis.posX * sinVal, unitAxis.posY * sinVal, unitAxis.posZ * sinVal, std::cos(halfAng)});
}

inline AnimQuat AnimQuatFromTo(const AnimVec3& fromDir, const AnimVec3& toDir) {
    const AnimVec3 srcVec = AnimVecNorm(fromDir);
    const AnimVec3 dstVec = AnimVecNorm(toDir);
    const float dotVal = (std::max)(-1.0f, (std::min)(1.0f, AnimVecDot(srcVec, dstVec)));
    if (dotVal > 0.9999f) return {0.0f, 0.0f, 0.0f, 1.0f};
    if (dotVal < -0.9999f) {
        AnimVec3 ortho = AnimVecCross({0.0f, 1.0f, 0.0f}, srcVec);
        if (AnimVecLen(ortho) < 1e-4f) ortho = AnimVecCross({1.0f, 0.0f, 0.0f}, srcVec);
        return AnimQuatAxisAngle(ortho, 3.14159265f);
    }
    const AnimVec3 crossVec = AnimVecCross(srcVec, dstVec);
    return AnimQuatNorm({crossVec.posX, crossVec.posY, crossVec.posZ, 1.0f + dotVal});
}

inline AnimMat34 AnimMatFromQuatPos(const AnimQuat& quatVal, const AnimVec3& posVec) {
    const AnimQuat unitQ = AnimQuatNorm(quatVal);
    const float xxVal = unitQ.quatX * unitQ.quatX;
    const float yyVal = unitQ.quatY * unitQ.quatY;
    const float zzVal = unitQ.quatZ * unitQ.quatZ;
    const float xyVal = unitQ.quatX * unitQ.quatY;
    const float xzVal = unitQ.quatX * unitQ.quatZ;
    const float yzVal = unitQ.quatY * unitQ.quatZ;
    const float wxVal = unitQ.quatW * unitQ.quatX;
    const float wyVal = unitQ.quatW * unitQ.quatY;
    const float wzVal = unitQ.quatW * unitQ.quatZ;
    AnimMat34 outMat{};
    outMat.col0[0] = 1.0f - 2.0f * (yyVal + zzVal);
    outMat.col0[1] = 2.0f * (xyVal + wzVal);
    outMat.col0[2] = 2.0f * (xzVal - wyVal);
    outMat.col1[0] = 2.0f * (xyVal - wzVal);
    outMat.col1[1] = 1.0f - 2.0f * (xxVal + zzVal);
    outMat.col1[2] = 2.0f * (yzVal + wxVal);
    outMat.col2[0] = 2.0f * (xzVal + wyVal);
    outMat.col2[1] = 2.0f * (yzVal - wxVal);
    outMat.col2[2] = 1.0f - 2.0f * (xxVal + yyVal);
    outMat.col3[0] = posVec.posX;
    outMat.col3[1] = posVec.posY;
    outMat.col3[2] = posVec.posZ;
    outMat.col3[3] = 1.0f;
    return outMat;
}

inline AnimQuat AnimQuatFromMat34(const AnimMat34& matIn) {
    const float m00 = matIn.col0[0], m10 = matIn.col0[1], m20 = matIn.col0[2];
    const float m01 = matIn.col1[0], m11 = matIn.col1[1], m21 = matIn.col1[2];
    const float m02 = matIn.col2[0], m12 = matIn.col2[1], m22 = matIn.col2[2];
    const float traceVal = m00 + m11 + m22;
    AnimQuat outQ{};
    if (traceVal > 0.0f) {
        const float scl = std::sqrt(traceVal + 1.0f) * 2.0f;
        outQ.quatW = 0.25f * scl;
        outQ.quatX = (m21 - m12) / scl;
        outQ.quatY = (m02 - m20) / scl;
        outQ.quatZ = (m10 - m01) / scl;
    } else if (m00 > m11 && m00 > m22) {
        const float scl = std::sqrt(1.0f + m00 - m11 - m22) * 2.0f;
        outQ.quatW = (m21 - m12) / scl;
        outQ.quatX = 0.25f * scl;
        outQ.quatY = (m01 + m10) / scl;
        outQ.quatZ = (m02 + m20) / scl;
    } else if (m11 > m22) {
        const float scl = std::sqrt(1.0f + m11 - m00 - m22) * 2.0f;
        outQ.quatW = (m02 - m20) / scl;
        outQ.quatX = (m01 + m10) / scl;
        outQ.quatY = 0.25f * scl;
        outQ.quatZ = (m12 + m21) / scl;
    } else {
        const float scl = std::sqrt(1.0f + m22 - m00 - m11) * 2.0f;
        outQ.quatW = (m10 - m01) / scl;
        outQ.quatX = (m02 + m20) / scl;
        outQ.quatY = (m12 + m21) / scl;
        outQ.quatZ = 0.25f * scl;
    }
    return AnimQuatNorm(outQ);
}

inline AnimMat34 AnimMulMat34(const AnimMat34& lhs, const AnimMat34& rhs) {
    AnimMat34 res{};
    for (int rowIdx = 0; rowIdx < 3; ++rowIdx) {
        res.col0[rowIdx] = lhs.col0[rowIdx] * rhs.col0[0] + lhs.col1[rowIdx] * rhs.col0[1] + lhs.col2[rowIdx] * rhs.col0[2];
        res.col1[rowIdx] = lhs.col0[rowIdx] * rhs.col1[0] + lhs.col1[rowIdx] * rhs.col1[1] + lhs.col2[rowIdx] * rhs.col1[2];
        res.col2[rowIdx] = lhs.col0[rowIdx] * rhs.col2[0] + lhs.col1[rowIdx] * rhs.col2[1] + lhs.col2[rowIdx] * rhs.col2[2];
        res.col3[rowIdx] = lhs.col0[rowIdx] * rhs.col3[0] + lhs.col1[rowIdx] * rhs.col3[1] + lhs.col2[rowIdx] * rhs.col3[2] + lhs.col3[rowIdx];
    }
    res.col3[3] = 1.0f;
    return res;
}

inline AnimVec3 AnimTransformPoint(const AnimMat34& matIn, const AnimVec3& pntIn) {
    return {
        matIn.col0[0] * pntIn.posX + matIn.col1[0] * pntIn.posY + matIn.col2[0] * pntIn.posZ + matIn.col3[0],
        matIn.col0[1] * pntIn.posX + matIn.col1[1] * pntIn.posY + matIn.col2[1] * pntIn.posZ + matIn.col3[1],
        matIn.col0[2] * pntIn.posX + matIn.col1[2] * pntIn.posY + matIn.col2[2] * pntIn.posZ + matIn.col3[2]
    };
}

inline std::string ResolvePhysBonesIniPath() {
    HMODULE modHandle = nullptr;
    if (!GetModuleHandleExA(
            GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
            reinterpret_cast<LPCSTR>(&ResolvePhysBonesIniPath),
            &modHandle)) {
        return "GTAVPhysBones.ini";
    }
    char pathBuf[MAX_PATH] = {};
    if (GetModuleFileNameA(modHandle, pathBuf, MAX_PATH) == 0) {
        return "GTAVPhysBones.ini";
    }
    std::string fullPath(pathBuf);
    const size_t slashPos = fullPath.find_last_of("\\/");
    if (slashPos == std::string::npos) return "GTAVPhysBones.ini";
    return fullPath.substr(0, slashPos) + "\\GTAVPhysBones.ini";
}

inline std::vector<int> LoadPhysBoneTagsFromIni(const std::string& iniPath) {
    std::vector<int> outTags;
    std::ifstream inStream(iniPath);
    if (!inStream.is_open()) return outTags;
    std::unordered_set<int> seenTags;
    std::string lineTxt;
    while (std::getline(inStream, lineTxt)) {
        const size_t eqPos = lineTxt.find('=');
        if (eqPos == std::string::npos) continue;
        std::string keyPart = lineTxt.substr(0, eqPos);
        size_t firstChar = 0;
        while (firstChar < keyPart.size() && std::isspace(static_cast<unsigned char>(keyPart[firstChar]))) ++firstChar;
        size_t lastChar = keyPart.size();
        while (lastChar > firstChar && std::isspace(static_cast<unsigned char>(keyPart[lastChar - 1]))) --lastChar;
        keyPart = keyPart.substr(firstChar, lastChar - firstChar);
        if (keyPart.size() < 10 || keyPart.compare(0, 5, "bone_") != 0) continue;
        if (keyPart.compare(keyPart.size() - 4, 4, "_tag") != 0) continue;
        if (keyPart.find("parent") != std::string::npos) continue;
        const int parsedTag = std::atoi(lineTxt.c_str() + eqPos + 1);
        if (parsedTag > 0 && seenTags.insert(parsedTag).second) {
            outTags.push_back(parsedTag);
        }
    }
    return outTags;
}

class VposClipPackReader {
public:
    bool LoadFile(const std::string& binPath) {
        Clear();
        std::ifstream inStream(binPath, std::ios::binary);
        if (!inStream.is_open()) return false;
        inStream.seekg(0, std::ios::end);
        const std::streamoff totalLen = inStream.tellg();
        if (totalLen < 24) return false;
        inStream.seekg(0, std::ios::beg);
        rawData_.resize(static_cast<size_t>(totalLen));
        inStream.read(reinterpret_cast<char*>(rawData_.data()), totalLen);
        if (!inStream || std::memcmp(rawData_.data(), "VPOS", 4u) != 0) {
            Clear();
            return false;
        }
        uint32_t verNum = 0u, clipCnt = 0u, boneCnt = 0u;
        std::memcpy(&verNum, rawData_.data() + 4u, 4u);
        std::memcpy(&clipCnt, rawData_.data() + 8u, 4u);
        std::memcpy(&boneCnt, rawData_.data() + 12u, 4u);
        // packs built before the fingers carry the body slots only
        if (verNum != 1u || (boneCnt != static_cast<uint32_t>(kAnimCoreBoneCount) &&
                             boneCnt != static_cast<uint32_t>(kAnimPoseSlotCount))) {
            Clear();
            return false;
        }
        const size_t boneOff = 24u;
        const size_t dirOff = boneOff + static_cast<size_t>(boneCnt) * 4u;
        if (rawData_.size() < dirOff + static_cast<size_t>(clipCnt) * 40u) {
            Clear();
            return false;
        }
        for (int slotIdx = 0; slotIdx < kAnimPoseSlotCount; ++slotIdx) {
            uint16_t tagVal = 0u;
            int16_t parVal = -1;
            if (static_cast<uint32_t>(slotIdx) < boneCnt) {
                std::memcpy(&tagVal, rawData_.data() + boneOff + static_cast<size_t>(slotIdx) * 4u, 2u);
                std::memcpy(&parVal, rawData_.data() + boneOff + static_cast<size_t>(slotIdx) * 4u + 2u, 2u);
            }
            // The pose is accumulated slot by slot, so a parent must be an earlier slot (the writer emits strict
            // topological order); anything else is a corrupt pack and would read a slot that is not computed yet.
            if (parVal < -1 || parVal >= slotIdx) {
                Clear();
                return false;
            }
            boneTags_[slotIdx] = tagVal;
            parentSlots_[slotIdx] = parVal;
        }
        for (uint32_t clipIdx = 0u; clipIdx < clipCnt; ++clipIdx) {
            const uint8_t* entPtr = rawData_.data() + dirOff + static_cast<size_t>(clipIdx) * 40u;
            VposClipEntry entVal{};
            std::memcpy(&entVal.clipHash, entPtr + 0u, 8u);
            std::memcpy(&entVal.dataOffset, entPtr + 8u, 4u);
            std::memcpy(&entVal.frameCount, entPtr + 12u, 4u);
            std::memcpy(&entVal.durationSec, entPtr + 16u, 4u);
            std::memcpy(&entVal.sampleFps, entPtr + 20u, 4u);
            std::memcpy(&entVal.flags, entPtr + 24u, 4u);
            std::memcpy(&entVal.boneMask, entPtr + 28u, 4u);
            std::memcpy(&entVal.rootBaseY, entPtr + 32u, 4u);
            std::memcpy(&entVal.slotCount, entPtr + 36u, 4u);
            if (entVal.slotCount == 0u) entVal.slotCount = static_cast<uint32_t>(kAnimCoreBoneCount);
            const size_t frameStride = 12u + static_cast<size_t>(entVal.slotCount) * 8u;
            if (entVal.frameCount > 0u && entVal.slotCount <= boneCnt &&
                static_cast<size_t>(entVal.dataOffset) + static_cast<size_t>(entVal.frameCount) * frameStride <= rawData_.size()) {
                clipsByHash_[entVal.clipHash] = entVal;
            }
        }
        loaded_ = !clipsByHash_.empty();
        return loaded_;
    }

    void Clear() {
        rawData_.clear();
        clipsByHash_.clear();
        loaded_ = false;
    }

    bool IsLoaded() const { return loaded_; }
    size_t ClipCount() const { return clipsByHash_.size(); }
    uint16_t BoneTag(int slotIdx) const { return boneTags_[slotIdx]; }
    int16_t ParentSlot(int slotIdx) const { return parentSlots_[slotIdx]; }

    bool HasClip(const std::string& clipId) const {
        if (!loaded_ || clipId.empty()) return false;
        return clipsByHash_.find(ComputeFnv1a64(clipId)) != clipsByHash_.end();
    }

    bool SampleClip(
        const std::string& clipId,
        float timeSec,
        AnimVec3& outRootDelta,
        AnimQuat outBoneQuats[kAnimPoseSlotCount],
        uint32_t& outBoneMask
    ) const {
        auto foundIter = clipsByHash_.find(ComputeFnv1a64(clipId));
        if (foundIter == clipsByHash_.end()) return false;
        const VposClipEntry& entVal = foundIter->second;
        const int clipSlots = (std::min)(static_cast<int>(entVal.slotCount), kAnimPoseSlotCount);
        // finger bits (21-30) only count when the frames really carry the finger joints
        outBoneMask = (clipSlots == kAnimPoseSlotCount) ? entVal.boneMask : (entVal.boneMask & ((1u << kAnimCoreBoneCount) - 1u));
        const size_t frameStride = 12u + static_cast<size_t>(clipSlots) * 8u;

        float evalTime = (std::max)(0.0f, timeSec);
        if (entVal.durationSec > 1e-4f) {
            if ((entVal.flags & 1u) != 0u) {
                evalTime = std::fmod(evalTime, entVal.durationSec);
            } else {
                evalTime = (std::min)(evalTime, entVal.durationSec);
            }
        } else {
            evalTime = 0.0f;
        }

        const float exactFrame = (entVal.frameCount > 1u && entVal.durationSec > 1e-4f)
            ? (evalTime / entVal.durationSec) * static_cast<float>(entVal.frameCount - 1u)
            : 0.0f;
        const uint32_t idxA = (std::min)(entVal.frameCount - 1u, static_cast<uint32_t>(exactFrame));
        const uint32_t idxB = (std::min)(entVal.frameCount - 1u, idxA + 1u);
        const float fracVal = (std::max)(0.0f, (std::min)(1.0f, exactFrame - static_cast<float>(idxA)));

        const uint8_t* ptrA = rawData_.data() + entVal.dataOffset + static_cast<size_t>(idxA) * frameStride;
        const uint8_t* ptrB = rawData_.data() + entVal.dataOffset + static_cast<size_t>(idxB) * frameStride;
        float posA[3] = {}, posB[3] = {};
        std::memcpy(posA, ptrA, 12u);
        std::memcpy(posB, ptrB, 12u);
        outRootDelta.posX = posA[0] + (posB[0] - posA[0]) * fracVal;
        outRootDelta.posY = posA[1] + (posB[1] - posA[1]) * fracVal;
        outRootDelta.posZ = posA[2] + (posB[2] - posA[2]) * fracVal;

        const float invScale = 1.0f / 32767.0f;
        for (int slotIdx = clipSlots; slotIdx < kAnimPoseSlotCount; ++slotIdx) {
            outBoneQuats[slotIdx] = {0.0f, 0.0f, 0.0f, 1.0f};
        }
        for (int slotIdx = 0; slotIdx < clipSlots; ++slotIdx) {
            int16_t rawA[4] = {}, rawB[4] = {};
            std::memcpy(rawA, ptrA + 12u + static_cast<size_t>(slotIdx) * 8u, 8u);
            std::memcpy(rawB, ptrB + 12u + static_cast<size_t>(slotIdx) * 8u, 8u);
            AnimQuat quatA = AnimQuatNorm({rawA[0] * invScale, rawA[1] * invScale, rawA[2] * invScale, rawA[3] * invScale});
            AnimQuat quatB = AnimQuatNorm({rawB[0] * invScale, rawB[1] * invScale, rawB[2] * invScale, rawB[3] * invScale});
            outBoneQuats[slotIdx] = AnimQuatNlerp(quatA, quatB, fracVal);
        }
        return true;
    }

private:
    std::vector<uint8_t> rawData_;
    std::unordered_map<uint64_t, VposClipEntry> clipsByHash_;
    uint16_t boneTags_[kAnimPoseSlotCount] = {};
    int16_t parentSlots_[kAnimPoseSlotCount] = {};
    bool loaded_ = false;
};

}  // namespace gtav_vtoon
