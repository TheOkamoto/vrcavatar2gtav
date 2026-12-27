#pragma once
/*
 * gtav_physbones_parent_guard.hpp
 * ===============================
 * When is the parent bone of a chain "reset by the game" and not a real pose? Two checks of PhysBones ask it, and both are here, free of
 * Windows and of the game, so that a test compiles and runs them alone (scripts/physbones_asi/gtav_physbones_parent_guard_test.cpp, run by
 * enhanced/test_physbones_parent_guard.py and by tools/handoff/enhanced/physbones_guard_test.bat).
 *
 *   - ParentTurnedAway: the live parent against the one the chain was simulated from (the apply step, gtav_physbones_skeleton.hpp);
 *   - ParentStepRejected: the parent of this tick against the last accepted tick (the solver, gtav_physbones_solver.hpp).
 *
 * The game now and then hands over a half-done pose (the bind pose, about 180 degrees off in yaw but only a few cm away), and a chain written against
 * it is thrown to the wrong side for a frame. That is what the guards are for. But the look-at IK of the head, a ragdoll, a landing or a pelvis
 * step also change the parent by tens of degrees in one frame and they are REAL: holding the old parent then writes ears, bust and hair
 * against a head that is not the one drawn, and the chain stretches (the "avatar explodes" of the Legacy on a car roof, 13/12/2026, and the head
 * of the Enhanced with a camera low on the ground, 27/12/2026). So only a turn past the limits below counts as a reset.
 */

#include <cmath>
#include <cstdlib>

namespace gtav_physbones {

// cosine of the angle between the live and the simulated axes below which the parent counts as reset: -0.5 = more than 120 degrees
// (the Legacy used 0.7, 45 degrees, which a head turned by the look-at IK passes)
constexpr float kParentResetDotDefault = -0.5f;
// absolute dot product of the two rotation quaternions below which the step of one tick counts as a glitch: 0.25 = about 151 degrees (the
// Legacy used 0.8, 74 degrees). Kept wider than the 120 degrees above on purpose: the value proved in the game, and a ragdoll or a landing can turn
// the parent by more than 120 degrees in ONE tick for real
constexpr float kParentRejectRotDotDefault = 0.25f;
// a parent that moved this far (metres) in one tick is held, as before (steps and car roofs are handled by orientation alone)
constexpr float kParentStepShiftLimit = 0.55f;

inline float AxisCosine(const float* axisFirst, const float* axisSecond) {
    const float lenFirst = std::sqrt(axisFirst[0] * axisFirst[0] + axisFirst[1] * axisFirst[1] + axisFirst[2] * axisFirst[2]);
    const float lenSecond = std::sqrt(axisSecond[0] * axisSecond[0] + axisSecond[1] * axisSecond[1] + axisSecond[2] * axisSecond[2]);
    if (lenFirst < 1e-6f || lenSecond < 1e-6f) return 1.0f;
    return (axisFirst[0] * axisSecond[0] + axisFirst[1] * axisSecond[1] + axisFirst[2] * axisSecond[2]) / (lenFirst * lenSecond);
}

/**
 * True when the 3x4 matrix of a parent can be written against: every lane finite and the three axes of near unit length, the rule of IsValidMat34 (the
 * solver only simulates a chain whose parent passes it). A zero axis has no direction, so the angle below cannot judge it: AxisCosine calls such an axis
 * "aligned", and a matrix with one zero axis and one flipped axis would pass as a good parent without this check.
 */
inline bool ParentMatrixUsable(const float* axisX, const float* axisY, const float* axisZ, const float* position) {
    const float* const vectors[4] = {axisX, axisY, axisZ, position};
    for (const float* vector : vectors) {
        for (int lane = 0; lane < 3; ++lane) {
            if (!std::isfinite(vector[lane])) return false;
        }
    }
    for (int axis = 0; axis < 3; ++axis) {
        const float* vector = vectors[axis];
        const float length = std::sqrt(vector[0] * vector[0] + vector[1] * vector[1] + vector[2] * vector[2]);
        if (!(length > 0.7f && length < 1.3f)) return false;
    }
    return true;
}

/**
 * True when the live parent is turned away from the simulated one by more than `resetDot` allows, whatever the axis of the turn: the three axes of the two
 * matrices are compared and the trace of the rotation, 1 + 2 cos(angle), must stay above 1 + 2 * resetDot (-0.5 = more than 120 degrees). Two axes alone miss
 * a turn about a diagonal axis: 180 degrees about the diagonal of x and y gives a cosine of 0 on both.
 */
inline bool ParentTurnedAway(const float* liveAxisX, const float* liveAxisY, const float* liveAxisZ, const float* simAxisX, const float* simAxisY,
                             const float* simAxisZ, float resetDot) {
    const float trace = AxisCosine(liveAxisX, simAxisX) + AxisCosine(liveAxisY, simAxisY) + AxisCosine(liveAxisZ, simAxisZ);
    if (!std::isfinite(trace)) return true;  // a torn or corrupt live matrix is a reset: the chain is written against the simulated parent
    return trace < 1.0f + 2.0f * resetDot;
}

/** The decision of the apply step: the live parent is a reset when it cannot be used at all, or is turned away from the simulated one by more than `resetDot`. */
inline bool ParentIsReset(const float* liveAxisX, const float* liveAxisY, const float* liveAxisZ, const float* livePosition, const float* simAxisX,
                          const float* simAxisY, const float* simAxisZ, float resetDot) {
    return !ParentMatrixUsable(liveAxisX, liveAxisY, liveAxisZ, livePosition) || ParentTurnedAway(liveAxisX, liveAxisY, liveAxisZ, simAxisX, simAxisY, simAxisZ, resetDot);
}

/** True when the parent of this tick must be held: it moved too far, or turned past `rotLimit` (absolute quaternion dot), since the last good tick. */
inline bool ParentStepRejected(float shiftLength, float rotDot, float rotLimit) {
    if (!std::isfinite(shiftLength) || !std::isfinite(rotDot)) return true;  // nan compares false with everything: it must not pass as a good step
    return shiftLength > kParentStepShiftLimit || std::fabs(rotDot) < rotLimit;
}

/** An ini value within [lowest, highest], alone or followed by a comment: false (keep the default) for empty text, a word, a number with text after it, nan, infinity or a value out of the range. */
inline bool ParseUnitLimit(const char* text, float lowest, float highest, float& out) {
    char* end = nullptr;
    const float value = std::strtof(text, &end);
    if (end == text || !std::isfinite(value) || value < lowest || value > highest) return false;
    while (*end == ' ' || *end == '\t') ++end;
    if (*end != '\0' && *end != ';' && *end != '#') return false;  // "0,25" or "0.25abc" is a typo, not 0
    out = value;
    return true;
}

}  // namespace gtav_physbones
