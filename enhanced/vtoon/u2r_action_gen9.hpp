#pragma once
// The animations and emotes of the Expression Menu in the Enhanced (M3). This is the pose half of the Legacy's VToonAnimatorDriver (u2r_animator_driver.hpp), without the parts that need
// D3D11 (the burst capture, the Legacy's cloth pose): the runtime says which clip the Action layer plays, VToonAnimatorSkeleton (the Legacy's class, untouched, with its calibration of the
// A-pose to the Unity humanoid pose and its cross-fades) turns the clip into the avatar's bones, and the job hook of the game (u2r_pose_job_hook_gen9.hpp) writes them after the game's own pose.
// The driver yields to the game whenever the player drives, aims, fights, swims, climbs or ragdolls; clips with no pose payload (the proxy VRCEmote states) fall back to a vanilla animation.
#include <atomic>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <string>

#include "../../scripts/vtoon_asi/u2r/u2r_animator_runtime.hpp"
#include "../../scripts/vtoon_asi/u2r/u2r_animator_skeleton.hpp"
#include "u2r_pose_job_hook_gen9.hpp"

namespace u2r_action12 {


using gtav_vtoon::VToonAnimatorRuntime;
using gtav_vtoon::VToonAnimatorSkeleton;
using gtav_vtoon::VToonNativeInvoker;

struct VanillaEmote {
    const char* animDict = "";
    const char* animClip = "";
    int animFlags = 1;  // 1 = loop, 49 = upper body + loop + allow movement
};

class Driver {
public:
    // PhysBones writes the chains and the eyelids against the live matrices (see SetBridgeFromLiveMatrices): the Enhanced's hook writes the pose after the game's jobs
    Driver() { skeleton_.SetBridgeFromLiveMatrices(true); }

    // Once per tick of the host's script thread, after the runtime evaluated the layers.
    void Tick(VToonNativeInvoker& natives, float deltaSec, float gameTimeScale) {
        // while a VRChat pose drives the body it runs in real time, so its PhysBones must too
        skeleton_.SetGameTimeScale(playingPose_ ? 1.0f : gameTimeScale);
        if (!natives.IsBound()) return;
        VToonAnimatorRuntime& runtime = VToonAnimatorRuntime::Instance();
        if (!runtime.IsLoaded()) {
            // the ped is needed to stop a looping vanilla animation that was playing when the runtime went away
            StopAll(natives, playingVanilla_ ? natives.CallInt(kPlayerPedId) : 0);
            skeleton_.LoadPosePack("");  // forget the pose pack so a reload or another ped re-reads it
            return;
        }
        const int ped = natives.CallInt(kPlayerPedId);
        if (ped == 0 || natives.CallInt(kEntityExists, ped) == 0) {
            if (playingPose_ || playingVanilla_) StopAll(natives, 0);  // no pose may stay active for a ped that is gone
            return;
        }
        skeleton_.LoadPosePack(runtime.GetPosePackPath());

        // GTA V keeps the body whenever it needs full control of the ped
        const int playerId = natives.CallInt(kPlayerId);
        const bool gameOwnsBody = natives.CallInt(kIsPedInVehicle, ped, false) != 0 || natives.CallInt(kIsPedRagdoll, ped) != 0 || natives.CallInt(kIsPlayerAiming, playerId) != 0 ||
                                  natives.CallInt(kIsPedInCombat, ped, 0) != 0 || natives.CallInt(kIsPedSwimming, ped) != 0 || natives.CallInt(kIsPedClimbing, ped) != 0;

        // 1. the real VRChat humanoid clip (`VPOS1`) of the Action layer
        std::string clipId, clipName;
        float sampleSec = 0.0f, weight = 0.0f, transitionSec = 0.0f;
        if (!gameOwnsBody && runtime.GetActiveActionPose(clipId, clipName, sampleSec, weight, transitionSec) && skeleton_.HasPoseClip(clipId)) {
            if (playingVanilla_ && !activeDict_.empty()) {
                natives.Call(kStopAnimTask, ped, activeDict_.c_str(), activeClip_.c_str(), -4.0f);
                activeDict_.clear();
                activeClip_.clear();
                playingVanilla_ = false;
            }
            // without the hook of the pass the pose would be overwritten by the game's jobs a moment after it is written: no pose is better than a flicker
            if (u2r_pose_job::g_installed.load(std::memory_order_acquire) && gtav_vtoon::U2RPoseHook::Instance().Active() && skeleton_.ApplyPoseFrame(natives, ped, clipId, clipName, sampleSec, weight, deltaSec, transitionSec)) {
                playingPose_ = true;
                poseName_ = clipName;
                poseSec_ = sampleSec;
                return;
            }
        }
        if (playingPose_) {
            if (!gameOwnsBody && skeleton_.TickFadeOut(deltaSec, runtime.GetActionFadeOutDuration())) return;
            skeleton_.ClearActivePose();
            playingPose_ = false;
            poseName_.clear();
            poseSec_ = 0.0f;
        }

        // 2. a vanilla Story Mode animation for the proxy VRCEmote (1..8)
        VanillaEmote wanted{};
        if (!gameOwnsBody && vanillaFallback_.load(std::memory_order_relaxed)) wanted = ResolveVanillaEmote(runtime);
        if (wanted.animDict[0] == '\0' || wanted.animClip[0] == '\0') {
            if (playingVanilla_ && !activeDict_.empty()) {
                natives.Call(kStopAnimTask, ped, activeDict_.c_str(), activeClip_.c_str(), -4.0f);
                natives.Call(kClearPedTasks, ped);
            }
            activeDict_.clear();
            activeClip_.clear();
            playingVanilla_ = false;
            return;
        }
        const bool same = (activeDict_ == wanted.animDict && activeClip_ == wanted.animClip);
        if (same && natives.CallInt(kIsEntityPlayingAnim, ped, wanted.animDict, wanted.animClip, 3) != 0) {
            playingVanilla_ = true;
            return;
        }
        natives.Call(kRequestAnimDict, wanted.animDict);
        if (natives.CallInt(kHasAnimDictLoaded, wanted.animDict) == 0) return;
        if (playingVanilla_ && !same && !activeDict_.empty()) natives.Call(kStopAnimTask, ped, activeDict_.c_str(), activeClip_.c_str(), -4.0f);
        natives.Call(kTaskPlayAnim, ped, wanted.animDict, wanted.animClip, 4.0f, -4.0f, -1, wanted.animFlags, 0.0f, false, false, false);
        activeDict_ = wanted.animDict;
        activeClip_ = wanted.animClip;
        playingVanilla_ = true;
    }

    // The player's object matrices as the skeleton class finds them (the same crSkeleton that the pose is written on): where the hook of the pass looks for the player's job
    // when GTAVPhysBones.asi publishes no skeleton for this ped (it is off, or does not track the player's model).
    bool LocatePlayerMatrices(VToonNativeInvoker& natives, uint64_t& objectMatrices, uint32_t& boneCount) {
        const int ped = natives.CallInt(kPlayerPedId);
        uint64_t pedMatrix = 0u;
        return ped != 0 && natives.CallInt(kEntityExists, ped) != 0 && skeleton_.LocatePedSkeleton(natives, ped, objectMatrices, pedMatrix, boneCount);
    }

    // What the animation is doing, without the time inside the clip (the log says it when it changes).
    std::string State() const {
        if (playingPose_ && !poseName_.empty()) return "vrc_pose=" + poseName_;
        if (!playingVanilla_ || activeDict_.empty()) return "idle";
        return "vanilla=" + activeDict_ + ":" + activeClip_;
    }
    float PoseSeconds() const { return poseSec_; }
    // The animations of the game for the proxy emotes (VRCEmote 1..8) use natives that were never run in the Enhanced (an unknown hash closes the game): off until an in-game test proves them.
    void SetVanillaFallback(bool enabled) { vanillaFallback_.store(enabled, std::memory_order_relaxed); }
    bool PlayingPose() const { return playingPose_; }

private:
    static constexpr uint64_t kPlayerId = 0x4F8644AF03D0E0D6ull;
    static constexpr uint64_t kPlayerPedId = 0xD80958FC74E988A6ull;
    static constexpr uint64_t kEntityExists = 0x7239B21A38F536BAull;
    static constexpr uint64_t kIsPedInVehicle = 0x997ABD671D25CA0Bull;
    static constexpr uint64_t kIsPedRagdoll = 0x47E4E977581C5B55ull;
    static constexpr uint64_t kIsPlayerAiming = 0x2E397FD2ECD37C87ull;
    static constexpr uint64_t kIsPedInCombat = 0x4859F1FC66A6278Eull;
    static constexpr uint64_t kIsPedSwimming = 0x9DE327631295B4C2ull;
    static constexpr uint64_t kIsPedClimbing = 0x53E8CB4F48BFE623ull;
    static constexpr uint64_t kRequestAnimDict = 0xD3BD40951412FEF6ull;
    static constexpr uint64_t kHasAnimDictLoaded = 0xD031A9162D01088Cull;
    static constexpr uint64_t kTaskPlayAnim = 0xEA47FE3719165B94ull;
    static constexpr uint64_t kStopAnimTask = 0x97FF36A1D40EA00Aull;
    static constexpr uint64_t kIsEntityPlayingAnim = 0x1F0B79228E461EC9ull;
    static constexpr uint64_t kClearPedTasks = 0xE1EF3C1216AFF2CDull;

    void StopAll(VToonNativeInvoker& natives, int ped) {
        skeleton_.ClearActivePose();
        playingPose_ = false;
        poseName_.clear();
        poseSec_ = 0.0f;
        if (playingVanilla_ && ped != 0 && !activeDict_.empty()) natives.Call(kStopAnimTask, ped, activeDict_.c_str(), activeClip_.c_str(), -4.0f);
        activeDict_.clear();
        activeClip_.clear();
        playingVanilla_ = false;
    }

    // Generic VRChat SDK3 VRCEmote (1..8) to GTA V Story Mode animations (the Legacy's table: a fallback for clips with no pose)
    static VanillaEmote ResolveVanillaEmote(const VToonAnimatorRuntime& runtime) {
        const int emote = static_cast<int>(std::llround(runtime.GetParamFloat("VRCEmote", 0.0f)));
        switch (emote) {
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

    VToonAnimatorSkeleton skeleton_;
    std::string activeDict_, activeClip_, poseName_;
    std::atomic<bool> vanillaFallback_{false};
    bool playingVanilla_ = false;
    bool playingPose_ = false;
    float poseSec_ = 0.0f;
};

}  // namespace u2r_action12
