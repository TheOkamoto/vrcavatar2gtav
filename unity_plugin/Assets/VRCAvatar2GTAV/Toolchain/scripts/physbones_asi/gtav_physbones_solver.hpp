#pragma once
/*
 * gtav_physbones_solver.hpp
 * =========================
 * Layer 4 (Physics & Eye Blink Solver): Underdamped filtered Verlet PhysBone
 * integration, VRChat Advanced (`integrationType == 1`) parent-relative
 * stiffness restraint, cone angle limit solver, natural asymmetrical eyelid
 * blink curve evaluation, and sync snapshot assembly.
 */

#include <map>
#include "gtav_physbones_collision.hpp"
#include "gtav_physbones_gizmos.hpp"
#include "gtav_physbones_skeleton.hpp"
#include "u2r_head_chain.hpp"
#include "gtav_physbones_variants.hpp"

#include <cmath>
#include <cstdint>
#include <set>
#include <sstream>
#include <string>
#include <vector>

namespace gtav_physbones {

/**
 * PhysBone 1.1: Gravity is how far each bone's rest direction turns toward down (up when negative), so a loose
 * piece keeps hanging however the limb it is attached to is turned. Bends the rest pose the chain is pulled to.
 */
inline void BendPoseTowardGravity(const PhysBoneChain& chain, Vec3* posePos, size_t node_count) {
    const float falloff = chain.gravityFalloff < 0.0f ? 0.0f : (chain.gravityFalloff > 1.0f ? 1.0f : chain.gravityFalloff);
    const float amount = chain.gravity * (1.0f - falloff);
    const float ratio = std::fabs(amount) > 1.0f ? 1.0f : std::fabs(amount);
    if (ratio < 0.001f) return;
    const Vec3 down{0.0f, 0.0f, amount > 0.0f ? -1.0f : 1.0f};
    Quat carried{0.0f, 0.0f, 0.0f, 1.0f};
    Vec3 authoredPrev = posePos[0];
    for (size_t idx = 1; idx < node_count; ++idx) {
        const Vec3 segment = QuatRotateVec(carried, VecSub(posePos[idx], authoredPrev));
        authoredPrev = posePos[idx];
        const Quat turn = QuatSlerpIdentity(QuatFromTwoVectors(segment, down), ratio);
        carried = QuatNorm(QuatMul(turn, carried));
        posePos[idx] = VecAdd(posePos[idx - 1], QuatRotateVec(turn, segment));
    }
}

// ---------------------------------------------------------------------------
// VRCPhysBone Verlet + Advanced Stiffness Solver
// ---------------------------------------------------------------------------
// ---------------------------------------------------------------------------
// Simulation origin. float32 is coarse far from the map's origin: one step of the grid is 0.12 mm at |x| 1000..2000 and 0.24 mm at 2000..4000 (the airport
// is at y -3044). A ribbon whose second bone sits 6.5 mm from the first turns 2 degrees per step of that grid, and a simulation that adds the ped's world
// position to every point and subtracts the points again every frame rounds each one of them to it: the ribbons of Sophina shook at the airport and not
// near the map's origin (measured offline on 30/12/2026: the step of the chain was 8..11 times larger at the airport; gtav_physbones_precision_test.cpp keeps the roughness there below 0.01 degrees). The chains therefore simulate in a frame that has the world's axes and
// an origin near the ped; the origin moves when the ped is more than kSimOriginRebaseDistance away from it (the state of the chains moves with it).
// ---------------------------------------------------------------------------
constexpr float kSimOriginRebaseDistance = 32.0f;

inline void ShiftChainState(PhysBoneChain& chain, const Vec3& shift) {
    for (Vec3& point : chain.worldPos) point = VecAdd(point, shift);
    for (Vec3& point : chain.prevWorldPos) point = VecAdd(point, shift);
    for (Vec3& point : chain.prevPosePos) point = VecAdd(point, shift);
    for (Vec3& point : chain.lastFramePose) point = VecAdd(point, shift);
    chain.prevEntWorldPos = VecAdd(chain.prevEntWorldPos, shift);
    chain.prevRootWorldPos = VecAdd(chain.prevRootWorldPos, shift);
    chain.lastFrameEnt = VecAdd(chain.lastFrameEnt, shift);
    // prevStepOffset and curStepOffset are node minus root: they do not depend on the origin
}

/** The entity matrix with its position relative to the simulation origin of the ped (the first call sets the origin where the ped stands). */
inline Mat34V RebaseToSimOrigin(Vec3& origin, bool& originSet, std::vector<PhysBoneChain>& chains, const Mat34V& entityWorldMtx) {
    const Vec3 entityPos{entityWorldMtx.col3[0], entityWorldMtx.col3[1], entityWorldMtx.col3[2]};
    // a corrupt position must never become the origin (it would poison every later frame): the matrix goes back as it came, for the checks of the caller
    if (!std::isfinite(entityPos.coord_x) || !std::isfinite(entityPos.coord_y) || !std::isfinite(entityPos.coord_z)) return entityWorldMtx;
    if (!originSet) {
        origin = entityPos;
        originSet = true;
    } else if (VecLen(VecSub(entityPos, origin)) > kSimOriginRebaseDistance) {
        const Vec3 shift = VecSub(origin, entityPos);  // the points stay where they are in the world: they get the new origin
        for (PhysBoneChain& chain : chains) ShiftChainState(chain, shift);
        origin = entityPos;
    }
    Mat34V relative = entityWorldMtx;
    relative.col3[0] = entityPos.coord_x - origin.coord_x;
    relative.col3[1] = entityPos.coord_y - origin.coord_y;
    relative.col3[2] = entityPos.coord_z - origin.coord_z;
    return relative;
}

// ---------------------------------------------------------------------------
// Short chains. The skeleton of the game is updated in steps (the pose of a bone stays for a few frames and then jumps by 0.1 to 0.2 mm, and every bone shares a
// vibration of about 0.1 mm between 3 and 15 Hz): nobody sees it on a body, but a ribbon whose second bone sits 6.5 mm from the first turns about one degree per
// jump, and the ribbons of Sophina (shoes, neck, waist) buzzed at 3 to 15 Hz wherever the ped stood. What is DRAWN of a chain whose first segment is shorter than
// kShortChainLength is therefore smoothed: its offsets from the root, in the frame of the parent bone (so a turn of the body is never smoothed), go through two
// exponential stages whose time constant is kShortChainSmoothTau scaled down to nothing as the segment gets to kShortChainLength. The soft springs of the hair turn the same vibration into
// 0.5 to 1.7 mm at the tips, so EVERY chain is smoothed by at least g_cfg.drawSmoothSeconds (30 ms; `draw_smoothing_ms` in the ini, 0 turns the smoothing off: the chains are drawn exactly as they were simulated, bit for bit).
// Measured offline with the real trajectory of the parent bone: the slow swing (< 1 Hz) stays at 99%, 1 to 3 Hz at 80..90%, 3 to 15 Hz falls to a third (ribbons) and to half (hair).
// ---------------------------------------------------------------------------
constexpr float kShortChainLength = 0.03f;
constexpr float kShortChainSmoothTau = 0.06f;

/** The time of a frame as the chains use it: 0 for a time that is not finite or not positive, never above `max_delta_time` (0.05 s when the ini value is not finite or not positive). */
inline float ValidChainStep(float deltaTime) {
    if (!std::isfinite(deltaTime) || deltaTime <= 0.0f) return 0.0f;
    const float limit = (std::isfinite(g_cfg.maxDeltaTime) && g_cfg.maxDeltaTime > 0.0f) ? g_cfg.maxDeltaTime : 0.05f;
    return deltaTime > limit ? limit : deltaTime;
}

/** A drawn direction held inside the cone of `maxAngle` radians around `limitAxis` (the smoothing averages poses that are valid one by one, and an average of cones is not a cone); one opposite to the axis has no tangent to follow and goes to the axis. */
inline Vec3 ClampDrawnConeDirection(const Vec3& dir, const Vec3& limitAxis, float maxAngle) {
    if (maxAngle < 0.0f) return dir;
    const float cosine = (std::max)(-1.0f, (std::min)(1.0f, VecDot(dir, limitAxis)));
    if (std::acos(cosine) <= maxAngle) return dir;
    Vec3 tangent = VecSub(dir, VecScale(limitAxis, cosine));
    tangent = VecSub(tangent, VecScale(limitAxis, VecDot(tangent, limitAxis)));  // near 180 degrees the subtraction above cancels: what is left of the axis in it is taken out again before it is normalised
    if (VecLen(tangent) <= 1e-6f) return limitAxis;
    return VecNorm(VecAdd(VecScale(limitAxis, std::cos(maxAngle)), VecScale(VecNorm(tangent), std::sin(maxAngle))));
}

/** Smooths what is drawn of the chain (see above); false (nothing changed) when `draw_smoothing_ms = 0` turned it off. */
inline bool SmoothShortChainOffsets(PhysBoneChain& chain, Vec3* renderPos, size_t node_count, const Quat& parentRot, float deltaTime) {
    if (g_cfg.drawSmoothSeconds <= 0.0f) {
        chain.smoothReady = false;  // `draw_smoothing_ms = 0`: every chain is drawn as simulated, the short ones too; a later change starts from what is drawn then
        return false;
    }
    const float segment = chain.segLengths.empty() ? 1.0f : chain.segLengths[0];
    const float shortTau = segment < kShortChainLength ? kShortChainSmoothTau * (1.0f - segment / kShortChainLength) : 0.0f;
    const float tau = shortTau > g_cfg.drawSmoothSeconds ? shortTau : g_cfg.drawSmoothSeconds;
    if (tau <= 1e-4f) {
        chain.smoothReady = false;
        return false;
    }
    const Quat inverse = QuatConj(parentRot);
    const float step = ValidChainStep(deltaTime);  // a bad ini value or a nan time never reaches the stages
    const float alpha = 1.0f - std::exp(-step / tau);  // the same smoothing at any frame rate
    if (!chain.smoothReady || chain.smoothFirst.size() != node_count || chain.smoothSecond.size() != node_count) {
        chain.smoothFirst.assign(node_count, Vec3{});
        chain.smoothSecond.assign(node_count, Vec3{});
        for (size_t idx = 1; idx < node_count; ++idx) {
            chain.smoothFirst[idx] = QuatRotateVec(inverse, VecSub(renderPos[idx], renderPos[0]));
            chain.smoothSecond[idx] = chain.smoothFirst[idx];
        }
        chain.smoothReady = true;
    }
    for (size_t idx = 1; idx < node_count; ++idx) {
        const Vec3 local = QuatRotateVec(inverse, VecSub(renderPos[idx], renderPos[0]));
        chain.smoothFirst[idx] = VecAdd(chain.smoothFirst[idx], VecScale(VecSub(local, chain.smoothFirst[idx]), alpha));
        chain.smoothSecond[idx] = VecAdd(chain.smoothSecond[idx], VecScale(VecSub(chain.smoothFirst[idx], chain.smoothSecond[idx]), alpha));
        renderPos[idx] = VecAdd(renderPos[0], QuatRotateVec(parentRot, chain.smoothSecond[idx]));
    }
    return true;
}

/**
 * Advance one PhysBone chain by `deltaTime`, writing updated local matrices,
 * object-space matrices, and local quaternions for all bones in the chain.
 * `entityWorldMtx` is the entity matrix in the frame the chain state lives in (RebaseToSimOrigin gives it); the outputs are in the ped's own space.
 */
inline void ComputeChainMatrices(
    PhysBoneChain& chain,
    const Mat34V& entityWorldMtx,
    const Mat34V& parentObjMtx,
    float deltaTime,
    Mat34V* outLocalMatrices,
    Mat34V* outObjectMatrices,
    Quat* outLocalQuats,
    size_t& outCount,
    const ColliderWorld* colliders = nullptr,
    size_t colliderCount = 0
) {
    outCount = 0;
    const std::vector<BoneNodeCfg>& simBones = SimulatedBones(chain);
    const size_t node_count = simBones.size();
    if (node_count < 2 || node_count > kMaxBonesPerChain) return;

    const Vec3 entWorldPos{
        entityWorldMtx.col3[0], entityWorldMtx.col3[1], entityWorldMtx.col3[2]};
    const Mat34V parentWorldMtx = MulMat34(entityWorldMtx, parentObjMtx);
    const Vec3 parentWorldPos{
        parentWorldMtx.col3[0], parentWorldMtx.col3[1], parentWorldMtx.col3[2]};
    const Quat parentWorldRot = Mat34ToQuat(parentWorldMtx);

    Vec3 posePos[kMaxBonesPerChain]{};
    Vec3 curPos = parentWorldPos;
    Quat curRot = parentWorldRot;
    for (size_t idx = 0; idx < node_count; ++idx) {
        curPos = VecAdd(curPos, QuatRotateVec(curRot, simBones[idx].localPos));
        curRot = QuatNorm(QuatMul(curRot, simBones[idx].localRot));
        posePos[idx] = curPos;
    }
    if (chain.version >= 1) BendPoseTowardGravity(chain, posePos, node_count);
    const bool onHead = U2RFollowsHead(chain);
    float simLen[kMaxBonesPerChain]{};
    float totalRealLen = 0.0f;
    float totalSimLen = 0.0f;
    for (size_t idx = 0; idx + 1 < node_count; ++idx) {
        simLen[idx] = onHead ? U2RSimLength(chain.segLengths[idx], simBones[idx].joints) : chain.segLengths[idx];
        totalRealLen += chain.segLengths[idx];
        totalSimLen += simLen[idx];
    }
    const float locoScale = (onHead && totalRealLen > 1e-4f) ? (totalSimLen / totalRealLen) : 1.0f;
    if (onHead) U2RShrinkPose(simLen, posePos, node_count);

    Vec3 rootStepDelta = VecSub(posePos[0], chain.prevRootWorldPos);
    Vec3 prevRelRoot = VecSub(chain.prevRootWorldPos, chain.prevEntWorldPos);
    Vec3 curRelRoot = VecSub(posePos[0], entWorldPos);
    Vec3 relRootDelta = VecSub(curRelRoot, prevRelRoot);
    constexpr float kFixedPhysDt = 1.0f / 60.0f;
    if (!chain.initialized || VecLen(rootStepDelta) > 12.0f || VecLen(relRootDelta) > 0.85f) {
        chain.worldPos.assign(posePos, posePos + node_count);
        chain.prevWorldPos.assign(posePos, posePos + node_count);
        chain.prevPosePos.assign(posePos, posePos + node_count);
        chain.lastFramePose.assign(posePos, posePos + node_count);
        chain.curStepOffset.assign(node_count, Vec3{});
        for (size_t idx = 0; idx < node_count; ++idx) chain.curStepOffset[idx] = VecSub(posePos[idx], posePos[0]);
        chain.prevStepOffset = chain.curStepOffset;
        chain.prevEntWorldPos = entWorldPos;
        chain.lastFrameEnt = entWorldPos;
        chain.prevRootWorldPos = posePos[0];
        chain.smoothedRootVel = {0.0f, 0.0f, 0.0f};
        chain.smoothReady = false;  // a chain that starts again draws from where the simulation puts it, not from where it was
        chain.contactWeight = 0.0f;
        chain.collidedLast = false;
        chain.stepAccum = 0.0f;
        chain.initialized = true;
    } else {
        float clampedDt = ValidChainStep(deltaTime);
        const float accumBefore = chain.stepAccum;
        chain.stepAccum += clampedDt;
        if (chain.stepAccum > 3.0f * kFixedPhysDt) chain.stepAccum = 3.0f * kFixedPhysDt;

        float immobileScale =
            (chain.immobile < 0.0f) ? 0.0f : (chain.immobile > 1.0f ? 1.0f : chain.immobile);
        // World immobile only holds back travel through the world (the steady part below); what is left of the
        // root's movement is the body's own animation, which must keep swinging the chain
        if (chain.immobileType == 1) immobileScale = 0.0f;
        float springClamped =
            (chain.spring < 0.0f) ? 0.0f : (chain.spring > 1.0f ? 1.0f : chain.spring);
        // VRChat's Spring is how much the bone wobbles: the share of its velocity it keeps from step to step
        float velRetention = springClamped < 0.95f ? springClamped : 0.95f;
        float pullClamped =
            (chain.pull < 0.0f) ? 0.0f : (chain.pull > 1.0f ? 1.0f : chain.pull);
        // Very soft Simplified body springs (pull < 0.12, spring ~1.0, e.g. Marshmallow chest setup) hit walking/running
        // step cadence resonance (~1.9 Hz) under raw 0.95 retention; add critical-ratio damping only in that band.
        if (!onHead && chain.integrationType == 0 && pullClamped < 0.12f) {
            const float softMix = (0.12f - pullClamped) / 0.08f;
            const float softClamped = softMix > 1.0f ? 1.0f : softMix;
            const float retCap = 0.95f - 0.40f * softClamped;
            if (velRetention > retCap) velRetention = retCap;
        }
        // Very short body segments (< 0.09 m) magnify linear chest bounce rotationally; normalize excitation lever arm.
        const float softLeverScale = (!onHead && chain.integrationType == 0 && pullClamped < 0.12f &&
                                      node_count == 2 && chain.segLengths[0] > 1e-4f && chain.segLengths[0] < 0.09f)
                                         ? ((chain.segLengths[0] / 0.09f) < 0.32f ? 0.32f : (chain.segLengths[0] / 0.09f))
                                         : 1.0f;
        // a stiff bone with a lot of Spring bounces around its rest pose instead of snapping onto it
        const float pullLimit = 1.0f - 0.65f * velRetention;
        if (pullClamped > pullLimit) pullClamped = pullLimit;
        float impulseGain = (g_cfg.velocityScale > 1.0f) ? (g_cfg.velocityScale - 1.0f) : 0.0f;
        float gravFalloffClamped = (chain.gravityFalloff < 0.0f)
                                       ? 0.0f
                                       : (chain.gravityFalloff > 1.0f ? 1.0f : chain.gravityFalloff);
        // 1.1 chains already have it in their rest pose; 1.0 ones feel it as a force
        float effGravity = chain.version >= 1 ? 0.0f : chain.gravity * (1.0f - gravFalloffClamped);

        // Fixed 60 Hz VRChat PhysBones timestep: identical speed & amplitude at 30/60/144/240 FPS
        // Each step sees the pose of its own instant: handing a whole frame of movement to one step and none to
        // the next one shook the chains while the ped walked
        int stepNum = 0;
        bool touchedNow = false;
        Vec3 stepPose[kMaxBonesPerChain]{};
        while (chain.stepAccum >= kFixedPhysDt) {
            chain.stepAccum -= kFixedPhysDt;
            ++stepNum;
            float along = clampedDt > 0.0f ? (static_cast<float>(stepNum) * kFixedPhysDt - accumBefore) / clampedDt : 1.0f;
            along = along < 0.0f ? 0.0f : (along > 1.0f ? 1.0f : along);
            for (size_t idx = 0; idx < node_count; ++idx) {
                stepPose[idx] = VecAdd(chain.lastFramePose[idx], VecScale(VecSub(posePos[idx], chain.lastFramePose[idx]), along));
            }
            Vec3 stepRootDelta = VecSub(stepPose[0], chain.prevRootWorldPos);
            Vec3 instRootVel = VecScale(stepRootDelta, 60.0f);
            float emaAlpha = kFixedPhysDt / 0.18f;
            chain.smoothedRootVel = VecAdd(
                VecScale(chain.smoothedRootVel, 1.0f - emaAlpha),
                VecScale(instRootVel, emaAlpha));
            Vec3 steadyShift = VecScale(chain.smoothedRootVel, kFixedPhysDt);
            Vec3 oscRootDelta = ClampVecLen(VecSub(stepRootDelta, steadyShift), 0.06f);
            const Vec3 stepEnt = VecAdd(chain.lastFrameEnt, VecScale(VecSub(entWorldPos, chain.lastFrameEnt), along));
            const Vec3 entDelta = VecSub(stepEnt, chain.prevEntWorldPos);
            const Vec3 oldRoot = chain.prevRootWorldPos;
            chain.prevEntWorldPos = stepEnt;
            chain.prevRootWorldPos = stepPose[0];

            Vec3 immobileShift = onHead ? U2RCarriedShift(chain, stepRootDelta, entDelta, locoScale)
                                        : VecAdd(steadyShift,
                                                 VecScale(oscRootDelta,
                                                          1.0f - (1.0f - immobileScale) * softLeverScale));
            // Simplified integration keeps its momentum relative to the moving root
            const Vec3 relativeBrake = onHead && chain.integrationType == 0
                                           ? VecScale(VecSub(stepRootDelta, immobileShift), velRetention)
                                           : Vec3{};
            chain.worldPos[0] = stepPose[0];
            chain.prevWorldPos[0] = onHead ? VecAdd(oldRoot, immobileShift) : stepPose[0];
            chain.prevPosePos[0] = stepPose[0];

            for (size_t idx = 1; idx < node_count; ++idx) {
                Vec3 nodeOscDelta =
                    ClampVecLen(VecSub(VecSub(stepPose[idx], chain.prevPosePos[idx]), steadyShift), 0.06f);
                chain.prevPosePos[idx] = stepPose[idx];

                Vec3 shiftedPrev = VecAdd(chain.prevWorldPos[idx], immobileShift);
                Vec3 shiftedCurr = VecAdd(chain.worldPos[idx], immobileShift);
                Vec3 vel = VecSub(VecScale(VecSub(shiftedCurr, shiftedPrev), velRetention), relativeBrake);
                Vec3 oscKick = VecScale(nodeOscDelta, -impulseGain * (1.0f - immobileScale));
                Vec3 grav{0.0f, 0.0f, -9.81f * effGravity * kFixedPhysDt * kFixedPhysDt};

                chain.prevWorldPos[idx] = shiftedCurr;
                Vec3 pred = VecAdd(VecAdd(VecAdd(shiftedCurr, vel), oscKick), grav);
                Vec3 pullDelta = VecScale(VecSub(stepPose[idx], pred), pullClamped);
                chain.worldPos[idx] = VecAdd(pred, pullDelta);
            }

            // Stage 2: Angle cone limit constraints + Advanced stiffness + segment length clamp at 60 Hz
            Quat stepRotOut[kMaxBonesPerChain]{};
            for (size_t idx = 0; idx + 1 < node_count; ++idx) {
                Vec3 nodePos = chain.worldPos[idx];
                Vec3 childPos = chain.worldPos[idx + 1];
                Vec3 curDir = VecNorm(VecSub(childPos, nodePos));

                Quat expParentRot = (idx == 0) ? parentWorldRot : stepRotOut[idx - 1];
                Quat restNodeRot = QuatNorm(QuatMul(expParentRot, simBones[idx].localRot));
                Vec3 restSegDir = VecNorm(QuatRotateVec(restNodeRot, simBones[idx + 1].localPos));

                if (onHead && chain.integrationType == 1 && chain.stiffness > 0.001f) {
                    const Vec3 lastDir = VecNorm(VecSub(chain.prevWorldPos[idx + 1], chain.prevWorldPos[idx]));
                    const float hold = U2RStiffnessHold(chain.stiffness);
                    curDir = VecNorm(VecAdd(VecScale(curDir, 1.0f - hold), VecScale(lastDir, hold)));
                } else if (chain.integrationType == 1 && chain.stiffness > 0.001f) {
                    float stiffClamped =
                        (chain.stiffness < 0.0f) ? 0.0f : (chain.stiffness > 1.0f ? 1.0f : chain.stiffness);
                    float stiffFactor = stiffClamped * 0.35f;
                    curDir = VecNorm(
                        VecAdd(VecScale(curDir, 1.0f - stiffFactor), VecScale(restSegDir, stiffFactor)));
                }

                if (chain.limitType > 0) {
                    Vec3 limRef = VecNorm(QuatRotateVec(restNodeRot, simBones[idx].limitAxisLocal));
                    float cosAng = VecDot(curDir, limRef);
                    if (cosAng > 1.0f) cosAng = 1.0f;
                    if (cosAng < -1.0f) cosAng = -1.0f;
                    float curAng = std::acos(cosAng);
                    const float maxDeg = onHead
                                             ? U2RSimMaxAngle(simBones[idx].maxAngleDeg, simBones[idx].joints, node_count - 1)
                                             : simBones[idx].maxAngleDeg;
                    float maxAng = maxDeg * (kPi / 180.0f);
                    if (curAng > maxAng && maxAng >= 0.0f) {
                        Vec3 tang = VecSub(curDir, VecScale(limRef, cosAng));
                        if (VecLen(tang) > 1e-6f) {
                            Vec3 tangUnit = VecNorm(tang);
                            curDir = VecNorm(VecAdd(
                                VecScale(limRef, std::cos(maxAng)),
                                VecScale(tangUnit, std::sin(maxAng))));
                        }
                    }
                }

                chain.worldPos[idx + 1] = VecAdd(nodePos, VecScale(curDir, simLen[idx]));
                Quat aimDelta = QuatFromTwoVectors(restSegDir, curDir);
                stepRotOut[idx] = QuatNorm(QuatMul(aimDelta, restNodeRot));
            }
            // VRCPhysBoneCollider: push the bones out of the colliders, then give the segments their length back.
            // Evaluate against world-space colliders at real segment lengths so U2R-shrunk multi-joint head chains
            // do not get trapped inside head/neck spheres, then project back to simLen and re-apply the cone limit.
            if (colliderCount > 0u && chain.collisionRadius > 0.0f && node_count <= static_cast<size_t>(kMaxBonesPerChain)) {
                Vec3 pushed[kMaxBonesPerChain]{};
                pushed[0] = chain.worldPos[0];
                for (size_t idx = 1; idx < node_count; ++idx) {
                    const Vec3 seg = VecSub(chain.worldPos[idx], chain.worldPos[idx - 1]);
                    const Vec3 segDir = VecLen(seg) > 1e-6f ? VecNorm(seg) : Vec3{0.0f, 0.0f, -1.0f};
                    pushed[idx] = VecAdd(pushed[idx - 1], VecScale(segDir, chain.segLengths[idx - 1]));
                }
                if (CollideChain(chain, colliders, colliderCount, pushed, node_count)) {
                    touchedNow = true;
                    Quat limParentRot = parentWorldRot;
                    // directions come from the collided points: pushed[] is rewritten at the simulated lengths below
                    Vec3 collided[kMaxBonesPerChain]{};
                    for (size_t idx = 0; idx < node_count; ++idx) collided[idx] = pushed[idx];
                    for (size_t idx = 0; idx + 1 < node_count; ++idx) {
                        const Vec3 along = VecSub(collided[idx + 1], collided[idx]);
                        Vec3 dir = VecLen(along) > 1e-6f ? VecNorm(along) : VecNorm(VecSub(chain.worldPos[idx + 1], chain.worldPos[idx]));
                        const Quat restNodeRot = QuatNorm(QuatMul(limParentRot, simBones[idx].localRot));
                        const Vec3 restSegDir = VecNorm(QuatRotateVec(restNodeRot, simBones[idx + 1].localPos));
                        if (chain.limitType > 0) {
                            const Vec3 limRef = VecNorm(QuatRotateVec(restNodeRot, simBones[idx].limitAxisLocal));
                            float cosAng = VecDot(dir, limRef);
                            if (cosAng > 1.0f) cosAng = 1.0f;
                            if (cosAng < -1.0f) cosAng = -1.0f;
                            const float curAng = std::acos(cosAng);
                            const float maxDeg = onHead
                                                     ? U2RSimMaxAngle(simBones[idx].maxAngleDeg, simBones[idx].joints, node_count - 1)
                                                     : simBones[idx].maxAngleDeg;
                            const float maxAng = maxDeg * (kPi / 180.0f);
                            if (curAng > maxAng && maxAng >= 0.0f) {
                                const Vec3 tang = VecSub(dir, VecScale(limRef, cosAng));
                                if (VecLen(tang) > 1e-6f) {
                                    dir = VecNorm(VecAdd(
                                        VecScale(limRef, std::cos(maxAng)),
                                        VecScale(VecNorm(tang), std::sin(maxAng))));
                                }
                            }
                        }
                        pushed[idx + 1] = VecAdd(pushed[idx], VecScale(dir, simLen[idx]));
                        const Quat aimDelta = QuatFromTwoVectors(restSegDir, dir);
                        limParentRot = QuatNorm(QuatMul(aimDelta, restNodeRot));
                        stepRotOut[idx] = limParentRot;
                    }
                    for (size_t idx = 1; idx < node_count; ++idx) chain.worldPos[idx] = pushed[idx];
                }
            }
            chain.prevStepOffset = chain.curStepOffset;
            for (size_t idx = 0; idx < node_count; ++idx) chain.curStepOffset[idx] = VecSub(chain.worldPos[idx], stepPose[0]);
        }
        if (stepNum > 0) chain.collidedLast = touchedNow;
        chain.lastFramePose.assign(posePos, posePos + node_count);
        chain.lastFrameEnt = entWorldPos;
    }

    // Build smooth render-frame bone transforms glued to live parentWorldMtx (zero 60Hz stutter at 144+ FPS)
    // Rendered frames fall between fixed steps: blend the two latest ones so the motion does not stair-step
    Vec3 renderPos[kMaxBonesPerChain]{};
    float blend = chain.stepAccum / kFixedPhysDt;
    blend = blend < 0.0f ? 0.0f : (blend > 1.0f ? 1.0f : blend);
    for (size_t idx = 0; idx < node_count; ++idx) {
        const Vec3 offset = VecAdd(chain.prevStepOffset[idx],
                                   VecScale(VecSub(chain.curStepOffset[idx], chain.prevStepOffset[idx]), blend));
        renderPos[idx] = VecAdd(posePos[0], offset);
    }
    // What the simulation drew, kept before the smoothing: the simulation already solved the collider and the cone limit on the right side, and the smoothing, which lags behind, must not undo that.
    Vec3 simulatedPos[kMaxBonesPerChain]{};
    for (size_t idx = 0; idx < node_count; ++idx) simulatedPos[idx] = renderPos[idx];
    const bool drawnSmoothed = SmoothShortChainOffsets(chain, renderPos, node_count, parentWorldRot, deltaTime);
    if (drawnSmoothed) {
        // in contact with a collider the drawn chain goes back to the simulated one (quickly in, slowly out; a large lag that built up before the first contact can still show as one correction on that frame): it is not filtered then, the collider holds it
        const float wanted = chain.collidedLast ? 1.0f : 0.0f;
        const float ease = wanted > chain.contactWeight ? 0.008f : 0.10f;
        chain.contactWeight += (wanted - chain.contactWeight) * (1.0f - std::exp(-ValidChainStep(deltaTime) / ease));
        for (size_t idx = 1; idx < node_count; ++idx) renderPos[idx] = VecAdd(renderPos[idx], VecScale(VecSub(simulatedPos[idx], renderPos[idx]), chain.contactWeight));
    } else {
        chain.contactWeight = 0.0f;
    }
    // directions come from the simulated chain, positions from the real bone lengths
    Vec3 renderDir[kMaxBonesPerChain]{};
    for (size_t idx = 0; idx + 1 < node_count; ++idx) renderDir[idx] = VecNorm(VecSub(renderPos[idx + 1], renderPos[idx]));
    Quat worldRotOut[kMaxBonesPerChain]{};
    for (size_t idx = 0; idx + 1 < node_count; ++idx) {
        Vec3 curDir = renderDir[idx];
        Quat expParentRot = (idx == 0) ? parentWorldRot : worldRotOut[idx - 1];
        Quat restNodeRot = QuatNorm(QuatMul(expParentRot, simBones[idx].localRot));
        Vec3 restSegDir = VecNorm(QuatRotateVec(restNodeRot, simBones[idx + 1].localPos));
        if (drawnSmoothed && chain.limitType > 0) {  // the average of poses that respect their cones does not: the cone of every joint is held again, in order, on the corrected parent
            const Vec3 limitAxis = VecNorm(QuatRotateVec(restNodeRot, simBones[idx].limitAxisLocal));
            const float maxDeg = onHead ? U2RSimMaxAngle(simBones[idx].maxAngleDeg, simBones[idx].joints, node_count - 1) : simBones[idx].maxAngleDeg;
            curDir = ClampDrawnConeDirection(curDir, limitAxis, maxDeg * (kPi / 180.0f));
        }
        renderPos[idx + 1] = VecAdd(renderPos[idx], VecScale(curDir, chain.segLengths[idx]));
        Quat aimDelta = QuatFromTwoVectors(restSegDir, curDir);
        worldRotOut[idx] = QuatNorm(QuatMul(aimDelta, restNodeRot));
    }
    worldRotOut[node_count - 1] =
        QuatNorm(QuatMul(worldRotOut[node_count - 2], simBones[node_count - 1].localRot));

    size_t boneCount = node_count;
    if (chain.activeVariant >= 0) boneCount = RebindToSharedBones(chain, parentWorldPos, parentWorldRot, renderPos, worldRotOut, node_count);

    const Quat entWorldRotInv = QuatConj(Mat34ToQuat(entityWorldMtx));

    for (size_t idx = 0; idx < boneCount; ++idx) {
        Quat parentBoneWorldRot = (idx == 0) ? parentWorldRot : worldRotOut[idx - 1];
        Quat locRot = QuatNorm(QuatMul(QuatConj(parentBoneWorldRot), worldRotOut[idx]));
        outLocalQuats[idx] = locRot;
        Vec3 locPos = chain.bones[idx].localPos;
        if (chain.activeVariant >= 0) {
            const Vec3 basePos = (idx == 0) ? parentWorldPos : renderPos[idx - 1];
            locPos = QuatRotateVec(QuatConj(parentBoneWorldRot), VecSub(renderPos[idx], basePos));
        }
        outLocalMatrices[idx] = QuatTransToMat34(locRot, locPos);

        Vec3 objPos = QuatRotateVec(entWorldRotInv, VecSub(renderPos[idx], entWorldPos));
        Quat objRot = QuatNorm(QuatMul(entWorldRotInv, worldRotOut[idx]));
        outObjectMatrices[idx] = QuatTransToMat34(objRot, objPos);
    }
    outCount = boneCount;
}

// ---------------------------------------------------------------------------
// Natural Eyelid Blink State Machine
// ---------------------------------------------------------------------------
inline float NextBlinkRand01(BlinkRuntimeState& blink_state) {
    uint32_t seed_val = blink_state.rngState ? blink_state.rngState : 0x9E3779B9U;
    seed_val ^= seed_val << 13;
    seed_val ^= seed_val >> 17;
    seed_val ^= seed_val << 5;
    blink_state.rngState = seed_val;
    return static_cast<float>(seed_val & 0x00FFFFFFU) / static_cast<float>(0x01000000U);
}

/** Asymmetric blink envelope: brisk closure (0..28%), short hold, smooth opening. */
inline float EvaluateNaturalBlinkCurve(float elapsed, float duration) {
    if (duration <= 0.01f) return 0.0f;
    float norm_time = elapsed / duration;
    if (norm_time <= 0.0f || norm_time >= 1.0f) return 0.0f;
    constexpr float kCloseEnd = 0.28f;
    constexpr float kHoldEnd = 0.40f;
    if (norm_time < kCloseEnd) {
        float close_ratio = norm_time / kCloseEnd;
        return close_ratio * close_ratio * (3.0f - 2.0f * close_ratio);
    }
    if (norm_time < kHoldEnd) {
        return 1.0f;
    }
    float open_ratio = (norm_time - kHoldEnd) / (1.0f - kHoldEnd);
    float eased_val = open_ratio * (2.0f - open_ratio);
    float blink_amt = 1.0f - (eased_val * eased_val * (3.0f - 2.0f * eased_val));
    return (blink_amt < 0.0f) ? 0.0f : ((blink_amt > 1.0f) ? 1.0f : blink_amt);
}

// Reads what the first eyelid bone really holds in game memory, whatever wrote it: a profile that is switched off
// (the animator owns the blink) must leave the bone at rest, a procedural one must move it. Logged once per model.
struct BlinkProbeState {
    bool hasRest = false;
    Quat rest{};
    int samples = 0;
    int movedFrames = 0;
    float maxDegrees = 0.0f;
    bool loggedMove = false;
    bool loggedSummary = false;
};
inline std::map<uint32_t, BlinkProbeState> g_blinkProbe;

inline void ProbeEyelidBone(const TrackedPedSlot& slot) {
    for (const BlinkProfile& prof : slot.blinkProfiles) {
        if (prof.bones.empty() || prof.modelHash == 0U || prof.modelHash != slot.modelHash) continue;
        const BlinkBoneNode& bone = prof.bones[0];
        if (bone.skelIndex < 0 || static_cast<uint32_t>(bone.skelIndex) >= slot.skel.numBones) return;
        Mat34V local{};
        if (!SafeReadMat34(reinterpret_cast<uint64_t>(slot.skel.localMatrices) +
                               static_cast<uint64_t>(bone.skelIndex) * sizeof(Mat34V), local) ||
            !IsValidMat34(local)) return;
        const Quat now = Mat34ToQuat(local);
        BlinkProbeState& state = g_blinkProbe[slot.modelHash];
        if (!state.hasRest) { state.hasRest = true; state.rest = now; }
        const float dot = std::fabs(state.rest.quat_x * now.quat_x + state.rest.quat_y * now.quat_y +
                                    state.rest.quat_z * now.quat_z + state.rest.quat_w * now.quat_w);
        const float degrees = 114.59156f * std::acos((std::min)(1.0f, dot));
        ++state.samples;
        if (degrees > 1.0f) ++state.movedFrames;
        state.maxDegrees = (std::max)(state.maxDegrees, degrees);
        const bool firstMove = degrees > 1.0f && !state.loggedMove;
        const bool summary = state.samples >= 900 && !state.loggedSummary;
        if (!firstMove && !summary) return;
        state.loggedMove = state.loggedMove || firstMove;
        state.loggedSummary = state.loggedSummary || summary;
        std::ostringstream probe_oss;
        probe_oss << "[BlinkProbe] " << prof.model << " profile_enabled=" << (prof.enabled ? 1 : 0)
                  << " eyelid_bone=" << bone.skelIndex << (firstMove ? " first move " : " summary ")
                  << "moved_frames=" << state.movedFrames << "/" << state.samples
                  << " max_deg=" << state.maxDegrees;
        WriteLog(probe_oss.str());
        return;
    }
}

inline const BlinkProfile* FindMatchingBlinkProfile(
    const std::vector<BlinkProfile>& profiles,
    uint32_t modelHash
) {
    const BlinkProfile* fallback = nullptr;
    for (const BlinkProfile& blink_prof : profiles) {
        if (!blink_prof.enabled || blink_prof.bones.empty()) continue;
        if (blink_prof.modelHash != 0U && blink_prof.modelHash == modelHash) {
            return &blink_prof;
        }
        if ((blink_prof.model.empty() || blink_prof.model == "all") && !fallback) {
            fallback = &blink_prof;
        }
    }
    return fallback;
}

inline float UpdatePedBlinkAmount(
    TrackedPedSlot& slot,
    const BlinkProfile& blink_prof,
    float deltaTime
) {
    BlinkRuntimeState& blink_state = slot.blinkState;
    if (!blink_state.initialized) {
        uint64_t ptrVal = reinterpret_cast<uintptr_t>(slot.pedAddr);
        blink_state.rngState = static_cast<uint32_t>((ptrVal >> 3) ^ slot.modelHash ^ 0xA5A55A5AU);
        if (blink_state.rngState == 0U) blink_state.rngState = 0x9E3779B9U;
        blink_state.nextDelay = 0.5f + NextBlinkRand01(blink_state) * 2.5f;
        blink_state.waitTimer = 0.0f;
        blink_state.blinking = false;
        blink_state.doubleBlinkPending = false;
        blink_state.blinkElapsed = 0.0f;
        blink_state.initialized = true;
    }

    if (CallIsEntityDead(slot.pedHandle)) {
        blink_state.blinking = false;
        blink_state.doubleBlinkPending = false;
        blink_state.blinkElapsed = 0.0f;
        return 0.0f;
    }

    float blinkDt = (deltaTime < 0.0f)
                        ? 0.0f
                        : ((deltaTime > g_cfg.maxDeltaTime) ? g_cfg.maxDeltaTime : deltaTime);
    if (blink_state.blinking) {
        blink_state.blinkElapsed += blinkDt;
        if (blink_state.blinkElapsed >= blink_prof.blinkDuration) {
            blink_state.blinking = false;
            blink_state.blinkElapsed = 0.0f;
            blink_state.waitTimer = 0.0f;
            if (!blink_state.doubleBlinkPending &&
                NextBlinkRand01(blink_state) < blink_prof.doubleBlinkChance) {
                blink_state.doubleBlinkPending = true;
                blink_state.nextDelay = 0.11f + NextBlinkRand01(blink_state) * 0.06f;
            } else {
                blink_state.doubleBlinkPending = false;
                float uMix = 0.5f * (NextBlinkRand01(blink_state) + NextBlinkRand01(blink_state));
                blink_state.nextDelay =
                    blink_prof.minInterval + uMix * (blink_prof.maxInterval - blink_prof.minInterval);
            }
            return 0.0f;
        }
        return EvaluateNaturalBlinkCurve(blink_state.blinkElapsed, blink_prof.blinkDuration) *
               blink_prof.maxBlink;
    }

    blink_state.waitTimer += blinkDt;
    if (blink_state.waitTimer >= blink_state.nextDelay) {
        blink_state.blinking = true;
        blink_state.blinkElapsed = 0.0f;
        blink_state.waitTimer = 0.0f;
    }
    return 0.0f;
}

// ---------------------------------------------------------------------------
// Per-Ped Frame Simulation & SyncSnapshot Publishing
// ---------------------------------------------------------------------------
inline void UpdatePedChainsAndBuildSync(
    TrackedPedSlot& slot,
    const Mat34V& entityWorldMtx,
    float deltaTime,
    SyncSnapshot& outSnap
) {
    outSnap = SyncSnapshot{};
    slot.debugColliders.clear();
    std::set<std::string> debugSeen;
    outSnap.crSkeleton = reinterpret_cast<uint64_t>(slot.skel.crSkeleton);
    outSnap.skelDataPtr = slot.skel.skelDataPtr;
    outSnap.skelGeneration = slot.skel.generation;
    outSnap.localMatrices = reinterpret_cast<uint64_t>(slot.skel.localMatrices);
    outSnap.objectMatrices = reinterpret_cast<uint64_t>(slot.skel.objectMatrices);
    outSnap.defaultTransforms = reinterpret_cast<uint64_t>(slot.skel.defaultTransforms);
    outSnap.boneDataArray = reinterpret_cast<uint64_t>(slot.skel.boneDataArray);
    outSnap.boneDataStride = slot.skel.boneDataStride;
    outSnap.boneDataRotOff = slot.skel.boneDataRotOff;
    outSnap.numBones = slot.skel.numBones;
    outSnap.refIdxA = slot.refA.skelIndex;
    outSnap.refPosA = slot.refA.expectedLocalPos;
    outSnap.parentResetDot = g_cfg.parentResetDot;
    // everything below simulates and places colliders relative to the origin of the ped (see RebaseToSimOrigin); the trace keeps the world values
    const Mat34V entityRelMtx = RebaseToSimOrigin(slot.simOrigin, slot.simOriginSet, slot.chains, entityWorldMtx);

    for (auto& chain_ref : slot.chains) {
        if (chain_ref.bones.size() < 2 ||
            chain_ref.bones.size() > static_cast<size_t>(kMaxBonesPerChain)) {
            continue;
        }
        bool allBonesValid = true;
        for (const auto& bone_node : chain_ref.bones) {
            if (bone_node.skelIndex < 0 ||
                static_cast<uint32_t>(bone_node.skelIndex) >= slot.skel.numBones) {
                allBonesValid = false;
                break;
            }
        }
        if (!allBonesValid) continue;

        Mat34V parentObjMtx{};
        if (chain_ref.parentSkelIndex < 0 ||
            static_cast<uint32_t>(chain_ref.parentSkelIndex) >= slot.skel.numBones) {
            continue;
        }
        const bool haveAnimParent = TryReadVrcAnimParentObj(
            reinterpret_cast<uint64_t>(slot.skel.crSkeleton), chain_ref.parentSkelIndex, parentObjMtx);
        if (!haveAnimParent &&
            !SafeReadMat34(
                reinterpret_cast<uint64_t>(slot.skel.objectMatrices) +
                    static_cast<uint64_t>(chain_ref.parentSkelIndex) * sizeof(Mat34V),
                parentObjMtx)) {
            continue;
        }
        if (!IsValidMat34(parentObjMtx)) {
            continue;
        }
        // The game can hand over the parent bone for one tick while its pose pass is still half done (the skeleton is
        // reset to the bind pose first): the head then sits ~180 degrees off and the whole chain is thrown to the other
        // side of it. No real motion turns a bone that far between two ticks, so hold the last good matrix instead;
        // a change that lasts is accepted after a few ticks (teleports, cutscene cuts)
        {
            const Vec3 parentPosNow{parentObjMtx.col3[0], parentObjMtx.col3[1], parentObjMtx.col3[2]};
            const Quat parentRotNow = Mat34ToQuat(parentObjMtx);
            if (chain_ref.hasGoodParent) {
                const Vec3 shift = VecSub(parentPosNow, chain_ref.goodParentPos);
                const float rotDot = std::fabs(
                    parentRotNow.quat_x * chain_ref.goodParentRot.quat_x + parentRotNow.quat_y * chain_ref.goodParentRot.quat_y +
                    parentRotNow.quat_z * chain_ref.goodParentRot.quat_z + parentRotNow.quat_w * chain_ref.goodParentRot.quat_w);
                if (ParentStepRejected(VecLen(shift), rotDot, g_cfg.parentRejectRotDot) && chain_ref.parentRejectStreak < 3) {
                    InterlockedIncrement(&g_parentRejectCount);
                    ++chain_ref.parentRejectStreak;
                    parentObjMtx = QuatTransToMat34(chain_ref.goodParentRot, chain_ref.goodParentPos);
                } else {
                    chain_ref.parentRejectStreak = 0;
                    chain_ref.goodParentPos = parentPosNow;
                    chain_ref.goodParentRot = parentRotNow;
                }
            } else {
                chain_ref.hasGoodParent = true;
                chain_ref.goodParentPos = parentPosNow;
                chain_ref.goodParentRot = parentRotNow;
            }
        }

        Mat34V localMats[kMaxBonesPerChain]{};
        Mat34V objMats[kMaxBonesPerChain]{};
        Quat localQuats[kMaxBonesPerChain]{};
        size_t outCount = 0;
        ColliderWorld colliderWorld[kMaxCollidersPerChain]{};
        size_t colliderCount = 0;
        if (g_cfg.collisionsEnabled && chain_ref.collisionRadius > 0.0f) {
            for (const ColliderCfg& collider_cfg : chain_ref.colliders) {
                if (colliderCount >= static_cast<size_t>(kMaxCollidersPerChain)) break;
                if (collider_cfg.skelIndex < 0 ||
                    static_cast<uint32_t>(collider_cfg.skelIndex) >= slot.skel.numBones) {
                    continue;
                }
                Mat34V boneObj{};
                if (!TryReadVrcAnimParentObj(
                        reinterpret_cast<uint64_t>(slot.skel.crSkeleton), collider_cfg.skelIndex, boneObj) &&
                    !SafeReadMat34(
                        reinterpret_cast<uint64_t>(slot.skel.objectMatrices) +
                            static_cast<uint64_t>(collider_cfg.skelIndex) * sizeof(Mat34V),
                        boneObj)) {
                    continue;
                }
                if (!IsValidMat34(boneObj)) continue;
                if (PlaceCollider(collider_cfg, MulMat34(entityRelMtx, boneObj), colliderWorld[colliderCount])) {
                    ColliderWorld shownCollider{};
                    if (g_cfg.debugGizmos && debugSeen.insert(collider_cfg.name + "#" + std::to_string(collider_cfg.boneTag)).second &&
                        PlaceCollider(collider_cfg, MulMat34(entityWorldMtx, boneObj), shownCollider)) {
                        slot.debugColliders.push_back(shownCollider);  // the gizmos draw in the world
                    }
                    ++colliderCount;
                }
            }
        }
        if (!chain_ref.variants.empty()) {  // two hairstyles share these bones: simulate the one on show
            uint32_t hidden[96]{};
            const int hiddenCount = ReadHiddenObjects(slot.modelHash, hidden);
            const int shownBefore = chain_ref.activeVariant;
            // a torn read keeps the current strand instead of snapping back for a frame
            if (hiddenCount >= 0) SelectChainVariant(chain_ref, PickChainVariant(chain_ref, hidden, static_cast<uint32_t>(hiddenCount)));
            if (chain_ref.activeVariant != shownBefore) {
                WriteLog("[HotSwap] " + chain_ref.name + " -> " +
                         (chain_ref.activeVariant < 0 ? std::string("own hair") : chain_ref.variants[chain_ref.activeVariant].object));
            }
        }
        ComputeChainMatrices(
            chain_ref, entityRelMtx, parentObjMtx, deltaTime,
            localMats, objMats, localQuats, outCount, colliderWorld, colliderCount);
        if (outCount == 0) continue;

        bool finiteMatrices = true;
        for (size_t idx = 0; idx < outCount; ++idx) {
            if (!IsValidMat34(localMats[idx]) || !IsValidMat34(objMats[idx])) {
                finiteMatrices = false;
                break;
            }
        }
        if (!finiteMatrices) {
            chain_ref.initialized = false;
            continue;
        }

        int indices[kMaxBonesPerChain]{};
        for (size_t idx = 0; idx < outCount; ++idx) {
            indices[idx] = chain_ref.bones[idx].skelIndex;
        }
        SafeWriteSkeletonBatch(slot.skel, indices, localMats, objMats, localQuats, outCount);

        if (g_cfg.debugTrace) {
            // one CSV row per chain and tick: time, dt, entity, parent as simulated vs as the game holds it, every bone
            Mat34V liveParent{};
            SafeReadMat34(
                reinterpret_cast<uint64_t>(slot.skel.objectMatrices) +
                    static_cast<uint64_t>(chain_ref.parentSkelIndex) * sizeof(Mat34V),
                liveParent);
            static bool headerDone = false;
            if (!headerDone) {
                headerDone = true;
                WriteTrace("tick_ms,model,chain,dt,hit,entx,enty,entz,fwdx,fwdy,simhx,simhy,simhz,livehx,livehy,livehz,"
                           "applies,simlive_avg,simlive_max,bridge,bridgelive_max,headq,entq,rejects,bones_xyz");
            }
            std::ostringstream traceRow;
            traceRow.setf(std::ios::fixed);
            traceRow.precision(6);  // micrometres: the ribbons of 6.5 mm turn 0.9 degrees per 0.1 mm, which four decimals cannot show
            const ApplyTraceStats applySeen = g_applyTrace;
            g_applyTrace = ApplyTraceStats{};
            traceRow << GetTickCount64() << ',' << std::hex << slot.modelHash << std::dec << ',' << chain_ref.name << ','
                     << deltaTime << ',' << (chain_ref.collidedLast ? 1 : 0) << ','
                     << entityWorldMtx.col3[0] << ',' << entityWorldMtx.col3[1] << ',' << entityWorldMtx.col3[2] << ','
                     << entityWorldMtx.col1[0] << ',' << entityWorldMtx.col1[1] << ','
                     << parentObjMtx.col3[0] << ',' << parentObjMtx.col3[1] << ',' << parentObjMtx.col3[2] << ','
                     << liveParent.col3[0] << ',' << liveParent.col3[1] << ',' << liveParent.col3[2] << ','
                     << applySeen.applyCount << ','
                     << (applySeen.applyCount > 0 ? applySeen.simVsLiveSum / static_cast<float>(applySeen.applyCount) : 0.0f)
                     << ',' << applySeen.simVsLiveMax << ',' << applySeen.bridgeCount << ',' << applySeen.bridgeVsLiveMax;
            const Quat headQuat = Mat34ToQuat(liveParent);
            const Quat entQuat = Mat34ToQuat(entityWorldMtx);
            traceRow << ',' << headQuat.quat_x << ' ' << headQuat.quat_y << ' ' << headQuat.quat_z << ' ' << headQuat.quat_w
                     << ',' << entQuat.quat_x << ' ' << entQuat.quat_y << ' ' << entQuat.quat_z << ' ' << entQuat.quat_w
                     << ',' << chain_ref.parentRejectStreak;
            for (size_t idx = 0; idx < outCount; ++idx) {
                traceRow << ',' << objMats[idx].col3[0] << ' ' << objMats[idx].col3[1] << ' ' << objMats[idx].col3[2];
            }
            WriteTrace(traceRow.str());
        }

        for (size_t idx = 0; idx < outCount && outSnap.count < kMaxSyncNodes; ++idx) {
            int bone_local_idx = chain_ref.bones[idx].skelIndex;
            int parent_local_idx =
                (idx == 0) ? chain_ref.parentSkelIndex : chain_ref.bones[idx - 1].skelIndex;
            if (bone_local_idx < 0 || parent_local_idx < 0) continue;
            outSnap.boneIdx[outSnap.count] = bone_local_idx;
            outSnap.parentBoneIdx[outSnap.count] = parent_local_idx;
            outSnap.writeDefault[outSnap.count] = 1;
            outSnap.localMat[outSnap.count] = localMats[idx];
            outSnap.localQuat[outSnap.count] = localQuats[idx];
            if (idx == 0) {
                outSnap.simParentPos[outSnap.count] = {
                    parentObjMtx.col3[0], parentObjMtx.col3[1], parentObjMtx.col3[2]};
                outSnap.simParentObj[outSnap.count] = parentObjMtx;
                outSnap.simParentValid[outSnap.count] = 1;
            }
            outSnap.count++;
        }
    }

    ProbeEyelidBone(slot);
    const BlinkProfile* activeBlink =
        FindMatchingBlinkProfile(slot.blinkProfiles, slot.modelHash);
    if (activeBlink != nullptr) {
        float blinkAmt = UpdatePedBlinkAmount(slot, *activeBlink, deltaTime);
        Mat34V blinkLocalMats[kMaxBlinkBonesPerProfile]{};
        Mat34V blinkObjMats[kMaxBlinkBonesPerProfile]{};
        int blinkIndices[kMaxBlinkBonesPerProfile]{};
        int blinkParents[kMaxBlinkBonesPerProfile]{};
        Quat blinkQuats[kMaxBlinkBonesPerProfile]{};
        size_t blinkValid = 0;
        bool anyPosDelta = false;
        Mat34V firstPreLoc{};
        bool hasFirstPreLoc = false;

        for (size_t idx = 0;
             idx < activeBlink->bones.size() &&
             idx < static_cast<size_t>(kMaxBlinkBonesPerProfile);
             ++idx) {
            const BlinkBoneNode& bone_node = activeBlink->bones[idx];
            if (bone_node.skelIndex < 0 ||
                static_cast<uint32_t>(bone_node.skelIndex) >= slot.skel.numBones) {
                continue;
            }
            if (bone_node.parentSkelIndex < 0 ||
                static_cast<uint32_t>(bone_node.parentSkelIndex) >= slot.skel.numBones) {
                continue;
            }

            Mat34V parentObjMtx{};
            bool foundPrev = false;
            for (size_t prev = 0; prev < blinkValid; ++prev) {
                if (blinkIndices[prev] == bone_node.parentSkelIndex) {
                    parentObjMtx = blinkObjMats[prev];
                    foundPrev = true;
                    break;
                }
            }
            if (!foundPrev) {
                const bool haveAnimBlinkParent = TryReadVrcAnimParentObj(
                    reinterpret_cast<uint64_t>(slot.skel.crSkeleton), bone_node.parentSkelIndex, parentObjMtx);
                if (!haveAnimBlinkParent &&
                    !SafeReadMat34(
                        reinterpret_cast<uint64_t>(slot.skel.objectMatrices) +
                            static_cast<uint64_t>(bone_node.parentSkelIndex) * sizeof(Mat34V),
                        parentObjMtx)) {
                    continue;
                }
                if (!IsValidMat34(parentObjMtx)) {
                    continue;
                }
            }

            if (idx == 0) {
                hasFirstPreLoc = SafeReadMat34(
                    reinterpret_cast<uint64_t>(slot.skel.localMatrices) +
                        static_cast<uint64_t>(bone_node.skelIndex) * sizeof(Mat34V),
                    firstPreLoc);
            }

            Vec3 animatedPos = bone_node.localPos;
            if (VecLen(bone_node.deltaPos) > 1e-6f) {
                animatedPos = VecAdd(bone_node.localPos, VecScale(bone_node.deltaPos, blinkAmt));
                anyPosDelta = true;
            }
            Quat animatedRot = bone_node.localRot;
            float deltaRotVecSq = bone_node.deltaRot.quat_x * bone_node.deltaRot.quat_x +
                                  bone_node.deltaRot.quat_y * bone_node.deltaRot.quat_y +
                                  bone_node.deltaRot.quat_z * bone_node.deltaRot.quat_z;
            if (deltaRotVecSq > 1e-9f || std::fabs(bone_node.deltaRot.quat_w) < 0.999999f) {
                Quat rotOffset = QuatSlerpIdentity(bone_node.deltaRot, blinkAmt);
                animatedRot = QuatMul(bone_node.localRot, rotOffset);
            }
            Mat34V locMat = QuatTransToMat34(animatedRot, animatedPos);
            Mat34V objMat = MulMat34(parentObjMtx, locMat);
            if (!IsValidMat34(locMat) || !IsValidMat34(objMat)) continue;

            blinkIndices[blinkValid] = bone_node.skelIndex;
            blinkParents[blinkValid] = bone_node.parentSkelIndex;
            blinkLocalMats[blinkValid] = locMat;
            blinkObjMats[blinkValid] = objMat;
            blinkQuats[blinkValid] = animatedRot;
            blinkValid++;
        }

        if (blinkValid > 0) {
            SafeWriteSkeletonBatch(
                slot.skel, blinkIndices, blinkLocalMats, blinkObjMats,
                blinkQuats, blinkValid, anyPosDelta);
            for (size_t idx = 0; idx < blinkValid && outSnap.count < kMaxSyncNodes; ++idx) {
                outSnap.boneIdx[outSnap.count] = blinkIndices[idx];
                outSnap.parentBoneIdx[outSnap.count] = blinkParents[idx];
                outSnap.writeDefault[outSnap.count] = anyPosDelta ? 2 : 1;
                outSnap.localMat[outSnap.count] = blinkLocalMats[idx];
                outSnap.localQuat[outSnap.count] = blinkQuats[idx];
                outSnap.count++;
            }

            if (blinkAmt > 0.10f && g_blinkLoggedModels.insert(slot.modelHash).second) {
                std::ostringstream blink_oss;
                blink_oss << "[Blink] Procedural blink drives " << activeBlink->model << " ped=0x" << std::hex
                          << reinterpret_cast<uintptr_t>(slot.pedAddr)
                          << " model=0x" << slot.modelHash << std::dec
                          << " amt=" << blinkAmt
                          << " max=" << activeBlink->maxBlink
                          << " valid=" << blinkValid
                          << " bone0=" << blinkIndices[0] << "(parent=" << blinkParents[0] << ")"
                          << " mode=" << (anyPosDelta ? "pos" : "rot");
                if (hasFirstPreLoc) {
                    Quat preRot = Mat34ToQuat(firstPreLoc);
                    blink_oss << " preRot=(" << preRot.quat_x << "," << preRot.quat_y << ","
                              << preRot.quat_z << "," << preRot.quat_w << ")";
                }
                blink_oss << " writtenRot=(" << blinkQuats[0].quat_x << ","
                          << blinkQuats[0].quat_y << "," << blinkQuats[0].quat_z << ","
                          << blinkQuats[0].quat_w << ")";
                WriteLog(blink_oss.str());
            }
        }
    }

    outSnap.active = (outSnap.count > 0);
}

inline void PublishSyncSnapshotList(const SyncSnapshotList& nextList) {
    EnterCriticalSection(&g_syncLock);
    CopySnapshotList(g_syncStateList, nextList);
    PublishJobHints(g_syncStateList);
    InterlockedExchange64(&g_lastPublishMs, static_cast<LONG64>(GetTickCount64()));
    LeaveCriticalSection(&g_syncLock);
}

inline void ClearSyncSnapshot() {
    EnterCriticalSection(&g_syncLock);
    g_syncStateList.slotCount = 0;
    PublishJobHints(g_syncStateList);
    for (OwnedPed& entry : g_ownedPeds) entry = OwnedPed{};  // a ped that comes back at the same addresses starts without a hold
    LeaveCriticalSection(&g_syncLock);
}

}  // namespace gtav_physbones
