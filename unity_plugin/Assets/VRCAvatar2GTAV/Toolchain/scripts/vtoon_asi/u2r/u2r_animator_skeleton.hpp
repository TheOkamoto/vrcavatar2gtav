#pragma once
/*
 * u2r_animator_skeleton.hpp
 * ===========================
 * Real-time VRChat Humanoid `.anim` (`VPOS1`) skeletal pose player for GTA V.
 * Resolves the live ped's `rage::crSkeleton` + `crSkeletonData`, self-calibrates
 * A-pose -> Unity Humanoid T-pose, smoothly cross-fades pose transitions (0.25s),
 * and drives the body, fingers, arm rolls and toes while explicitly skipping PhysBones/Blink
 * bones (`GTAVPhysBones.ini`) so `GTAVPhysBones.asi` remains jitter-free.
 */

#include <mutex>
#include <windows.h>

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <string>
#include <vector>

#include "u2r_animator_apply.hpp"
#include "u2r_animator_bonedump.hpp"
#include "u2r_animator_pose_pack.hpp"
#include "u2r_pose_hook.hpp"
#include "../vtoon_native_call.hpp"

namespace gtav_vtoon {

inline bool IsAnimCanonicalPtr(uint64_t ptrVal) {
    return ptrVal > 0x10000ull && ptrVal < 0x00007FFFFFFFFFFFull && ((ptrVal & 0x7ull) == 0u);
}

inline bool SafeAnimReadU64(uint64_t memAddr, uint64_t& outVal) {
    if (memAddr <= 0x10000ull || memAddr >= 0x00007FFFFFFFFFFFull) return false;
    __try {
        outVal = *reinterpret_cast<const uint64_t*>(memAddr);
        return true;
    } __except (EXCEPTION_EXECUTE_HANDLER) {
        return false;
    }
}

inline bool SafeAnimReadU16(uint64_t memAddr, uint16_t& outVal) {
    if (memAddr <= 0x10000ull || memAddr >= 0x00007FFFFFFFFFFFull) return false;
    __try {
        outVal = *reinterpret_cast<const uint16_t*>(memAddr);
        return true;
    } __except (EXCEPTION_EXECUTE_HANDLER) {
        return false;
    }
}

inline bool SafeAnimReadI16Array(uint64_t memAddr, int16_t* dstBuf, uint32_t count) {
    if (memAddr <= 0x10000ull || memAddr >= 0x00007FFFFFFFFFFFull) return false;
    __try {
        std::memcpy(dstBuf, reinterpret_cast<const void*>(memAddr), static_cast<size_t>(count) * sizeof(int16_t));
        return true;
    } __except (EXCEPTION_EXECUTE_HANDLER) {
        return false;
    }
}

inline bool SafeAnimReadMat34(uint64_t memAddr, AnimMat34& outMat) {
    if (memAddr <= 0x10000ull || memAddr >= 0x00007FFFFFFFFFFFull) return false;
    __try {
        std::memcpy(&outMat, reinterpret_cast<const void*>(memAddr), sizeof(AnimMat34));
        return true;
    } __except (EXCEPTION_EXECUTE_HANDLER) {
        return false;
    }
}

inline bool IsValidAnimMat34(const AnimMat34& matIn) {
    for (int idx = 0; idx < 3; ++idx) {
        if (!std::isfinite(matIn.col0[idx]) || !std::isfinite(matIn.col1[idx]) ||
            !std::isfinite(matIn.col2[idx]) || !std::isfinite(matIn.col3[idx])) {
            return false;
        }
    }
    const float len0 = AnimVecLen({matIn.col0[0], matIn.col0[1], matIn.col0[2]});
    const float len1 = AnimVecLen({matIn.col1[0], matIn.col1[1], matIn.col1[2]});
    const float len2 = AnimVecLen({matIn.col2[0], matIn.col2[1], matIn.col2[2]});
    return len0 > 0.7f && len0 < 1.3f && len1 > 0.7f && len1 < 1.3f && len2 > 0.7f && len2 < 1.3f;
}

class VToonAnimatorSkeleton {
public:
    static constexpr float kAnimTransitionSec = 0.25f;

    VToonAnimatorSkeleton() {
        InitializeCriticalSection(&syncLock_);
        physBoneTags_ = LoadPhysBoneTagsFromIni(ResolvePhysBonesIniPath());
    }

    ~VToonAnimatorSkeleton() {
        Shutdown();
        // A worker that outlived the wait below still uses the lock: leaking one lock beats a crash on unload
        if (!workerLeaked_) DeleteCriticalSection(&syncLock_);
    }

    bool LoadPosePack(const std::string& poseBinPath) {
        // Same path: keep the previous result. A pack that failed to load must not be re-read from disk every
        // frame (the driver passes an empty path while the runtime is unloaded, which forgets the path)
        if (poseBinPath == loadedPosePath_) return posePack_.IsLoaded();
        loadedPosePath_ = poseBinPath;
        if (poseBinPath.empty()) {
            posePack_.Clear();
            return false;
        }
        return posePack_.LoadFile(poseBinPath);
    }

    bool HasPoseClip(const std::string& clipId) const {
        return posePack_.HasClip(clipId);
    }

    bool IsPoseActive() const {
        return sharedSync_.active;
    }

    // Installed from the first frame, not only once a pose plays: GTAVPhysBones.asi writes its chains from the
    // same hook, and without it the chains flicker while they race the game
    void EnsurePoseHook() {
        U2RPoseHook::Instance().EnsureInstalled(&VToonAnimatorSkeleton::ApplyFromHook, this);
    }

    void SetGameTimeScale(float timeScaleVal) {
        sharedPoseWriter_.PublishTimeScale(timeScaleVal);
    }

    // The Enhanced poses the ped in jobs on other threads and writes the body pose after the last of them. PhysBones writes its chains and eyelids against the matrices published here;
    // the smooth copy built on the script thread differs from the live ones by centimetres (the bones between the core bones keep their rest pose there), and then the chains and the
    // eyelids come away from the head. With this on, what is published is the live object matrices, copied every time the body pose is written. The Legacy leaves it off.
    void SetBridgeFromLiveMatrices(bool enabled) {
        bridgeFromLive_ = enabled;
    }

    void ClearActivePose() {
        EnterCriticalSection(&syncLock_);
        sharedSync_.active = false;
        gameCache_.Reset();
        sharedPoseWriter_.Clear();  // under the lock: the hook publishes under it too (two writers of the seqLock would tear a read)
        LeaveCriticalSection(&syncLock_);
        activeClipName_.clear();
        lastClipId_.clear();
        hasLastPose_ = false;
        isFadingOut_ = false;
        fadeOutElapsed_ = 0.0f;
        fadeOutDuration_ = 0.0f;
        transElapsedSec_ = 0.0f;
        transDurationSec_ = 0.0f;
        entryFrom_ = 0.0f;
        entryElapsed_ = 0.0f;
        entryDuration_ = 0.0f;
        lastWeight_ = 0.0f;
    }

    void Shutdown() {
        ClearActivePose();
        sharedPoseWriter_.Close();
        U2RPoseHook::Instance().Detach(this);
        InterlockedExchange(&stopWorker_, 1);
        if (workerThread_) {
            if (WaitForSingleObject(workerThread_, 2000) == WAIT_TIMEOUT) workerLeaked_ = true;
            CloseHandle(workerThread_);
            workerThread_ = nullptr;
        }
    }

    bool ApplyPoseFrame(
        VToonNativeInvoker& natives,
        int pedHandle,
        const std::string& clipId,
        const std::string& clipName,
        float sampleSec,
        float blendWeight,
        float deltaSec,
        float unityTransDurSec
    ) {
        if (!posePack_.IsLoaded() || clipId.empty() || blendWeight <= 0.01f) {
            ClearActivePose();
            return false;
        }
        if (!EnsurePedSkeletonResolved(natives, pedHandle)) {
            ClearActivePose();
            return false;
        }
        AnimVec3 unityRootDelta{};
        AnimQuat unityBoneQuats[kAnimPoseSlotCount];
        uint32_t boneMask = 0u;
        if (!posePack_.SampleClip(clipId, sampleSec, unityRootDelta, unityBoneQuats, boneMask)) {
            ClearActivePose();
            return false;
        }

        const float clampedDt = (std::max)(0.0f, (std::min)(0.1f, deltaSec));
        const float reqTransDur = (std::max)(0.0f, unityTransDurSec);
        // coming from the game's pose (or back from a fade out) the weight ramps up; between clips the poses cross-fade
        if (!hasLastPose_ || isFadingOut_) {
            entryFrom_ = hasLastPose_ ? lastWeight_ : 0.0f;
            entryElapsed_ = 0.0f;
            entryDuration_ = reqTransDur;
        }
        isFadingOut_ = false;
        fadeOutElapsed_ = 0.0f;
        if (!hasLastPose_) {
            transElapsedSec_ = 0.0f;
            transDurationSec_ = 0.0f;
            lastClipId_ = clipId;
        } else if (clipId != lastClipId_) {
            fromRootDelta_ = lastRootDelta_;
            for (int slotIdx = 0; slotIdx < kAnimPoseSlotCount; ++slotIdx) {
                fromBoneQuats_[slotIdx] = lastBoneQuats_[slotIdx];
            }
            transElapsedSec_ = 0.0f;
            transDurationSec_ = reqTransDur;
            lastClipId_ = clipId;
        }
        float entryMix = 1.0f;
        if (entryDuration_ > 1e-4f) {
            entryElapsed_ = (std::min)(entryDuration_, entryElapsed_ + clampedDt);
            const float rawEntry = entryElapsed_ / entryDuration_;
            entryMix = rawEntry * rawEntry * (3.0f - 2.0f * rawEntry);
        }
        lastWeight_ = entryFrom_ + (blendWeight - entryFrom_) * entryMix;

        float smoothMix = 1.0f;
        if (transDurationSec_ > 1e-4f) {
            transElapsedSec_ = (std::min)(transDurationSec_, transElapsedSec_ + clampedDt);
            const float rawMix = transElapsedSec_ / transDurationSec_;
            smoothMix = rawMix * rawMix * (3.0f - 2.0f * rawMix);
        }

        AnimVec3 blendedRoot = unityRootDelta;
        AnimQuat blendedQuats[kAnimPoseSlotCount];
        if (smoothMix < 0.999f) {
            blendedRoot = AnimVecLerp(fromRootDelta_, unityRootDelta, smoothMix);
            for (int slotIdx = 0; slotIdx < kAnimPoseSlotCount; ++slotIdx) {
                blendedQuats[slotIdx] = AnimQuatNlerp(fromBoneQuats_[slotIdx], unityBoneQuats[slotIdx], smoothMix);
            }
        } else {
            for (int slotIdx = 0; slotIdx < kAnimPoseSlotCount; ++slotIdx) {
                blendedQuats[slotIdx] = unityBoneQuats[slotIdx];
            }
        }

        lastRootDelta_ = blendedRoot;
        for (int slotIdx = 0; slotIdx < kAnimPoseSlotCount; ++slotIdx) {
            lastBoneQuats_[slotIdx] = blendedQuats[slotIdx];
        }
        hasLastPose_ = true;
        dumpClipName_ = clipName;
        dumpSampleSec_ = sampleSec;

        if (!PushPoseToSkeleton(blendedRoot, blendedQuats, lastWeight_)) {
            return false;
        }
        activeClipName_ = clipName;
        return true;
    }

    bool TickFadeOut(float deltaSec, float unityFadeOutSec) {
        if (!hasLastPose_ || resolvedCrSkel_ == 0u || unityFadeOutSec <= 1e-4f) {
            ClearActivePose();
            return false;
        }
        if (!isFadingOut_) {
            isFadingOut_ = true;
            fadeOutElapsed_ = 0.0f;
            fadeOutDuration_ = unityFadeOutSec;
            fadeOutFrom_ = lastWeight_;  // the Animator may have taken the weight most of the way down already
        }
        fadeOutElapsed_ += (std::max)(0.0f, (std::min)(0.1f, deltaSec));
        if (fadeOutElapsed_ >= fadeOutDuration_) {
            ClearActivePose();
            return false;
        }
        const float rawFade = 1.0f - (fadeOutElapsed_ / fadeOutDuration_);
        lastWeight_ = fadeOutFrom_ * rawFade * rawFade * (3.0f - 2.0f * rawFade);
        return PushPoseToSkeleton(lastRootDelta_, lastBoneQuats_, lastWeight_);
    }

    // The live ped's matrix arrays, for readers outside the pose player (u2r_cloth_runtime.hpp)
    bool LocatePedSkeleton(VToonNativeInvoker& natives, int pedHandle, uint64_t& objectMats, uint64_t& pedMatrix,
                           uint32_t& boneCount) {
        if (!EnsurePedSkeletonResolved(natives, pedHandle)) return false;
        objectMats = resolvedObjectPtr_;
        boneCount = resolvedNumBones_;
        return SafeAnimReadU64(resolvedCrSkel_ + 0x08u, pedMatrix);
    }

    std::string DescribeActivePose() const {
        if (!sharedSync_.active || activeClipName_.empty()) return "";
        return "vrc_pose=" + activeClipName_;
    }

private:
    static constexpr uint64_t kNativeGetPedBoneIndex = 0x3F428D08BE5AAE31ull;
    static constexpr uint64_t kNativeGetEntityCoords = 0x3FEF770D40960D5Aull;
    static constexpr uint64_t kNativeGetPedBoneCoords = 0x17C07FC640E86B4Eull;

    using GetScriptHandleBaseFn = uint8_t* (*)(int);

    static uint8_t* ResolvePedBaseAddress(int pedHandle) {
        static GetScriptHandleBaseFn resolveFn = nullptr;
        static bool triedResolve = false;
        if (!triedResolve) {
            triedResolve = true;
            HMODULE shvMod = GetModuleHandleA("ScriptHookV.dll");
            if (shvMod) {
                resolveFn = reinterpret_cast<GetScriptHandleBaseFn>(
                    GetProcAddress(shvMod, "?getScriptHandleBaseAddress@@YAPEAEH@Z"));
            }
        }
        return resolveFn ? resolveFn(pedHandle) : nullptr;
    }

    bool PushPoseToSkeleton(
        const AnimVec3& unityRootDelta,
        const AnimQuat unityBoneQuats[kAnimPoseSlotCount],
        float poseWeight
    ) {
        AnimMat34 rootObjMat{};
        if (!SafeAnimReadMat34(resolvedLocalPtr_, rootObjMat) || !IsValidAnimMat34(rootObjMat)) {
            resolvedPedAddr_ = 0u;
            ClearActivePose();
            return false;
        }

        AnimQuat animAccObj[kAnimPoseSlotCount];
        AnimQuat targetObjQuat[kAnimPoseSlotCount];
        AnimMat34 outCoreLocals[kU2RMaxPoseEntries];
        int outCoreIndices[kU2RMaxPoseEntries];
        AnimQuat slotLocalQuat[kAnimPoseSlotCount] = {};
        int outCoreCount = 0;
        int anchorCount = 0;
        int anchorEntry[2] = {};
        AnimVec3 anchorBase[2] = {};
        AnimQuat anchorTurn[2] = {};
        AnimVec3 anchorTravel{};

        for (int slotIdx = 0; slotIdx < kAnimPoseSlotCount; ++slotIdx) {
            const int boneIdx = coreSkelIdx_[slotIdx];
            const int16_t parSlot = posePack_.ParentSlot(slotIdx);
            // a slot the clip does not animate is identity here: the bone follows its parent as in the bind pose
            const AnimQuat gtaDelta = UnityQuatToGtaObj(unityBoneQuats[slotIdx]);
            animAccObj[slotIdx] = (parSlot < 0) ? gtaDelta : AnimQuatMul(animAccObj[parSlot], gtaDelta);
            const AnimQuat tposeObj = AnimQuatMul(tposeDeltaObj_[slotIdx], restObjQuat_[slotIdx]);
            targetObjQuat[slotIdx] = AnimQuatMul(animAccObj[slotIdx], tposeObj);

            if (boneIdx < 0 || static_cast<uint32_t>(boneIdx) >= resolvedNumBones_) continue;

            const AnimQuat liveRootQ = AnimQuatFromMat34(rootObjMat);
            AnimQuat parentTargetObj = liveRootQ;
            if (parSlot >= 0) {
                parentTargetObj = targetObjQuat[parSlot];
                const int actualParentIdx = hasParentIndices_ ? parentIndices_[boneIdx] : -1;
                if (actualParentIdx >= 0 && actualParentIdx != coreSkelIdx_[parSlot]) {
                    if (actualParentIdx == spineRootSkelIdx_) {
                        parentTargetObj = AnimQuatMul(animAccObj[0], spineRootRestObjQuat_);
                    } else {
                        const AnimQuat interRestDelta = AnimQuatMul(AnimQuatConj(restObjQuat_[parSlot]), restInterParentObj_[slotIdx]);
                        parentTargetObj = AnimQuatMul(targetObjQuat[parSlot], interRestDelta);
                    }
                }
            }
            const AnimQuat localQuat = AnimQuatNorm(AnimQuatMul(AnimQuatConj(parentTargetObj), targetObjQuat[slotIdx]));
            slotLocalQuat[slotIdx] = localQuat;
            AnimVec3 localPos = restLocalPos_[slotIdx];
            if (slotIdx == 0) {
                // where the body stands: applied to the root bone (u2r_animator_apply.hpp), not to the hips
                anchorTravel = AnimVecScale(AnimVecAdd(
                    AnimVecAdd(AnimVecScale(pedRight_, unityRootDelta.posX), AnimVecScale(pedUp_, unityRootDelta.posY)),
                    AnimVecScale(pedFwd_, unityRootDelta.posZ)), hipsHeight_);
                if (spineRootSkelIdx_ >= 0 && static_cast<uint32_t>(spineRootSkelIdx_) < resolvedNumBones_) {
                    const AnimQuat srTargetObj = AnimQuatMul(animAccObj[0], spineRootRestObjQuat_);
                    const AnimQuat srLocalQ = AnimQuatNorm(AnimQuatMul(AnimQuatConj(liveRootQ), srTargetObj));
                    anchorEntry[anchorCount] = outCoreCount;
                    anchorBase[anchorCount] = spineRootRestLocalPos_;
                    anchorTurn[anchorCount++] = srTargetObj;
                    outCoreIndices[outCoreCount] = spineRootSkelIdx_;
                    outCoreLocals[outCoreCount] = AnimMatFromQuatPos(srLocalQ, spineRootRestLocalPos_);
                    ++outCoreCount;
                }
                anchorEntry[anchorCount] = outCoreCount;
                anchorBase[anchorCount] = restLocalPos_[0];
                anchorTurn[anchorCount++] = targetObjQuat[0];
            }
            outCoreIndices[outCoreCount] = boneIdx;
            outCoreLocals[outCoreCount] = AnimMatFromQuatPos(localQuat, localPos);
            ++outCoreCount;
        }
        AppendHeldBones(slotLocalQuat, outCoreIndices, outCoreLocals, outCoreCount);

        EnsureWorkerStarted();
        EnterCriticalSection(&syncLock_);
        sharedSync_.active = (outCoreCount > 0);
        sharedSync_.anchorCount = anchorCount;
        for (int idx = 0; idx < anchorCount; ++idx) {
            sharedSync_.anchorEntry[idx] = anchorEntry[idx];
            sharedSync_.anchorBase[idx] = anchorBase[idx];
            sharedSync_.anchorTurn[idx] = anchorTurn[idx];
        }
        sharedSync_.anchorTravel = anchorTravel;
        sharedSync_.poseWeight = poseWeight;
        sharedSync_.anchorRootRest = rootRestObjMat_;
        sharedSync_.crSkeleton = resolvedCrSkel_;
        sharedSync_.skelDataPtr = resolvedSkelData_;
        sharedSync_.localMatPtr = resolvedLocalPtr_;
        sharedSync_.objectMatPtr = resolvedObjectPtr_;
        sharedSync_.numBones = resolvedNumBones_;
        sharedSync_.coreCount = outCoreCount;
        for (int idx = 0; idx < outCoreCount; ++idx) {
            sharedSync_.coreSkelIdx[idx] = outCoreIndices[idx];
            sharedSync_.coreLocalMat[idx] = outCoreLocals[idx];
        }
        sharedSync_.hasParentIndices = hasParentIndices_;
        sharedSync_.recomputeSkippedBones = bridgeFromLive_;  // the Enhanced (see SetBridgeFromLiveMatrices): the bones nothing animates follow their parent too
        if (hasParentIndices_) {
            const uint32_t copyCnt = (std::min)(resolvedNumBones_, static_cast<uint32_t>(kAnimMaxSkelBones));
            std::memcpy(sharedSync_.parentIndices, parentIndices_, static_cast<size_t>(copyCnt) * sizeof(int16_t));
            std::memcpy(sharedSync_.skipBone, skipBone_, static_cast<size_t>(copyCnt));
        }
        // THE POSE IS WRITTEN HERE, ON THE THREAD OF THE SCRIPT, IN THE ENHANCED TOO (and again by the hook, after the last job of the game). Do NOT take this write out for the Enhanced.
        // Why it looks removable: the Enhanced poses the ped in jobs on other threads, so this write can land in the middle of a job and tear the pose for a frame. An audit (27/12/2026,
        // round 2) asked for it to go, leaving the hook (ApplyFromHook) as the only writer. It was tried, and it broke the game: the avatar trembled in all three (Shinano, Miltina,
        // Airi), the PhysBones chains glitched and the Airi's face deformed in the dances (no eyes, a twisted mouth, a stretched body). With the write back, the same frame of the same dance is normal.
        // Why it must stay: GTAVPhysBones.asi ticks on a thread of the script and READS THE SKELETON MEMORY there. Without the pose in that memory at that moment it computes the chains and
        // the face parts (eyelids, mouth, constraints) against the game's own idle pose; the hook writes the real pose afterwards, but the chains were already computed against the wrong one.
        // TWO things came off together in that attempt: this write into the memory AND the publication of the live bridge from this thread (PublishLiveBridge, below). It was never isolated which
        // of the two weighed more (the solver of PhysBones reads the bridge first and the memory when the bridge does not serve): NEITHER may leave the thread of the script.
        // The hook's write is the one that reaches the screen; this one is the one PhysBones sees. If the race must be closed for real, the replacement has to keep the posed matrices in the
        // skeleton memory when PhysBones ticks, and has to be proven in game with the three avatars (tools\handoff\enhanced\roda_todos*.bat, medir_tremida.py, and the face of the Airi in
        // Bling-Bang-Bang-Born) BEFORE it is committed: no test of the code and no audit can see this failure. Note: the [PERF] "parent bone refused as reset" counter of GTAVPhysBones.log
        // does not tell a good build from a bad one (its first window is high in every session), look at the image.
        const bool applied = SafeApplyAnimSyncState(sharedSync_, gameCache_);

        // Build RAGE-free smooth object matrices so GTAVPhysBones.asi never sees idle-vs-dance jitter
        if (hasParentIndices_ && outCoreCount > 0) {
            const uint32_t limBones = (std::min)(resolvedNumBones_, static_cast<uint32_t>(kAnimMaxSkelBones));
            if (bridgeFromLive_) {
                if (applied) PublishLiveBridge();  // the live matrices go out as they are: the smooth copy below is the Legacy's, and here it would only be thrown away
            } else {
                AnimMat34 smoothLoc[kAnimMaxSkelBones];
                AnimMat34 smoothObj[kAnimMaxSkelBones];
                smoothLoc[0] = gameCache_.rootHeld ? gameCache_.rootWritten : rootObjMat;
                for (uint32_t boneIdx = 1u; boneIdx < limBones; ++boneIdx) {
                    smoothLoc[boneIdx] = restAllLocal_[boneIdx];
                }
                for (int idx = 0; idx < outCoreCount; ++idx) {
                    const int boneIdx = outCoreIndices[idx];
                    if (boneIdx >= 0 && static_cast<uint32_t>(boneIdx) < limBones) {
                        smoothLoc[boneIdx] = gameCache_.boneIdx[idx] == boneIdx ? gameCache_.written[idx] : outCoreLocals[idx];
                    }
                }
                smoothObj[0] = smoothLoc[0];
                for (uint32_t boneIdx = 1u; boneIdx < limBones; ++boneIdx) {
                    const int16_t parIdx = parentIndices_[boneIdx];
                    smoothObj[boneIdx] = (parIdx >= 0 && static_cast<uint32_t>(parIdx) < boneIdx)
                        ? AnimMulMat34(smoothObj[parIdx], smoothLoc[boneIdx])
                        : smoothLoc[boneIdx];
                }
                sharedPoseWriter_.Publish(resolvedCrSkel_, limBones, skipBone_, smoothObj);
            }
        }
        LeaveCriticalSection(&syncLock_);

        dumpWeight_ = poseWeight;
        VToonBoneDump::Instance().Record(
            resolvedObjectPtr_, resolvedNumBones_, coreSkelIdx_, skipBone_, parentIndices_, hasParentIndices_,
            dumpClipName_, dumpSampleSec_, dumpWeight_, resolvedCrSkel_);
        return true;
    }

    // Arm roll bones take half the twist of the next joint; toes stay as in the bind pose (no clip data)
    void AppendHeldBones(const AnimQuat slotLocalQuat[kAnimPoseSlotCount], int* outIndices, AnimMat34* outLocals,
                         int& outCount) const {
        static constexpr int kSourceSlot[kU2RHeldBoneCount] = {9, 13, 10, 14, -1, -1};
        for (int held = 0; held < kU2RHeldBoneCount; ++held) {
            const int boneIdx = heldSkelIdx_[held];
            if (boneIdx <= 0 || static_cast<uint32_t>(boneIdx) >= resolvedNumBones_) continue;
            AnimMat34 target = restAllLocal_[boneIdx];
            const int slotIdx = kSourceSlot[held];
            const int sourceBone = slotIdx >= 0 ? coreSkelIdx_[slotIdx] : -1;
            if (sourceBone > 0 && static_cast<uint32_t>(sourceBone) < resolvedNumBones_) {
                const AnimQuat rollQuat = U2RRollLocalQuat(slotLocalQuat[slotIdx], AnimQuatFromMat34(restAllLocal_[sourceBone]),
                    restLocalPos_[slotIdx], AnimQuatFromMat34(target), 0.5f);
                target = AnimMatFromQuatPos(rollQuat, {target.col3[0], target.col3[1], target.col3[2]});
            }
            outIndices[outCount] = boneIdx;
            outLocals[outCount] = target;
            ++outCount;
        }
    }

    AnimQuat UnityQuatToGtaObj(const AnimQuat& unityQ) const {
        const AnimQuat normQ = AnimQuatNorm(unityQ);
        const float sinHalf = std::sqrt(normQ.quatX * normQ.quatX + normQ.quatY * normQ.quatY + normQ.quatZ * normQ.quatZ);
        if (sinHalf < 1e-5f) return {0.0f, 0.0f, 0.0f, 1.0f};
        const float unityAng = 2.0f * std::atan2(sinHalf, normQ.quatW);
        const float invSin = 1.0f / sinHalf;
        const AnimVec3 gtaAxis = AnimVecAdd(
            AnimVecAdd(AnimVecScale(pedRight_, normQ.quatX * invSin), AnimVecScale(pedUp_, normQ.quatY * invSin)),
            AnimVecScale(pedFwd_, normQ.quatZ * invSin));
        return AnimQuatAxisAngle(gtaAxis, -unityAng);
    }

    // Right after the game's last pose pass of the frame (u2r_pose_hook.hpp)
    // (The hook is NOT the only writer of the pose in the Enhanced: PushPoseToSkeleton writes it on the thread of the script too, on purpose. Read the comment there before changing either.)
    static void ApplyFromHook(void* paramPtr) {
        VToonAnimatorSkeleton* selfInst = reinterpret_cast<VToonAnimatorSkeleton*>(paramPtr);
        EnterCriticalSection(&selfInst->syncLock_);
        if (selfInst->sharedSync_.active) {
            const bool applied = SafeApplyAnimSyncState(selfInst->sharedSync_, selfInst->gameCache_);
            if (applied && selfInst->bridgeFromLive_) selfInst->PublishLiveBridge();  // a refused apply (the skeleton went away) publishes nothing
        }
        LeaveCriticalSection(&selfInst->syncLock_);
    }

    // The live object matrices as the bridge for PhysBones (syncLock_ is held)
    // Everything comes from sharedSync_: the hook runs on a job thread and the script thread rewrites resolvedXxx_ and skipBone_ without the lock when the ped changes
    void PublishLiveBridge() {
        if (!sharedSync_.hasParentIndices || sharedSync_.objectMatPtr == 0u || sharedSync_.crSkeleton == 0u) return;
        const uint32_t limBones = (std::min)(sharedSync_.numBones, static_cast<uint32_t>(kAnimMaxSkelBones));
        __try {
            std::memcpy(liveBridge_, reinterpret_cast<const void*>(sharedSync_.objectMatPtr), static_cast<size_t>(limBones) * sizeof(AnimMat34));
        } __except (EXCEPTION_EXECUTE_HANDLER) {
            return;
        }
        sharedPoseWriter_.Publish(sharedSync_.crSkeleton, limBones, sharedSync_.skipBone, liveBridge_);
    }

    void EnsureWorkerStarted() {
        EnsurePoseHook();
        if (workerThread_) return;
        InterlockedExchange(&stopWorker_, 0);
        workerThread_ = CreateThread(nullptr, 0, &VToonAnimatorSkeleton::WorkerProc, this, 0, nullptr);
    }

    static DWORD WINAPI WorkerProc(LPVOID paramPtr) {
        VToonAnimatorSkeleton* selfInst = reinterpret_cast<VToonAnimatorSkeleton*>(paramPtr);
        while (InterlockedCompareExchange(&selfInst->stopWorker_, 0, 0) == 0) {
            // fallback for game builds without the hook: racing the game makes the avatar tremble
            if (!U2RPoseHook::Instance().Active() && !U2RPoseHook::Instance().UsesExternalHook()) {
                EnterCriticalSection(&selfInst->syncLock_);
                if (selfInst->sharedSync_.active) {
                    SafeApplyAnimSyncState(selfInst->sharedSync_, selfInst->gameCache_);
                }
                LeaveCriticalSection(&selfInst->syncLock_);
            }
            Sleep(1);
        }
        return 0;
    }

    bool ValidateCrSkeletonCandidate(
        uint64_t pedBase,
        uint64_t candSkel,
        int headIdx,
        const AnimVec3& expEntPos,
        const AnimVec3& expHeadWorld
    ) {
        if (!IsAnimCanonicalPtr(candSkel)) return false;
        uint16_t numBones16 = 0u;
        if (!SafeAnimReadU16(candSkel + 0x20, numBones16)) return false;
        if (numBones16 <= static_cast<uint16_t>(headIdx) || numBones16 > kAnimMaxSkelBones) return false;
        uint64_t skelData = 0u, entMtxPtr = 0u, arr1Ptr = 0u, arr2Ptr = 0u;
        if (!SafeAnimReadU64(candSkel + 0x00, skelData) ||
            !SafeAnimReadU64(candSkel + 0x08, entMtxPtr) ||
            !SafeAnimReadU64(candSkel + 0x10, arr1Ptr) ||
            !SafeAnimReadU64(candSkel + 0x18, arr2Ptr)) {
            return false;
        }
        if (!IsAnimCanonicalPtr(skelData) || !IsAnimCanonicalPtr(arr1Ptr) ||
            !IsAnimCanonicalPtr(arr2Ptr) || arr1Ptr == arr2Ptr) {
            return false;
        }
        AnimMat34 entMat{};
        if (!IsAnimCanonicalPtr(entMtxPtr) || !SafeAnimReadMat34(entMtxPtr, entMat) || !IsValidAnimMat34(entMat)) {
            if (!SafeAnimReadMat34(pedBase + 0x60, entMat) || !IsValidAnimMat34(entMat)) return false;
        }
        const AnimVec3 entOrig{entMat.col3[0], entMat.col3[1], entMat.col3[2]};
        if (AnimVecLen(AnimVecSub(entOrig, expEntPos)) > 2.0f) return false;

        auto checkOrder = [&](uint64_t objPtr) -> bool {
            AnimMat34 headObj{};
            if (!SafeAnimReadMat34(objPtr + static_cast<uint64_t>(headIdx) * sizeof(AnimMat34), headObj) ||
                !IsValidAnimMat34(headObj)) {
                return false;
            }
            const AnimVec3 headW = AnimTransformPoint(entMat, {headObj.col3[0], headObj.col3[1], headObj.col3[2]});
            return AnimVecLen(AnimVecSub(headW, expHeadWorld)) < 0.75f;
        };

        if (checkOrder(arr2Ptr)) {
            resolvedCrSkel_ = candSkel;
            resolvedSkelData_ = skelData;
            resolvedLocalPtr_ = arr1Ptr;
            resolvedObjectPtr_ = arr2Ptr;
            resolvedNumBones_ = numBones16;
            return true;
        }
        if (checkOrder(arr1Ptr)) {
            resolvedCrSkel_ = candSkel;
            resolvedSkelData_ = skelData;
            resolvedLocalPtr_ = arr2Ptr;
            resolvedObjectPtr_ = arr1Ptr;
            resolvedNumBones_ = numBones16;
            return true;
        }
        return false;
    }

    void BuildPhysBoneSkipMask(VToonNativeInvoker& natives, int pedHandle) {
        std::memset(skipBone_, 0, sizeof(skipBone_));
        if (physBoneTags_.empty()) {
            physBoneTags_ = LoadPhysBoneTagsFromIni(ResolvePhysBonesIniPath());
        }
        const uint32_t limBones = (std::min)(resolvedNumBones_, static_cast<uint32_t>(kAnimMaxSkelBones));
        for (int boneTag : physBoneTags_) {
            const int boneIdx = natives.CallInt(kNativeGetPedBoneIndex, pedHandle, boneTag);
            if (boneIdx > 0 && static_cast<uint32_t>(boneIdx) < limBones) {
                skipBone_[boneIdx] = 1u;
            }
        }
        // Protect body and finger bones from ever being skipped
        for (int slotIdx = 0; slotIdx < kAnimPoseSlotCount; ++slotIdx) {
            const int coreIdx = coreSkelIdx_[slotIdx];
            if (coreIdx >= 0 && static_cast<uint32_t>(coreIdx) < limBones) {
                skipBone_[coreIdx] = 0u;
            }
        }
        if (spineRootSkelIdx_ >= 0 && static_cast<uint32_t>(spineRootSkelIdx_) < limBones) {
            skipBone_[spineRootSkelIdx_] = 0u;
        }
        for (const int heldIdx : heldSkelIdx_) {
            if (heldIdx > 0 && static_cast<uint32_t>(heldIdx) < limBones) skipBone_[heldIdx] = 0u;
        }
        // Propagate skip flag to all descendants of PhysBones/Blink bones
        if (hasParentIndices_) {
            for (uint32_t boneIdx = 1u; boneIdx < limBones; ++boneIdx) {
                const int16_t parIdx = parentIndices_[boneIdx];
                if (parIdx > 0 && static_cast<uint32_t>(parIdx) < boneIdx && skipBone_[parIdx] != 0u) {
                    skipBone_[boneIdx] = 1u;
                }
            }
        }
    }

    void ProbeSkeletonDataAndCalibrate(VToonNativeInvoker& natives, int pedHandle) {
        hasParentIndices_ = false;
        uint64_t defTransPtr = 0u;
        const int headIdx = coreSkelIdx_[6];
        const int neckIdx = coreSkelIdx_[5];
        const int leftUpperIdx = coreSkelIdx_[8];
        const int leftForeIdx = coreSkelIdx_[9];
        const int rightUpperIdx = coreSkelIdx_[12];
        const int rightForeIdx = coreSkelIdx_[13];

        AnimMat34 curHeadLoc{}, curForeLoc{};
        const bool haveRefs = (headIdx >= 0 && leftForeIdx >= 0 &&
            SafeAnimReadMat34(resolvedLocalPtr_ + static_cast<uint64_t>(headIdx) * sizeof(AnimMat34), curHeadLoc) &&
            SafeAnimReadMat34(resolvedLocalPtr_ + static_cast<uint64_t>(leftForeIdx) * sizeof(AnimMat34), curForeLoc));
        const AnimVec3 expHeadPos{curHeadLoc.col3[0], curHeadLoc.col3[1], curHeadLoc.col3[2]};
        const AnimVec3 expForePos{curForeLoc.col3[0], curForeLoc.col3[1], curForeLoc.col3[2]};

        for (int offByte = 0x08; offByte <= 0x80; offByte += 8) {
            uint64_t candPtr = 0u;
            if (!SafeAnimReadU64(resolvedSkelData_ + static_cast<uint64_t>(offByte), candPtr) || !IsAnimCanonicalPtr(candPtr)) {
                continue;
            }
            if (candPtr == resolvedLocalPtr_ || candPtr == resolvedObjectPtr_) continue;

            if (!hasParentIndices_) {
                int16_t candPar[kAnimMaxSkelBones] = {};
                if (SafeAnimReadI16Array(candPtr, candPar, resolvedNumBones_) && candPar[0] == -1) {
                    const bool matchHead = (headIdx >= 0 && neckIdx >= 0 && candPar[headIdx] == neckIdx);
                    const bool matchLeft = (leftForeIdx >= 0 && leftUpperIdx >= 0 && candPar[leftForeIdx] == leftUpperIdx);
                    const bool matchRight = (rightForeIdx >= 0 && rightUpperIdx >= 0 && candPar[rightForeIdx] == rightUpperIdx);
                    if (matchHead && matchLeft && matchRight) {
                        std::memcpy(parentIndices_, candPar, static_cast<size_t>(resolvedNumBones_) * sizeof(int16_t));
                        hasParentIndices_ = true;
                        continue;
                    }
                }
            }
            if (defTransPtr == 0u && haveRefs) {
                AnimMat34 matH{}, matF{};
                if (SafeAnimReadMat34(candPtr + static_cast<uint64_t>(headIdx) * sizeof(AnimMat34), matH) &&
                    SafeAnimReadMat34(candPtr + static_cast<uint64_t>(leftForeIdx) * sizeof(AnimMat34), matF) &&
                    IsValidAnimMat34(matH) && IsValidAnimMat34(matF)) {
                    const AnimVec3 posH{matH.col3[0], matH.col3[1], matH.col3[2]};
                    const AnimVec3 posF{matF.col3[0], matF.col3[1], matF.col3[2]};
                    if (AnimVecLen(AnimVecSub(posH, expHeadPos)) < 0.02f &&
                        AnimVecLen(AnimVecSub(posF, expForePos)) < 0.02f) {
                        defTransPtr = candPtr;
                    }
                }
            }
        }

        BuildPhysBoneSkipMask(natives, pedHandle);

        const uint64_t restSourcePtr = (defTransPtr != 0u) ? defTransPtr : resolvedLocalPtr_;
        std::vector<AnimMat34> allRestLoc(resolvedNumBones_);
        std::vector<AnimMat34> allRestObj(resolvedNumBones_);
        for (uint32_t boneIdx = 0u; boneIdx < resolvedNumBones_; ++boneIdx) {
            if (!SafeAnimReadMat34(restSourcePtr + static_cast<uint64_t>(boneIdx) * sizeof(AnimMat34), allRestLoc[boneIdx])) {
                allRestLoc[boneIdx] = AnimMat34{};
            }
            if (boneIdx == 0u) {
                // The root's live pose is wherever the game's idle left it: calibrating from that turned and shifted every
                // avatar pose by a different amount on each run. The game's clips move the root around no rotation (its
                // default transform carries a half turn the live skeleton does not use) at the default position
                AnimMat34 liveRoot{};
                SafeAnimReadMat34(resolvedLocalPtr_, liveRoot);
                const AnimMat34& restRoot = IsValidAnimMat34(allRestLoc[0]) ? allRestLoc[0] : liveRoot;
                allRestLoc[0] = AnimMatFromQuatPos({0.0f, 0.0f, 0.0f, 1.0f}, {restRoot.col3[0], restRoot.col3[1], restRoot.col3[2]});
            }
            if (boneIdx < static_cast<uint32_t>(kAnimMaxSkelBones)) {
                restAllLocal_[boneIdx] = allRestLoc[boneIdx];
            }
            if (boneIdx == 0u || !hasParentIndices_) {
                allRestObj[boneIdx] = allRestLoc[boneIdx];
            } else {
                const int16_t parIdx = parentIndices_[boneIdx];
                allRestObj[boneIdx] = (parIdx >= 0 && static_cast<uint32_t>(parIdx) < boneIdx)
                    ? AnimMulMat34(allRestObj[parIdx], allRestLoc[boneIdx])
                    : allRestLoc[boneIdx];
            }
        }
        rootRestObjMat_ = allRestObj[0];
        if (spineRootSkelIdx_ >= 0 && static_cast<uint32_t>(spineRootSkelIdx_) < resolvedNumBones_) {
            const AnimMat34& srLoc = allRestLoc[spineRootSkelIdx_];
            spineRootRestLocalPos_ = {srLoc.col3[0], srLoc.col3[1], srLoc.col3[2]};
            spineRootRestObjQuat_ = AnimQuatFromMat34(allRestObj[spineRootSkelIdx_]);
        } else {
            spineRootRestLocalPos_ = {};
            spineRootRestObjQuat_ = {0.0f, 0.0f, 0.0f, 1.0f};
        }
        if (!hasParentIndices_) {
            for (uint32_t boneIdx = 0u; boneIdx < resolvedNumBones_; ++boneIdx) {
                SafeAnimReadMat34(resolvedObjectPtr_ + static_cast<uint64_t>(boneIdx) * sizeof(AnimMat34), allRestObj[boneIdx]);
            }
        }

        AnimVec3 restObjPos[kAnimPoseSlotCount];
        for (int slotIdx = 0; slotIdx < kAnimPoseSlotCount; ++slotIdx) {
            const int boneIdx = coreSkelIdx_[slotIdx];
            if (boneIdx >= 0 && static_cast<uint32_t>(boneIdx) < resolvedNumBones_) {
                restLocalPos_[slotIdx] = {allRestLoc[boneIdx].col3[0], allRestLoc[boneIdx].col3[1], allRestLoc[boneIdx].col3[2]};
                restObjQuat_[slotIdx] = AnimQuatFromMat34(allRestObj[boneIdx]);
                restObjPos[slotIdx] = {allRestObj[boneIdx].col3[0], allRestObj[boneIdx].col3[1], allRestObj[boneIdx].col3[2]};
                restInterParentObj_[slotIdx] = (hasParentIndices_ && parentIndices_[boneIdx] >= 0 &&
                                                static_cast<uint32_t>(parentIndices_[boneIdx]) < resolvedNumBones_)
                    ? AnimQuatFromMat34(allRestObj[parentIndices_[boneIdx]])
                    : AnimQuat{0.0f, 0.0f, 0.0f, 1.0f};
            } else {
                restLocalPos_[slotIdx] = {};
                restObjQuat_[slotIdx] = {0.0f, 0.0f, 0.0f, 1.0f};
                restObjPos[slotIdx] = {};
                restInterParentObj_[slotIdx] = {0.0f, 0.0f, 0.0f, 1.0f};
            }
            tposeDeltaObj_[slotIdx] = {0.0f, 0.0f, 0.0f, 1.0f};
        }

        pedUp_ = AnimVecNorm(AnimVecSub(restObjPos[6], restObjPos[0]));
        pedLeft_ = AnimVecNorm(AnimVecSub(restObjPos[8], restObjPos[12]));
        pedRight_ = AnimVecScale(pedLeft_, -1.0f);
        pedFwd_ = AnimVecNorm(AnimVecCross(pedLeft_, pedUp_));
        // pose packs give the hips travel as a share of the hips height; the ankle stands about 8 cm above the floor
        const AnimVec3 ankleToHips = AnimVecSub(restObjPos[0], restObjPos[17]);
        const float legSpan = ankleToHips.posX * pedUp_.posX + ankleToHips.posY * pedUp_.posY + ankleToHips.posZ * pedUp_.posZ;
        hipsHeight_ = (std::max)(0.3f, (std::min)(1.5f, legSpan + 0.08f));

        auto calibrateLimb = [&](int boneSlot, int childSlot, const AnimVec3& tposeDir) {
            if (coreSkelIdx_[boneSlot] >= 0 && coreSkelIdx_[childSlot] >= 0) {
                const AnimVec3 restDir = AnimVecSub(restObjPos[childSlot], restObjPos[boneSlot]);
                if (AnimVecLen(restDir) > 0.03f) {
                    tposeDeltaObj_[boneSlot] = AnimQuatFromTo(restDir, tposeDir);
                }
            }
        };
        const AnimVec3 pedDown = AnimVecScale(pedUp_, -1.0f);
        calibrateLimb(8, 9, pedLeft_);
        calibrateLimb(9, 10, pedLeft_);
        tposeDeltaObj_[10] = tposeDeltaObj_[9];
        calibrateLimb(12, 13, pedRight_);
        calibrateLimb(13, 14, pedRight_);
        tposeDeltaObj_[14] = tposeDeltaObj_[13];
        calibrateLimb(15, 16, pedDown);
        calibrateLimb(16, 17, pedDown);
        calibrateLimb(18, 19, pedDown);
        calibrateLimb(19, 20, pedDown);
        // the converter turns the whole arm to the A-pose in one piece, so each finger undoes it like its hand does
        for (int slotIdx = kAnimCoreBoneCount; slotIdx < kAnimPoseSlotCount; ++slotIdx) {
            tposeDeltaObj_[slotIdx] = tposeDeltaObj_[(slotIdx < kAnimCoreBoneCount + 15) ? 10 : 14];
        }
    }

    // A ped whose skeleton cannot be found is retried once a second, not on every frame: the search reads a lot of memory
    // and calls a dozen natives, which stalled the script thread each time.
    bool EnsurePedSkeletonResolved(VToonNativeInvoker& natives, int pedHandle) {
        uint8_t* pedPtr = ResolvePedBaseAddress(pedHandle);
        if (!pedPtr) return false;
        const uint64_t pedBase = reinterpret_cast<uint64_t>(pedPtr);
        const ULONGLONG nowTick = GetTickCount64();
        if (pedBase == failedPedAddr_ && nowTick - failedTick_ < 1000u) return false;
        if (TryResolvePedSkeleton(natives, pedHandle, pedBase)) {
            failedPedAddr_ = 0u;
            return true;
        }
        failedPedAddr_ = pedBase;
        failedTick_ = nowTick;
        return false;
    }

    bool TryResolvePedSkeleton(VToonNativeInvoker& natives, int pedHandle, uint64_t pedBase) {
        if (pedBase == resolvedPedAddr_ && resolvedCrSkel_ != 0u) {
            uint64_t curData = 0u;
            uint16_t curCount = 0u;
            if (SafeAnimReadU64(resolvedCrSkel_, curData) && SafeAnimReadU16(resolvedCrSkel_ + 0x20, curCount) &&
                curData == resolvedSkelData_ && curCount == resolvedNumBones_) {
                return true;
            }
        }
        resolvedPedAddr_ = 0u;
        resolvedCrSkel_ = 0u;

        for (int slotIdx = 0; slotIdx < kAnimPoseSlotCount; ++slotIdx) {
            const int boneTag = static_cast<int>(posePack_.BoneTag(slotIdx));
            coreSkelIdx_[slotIdx] = (boneTag != 0) ? natives.CallInt(kNativeGetPedBoneIndex, pedHandle, boneTag) : -1;
        }
        spineRootSkelIdx_ = natives.CallInt(kNativeGetPedBoneIndex, pedHandle, 57597);
        // arm rolls, forearm rolls (left, right) and toes, in the order of AppendHeldBones
        static constexpr int kHeldTags[kU2RHeldBoneCount] = {5232, 37119, 61007, 43810, 2108, 20781};
        for (int held = 0; held < kU2RHeldBoneCount; ++held) {
            heldSkelIdx_[held] = natives.CallInt(kNativeGetPedBoneIndex, pedHandle, kHeldTags[held]);
        }
        const int headIdx = coreSkelIdx_[6];
        if (headIdx < 0) return false;

        const VToonNativeVec3 entRaw = natives.CallVec3(kNativeGetEntityCoords, pedHandle, true);
        const VToonNativeVec3 headRaw = natives.CallVec3(kNativeGetPedBoneCoords, pedHandle, 31086, 0.0f, 0.0f, 0.0f);
        const AnimVec3 expEnt{entRaw.posX, entRaw.posY, entRaw.posZ};
        const AnimVec3 expHead{headRaw.posX, headRaw.posY, headRaw.posZ};

        static const int kHop1List[] = {0x50, 0x30, 0x178, 0x180, 0x48, 0x20, 0x28, 0x38, 0x40, 0x170, 0x188, 0x190};
        for (int off1 : kHop1List) {
            uint64_t ptr1 = 0u;
            if (!SafeAnimReadU64(pedBase + static_cast<uint64_t>(off1), ptr1) || !IsAnimCanonicalPtr(ptr1)) continue;
            if (ValidateCrSkeletonCandidate(pedBase, ptr1, headIdx, expEnt, expHead)) {
                resolvedPedAddr_ = pedBase;
                ProbeSkeletonDataAndCalibrate(natives, pedHandle);
                return true;
            }
            for (int off2 = 0x00; off2 <= 0x1C0; off2 += 8) {
                uint64_t ptr2 = 0u;
                if (!SafeAnimReadU64(ptr1 + static_cast<uint64_t>(off2), ptr2) || !IsAnimCanonicalPtr(ptr2)) continue;
                if (ValidateCrSkeletonCandidate(pedBase, ptr2, headIdx, expEnt, expHead)) {
                    resolvedPedAddr_ = pedBase;
                    ProbeSkeletonDataAndCalibrate(natives, pedHandle);
                    return true;
                }
                if (off2 <= 0x90) {
                    for (int off3 = 0x00; off3 <= 0x80; off3 += 8) {
                        uint64_t ptr3 = 0u;
                        if (!SafeAnimReadU64(ptr2 + static_cast<uint64_t>(off3), ptr3) || !IsAnimCanonicalPtr(ptr3)) continue;
                        if (ValidateCrSkeletonCandidate(pedBase, ptr3, headIdx, expEnt, expHead)) {
                            resolvedPedAddr_ = pedBase;
                            ProbeSkeletonDataAndCalibrate(natives, pedHandle);
                            return true;
                        }
                    }
                }
            }
        }
        return false;
    }

    VposClipPackReader posePack_;
    VToonAnimPoseSharedWriter sharedPoseWriter_;
    std::string loadedPosePath_;
    std::string activeClipName_;
    std::vector<int> physBoneTags_;
    CRITICAL_SECTION syncLock_{};
    AnimSkelSyncState sharedSync_{};
    U2RGamePoseCache gameCache_;
    HANDLE workerThread_ = nullptr;
    volatile LONG stopWorker_ = 0;
    bool bridgeFromLive_ = false;
    AnimMat34 liveBridge_[kAnimMaxSkelBones];
    bool workerLeaked_ = false;  // the worker did not stop in time: its lock must stay alive

    uint64_t resolvedPedAddr_ = 0u;
    uint64_t failedPedAddr_ = 0u;  // last ped whose skeleton search failed, and when
    ULONGLONG failedTick_ = 0u;
    uint64_t resolvedCrSkel_ = 0u;
    uint64_t resolvedSkelData_ = 0u;
    uint64_t resolvedLocalPtr_ = 0u;
    uint64_t resolvedObjectPtr_ = 0u;
    uint32_t resolvedNumBones_ = 0u;
    int coreSkelIdx_[kAnimPoseSlotCount] = {};
    int spineRootSkelIdx_ = -1;
    int heldSkelIdx_[kU2RHeldBoneCount] = {};
    AnimVec3 spineRootRestLocalPos_{};
    AnimQuat spineRootRestObjQuat_{};
    AnimMat34 rootRestObjMat_{};
    bool hasParentIndices_ = false;
    int16_t parentIndices_[kAnimMaxSkelBones] = {};
    uint8_t skipBone_[kAnimMaxSkelBones] = {};
    AnimMat34 restAllLocal_[kAnimMaxSkelBones] = {};

    std::string dumpClipName_;
    float dumpSampleSec_ = 0.0f;
    float dumpWeight_ = 0.0f;
    bool hasLastPose_ = false;
    bool isFadingOut_ = false;
    float fadeOutElapsed_ = 0.0f;
    float fadeOutDuration_ = 0.0f;
    float transElapsedSec_ = 0.0f;
    float transDurationSec_ = 0.0f;
    std::string lastClipId_;
    AnimVec3 fromRootDelta_{};
    AnimQuat fromBoneQuats_[kAnimPoseSlotCount] = {};
    AnimVec3 lastRootDelta_{};
    AnimQuat lastBoneQuats_[kAnimPoseSlotCount] = {};
    float entryFrom_ = 0.0f;
    float entryElapsed_ = 0.0f;
    float entryDuration_ = 0.0f;
    float lastWeight_ = 0.0f;
    float fadeOutFrom_ = 0.0f;

    AnimVec3 restLocalPos_[kAnimPoseSlotCount] = {};
    AnimQuat restObjQuat_[kAnimPoseSlotCount] = {};
    AnimQuat restInterParentObj_[kAnimPoseSlotCount] = {};
    AnimQuat tposeDeltaObj_[kAnimPoseSlotCount] = {};
    AnimVec3 pedLeft_{1.0f, 0.0f, 0.0f};
    AnimVec3 pedRight_{-1.0f, 0.0f, 0.0f};
    AnimVec3 pedUp_{0.0f, 0.0f, 1.0f};
    AnimVec3 pedFwd_{0.0f, -1.0f, 0.0f};
    float hipsHeight_ = 1.0f;
};

}  // namespace gtav_vtoon
