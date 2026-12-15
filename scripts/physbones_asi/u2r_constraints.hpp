#pragma once
/*
 * u2r_constraints.hpp
 * ===================
 * Runtime Unity / VRChat Constraint solver for GTAVPhysBones.asi (`[Constraint_*]`).
 * Evaluates topologically ordered Rotation, Parent, Position, Aim, and LookAt
 * constraints after PhysBone Verlet integration so constrained chains and helper
 * bones follow live simulated PhysBones and vanilla bones cleanly in idle, locomotion,
 * cutscenes, and ragdoll.
 */

#include "gtav_physbones_skeleton.hpp"

#include <cmath>
#include <cstdint>
#include <set>
#include <sstream>
#include <vector>

namespace gtav_physbones {

inline std::set<uint32_t> g_constraintLoggedModels;

inline int ResolveConstraintTag(int ped, int boneTag, const std::string& boneName) {
    int idx = (boneTag != 0) ? CallGetPedBoneIndex(ped, boneTag) : -1;
    if (idx < 0 && !boneName.empty()) {
        idx = CallGetEntityBoneIndexByName(ped, boneName.c_str());
    }
    return idx;
}

inline void ResolveConstraintBoneIndices(int ped, std::vector<ConstraintCfg>& constraints) {
    for (ConstraintCfg& con : constraints) {
        con.skelIndex = ResolveConstraintTag(ped, con.tag, con.name);
        con.parentSkelIndex = ResolveConstraintTag(ped, con.parentTag, con.parentName);
        for (ConstraintSourceCfg& src : con.sources) {
            src.skelIndex = ResolveConstraintTag(ped, src.tag, src.name);
            src.parentSkelIndex = (src.parentTag != 0) ? CallGetPedBoneIndex(ped, src.parentTag) : -1;
        }
    }
}

inline bool ReadLiveBoneObjMat(
    const TrackedPedSlot& slot,
    int skelIndex,
    Mat34V& outMat
) {
    if (skelIndex < 0 || static_cast<uint32_t>(skelIndex) >= slot.skel.numBones) {
        return false;
    }
    if (!TryReadVrcAnimParentObj(reinterpret_cast<uint64_t>(slot.skel.crSkeleton), skelIndex, outMat) &&
        !SafeReadMat34(
            reinterpret_cast<uint64_t>(slot.skel.objectMatrices) +
                static_cast<uint64_t>(skelIndex) * sizeof(Mat34V),
            outMat)) {
        return false;
    }
    return IsValidMat34(outMat);
}

inline Quat BlendWeightedQuats(
    const Quat* quats,
    const float* weights,
    size_t count
) {
    if (count == 0) return {0.0f, 0.0f, 0.0f, 1.0f};
    Quat accum{0.0f, 0.0f, 0.0f, 0.0f};
    const Quat& ref = quats[0];
    float totalW = 0.0f;
    for (size_t idx = 0; idx < count; ++idx) {
        const float weightVal = weights[idx];
        if (weightVal <= 1e-6f) continue;
        Quat qItem = QuatNorm(quats[idx]);
        const float dotVal = qItem.quat_x * ref.quat_x + qItem.quat_y * ref.quat_y +
                             qItem.quat_z * ref.quat_z + qItem.quat_w * ref.quat_w;
        if (dotVal < 0.0f) {
            qItem = {-qItem.quat_x, -qItem.quat_y, -qItem.quat_z, -qItem.quat_w};
        }
        accum.quat_x += qItem.quat_x * weightVal;
        accum.quat_y += qItem.quat_y * weightVal;
        accum.quat_z += qItem.quat_z * weightVal;
        accum.quat_w += qItem.quat_w * weightVal;
        totalW += weightVal;
    }
    if (totalW <= 1e-6f) return {0.0f, 0.0f, 0.0f, 1.0f};
    return QuatNorm(accum);
}

inline Quat QuatBlendFromRest(Quat restQuat, Quat targetQuat, float weight) {
    const float clamped = (weight < 0.0f) ? 0.0f : (weight > 1.0f ? 1.0f : weight);
    const Quat normRest = QuatNorm(restQuat);
    const Quat normTgt = QuatNorm(targetQuat);
    const Quat rel = QuatMul(QuatConj(normRest), normTgt);
    return QuatNorm(QuatMul(normRest, QuatSlerpIdentity(rel, clamped)));
}

/** Mask local rotation delta relative to `restLocalRot` when `rotMask` bits (`1=X, 2=Y, 4=Z`) != 7. */
inline Quat ApplyRotAxesMask(Quat restLocalRot, Quat solvedLocalRot, int rotMask) {
    if ((rotMask & 7) == 7) return solvedLocalRot;
    if ((rotMask & 7) == 0) return restLocalRot;
    const Quat delta = QuatNorm(QuatMul(QuatConj(QuatNorm(restLocalRot)), QuatNorm(solvedLocalRot)));
    const float wClamped = (delta.quat_w < 0.0f) ? -delta.quat_w : delta.quat_w;
    const float signFlip = (delta.quat_w < 0.0f) ? -1.0f : 1.0f;
    const float vecX = ((rotMask & 1) ? delta.quat_x * signFlip : 0.0f);
    const float vecY = ((rotMask & 2) ? delta.quat_y * signFlip : 0.0f);
    const float vecZ = ((rotMask & 4) ? delta.quat_z * signFlip : 0.0f);
    const Quat masked = QuatNorm({vecX, vecY, vecZ, wClamped});
    return QuatNorm(QuatMul(QuatNorm(restLocalRot), masked));
}

inline void EvaluatePedConstraintsAndSync(
    TrackedPedSlot& slot,
    SyncSnapshot& outSnap
) {
    if (slot.constraints.empty() || !slot.hasSkel || slot.skel.numBones == 0u) return;

    int activeCount = 0;
    // Records of one bone are contiguous (Position + Rotation on one object): each builds on the one before it
    int stackedIndex = -1;
    Vec3 stackedPos{};
    Quat stackedRot{0.0f, 0.0f, 0.0f, 1.0f};
    bool stackedWritePos = false;
    for (const ConstraintCfg& con : slot.constraints) {
        if (con.globalWeight <= 1e-4f) continue;
        if (con.skelIndex <= 0 || static_cast<uint32_t>(con.skelIndex) >= slot.skel.numBones) continue;
        if (con.parentSkelIndex < 0 || static_cast<uint32_t>(con.parentSkelIndex) >= slot.skel.numBones) continue;

        Mat34V parentObjMtx{};
        if (!ReadLiveBoneObjMat(slot, con.parentSkelIndex, parentObjMtx)) continue;
        const Quat parentObjRot = Mat34ToQuat(parentObjMtx);

        const bool stacked = con.skelIndex == stackedIndex;
        Vec3 targetLocalPos = stacked ? stackedPos : con.restLocalPos;
        Quat targetLocalRot = stacked ? stackedRot : QuatNorm(con.restLocalRot);
        bool writePos = stacked && stackedWritePos;

        Quat srcObjQuats[kMaxConstraintSources]{};
        Vec3 srcObjPos[kMaxConstraintSources]{};
        Quat srcDeltaQuats[kMaxConstraintSources]{};
        float srcWeights[kMaxConstraintSources]{};
        const ConstraintSourceCfg* usedSrc[kMaxConstraintSources]{};  // skipped sources shift the positions
        size_t validSrcs = 0;

        for (size_t idx = 0; idx < con.sources.size() && idx < static_cast<size_t>(kMaxConstraintSources); ++idx) {
            const ConstraintSourceCfg& src = con.sources[idx];
            if (src.weight <= 1e-4f) continue;
            Mat34V sObj{};
            if (!ReadLiveBoneObjMat(slot, src.skelIndex, sObj)) continue;
            srcObjQuats[validSrcs] = Mat34ToQuat(sObj);
            srcObjPos[validSrcs] = {sObj.col3[0], sObj.col3[1], sObj.col3[2]};
            if (con.solveLocal && src.parentSkelIndex >= 0) {
                Mat34V spObj{};
                if (ReadLiveBoneObjMat(slot, src.parentSkelIndex, spObj)) {
                    const Quat sLiveLoc = QuatNorm(QuatMul(QuatConj(Mat34ToQuat(spObj)), srcObjQuats[validSrcs]));
                    srcDeltaQuats[validSrcs] = QuatNorm(QuatMul(sLiveLoc, QuatConj(QuatNorm(src.restLocalRot))));
                } else {
                    srcDeltaQuats[validSrcs] = QuatNorm(QuatMul(srcObjQuats[validSrcs], QuatConj(QuatNorm(src.restObjRot))));
                }
            } else {
                srcDeltaQuats[validSrcs] = QuatNorm(QuatMul(srcObjQuats[validSrcs], QuatConj(QuatNorm(src.restObjRot))));
            }
            srcWeights[validSrcs] = src.weight;
            usedSrc[validSrcs] = &src;
            validSrcs++;
        }
        if (validSrcs == 0) continue;

        float weightSum = 0.0f;
        for (size_t idx = 0; idx < validSrcs; ++idx) weightSum += srcWeights[idx];
        if (weightSum <= 1e-5f) continue;

        const float gWeight = (con.globalWeight > 1.0f) ? 1.0f : con.globalWeight;
        const int posMask = con.axesMask & 7;
        const int rotMask = (con.axesMask >> 3) & 7;

        // ApplyRotAxesMask keeps the other axes of what is solved so far; on a stacked record the weight must not fade them
        const auto applyRot = [&](const Quat& restRot, const Quat& rawRot) {
            const Quat blended = QuatBlendFromRest(restRot, ApplyRotAxesMask(targetLocalRot, rawRot, rotMask), gWeight);
            targetLocalRot = stacked ? ApplyRotAxesMask(targetLocalRot, blended, rotMask) : blended;
        };

        if (con.kind == 0) {
            // RotationConstraint / VRCRotationConstraint
            const Quat blendedDelta = BlendWeightedQuats(srcDeltaQuats, srcWeights, validSrcs);
            const Quat restLocalQ = QuatNorm(con.restLocalRot);
            const Quat targetObjRot = con.solveLocal
                ? QuatNorm(QuatMul(parentObjRot, QuatMul(blendedDelta, restLocalQ)))
                : QuatNorm(QuatMul(blendedDelta, QuatNorm(con.restObjRot)));
            const Quat rawLocal = QuatNorm(QuatMul(QuatConj(parentObjRot), targetObjRot));
            applyRot(restLocalQ, rawLocal);
        } else if (con.kind == 1 || con.kind == 2) {
            // ParentConstraint (1) / PositionConstraint (2)
            Vec3 avgObjPos{0.0f, 0.0f, 0.0f};
            Quat tgtObjQuats[kMaxConstraintSources]{};
            for (size_t idx = 0; idx < validSrcs; ++idx) {
                const ConstraintSourceCfg& src = *usedSrc[idx];
                const Vec3 offsetInRestSrc = VecSub(con.restObjPos, src.restObjPos);
                const Quat deltaQ = srcDeltaQuats[idx];
                const Vec3 carriedPos = (con.kind == 1)
                    ? VecAdd(srcObjPos[idx], QuatRotateVec(deltaQ, offsetInRestSrc))
                    : VecAdd(con.restObjPos, VecSub(srcObjPos[idx], src.restObjPos));
                const float normW = srcWeights[idx] / weightSum;
                avgObjPos = VecAdd(avgObjPos, VecScale(carriedPos, normW));
                tgtObjQuats[idx] = QuatNorm(QuatMul(deltaQ, QuatNorm(con.restObjRot)));
            }
            if (posMask != 0) {
                const Vec3 fullLocalPos = QuatRotateVec(
                    QuatConj(parentObjRot),
                    VecSub(avgObjPos, {parentObjMtx.col3[0], parentObjMtx.col3[1], parentObjMtx.col3[2]}));
                const Vec3 deltaPos = ClampVecLen(VecSub(fullLocalPos, con.restLocalPos), 0.35f);
                targetLocalPos = {
                    (posMask & 1) ? con.restLocalPos.coord_x + deltaPos.coord_x * gWeight : targetLocalPos.coord_x,
                    (posMask & 2) ? con.restLocalPos.coord_y + deltaPos.coord_y * gWeight : targetLocalPos.coord_y,
                    (posMask & 4) ? con.restLocalPos.coord_z + deltaPos.coord_z * gWeight : targetLocalPos.coord_z,
                };
                writePos = true;
            }
            if (con.kind == 1 && rotMask != 0) {
                const Quat avgObjRot = BlendWeightedQuats(tgtObjQuats, srcWeights, validSrcs);
                const Quat rawLocalRot = QuatNorm(QuatMul(QuatConj(parentObjRot), avgObjRot));
                applyRot(con.restLocalRot, rawLocalRot);
            }
        } else if (con.kind == 3 || con.kind == 4) {
            // AimConstraint (3) / LookAtConstraint (4)
            Vec3 aimTargetPos{0.0f, 0.0f, 0.0f};
            for (size_t idx = 0; idx < validSrcs; ++idx) {
                aimTargetPos = VecAdd(aimTargetPos, VecScale(srcObjPos[idx], srcWeights[idx] / weightSum));
            }
            const Vec3 pivotObjPos = TransformPoint(parentObjMtx, targetLocalPos);
            const Vec3 toTargetObj = VecSub(aimTargetPos, pivotObjPos);
            if (VecLen(toTargetObj) > 1e-4f) {
                const Quat aimDeltaObj = QuatFromTwoVectors(VecNorm(con.aimDirObj), VecNorm(toTargetObj));
                const Quat targetObjRot = QuatNorm(QuatMul(aimDeltaObj, QuatNorm(con.restObjRot)));
                const Quat rawLocal = QuatNorm(QuatMul(QuatConj(parentObjRot), targetObjRot));
                applyRot(con.restLocalRot, rawLocal);
            }
        }

        const Mat34V locMat = QuatTransToMat34(targetLocalRot, targetLocalPos);
        const Mat34V objMat = MulMat34(parentObjMtx, locMat);
        if (!IsValidMat34(locMat) || !IsValidMat34(objMat)) continue;

        stackedIndex = con.skelIndex;
        stackedPos = targetLocalPos;
        stackedRot = targetLocalRot;
        stackedWritePos = writePos;
        const int writeIdx = con.skelIndex;
        SafeWriteSkeletonBatch(slot.skel, &writeIdx, &locMat, &objMat, &targetLocalRot, 1, writePos);
        if (outSnap.count < kMaxSyncNodes) {
            outSnap.boneIdx[outSnap.count] = con.skelIndex;
            outSnap.parentBoneIdx[outSnap.count] = con.parentSkelIndex;
            outSnap.writeDefault[outSnap.count] = writePos ? 2 : 1;
            outSnap.localMat[outSnap.count] = locMat;
            outSnap.localQuat[outSnap.count] = targetLocalRot;
            outSnap.simParentPos[outSnap.count] = {
                parentObjMtx.col3[0], parentObjMtx.col3[1], parentObjMtx.col3[2]};
            outSnap.simParentObj[outSnap.count] = parentObjMtx;
            outSnap.simParentValid[outSnap.count] = 1;
            outSnap.count++;
        }
        activeCount++;
    }

    if (!slot.constraints.empty() && g_constraintLoggedModels.insert(slot.modelHash).second) {
        const ConstraintCfg& firstCon = slot.constraints[0];
        const int firstSrc = firstCon.sources.empty() ? -2 : firstCon.sources[0].skelIndex;
        std::ostringstream oss;
        oss << "[Constraint] Active constraints model=0x" << std::hex << slot.modelHash << std::dec
            << " ped=0x" << reinterpret_cast<uintptr_t>(slot.pedAddr)
            << " evaluated=" << activeCount << "/" << slot.constraints.size()
            << " c0=(" << firstCon.name << " tag=" << firstCon.tag << " skel=" << firstCon.skelIndex
            << " par=" << firstCon.parentSkelIndex << " src0=" << firstSrc << " nBones=" << slot.skel.numBones << ")";
        WriteLog(oss.str());
    }
}

}  // namespace gtav_physbones
