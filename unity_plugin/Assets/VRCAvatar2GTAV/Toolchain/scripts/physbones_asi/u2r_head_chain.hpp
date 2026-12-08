#pragma once
/*
 * u2r_head_chain.hpp
 * ==================
 * Response of the chains hanging from the head or neck (hair, ears, ribbons), matched against curves recorded from
 * VRChat's own PhysBones in the Unity editor:
 *   - Immobile holds back only its own share of the movement; the rest trails the chain, also at a steady pace
 *   - Stiffness does not move the resting angle, it only slows the way there
 *   - a game segment that stands for several short Unity joints bends like those joints, not like one long bone
 */

#include "gtav_physbones_config.hpp"

namespace gtav_physbones {

constexpr int kU2RNeckTag = 39317;
// above a sprint the travel is a vehicle's: it stops dragging the chain between these two speeds (m/s)
constexpr float kU2RDragFullSpeed = 9.0f;
constexpr float kU2RDragGoneSpeed = 14.0f;

inline bool U2RFollowsHead(const PhysBoneChain& chain) {
    return chain.parentBoneTag == kSkelHeadTag || chain.parentBoneTag == kU2RNeckTag;
}

/** Length to simulate a segment with, so one game bone leans as far as the `joints` Unity bones it replaces. */
inline float U2RSimLength(float seg_len, int joints) {
    if (joints <= 1) return seg_len;
    const float count = static_cast<float>(joints);
    return seg_len / count * (0.5f + 0.5f / count);
}

/** The joint limit applies to every Unity joint, so a segment of several can lean further (up to double). */
inline float U2RSimMaxAngle(float max_deg, int joints) {
    const float gain = joints <= 1 ? 1.0f : (joints >= 3 ? 2.0f : 1.5f);
    return max_deg * gain > 150.0f ? 150.0f : max_deg * gain;
}

/** Part of this step's movement the chain is carried along with; what is left over is what swings it. */
inline Vec3 U2RCarriedShift(const PhysBoneChain& chain, const Vec3& root_delta, const Vec3& ent_delta) {
    const Vec3 moved = chain.immobileType == 1 ? ent_delta : root_delta;
    const float held = chain.immobile < 0.0f ? 0.0f : (chain.immobile > 1.0f ? 1.0f : chain.immobile);
    float fade = (kU2RDragGoneSpeed - VecLen(ent_delta) * 60.0f) / (kU2RDragGoneSpeed - kU2RDragFullSpeed);
    fade = fade < 0.0f ? 0.0f : (fade > 1.0f ? 1.0f : fade);
    return VecSub(moved, VecScale(moved, (1.0f - held) * fade));
}

/** Share of the previous direction a stiff bone keeps on each 60 Hz step. */
inline float U2RStiffnessHold(float stiffness) {
    const float value = stiffness < 0.0f ? 0.0f : (stiffness > 1.0f ? 1.0f : stiffness);
    return value / (1.0f + value);
}

/** Rebuild the rest pose with the simulated segment lengths (directions unchanged, root in place). */
inline void U2RShrinkPose(const float* sim_len, Vec3* pose_pos, size_t node_count) {
    Vec3 authored = pose_pos[0];
    for (size_t idx = 1; idx < node_count; ++idx) {
        const Vec3 dir = VecNorm(VecSub(pose_pos[idx], authored));
        authored = pose_pos[idx];
        pose_pos[idx] = VecAdd(pose_pos[idx - 1], VecScale(dir, sim_len[idx - 1]));
    }
}

}  // namespace gtav_physbones
