/*
 * u2r_constraints_harness.cpp
 * ===========================
 * Verifies [Constraint_*] INI parsing and runtime evaluation of Rotation, Parent,
 * Position, Aim, and axis-masked constraints directly against `u2r_constraints.hpp`.
 */
#include <cstdio>
#include <cmath>
#include <fstream>

#include "gtav_physbones_config.hpp"
#include "u2r_constraints.hpp"

using namespace gtav_physbones;

static bool NearQuat(const Quat& lhs, const Quat& rhs) {
    const float dot = std::fabs(lhs.quat_x * rhs.quat_x + lhs.quat_y * rhs.quat_y +
                                lhs.quat_z * rhs.quat_z + lhs.quat_w * rhs.quat_w);
    return dot > 0.999f;
}

static bool NearVec(const Vec3& lhs, const Vec3& rhs) {
    return VecLen(VecSub(lhs, rhs)) < 1e-3f;
}

int main() {
    const char* tmpPath = "tmp_constraints_test.ini";
    {
        std::ofstream out(tmpPath);
        out << "[General]\nenabled = 1\ntarget_ped_model = test_ped\nconstraint_count = 7\n\n";
        out << "[Constraint_0]\nmodel = test_ped\nname = PB_ConRot\ntag = 40001\nparent_name = SKEL_Pelvis\nparent_tag = 56200\n";
        out << "kind = 0\nglobal_weight = 1.0\naxes_mask = 56\nsolve_local = 0\n";
        out << "rest_local_pos = 0.0, 0.1, 0.0\nrest_local_rot = 0, 0, 0, 1\n";
        out << "rest_obj_pos = 0.0, 0.1, 0.0\nrest_obj_rot = 0, 0, 0, 1\naim_dir_obj = 0, 1, 0\n";
        out << "source_count = 2\n";
        out << "src_0_name = SrcA\nsrc_0_tag = 40002\nsrc_0_weight = 0.5\nsrc_0_rest_pos = 0.1, 0, 0\nsrc_0_rest_rot = 0,0,0,1\n";
        out << "src_1_name = SrcB\nsrc_1_tag = 40003\nsrc_1_weight = 0.5\nsrc_1_rest_pos = -0.1, 0, 0\nsrc_1_rest_rot = 0,0,0,1\n\n";
        out << "[Constraint_1]\nmodel = test_ped\nname = PB_ConParent\ntag = 40004\nparent_name = SKEL_Spine2\nparent_tag = 24817\n";
        out << "kind = 1\nglobal_weight = 1.0\naxes_mask = 63\nsolve_local = 0\n";
        out << "rest_local_pos = 0.0, 0.2, 0.0\nrest_local_rot = 0, 0, 0, 1\n";
        out << "rest_obj_pos = 0.0, 0.2, 0.0\nrest_obj_rot = 0, 0, 0, 1\naim_dir_obj = 0, 1, 0\n";
        out << "source_count = 1\nsrc_0_name = SrcA\nsrc_0_tag = 40002\nsrc_0_weight = 1.0\nsrc_0_rest_pos = 0.1, 0, 0\nsrc_0_rest_rot = 0,0,0,1\n\n";
        out << "[Constraint_2]\nmodel = test_ped\nname = PB_ConAim\ntag = 40005\nparent_name = SKEL_Head\nparent_tag = 31086\n";
        out << "kind = 3\nglobal_weight = 1.0\naxes_mask = 56\nsolve_local = 0\n";
        out << "rest_local_pos = 0.0, 0.0, 0.0\nrest_local_rot = 0, 0, 0, 1\n";
        out << "rest_obj_pos = 0.0, 0.0, 0.0\nrest_obj_rot = 0, 0, 0, 1\naim_dir_obj = 0, 1, 0\n";
        out << "source_count = 1\nsrc_0_name = SrcA\nsrc_0_tag = 40002\nsrc_0_weight = 1.0\nsrc_0_rest_pos = 0.0, 1.0, 0.0\nsrc_0_rest_rot = 0,0,0,1\n\n";
        // Parent whose first source is missing on the ped: the second one must keep its own rest pose
        out << "[Constraint_3]\nmodel = test_ped\nname = PB_ConMissing\nparent_name = SKEL_Pelvis\nkind = 1\naxes_mask = 63\n";
        out << "rest_local_pos = 0.0, 0.3, 0.0\nrest_local_rot = 0,0,0,1\nrest_obj_pos = 0.0, 0.3, 0.0\nrest_obj_rot = 0,0,0,1\n";
        out << "source_count = 2\nsrc_0_weight = 0.5\nsrc_0_rest_pos = 0.5, 0, 0\nsrc_0_rest_rot = 0,0,0,1\n";
        out << "src_1_weight = 0.5\nsrc_1_rest_pos = -0.1, 0, 0\nsrc_1_rest_rot = 0,0,0,1\n\n";
        // Position, Rotation and a Y-only Rotation on one bone: the position and the Z turn must survive
        for (int stackedIdx = 4; stackedIdx < 7; ++stackedIdx) {
            out << "[Constraint_" << stackedIdx << "]\nmodel = test_ped\nname = PB_ConStack\nparent_name = SKEL_Pelvis\n";
            out << (stackedIdx == 6 ? "global_weight = 0.5\n" : "");  // weighs its own axis only
            out << "kind = " << (stackedIdx == 4 ? "2\naxes_mask = 7\n" : (stackedIdx == 5 ? "0\naxes_mask = 56\n" : "0\naxes_mask = 16\n"));
            out << "rest_local_pos = 0.0, 0.4, 0.0\nrest_local_rot = 0,0,0,1\nrest_obj_pos = 0.0, 0.4, 0.0\nrest_obj_rot = 0,0,0,1\n";
            out << "source_count = 1\nsrc_0_weight = 1.0\nsrc_0_rest_pos = 0.1, 0, 0\nsrc_0_rest_rot = 0,0,0,1\n\n";
        }
    }

    PluginConfig cfg;
    const bool loaded = LoadIniConfig(tmpPath, cfg) && cfg.constraints.size() == 7;
    std::printf("loaded=%d\n", loaded ? 1 : 0);
    std::remove(tmpPath);
    if (!loaded) return 1;

    uint64_t fakeSkelData = 0x1000;
    Mat34V locMats[8]{};
    Mat34V objMats[8]{};
    uint8_t fakeSkelBuf[64]{};
    *reinterpret_cast<uint64_t*>(fakeSkelBuf + 0x00) = fakeSkelData;
    *reinterpret_cast<uint64_t*>(fakeSkelBuf + 0x10) = reinterpret_cast<uint64_t>(locMats);
    *reinterpret_cast<uint64_t*>(fakeSkelBuf + 0x18) = reinterpret_cast<uint64_t>(objMats);
    *reinterpret_cast<uint16_t*>(fakeSkelBuf + 0x20) = 8;

    for (int boneIdx = 0; boneIdx < 8; ++boneIdx) {
        locMats[boneIdx] = QuatTransToMat34({0, 0, 0, 1}, {0, 0, 0});
        objMats[boneIdx] = QuatTransToMat34({0, 0, 0, 1}, {0, 0, 0});
    }
    // Indices: 0=pelvis/spine/head parent, 1=SrcA, 2=SrcB, 3=PB_ConRot, 4=PB_ConParent, 5=PB_ConAim
    const float angleHalf = 0.30f; // 0.6 rad around Z (~34.4 deg)
    const Quat qTurn{0.0f, 0.0f, std::sin(angleHalf), std::cos(angleHalf)};
    objMats[1] = QuatTransToMat34(qTurn, {0.1f, 0.1f, 0.0f});
    objMats[2] = QuatTransToMat34({0, 0, 0, 1}, {-0.1f, 0.0f, 0.0f});

    TrackedPedSlot slot{};
    slot.hasSkel = true;
    slot.modelHash = JoaatLower("test_ped");
    slot.skel.crSkeleton = fakeSkelBuf;
    slot.skel.skelDataPtr = fakeSkelData;
    slot.skel.localMatrices = locMats;
    slot.skel.objectMatrices = objMats;
    slot.skel.numBones = 8;
    slot.constraints = SelectConstraintsForModel(cfg.constraints, slot.modelHash);

    slot.constraints[0].parentSkelIndex = 0;
    slot.constraints[0].skelIndex = 3;
    slot.constraints[0].sources[0].skelIndex = 1;
    slot.constraints[0].sources[1].skelIndex = 2;

    slot.constraints[1].parentSkelIndex = 0;
    slot.constraints[1].skelIndex = 4;
    slot.constraints[1].sources[0].skelIndex = 1;

    slot.constraints[2].parentSkelIndex = 0;
    slot.constraints[2].skelIndex = 5;
    slot.constraints[2].sources[0].skelIndex = 1;

    slot.constraints[3].parentSkelIndex = 0;
    slot.constraints[3].skelIndex = 6;
    slot.constraints[3].sources[0].skelIndex = -1;
    slot.constraints[3].sources[1].skelIndex = 2;

    for (int stackedIdx = 4; stackedIdx < 7; ++stackedIdx) {
        slot.constraints[stackedIdx].parentSkelIndex = 0;
        slot.constraints[stackedIdx].skelIndex = 7;
        slot.constraints[stackedIdx].sources[0].skelIndex = 1;
    }

    SyncSnapshot snap{};
    EvaluatePedConstraintsAndSync(slot, snap);

    // 50% qTurn (halfAngle = 0.15 rad) for RotationConstraint
    const Quat expectedMid{0.0f, 0.0f, std::sin(0.15f), std::cos(0.15f)};
    const bool rotOk = NearQuat(Mat34ToQuat(locMats[3]), expectedMid);

    // ParentConstraint shifts by (0, +0.1, 0) + rotates restOffset (-0.1, 0.2, 0) by qTurn around shifted SrcA
    const Vec3 carried = VecAdd({0.1f, 0.1f, 0.0f}, QuatRotateVec(qTurn, {-0.1f, 0.2f, 0.0f}));
    const bool parentOk = NearQuat(Mat34ToQuat(locMats[4]), qTurn) && NearVec({locMats[4].col3[0], locMats[4].col3[1], locMats[4].col3[2]}, carried);

    // AimConstraint points from (0,0,0) toward (0.1,0.1,0) instead of (0,1,0) -> -45 deg around Z
    const Vec3 aimDirNow = VecNorm({objMats[5].col1[0], objMats[5].col1[1], objMats[5].col1[2]});
    const bool aimOk = NearVec(aimDirNow, VecNorm({0.1f, 0.1f, 0.0f}));

    const bool missingOk = NearVec({locMats[6].col3[0], locMats[6].col3[1], locMats[6].col3[2]}, {0.0f, 0.3f, 0.0f});
    const bool stackedOk = NearQuat(Mat34ToQuat(locMats[7]), qTurn) &&
                           NearVec({locMats[7].col3[0], locMats[7].col3[1], locMats[7].col3[2]}, {0.0f, 0.5f, 0.0f});

    std::printf("rot=%d\nparent=%d\naim=%d\nmissing=%d\nstacked=%d\nsnap=%d\n", rotOk ? 1 : 0, parentOk ? 1 : 0,
                aimOk ? 1 : 0, missingOk ? 1 : 0, stackedOk ? 1 : 0, snap.count);
    return (rotOk && parentOk && aimOk && missingOk && stackedOk && snap.count == 7) ? 0 : 2;
}
