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
// Steady entity travel fades down so walking/running does not pin long multi-joint hair horizontally like a car wind tunnel
constexpr float kU2RWalkFadeStartSpeed = 1.2f;
constexpr float kU2RDragFullSpeed = 6.5f;
constexpr float kU2RDragGoneSpeed = 12.0f;

inline bool U2RFollowsHead(const PhysBoneChain& chain) {
    return chain.parentBoneTag == kSkelHeadTag || chain.parentBoneTag == kU2RNeckTag;
}

/** Length to simulate a segment with, so one game bone leans as far as the `joints` Unity bones it replaces. */
inline float U2RSimLength(float seg_len, int joints) {
    if (joints <= 1) return seg_len;
    const float count = static_cast<float>(joints);
    return seg_len / count * (0.5f + 0.5f / count);
}

/**
 * The joint limit applies to every Unity joint, so a single game segment representing several can lean further.
 * When the chain already has 2+ simulated segments in series, each segment stacks on its parent, so avoid doubling
 * every segment's cone limit simultaneously.
 */
inline float U2RSimMaxAngle(float max_deg, int joints, size_t seg_count = 1) {
    float gain = joints <= 1 ? 1.0f : (joints >= 3 ? 2.0f : 1.5f);
    if (seg_count >= 2 && gain > 1.0f) {
        gain = 1.0f + (gain - 1.0f) * 0.25f;
    }
    return max_deg * gain > 150.0f ? 150.0f : max_deg * gain;
}

/**
 * Part of this step's movement the chain is carried along with; what is left over is what swings it.
 * Head/body animation (`root_delta - ent_delta`) keeps full responsiveness, while steady world locomotion (`ent_delta`)
 * is scaled by `loco_scale` (so `U2RShrinkPose` never multiplies walking wind) and tapers cleanly above walk speed.
 */
inline Vec3 U2RCarriedShift(
    const PhysBoneChain& chain,
    const Vec3& root_delta,
    const Vec3& ent_delta,
    float loco_scale = 1.0f
) {
    const float held = chain.immobile < 0.0f ? 0.0f : (chain.immobile > 1.0f ? 1.0f : chain.immobile);
    const float travel_speed = VecLen(ent_delta) * 60.0f;
    float fade = (kU2RDragGoneSpeed - travel_speed) / (kU2RDragGoneSpeed - kU2RDragFullSpeed);
    fade = fade < 0.0f ? 0.0f : (fade > 1.0f ? 1.0f : fade);
    if (chain.immobileType == 1) {
        return VecSub(ent_delta, VecScale(ent_delta, (1.0f - held) * fade));
    }
    const float walk_taper = (travel_speed <= kU2RWalkFadeStartSpeed)
                                 ? 0.65f
                                 : (0.65f - 0.35f * ((travel_speed - kU2RWalkFadeStartSpeed) /
                                                     (kU2RDragFullSpeed - kU2RWalkFadeStartSpeed)));
    const float clamped_taper = walk_taper < 0.30f ? 0.30f : (walk_taper > 0.65f ? 0.65f : walk_taper);
    const float clamped_scale = loco_scale < 0.20f ? 0.20f : (loco_scale > 1.0f ? 1.0f : loco_scale);
    const float ent_fade = fade * clamped_taper * clamped_scale;
    const Vec3 anim_move = VecSub(root_delta, ent_delta);
    const Vec3 ent_swing = VecScale(ent_delta, (1.0f - held) * ent_fade);
    const Vec3 anim_swing = VecScale(anim_move, 1.0f - held);
    return VecSub(root_delta, VecAdd(ent_swing, anim_swing));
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
