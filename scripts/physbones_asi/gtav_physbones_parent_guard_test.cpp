// Offline test of gtav_physbones_parent_guard.hpp: the two checks that decide when the parent bone of a PhysBones chain counts as "reset by the game".
// They are shared with the Legacy. The Legacy bug of 13/12/2026 (ears and bust stretched on a car roof) and the Enhanced one of 27/12/2026 (ears and hair thrown
// while the look-at IK turns the head, camera low on the ground) are the same: a REAL pose change was refused as a reset and the chain was written against the old parent.
// Run by enhanced/test_physbones_parent_guard.py (the suite compiles it with the C++ compiler of the machine) and by tools/handoff/enhanced/physbones_guard_test.bat.
// It needs no game and no Windows header.
#include <cmath>
#include <cstdio>
#include <initializer_list>

#include "gtav_physbones_parent_guard.hpp"

namespace {

int failures = 0;

void Check(bool condition, const char* what) {
    if (condition) {
        std::printf("PASS %s\n", what);
    } else {
        std::printf("FAIL %s\n", what);
        ++failures;
    }
}

constexpr float kPi = 3.14159265358979f;

// the three axes of a bone matrix after a rotation of `degrees` about the unit vector (axisX, axisY, axisZ) (Rodrigues' formula)
struct Basis {
    float xAxis[3];
    float yAxis[3];
    float zAxis[3];
};

void Rotate(const float* vector, const float* about, float cosine, float sine, float* out) {
    const float along = about[0] * vector[0] + about[1] * vector[1] + about[2] * vector[2];
    const float cross[3] = {about[1] * vector[2] - about[2] * vector[1], about[2] * vector[0] - about[0] * vector[2], about[0] * vector[1] - about[1] * vector[0]};
    for (int lane = 0; lane < 3; ++lane) out[lane] = vector[lane] * cosine + cross[lane] * sine + about[lane] * along * (1.0f - cosine);
}

Basis Rotated(float aboutX, float aboutY, float aboutZ, float degrees) {
    const float length = std::sqrt(aboutX * aboutX + aboutY * aboutY + aboutZ * aboutZ);
    const float about[3] = {aboutX / length, aboutY / length, aboutZ / length};
    const float radians = degrees * kPi / 180.0f;
    const float cosine = std::cos(radians), sine = std::sin(radians);
    const float unitX[3] = {1.0f, 0.0f, 0.0f}, unitY[3] = {0.0f, 1.0f, 0.0f}, unitZ[3] = {0.0f, 0.0f, 1.0f};
    Basis out{};
    Rotate(unitX, about, cosine, sine, out.xAxis);
    Rotate(unitY, about, cosine, sine, out.yAxis);
    Rotate(unitZ, about, cosine, sine, out.zAxis);
    return out;
}

Basis Pitched(float degrees) { return Rotated(1.0f, 0.0f, 0.0f, degrees); }  // the head nodding up or down
Basis Yawed(float degrees) { return Rotated(0.0f, 0.0f, 1.0f, degrees); }    // the head turning round the vertical

// the bones of an avatar can be scaled (IsValidMat34 accepts 0.7 to 1.3): the axes are normalised, the angle must not change
Basis Scaled(const Basis& basis, float onX, float onY, float onZ) {
    Basis out = basis;
    for (int lane = 0; lane < 3; ++lane) {
        out.xAxis[lane] *= onX;
        out.yAxis[lane] *= onY;
        out.zAxis[lane] *= onZ;
    }
    return out;
}

bool Turned(const Basis& live, const Basis& simulated, float resetDot) {
    return gtav_physbones::ParentTurnedAway(live.xAxis, live.yAxis, live.zAxis, simulated.xAxis, simulated.yAxis, simulated.zAxis, resetDot);
}

// the decision of the apply step on a whole matrix (the three axes and the position of the live parent)
bool IsReset(const Basis& live, const float* livePosition, const Basis& simulated, float resetDot) {
    return gtav_physbones::ParentIsReset(live.xAxis, live.yAxis, live.zAxis, livePosition, simulated.xAxis, simulated.yAxis, simulated.zAxis, resetDot);
}

// the rule of the Legacy and of the first fix: the x and y axes apart (kept here to show what it missed)
bool TwoAxisRule(const Basis& live, const Basis& simulated, float resetDot) {
    return gtav_physbones::AxisCosine(live.xAxis, simulated.xAxis) < resetDot || gtav_physbones::AxisCosine(live.yAxis, simulated.yAxis) < resetDot;
}

constexpr float kLegacyResetDot = 0.7f;
constexpr float kLegacyRejectRotDot = 0.8f;

}  // namespace

int main() {
    using namespace gtav_physbones;
    const Basis rest = Pitched(0.0f);
    const float notNumber = std::nanf("");

    Check(kParentResetDotDefault < 0.0f && kParentRejectRotDotDefault < kLegacyRejectRotDot, "the defaults are looser than the Legacy values");

    // 1. the head turned by the look-at IK follows the camera: a pitch of 60, 75 or 85 degrees is a REAL pose and is followed
    for (float degrees : {30.0f, 60.0f, 75.0f, 85.0f}) {
        char label[96];
        std::snprintf(label, sizeof(label), "a head pitched by %.0f degrees is followed", degrees);
        Check(!Turned(Pitched(degrees), rest, kParentResetDotDefault), label);
    }
    // ... and the Legacy limit refused it (this is the bug: the test would have failed there)
    Check(Turned(Pitched(60.0f), rest, kLegacyResetDot), "the Legacy limit refused a pitch of 60 degrees (the bug)");
    Check(Turned(Pitched(75.0f), rest, kLegacyResetDot), "the Legacy limit refused a pitch of 75 degrees (the bug)");

    // 2. a yaw of 60 or 100 degrees (the head turning to the camera, a ragdoll landing) is followed too
    Check(!Turned(Yawed(60.0f), rest, kParentResetDotDefault), "a yaw of 60 degrees is followed");
    Check(!Turned(Yawed(100.0f), rest, kParentResetDotDefault), "a yaw of 100 degrees is followed");
    Check(Turned(Yawed(60.0f), rest, kLegacyResetDot), "the Legacy limit refused a yaw of 60 degrees (the bug)");

    // 3. the half-done pose of the game (bind pose, about 180 degrees off in yaw) is still refused
    Check(Turned(Yawed(180.0f), rest, kParentResetDotDefault), "a flip of 180 degrees is refused");
    Check(Turned(Yawed(150.0f), rest, kParentResetDotDefault), "a flip of 150 degrees is refused");
    Check(Turned(Yawed(130.0f), rest, kParentResetDotDefault), "a flip of 130 degrees is refused");

    // 4. whatever the axis of the turn: 180 degrees about the diagonal of x and y is refused (the two-axis rule gave a cosine of 0 on both and let it pass)
    const Basis diagonalFlip = Rotated(1.0f, 1.0f, 0.0f, 180.0f);
    Check(!TwoAxisRule(diagonalFlip, rest, kParentResetDotDefault), "the two-axis rule missed a flip of 180 degrees about a diagonal");
    Check(Turned(diagonalFlip, rest, kParentResetDotDefault), "a flip of 180 degrees about a diagonal is refused");
    Check(Turned(Rotated(1.0f, 1.0f, 1.0f, 170.0f), rest, kParentResetDotDefault), "a turn of 170 degrees about a skew axis is refused");
    Check(!Turned(Rotated(1.0f, 1.0f, 1.0f, 100.0f), rest, kParentResetDotDefault), "a turn of 100 degrees about a skew axis is followed");
    Check(!Turned(Rotated(1.0f, 1.0f, 0.0f, 110.0f), rest, kParentResetDotDefault), "a turn of 110 degrees about a diagonal is followed");

    // 4b. the scale of the bone does not change the angle (a division by the lengths is part of the cosine)
    Check(!Turned(Scaled(Rotated(1.0f, 1.0f, 1.0f, 110.0f), 0.8f, 1.2f, 1.0f), Scaled(rest, 1.2f, 0.8f, 1.1f), kParentResetDotDefault), "a turn of 110 degrees of a bone scaled apart is followed");
    Check(Turned(Scaled(Rotated(1.0f, 1.0f, 1.0f, 170.0f), 0.8f, 1.2f, 1.0f), Scaled(rest, 1.2f, 0.8f, 1.1f), kParentResetDotDefault), "a turn of 170 degrees of a bone scaled apart is refused");
    // about the vertical axis the x and y axes turn and z stays: a live x axis three times longer and a z axis a third as long would make the raw trace wrong without the division
    Check(!Turned(Scaled(Yawed(100.0f), 1.3f, 0.7f, 1.0f), Scaled(rest, 0.7f, 1.3f, 1.0f), kParentResetDotDefault), "a yaw of 100 degrees of a bone scaled apart is followed");
    Check(Turned(Scaled(Yawed(150.0f), 0.7f, 1.3f, 1.0f), Scaled(rest, 1.3f, 0.7f, 1.0f), kParentResetDotDefault), "a yaw of 150 degrees of a bone scaled apart is refused");

    // 5. the same parent, and a degenerate (zero) axis, are never refused
    Check(!Turned(rest, rest, kParentResetDotDefault), "the same parent is not refused");
    const Basis empty = {{0.0f, 0.0f, 0.0f}, {0.0f, 0.0f, 0.0f}, {0.0f, 0.0f, 0.0f}};
    Check(!Turned(empty, rest, kParentResetDotDefault), "a zero axis is not refused");

    // 5b. the whole decision of the apply step: a live parent that cannot be used is a reset, a good one is judged by its angle
    const float position[3] = {0.1f, 0.2f, 1.5f};
    const float brokenPosition[3] = {0.1f, notNumber, 1.5f};
    Check(!IsReset(rest, position, rest, kParentResetDotDefault), "a good parent is not a reset");
    Check(IsReset(empty, position, rest, kParentResetDotDefault), "a parent with three zero axes is a reset");
    Basis halfBroken = rest;  // one zero axis and one flipped axis: the angle alone calls the zero axis aligned and the trace 1 (the old rule refused the flipped one)
    for (int lane = 0; lane < 3; ++lane) { halfBroken.xAxis[lane] = 0.0f; halfBroken.yAxis[lane] = -halfBroken.yAxis[lane]; }
    Check(!Turned(halfBroken, rest, kParentResetDotDefault), "the angle alone lets a parent with a zero axis and a flipped one pass");
    Check(IsReset(halfBroken, position, rest, kParentResetDotDefault), "a parent with a zero axis and a flipped one is a reset");
    Check(IsReset(rest, brokenPosition, rest, kParentResetDotDefault), "a parent with a nan position is a reset");
    Check(IsReset(Scaled(rest, 0.5f, 1.0f, 1.0f), position, rest, kParentResetDotDefault), "an axis of length 0.5 is not a usable parent (the rule of IsValidMat34)");
    Check(!IsReset(Scaled(rest, 1.2f, 0.8f, 1.0f), position, rest, kParentResetDotDefault), "axes of length 1.2 and 0.8 are usable");
    Check(!IsReset(Rotated(1.0f, 1.0f, 1.0f, 110.0f), position, rest, kParentResetDotDefault), "a usable parent turned by 110 degrees is followed");
    Check(IsReset(Rotated(1.0f, 1.0f, 1.0f, 170.0f), position, rest, kParentResetDotDefault), "a usable parent turned by 170 degrees is a reset");

    // 6. the step check of the solver: one tick of the parent
    Check(!ParentStepRejected(0.05f, 0.95f, kParentRejectRotDotDefault), "a small step is accepted");
    Check(ParentStepRejected(0.60f, 1.0f, kParentRejectRotDotDefault), "a jump of more than 0.55 m is held");
    // the car roof and the steps of the Legacy (13/12/2026): the game lifts the pelvis by 0.15 to 0.17 m with the SAME orientation, and that is followed (the first limit of 0.15 m held it)
    Check(!ParentStepRejected(0.16f, 1.0f, kParentRejectRotDotDefault), "a lift of 0.16 m of the pelvis (a car roof) is followed");
    Check(!ParentStepRejected(0.17f, 1.0f, kParentRejectRotDotDefault), "a lift of 0.17 m of the pelvis (a step) is followed");
    Check(!ParentStepRejected(0.54f, 1.0f, kParentRejectRotDotDefault), "a shift of 0.54 m is still followed");
    Check(ParentStepRejected(0.56f, 1.0f, kParentRejectRotDotDefault), "a shift of 0.56 m is held");
    Check(kParentStepShiftLimit > 0.17f, "the shift limit stays above the lift of a car roof");
    Check(!ParentStepRejected(0.10f, 0.70f, kParentRejectRotDotDefault), "a quaternion dot of 0.70 (about 91 degrees) is accepted");
    Check(ParentStepRejected(0.10f, 0.70f, kLegacyRejectRotDot), "the Legacy limit held a quaternion dot of 0.70 (the bug)");
    Check(!ParentStepRejected(0.10f, 0.30f, kParentRejectRotDotDefault), "a quaternion dot of 0.30 (about 145 degrees, one tick of a ragdoll) is accepted");
    Check(ParentStepRejected(0.10f, 0.10f, kParentRejectRotDotDefault), "a quaternion dot of 0.10 (about 168 degrees) is held");
    Check(ParentStepRejected(0.10f, -0.10f, kParentRejectRotDotDefault), "the sign of the quaternion dot does not matter");
    Check(!ParentStepRejected(0.10f, -0.90f, kParentRejectRotDotDefault), "a quaternion with the opposite sign (the same turn) is accepted");

    // 6b. a nan never passes as a good parent
    Check(ParentStepRejected(notNumber, 1.0f, kParentRejectRotDotDefault), "a nan shift is held");
    Check(ParentStepRejected(0.10f, notNumber, kParentRejectRotDotDefault), "a nan quaternion dot is held");
    Basis corrupt = rest;
    corrupt.yAxis[1] = notNumber;
    Check(Turned(corrupt, rest, kParentResetDotDefault), "a live parent with a nan axis counts as reset");

    // 7. the ini keys: a bad value keeps the default
    float value = 7.0f;
    Check(ParseUnitLimit("-0.5", -1.0f, 1.0f, value) && value == -0.5f, "a value of the ini inside the range is taken");
    value = 7.0f;
    Check(!ParseUnitLimit("", -1.0f, 1.0f, value) && value == 7.0f, "an empty value keeps the default");
    Check(!ParseUnitLimit("abc", -1.0f, 1.0f, value) && value == 7.0f, "a word keeps the default");
    Check(!ParseUnitLimit("nan", -1.0f, 1.0f, value) && value == 7.0f, "nan keeps the default");
    Check(!ParseUnitLimit("inf", -1.0f, 1.0f, value) && value == 7.0f, "infinity keeps the default");
    Check(!ParseUnitLimit("2", -1.0f, 1.0f, value) && value == 7.0f, "a value above the range keeps the default");
    Check(!ParseUnitLimit("-2", 0.0f, 1.0f, value) && value == 7.0f, "a value below the range keeps the default");
    Check(!ParseUnitLimit("0,25", 0.0f, 1.0f, value) && value == 7.0f, "a comma instead of the point keeps the default");
    Check(!ParseUnitLimit("0.25abc", 0.0f, 1.0f, value) && value == 7.0f, "a number with text after it keeps the default");
    Check(ParseUnitLimit("0.25  ; the limit", 0.0f, 1.0f, value) && value == 0.25f, "a number followed by a comment is taken");

    if (failures == 0) std::printf("OK: parent guard (0 failures)\n");
    return failures == 0 ? 0 : 1;
}
