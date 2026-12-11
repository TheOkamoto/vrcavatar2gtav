#pragma once
/*
 * u2r_animator_driver.hpp
 * =========================
 * Bridges live VRChat Animator runtime states/parameters (`VToonAnimatorRuntime`)
 * into real-time GTA V ped animations:
 *   1. Direct `VPOS1` VRChat Humanoid `.anim` skeletal playback via `VToonAnimatorSkeleton`
 *      for Action Layer dances/emotes (`Exp1` e.g. `Warming`, `Bling-Bang-Bang-Born`, etc.).
 *   2. GTA V Story Mode vanilla animation fallback (`TASK_PLAY_ANIM`) for proxy `VRCEmote`
 *      states whose clips carry no skeletal pose payload.
 * Automatically yields back to GTA V whenever the player aims, drives, fights,
 * swims, climbs, or ragdolls.
 */

#include <windows.h>

#include <cmath>
#include <cstdint>
#include <cstdio>
#include <string>

#include "u2r_animator_runtime.hpp"
#include "u2r_animator_skeleton.hpp"
#include "u2r_burst_capture.hpp"
#include "../vtoon_native_call.hpp"

namespace gtav_vtoon {

struct GtaAnimClipMapping {
    const char* animDict = "";
    const char* animClip = "";
    int animFlags = 1;  // 1 = loop, 49 = upper body + loop + allow movement
};

class VToonAnimatorDriver {
public:
    static VToonAnimatorDriver& Instance() {
        static VToonAnimatorDriver driverInst;
        return driverInst;
    }

    void Tick(VToonNativeInvoker& natives, float deltaSec = 0.016f, float gameTimeScale = 1.0f) {
        // while a VRChat pose drives the body it runs in real time, so its PhysBones must too
        skeletonDriver_.SetGameTimeScale(isPlayingVrcPose_ ? 1.0f : gameTimeScale);
        if (!natives.IsBound()) return;
        skeletonDriver_.EnsurePoseHook();
        PublishClothPose(natives);
        VToonAnimatorRuntime& animRuntime = VToonAnimatorRuntime::Instance();
        if (!animRuntime.IsLoaded()) {
            // the ped is needed to stop a looping vanilla animation that was playing when the runtime went away
            StopAllAnimations(natives, isPlayingVanilla_ ? natives.CallInt(kNativePlayerPedId) : 0);
            skeletonDriver_.LoadPosePack("");  // forget the pose pack so a reload (F10) or another ped re-reads it
            return;
        }
        const int pedHandle = natives.CallInt(kNativePlayerPedId);
        if (pedHandle == 0 || natives.CallInt(kNativeEntityExists, pedHandle) == 0) {
            if (isPlayingVrcPose_ || isPlayingVanilla_) StopAllAnimations(natives, 0);  // no pose may stay active for a ped that is gone
            return;
        }

        skeletonDriver_.LoadPosePack(animRuntime.GetPosePackPath());

        // Auto-yield animations whenever GTA V needs full ped control
        const int playerId = natives.CallInt(kNativePlayerId);
        const bool gtaOverride =
            natives.CallInt(kNativeIsPedInVehicle, pedHandle, false) != 0 ||
            natives.CallInt(kNativeIsPedRagdoll, pedHandle) != 0 ||
            natives.CallInt(kNativeIsPlayerAiming, playerId) != 0 ||
            natives.CallInt(kNativeIsPedInCombat, pedHandle, 0) != 0 ||
            natives.CallInt(kNativeIsPedSwimming, pedHandle) != 0 ||
            natives.CallInt(kNativeIsPedClimbing, pedHandle) != 0;

        // 1. Prefer real VRChat Humanoid `.anim` skeletal playback from Action Layer (`VPOS1`)
        std::string actionClipId;
        std::string actionClipName;
        float actionSampleSec = 0.0f;
        float actionWeight = 0.0f;
        float actionTransDur = 0.0f;
        if (!gtaOverride &&
            animRuntime.GetActiveActionPose(actionClipId, actionClipName, actionSampleSec, actionWeight, actionTransDur) &&
            skeletonDriver_.HasPoseClip(actionClipId)) {
            if (isPlayingVanilla_ && !activeDict_.empty()) {
                natives.Call(kNativeStopAnimTask, pedHandle, activeDict_.c_str(), activeClip_.c_str(), -4.0f);
                activeDict_.clear();
                activeClip_.clear();
                isPlayingVanilla_ = false;
            }
            if (skeletonDriver_.ApplyPoseFrame(natives, pedHandle, actionClipId, actionClipName, actionSampleSec, actionWeight, deltaSec, actionTransDur)) {
                isPlayingVrcPose_ = true;
                U2RBurstCapture::Instance().NotePoseApplied();
                activeVrcPoseName_ = actionClipName;
                activeVrcPoseSec_ = actionSampleSec;
                return;
            }
        }

        if (isPlayingVrcPose_) {
            if (!gtaOverride && skeletonDriver_.TickFadeOut(deltaSec, animRuntime.GetActionFadeOutDuration())) {
                return;
            }
            skeletonDriver_.ClearActivePose();
            isPlayingVrcPose_ = false;
            activeVrcPoseName_.clear();
            activeVrcPoseSec_ = 0.0f;
        }

        // 2. Fallback to GTA V vanilla Story Mode animations for SDK3 proxy VRCEmote (1..8)
        GtaAnimClipMapping desiredAnim{};
        if (!gtaOverride) {
            desiredAnim = ResolveDesiredEmoteAnim(animRuntime);
        }

        const bool wantAnim = desiredAnim.animDict[0] != '\0' && desiredAnim.animClip[0] != '\0';
        if (!wantAnim) {
            if (isPlayingVanilla_ && !activeDict_.empty()) {
                natives.Call(kNativeStopAnimTask, pedHandle, activeDict_.c_str(), activeClip_.c_str(), -4.0f);
                natives.Call(kNativeClearPedTasks, pedHandle);
            }
            activeDict_.clear();
            activeClip_.clear();
            isPlayingVanilla_ = false;
            return;
        }

        const bool sameAnim = (activeDict_ == desiredAnim.animDict && activeClip_ == desiredAnim.animClip);
        const bool alreadyPlaying = sameAnim &&
            natives.CallInt(kNativeIsEntityPlayingAnim, pedHandle, desiredAnim.animDict, desiredAnim.animClip, 3) != 0;
        if (alreadyPlaying) {
            isPlayingVanilla_ = true;
            return;
        }

        natives.Call(kNativeRequestAnimDict, desiredAnim.animDict);
        if (natives.CallInt(kNativeHasAnimDictLoaded, desiredAnim.animDict) == 0) {
            return;
        }

        if (isPlayingVanilla_ && !sameAnim && !activeDict_.empty()) {
            natives.Call(kNativeStopAnimTask, pedHandle, activeDict_.c_str(), activeClip_.c_str(), -4.0f);
        }

        natives.Call(
            kNativeTaskPlayAnim,
            pedHandle,
            desiredAnim.animDict,
            desiredAnim.animClip,
            4.0f,
            -4.0f,
            -1,
            desiredAnim.animFlags,
            0.0f,
            false,
            false,
            false
        );
        activeDict_ = desiredAnim.animDict;
        activeClip_ = desiredAnim.animClip;
        isPlayingVanilla_ = true;
    }

    std::string DescribeDriverState() const {
        if (isPlayingVrcPose_ && !activeVrcPoseName_.empty()) {
            char timeBuf[32] = {};
            std::snprintf(timeBuf, sizeof(timeBuf), "%.2fs", activeVrcPoseSec_);
            return "vrc_pose=" + activeVrcPoseName_ + "@" + timeBuf;
        }
        if (!isPlayingVanilla_ || activeDict_.empty()) return "anim=idle";
        return "anim=" + activeDict_ + ":" + activeClip_;
    }

private:
    static constexpr uint64_t kNativePlayerId = 0x4F8644AF03D0E0D6ull;
    static constexpr uint64_t kNativePlayerPedId = 0xD80958FC74E988A6ull;
    static constexpr uint64_t kNativeEntityExists = 0x7239B21A38F536BAull;
    static constexpr uint64_t kNativeIsPedInVehicle = 0x997ABD671D25CA0Bull;
    static constexpr uint64_t kNativeIsPedRagdoll = 0x47E4E977581C5B55ull;
    static constexpr uint64_t kNativeIsPlayerAiming = 0x2E397FD2ECD37C87ull;
    static constexpr uint64_t kNativeIsPedInCombat = 0x4859F1FC66A6278Eull;
    static constexpr uint64_t kNativeIsPedSwimming = 0x9DE327631295B4C2ull;
    static constexpr uint64_t kNativeIsPedClimbing = 0x53E8CB4F48BFE623ull;
    static constexpr uint64_t kNativeRequestAnimDict = 0xD3BD40951412FEF6ull;
    static constexpr uint64_t kNativeHasAnimDictLoaded = 0xD031A9162D01088Cull;
    static constexpr uint64_t kNativeTaskPlayAnim = 0xEA47FE3719165B94ull;
    static constexpr uint64_t kNativeStopAnimTask = 0x97FF36A1D40EA00Aull;
    static constexpr uint64_t kNativeIsEntityPlayingAnim = 0x1F0B79228E461EC9ull;
    static constexpr uint64_t kNativeClearPedTasks = 0xE1EF3C1216AFF2CDull;

    void StopAllAnimations(VToonNativeInvoker& natives, int pedHandle) {
        skeletonDriver_.ClearActivePose();
        isPlayingVrcPose_ = false;
        activeVrcPoseName_.clear();
        activeVrcPoseSec_ = 0.0f;
        if (isPlayingVanilla_ && pedHandle != 0 && !activeDict_.empty()) {
            natives.Call(kNativeStopAnimTask, pedHandle, activeDict_.c_str(), activeClip_.c_str(), -4.0f);
        }
        activeDict_.clear();
        activeClip_.clear();
        isPlayingVanilla_ = false;
    }

public:
    // Where the drawn skeleton has these bones, in the ped's own space (x y z per tag): the autotest's pose log
    bool PedBonePositions(VToonNativeInvoker& natives, int ped, const std::vector<int>& boneTags, std::vector<float>& outXyz) {
        static constexpr uint64_t kGetPedBoneIndex = 0x3F428D08BE5AAE31ull;
        uint64_t objectMats = 0u, pedMatrix = 0u;
        uint32_t boneCount = 0u;
        if (!skeletonDriver_.LocatePedSkeleton(natives, ped, objectMats, pedMatrix, boneCount)) return false;
        outXyz.clear();
        for (int boneTag : boneTags) {
            const int boneIdx = natives.CallInt(kGetPedBoneIndex, ped, boneTag);
            AnimMat34 found{};
            if (boneIdx < 0 || static_cast<uint32_t>(boneIdx) >= boneCount ||
                !SafeAnimReadMat34(objectMats + static_cast<uint64_t>(boneIdx) * sizeof(AnimMat34), found)) {
                return false;
            }
            outXyz.insert(outXyz.end(), {found.col3[0], found.col3[1], found.col3[2]});
        }
        return true;
    }

private:
    // Where the cloth simulation reads the player's pose from (the render thread cannot call natives)
    void PublishClothPose(VToonNativeInvoker& natives) {
        static constexpr uint64_t kGetPedBoneIndex = 0x3F428D08BE5AAE31ull;
        static constexpr uint64_t kGetEntityModel = 0x9F47B058362C84B5ull;
        const int ped = natives.CallInt(kNativePlayerPedId);
        U2RClothPose pose;
        std::vector<uint32_t> tags;
        if (ped != 0 && natives.CallInt(kNativeEntityExists, ped) != 0) {
            pose.model = static_cast<uint32_t>(natives.CallInt(kGetEntityModel, ped));
            tags = U2RMorphRuntime::Instance().ClothBoneTags(pose.model);
        }
        if (tags.empty() || !skeletonDriver_.LocatePedSkeleton(natives, ped, pose.objectMats, pose.pedMatrix, pose.boneCount)) {
            U2RClothFrame::Instance().Clear();
            return;
        }
        if (ped != clothPed_ || pose.model != clothModel_) clothBones_.clear();
        clothPed_ = ped;
        clothModel_ = pose.model;
        for (uint32_t tag : tags) {
            if (!clothBones_.count(tag)) clothBones_[tag] = natives.CallInt(kGetPedBoneIndex, ped, static_cast<int>(tag));
        }
        pose.boneByTag = clothBones_;
        U2RClothFrame::Instance().Publish(pose);
    }

    // Generic VRChat SDK3 VRCEmote (1..8) -> GTA V Story Mode vanilla animations (fallback for proxy clips)
    static GtaAnimClipMapping ResolveDesiredEmoteAnim(const VToonAnimatorRuntime& animRuntime) {
        const int vrcEmote = static_cast<int>(std::llround(animRuntime.GetParamFloat("VRCEmote", 0.0f)));
        switch (vrcEmote) {
            case 1: return {"friends@frj@ig_1", "wave_a", 49};
            case 2: return {"amb@world_human_cheering@female_a", "base", 49};
            case 3: return {"gestures@f@standing@casual", "gesture_point", 49};
            case 4: return {"amb@world_human_cheering@female_b", "base", 1};
            case 5: return {"misschinese2_crystalmazemcs1_cs", "dance_loop_tao", 1};
            case 6: return {"gestures@f@standing@casual", "gesture_bring_it_on", 1};
            case 7: return {"amb@world_human_bum_standing@depressed@idle_a", "idle_a", 1};
            case 8: return {"timetable@tracy@sleep@", "idle_c", 1};
            default: break;
        }
        return {};
    }

    VToonAnimatorSkeleton skeletonDriver_;
    int clothPed_ = 0;
    uint32_t clothModel_ = 0u;
    std::unordered_map<uint32_t, int> clothBones_;
    std::string activeDict_;
    std::string activeClip_;
    bool isPlayingVanilla_ = false;
    bool isPlayingVrcPose_ = false;
    std::string activeVrcPoseName_;
    float activeVrcPoseSec_ = 0.0f;
};

}  // namespace gtav_vtoon
