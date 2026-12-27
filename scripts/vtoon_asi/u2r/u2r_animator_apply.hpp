#pragma once
/*
 * u2r_animator_apply.hpp
 * ======================
 * Writes the avatar's pose on top of the pose the game just made. The Animator weight blends between the two,
 * like VRChat's Action layer over locomotion, so fading in or out never passes through the bind pose.
 */

#include <windows.h>

#include <cstdint>
#include <cstring>

#include "u2r_animator_pose_pack.hpp"

namespace gtav_vtoon {

// Arm roll bones and toes: the game poses them from its own animation, so the avatar's pose holds them too
static constexpr int kU2RHeldBoneCount = 6;
static constexpr int kU2RMaxPoseEntries = kAnimPoseSlotCount + 1 + kU2RHeldBoneCount;

struct AnimSkelSyncState {
    bool active = false;
    uint64_t crSkeleton = 0u;
    uint64_t skelDataPtr = 0u;
    uint64_t localMatPtr = 0u;
    uint64_t objectMatPtr = 0u;
    uint32_t numBones = 0u;
    int coreCount = 0;
    int coreSkelIdx[kU2RMaxPoseEntries] = {};
    AnimMat34 coreLocalMat[kU2RMaxPoseEntries] = {};  // the avatar's pose at full weight
    float poseWeight = 0.0f;
    bool hasParentIndices = false;
    // The Enhanced's game recomputes the object matrices of the bones it animates only: a bone that nothing animates (the eyelid bones of an avatar whose blink is off, which the skip mask
    // leaves to PhysBones, that writes nothing for them) stays where it was while the head dances (the eyes stand still in the air). With this on the skipped bones are recomputed from their
    // parent too; the chains that PhysBones does write are written over afterwards. The Legacy leaves it off.
    bool recomputeSkippedBones = false;
    int16_t parentIndices[kAnimMaxSkelBones] = {};
    uint8_t skipBone[kAnimMaxSkelBones] = {};
    // hips and spine root hang off the game's root bone, which it rewrites: solved against the root found when applying
    int anchorCount = 0;
    int anchorEntry[2] = {};
    AnimVec3 anchorBase[2] = {};
    AnimQuat anchorTurn[2] = {};
    AnimVec3 anchorTravel{};
    AnimMat34 anchorRootRest{};
};

// What the game last wrote to each driven bone: the pose is applied more than once per frame and must not
// blend with its own previous write
struct U2RGamePoseCache {
    int boneIdx[kU2RMaxPoseEntries];
    AnimMat34 gameMat[kU2RMaxPoseEntries];
    AnimMat34 written[kU2RMaxPoseEntries];
    AnimMat34 rootGame{};     // the game's own root bone, and what replaced it
    AnimMat34 rootWritten{};
    bool rootHeld = false;

    U2RGamePoseCache() { Reset(); }

    void Reset() {
        for (int& idx : boneIdx) idx = -1;
        rootHeld = false;
    }
};

inline AnimMat34 U2RBlendMat34(const AnimMat34& fromMat, const AnimMat34& toMat, float weight) {
    if (weight >= 0.999f) return toMat;
    const AnimQuat turn = AnimQuatNlerp(AnimQuatFromMat34(fromMat), AnimQuatFromMat34(toMat), weight);
    const AnimVec3 pos = AnimVecLerp({fromMat.col3[0], fromMat.col3[1], fromMat.col3[2]},
                                     {toMat.col3[0], toMat.col3[1], toMat.col3[2]}, weight);
    return AnimMatFromQuatPos(turn, pos);
}

// The share `fraction` of the twist a bone made around its own axis since the bind pose (what the avatar's
// twist constraints give its support bones), applied to a roll bone that hangs from the same parent
inline AnimQuat U2RRollLocalQuat(const AnimQuat& sourceNow, const AnimQuat& sourceRest, const AnimVec3& sourceOffset,
                                 const AnimQuat& rollRest, float fraction) {
    const AnimVec3 axis = AnimVecNorm(sourceOffset);
    const AnimQuat delta = AnimQuatMul(sourceNow, AnimQuatConj(sourceRest));
    const float along = delta.quatX * axis.posX + delta.quatY * axis.posY + delta.quatZ * axis.posZ;
    const AnimQuat twist = AnimQuatNorm({axis.posX * along, axis.posY * along, axis.posZ * along, delta.quatW});
    return AnimQuatNorm(AnimQuatMul(AnimQuatNlerp({0.0f, 0.0f, 0.0f, 1.0f}, twist, fraction), rollRest));
}

inline bool SafeApplyAnimSyncState(const AnimSkelSyncState& syncRef, U2RGamePoseCache& cache) {
    if (!syncRef.active || syncRef.coreCount <= 0 || syncRef.numBones == 0u) return false;
    __try {
        const uint64_t curData = *reinterpret_cast<const uint64_t*>(syncRef.crSkeleton + 0x00);
        const uint16_t curCount = *reinterpret_cast<const uint16_t*>(syncRef.crSkeleton + 0x20);
        const uint64_t curArr1 = *reinterpret_cast<const uint64_t*>(syncRef.crSkeleton + 0x10);
        const uint64_t curArr2 = *reinterpret_cast<const uint64_t*>(syncRef.crSkeleton + 0x18);
        if (curData != syncRef.skelDataPtr || curCount != syncRef.numBones) return false;
        if ((curArr1 != syncRef.localMatPtr && curArr2 != syncRef.localMatPtr) ||
            (curArr1 != syncRef.objectMatPtr && curArr2 != syncRef.objectMatPtr)) {
            return false;
        }
        AnimMat34* locArr = reinterpret_cast<AnimMat34*>(syncRef.localMatPtr);
        AnimMat34* objArr = reinterpret_cast<AnimMat34*>(syncRef.objectMatPtr);

        // the game draws where the root bone is, but not a translation written on the hips: while a VRChat pose owns
        // the body the root is held at its bind pose (the game's idle keeps sliding it) plus the clip's body travel
        AnimMat34 rootTarget = syncRef.anchorRootRest;
        rootTarget.col3[0] += syncRef.anchorTravel.posX;
        rootTarget.col3[1] += syncRef.anchorTravel.posY;
        rootTarget.col3[2] += syncRef.anchorTravel.posZ;
        if (syncRef.anchorCount > 0) {
            const AnimMat34 rootFound = locArr[0];
            if (!cache.rootHeld || std::memcmp(&rootFound, &cache.rootWritten, sizeof(AnimMat34)) != 0) {
                cache.rootGame = rootFound;
                cache.rootHeld = true;
            }
            cache.rootWritten = U2RBlendMat34(cache.rootGame, rootTarget, syncRef.poseWeight);
            locArr[0] = cache.rootWritten;
        }

        for (int idx = 0; idx < syncRef.coreCount; ++idx) {
            const int boneIdx = syncRef.coreSkelIdx[idx];
            if (boneIdx <= 0 || static_cast<uint32_t>(boneIdx) >= syncRef.numBones) continue;
            AnimMat34 target = syncRef.coreLocalMat[idx];
            for (int anchor = 0; anchor < syncRef.anchorCount; ++anchor) {
                if (syncRef.anchorEntry[anchor] != idx) continue;
                const AnimMat34 rootNow = locArr[0];
                const AnimQuat invTurn = AnimQuatConj(AnimQuatFromMat34(rootNow));
                const AnimVec3 basePos = syncRef.anchorBase[anchor];
                const AnimVec3 objOffset = AnimVecSub(AnimTransformPoint(rootTarget, basePos),
                                                      AnimTransformPoint(rootNow, basePos));
                const AnimVec3 locOffset = AnimTransformPoint(AnimMatFromQuatPos(invTurn, {0.0f, 0.0f, 0.0f}), objOffset);
                target = AnimMatFromQuatPos(AnimQuatNorm(AnimQuatMul(invTurn, syncRef.anchorTurn[anchor])),
                                            AnimVecAdd(basePos, locOffset));
            }
            const AnimMat34 found = locArr[boneIdx];
            if (cache.boneIdx[idx] != boneIdx || std::memcmp(&found, &cache.written[idx], sizeof(AnimMat34)) != 0) {
                cache.boneIdx[idx] = boneIdx;
                cache.gameMat[idx] = found;
            }
            cache.written[idx] = U2RBlendMat34(cache.gameMat[idx], target, syncRef.poseWeight);
            locArr[boneIdx] = cache.written[idx];
        }
        if (syncRef.hasParentIndices) {
            const uint32_t limBones = syncRef.numBones < static_cast<uint32_t>(kAnimMaxSkelBones)
                ? syncRef.numBones : static_cast<uint32_t>(kAnimMaxSkelBones);
            objArr[0] = locArr[0];
            for (uint32_t boneIdx = 1u; boneIdx < limBones; ++boneIdx) {
                if (syncRef.skipBone[boneIdx] != 0u && !syncRef.recomputeSkippedBones) continue;
                const int16_t parIdx = syncRef.parentIndices[boneIdx];
                if (parIdx >= 0 && static_cast<uint32_t>(parIdx) < boneIdx) {
                    objArr[boneIdx] = AnimMulMat34(objArr[parIdx], locArr[boneIdx]);
                }
            }
        }
        return true;
    } __except (EXCEPTION_EXECUTE_HANDLER) {
        return false;
    }
}

}  // namespace gtav_vtoon
