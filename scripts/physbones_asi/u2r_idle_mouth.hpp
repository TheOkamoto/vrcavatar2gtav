#pragma once
/*
 * u2r_idle_mouth.hpp
 * ==================
 * Suppresses GTA V ambient idle jaw opening (`FACIAL_jaw` / `FACIAL_C_Jaw` / `FB_Jaw_000`)
 * while leaving scripted/ambient speech, mobile phone calls, and cutscenes untouched.
 */

#include "gtav_physbones_skeleton.hpp"

#include <cmath>
#include <cstdint>
#include <iomanip>
#include <set>
#include <sstream>

namespace gtav_physbones {

// Verified against D:\GTAV\ScriptHookV.dll
constexpr uint64_t kNativeCutsceneIsPlaying = 0xD3C2E180A40F031EULL;
constexpr uint64_t kNativeCutsceneIsActive = 0x991251AFC3981F84ULL;
constexpr uint64_t kNativeSpeechAnyPlaying = 0x729072355FA39EC9ULL;
constexpr uint64_t kNativeSpeechAmbientPlaying = 0x9072C8B49907BFADULL;
constexpr uint64_t kNativeSpeechScriptedPlaying = 0xCC9AA18DCC7084F4ULL;
constexpr uint64_t kNativePhoneCallOngoing = 0x7497D2CE2C30D24CULL;
constexpr uint64_t kNativeScriptedConvOngoing = 0x16754C556D2EDE3DULL;
constexpr int kFacialRootBoneTag = 65068;
constexpr int kFacialJawBoneTag = 2849;
constexpr int kFbJawBoneTag = 46240;

inline std::set<uint32_t> g_mouthLoggedModels;
inline std::set<uint32_t> g_mouthDiagModels;

inline bool CallMouthNative0(uint64_t nativeHash) {
    if (!g_shv.nativeInit || !g_shv.nativeCall) return false;
    g_shv.nativeInit(nativeHash);
    uint64_t* resultPtr = g_shv.nativeCall();
    return resultPtr && (static_cast<int>(resultPtr[0]) != 0);
}

inline bool CallMouthNative1(uint64_t nativeHash, int entityHandle) {
    if (!g_shv.nativeInit || !g_shv.nativePush64 || !g_shv.nativeCall || entityHandle <= 0) {
        return false;
    }
    g_shv.nativeInit(nativeHash);
    g_shv.nativePush64(PackArg(entityHandle));
    uint64_t* resultPtr = g_shv.nativeCall();
    return resultPtr && (static_cast<int>(resultPtr[0]) != 0);
}

constexpr uint64_t kNativeSetFacialIdleAnim = 0xFFC24B988B938B38ULL;    // (ped, animName, animDict)
constexpr uint64_t kNativeClearFacialIdleAnim = 0x726256CC1EEB182FULL;  // (ped)
/** Measured on the three protagonists: this mood never turns the jaw, most others turn it 0.5-2.5 degrees. */
constexpr const char* kClosedMouthMood = "mood_happy_1";

/**
 * The game turns the jaw again after the pose hook on part of the frames (its idle facial mood), over the locked rest
 * pose. While the lock holds, that mood is replaced by one that leaves the mouth shut; nullptr gives the game's back.
 */
inline void SetIdleFacialMood(int pedHandle, const char* mood) {
    if (!g_shv.nativeInit || !g_shv.nativePush64 || !g_shv.nativeCall || pedHandle <= 0 || !CallDoesEntityExist(pedHandle)) return;
    g_shv.nativeInit(mood ? kNativeSetFacialIdleAnim : kNativeClearFacialIdleAnim);
    g_shv.nativePush64(PackArg(pedHandle));
    if (mood) {
        g_shv.nativePush64(reinterpret_cast<uint64_t>(mood));
        g_shv.nativePush64(0ULL);  // no dictionary: the mood of the ped's own facial set
    }
    g_shv.nativeCall();
}

/** Give the ped the game's own idle face back (speech, cutscene, phone, or the option turned off). */
inline void ReleaseIdleFacialMood(TrackedPedSlot& slot) {
    if (slot.jawMoodMs == 0) return;
    slot.jawMoodMs = 0;
    SetIdleFacialMood(slot.pedHandle, nullptr);
}

/** Forget a tracked ped. Every slot reset goes through here, so no ped is left wearing the closed-mouth mood. */
inline void ResetTrackedSlot(TrackedPedSlot& slot) {
    ReleaseIdleFacialMood(slot);
    slot = TrackedPedSlot{};
}

/** Return true if a ped model hash has idle jaw suppression enabled via `[Mouth_*]` or `[General]`. */
inline bool ShouldSuppressIdleMouth(const PluginConfig& cfg, uint32_t pedModelHash) {
    for (const MouthProfile& mouthProf : cfg.mouthProfiles) {
        if (mouthProf.modelHash != 0U && mouthProf.modelHash == pedModelHash) {
            return mouthProf.disableIdleOpen;
        }
    }
    for (const MouthProfile& mouthProf : cfg.mouthProfiles) {
        if (mouthProf.modelHash == 0U) {
            return mouthProf.disableIdleOpen;
        }
    }
    return cfg.disableIdleMouthDefault;
}

/** Evaluate on ScriptMain fiber whether cutscenes, speech, or phone calls allow jaw animation. */
inline bool ShouldAllowMouthOpenForContext(int pedHandle, bool isPlayerPed) {
    if (CallMouthNative0(kNativeCutsceneIsPlaying) ||
        CallMouthNative0(kNativeCutsceneIsActive) ||
        CallMouthNative0(kNativeScriptedConvOngoing)) {
        return true;
    }
    if (isPlayerPed && CallMouthNative0(kNativePhoneCallOngoing)) {
        return true;
    }
    if (pedHandle > 0 && CallDoesEntityExist(pedHandle)) {
        if (CallMouthNative1(kNativeSpeechAnyPlaying, pedHandle) ||
            CallMouthNative1(kNativeSpeechAmbientPlaying, pedHandle) ||
            CallMouthNative1(kNativeSpeechScriptedPlaying, pedHandle)) {
            return true;
        }
    }
    return false;
}

/** Resolve vanilla jaw bone (`FACIAL_jaw`/`FACIAL_C_Jaw`/`FB_Jaw_000`) and `FACIAL_facialRoot`. */
inline void ResolveJawBoneIndices(int pedHandle, int& outJawIdx, int& outParentIdx) {
    outJawIdx = -1;
    outParentIdx = -1;
    if (pedHandle <= 0 || !CallDoesEntityExist(pedHandle)) return;

    int jawIdx = CallGetPedBoneIndex(pedHandle, kFacialJawBoneTag);
    if (jawIdx < 0) jawIdx = CallGetEntityBoneIndexByName(pedHandle, "FACIAL_jaw");
    if (jawIdx < 0) jawIdx = CallGetEntityBoneIndexByName(pedHandle, "FACIAL_C_Jaw");
    if (jawIdx < 0) jawIdx = CallGetPedBoneIndex(pedHandle, kFbJawBoneTag);
    if (jawIdx < 0) jawIdx = CallGetEntityBoneIndexByName(pedHandle, "FB_Jaw_000");
    if (jawIdx < 0) return;

    int parentIdx = CallGetPedBoneIndex(pedHandle, kFacialRootBoneTag);
    if (parentIdx < 0) parentIdx = CallGetEntityBoneIndexByName(pedHandle, "FACIAL_facialRoot");
    if (parentIdx < 0 || parentIdx == jawIdx) return;

    outJawIdx = jawIdx;
    outParentIdx = parentIdx;
}

/** Read rest-pose local matrix of the jaw from crSkeleton defaultTransforms or boneDataArray. */
inline bool SafeReadJawRestLocal(const ResolvedSkeleton& skel, int jawIdx, Mat34V& outRestLoc) {
    if (jawIdx < 0 || static_cast<uint32_t>(jawIdx) >= skel.numBones) return false;
    __try {
        if (skel.defaultTransforms != nullptr) {
            Mat34V cand = skel.defaultTransforms[jawIdx];
            if (IsValidMat34(cand)) {
                outRestLoc = cand;
                return true;
            }
        }
        if (skel.boneDataArray != nullptr && skel.boneDataRotOff >= 0) {
            const int boneTransOff = (skel.boneDataRotOff == 0) ? 0x10 : 0x00;
            const uint8_t* boneEntry =
                skel.boneDataArray + static_cast<size_t>(jawIdx) * skel.boneDataStride;
            const Quat rawRot = *reinterpret_cast<const Quat*>(boneEntry + skel.boneDataRotOff);
            const Vec3 rawTrans = *reinterpret_cast<const Vec3*>(boneEntry + boneTransOff);
            if (std::isfinite(rawRot.quat_x) && std::isfinite(rawRot.quat_y) &&
                std::isfinite(rawRot.quat_z) && std::isfinite(rawRot.quat_w) &&
                std::isfinite(rawTrans.coord_x) && std::isfinite(rawTrans.coord_y) &&
                std::isfinite(rawTrans.coord_z)) {
                const Quat normRot = QuatNorm(rawRot);
                const Mat34V cand = QuatTransToMat34(normRot, rawTrans);
                if (IsValidMat34(cand)) {
                    outRestLoc = cand;
                    return true;
                }
            }
        }
        return false;
    } __except (EXCEPTION_EXECUTE_HANDLER) {
        return false;
    }
}

/** Write ONLY local/object pose matrices so vanilla rest-pose buffers remain intact for speech. */
inline bool SafeWriteBoneMatricesOnly(
    ResolvedSkeleton& skel,
    int boneIdx,
    const Mat34V& localMat,
    const Mat34V& objectMat
) {
    if (boneIdx < 0 || static_cast<uint32_t>(boneIdx) >= skel.numBones) return false;
    __try {
        skel.localMatrices[boneIdx] = localMat;
        skel.objectMatrices[boneIdx] = objectMat;
        return true;
    } __except (EXCEPTION_EXECUTE_HANDLER) {
        return false;
    }
}

/** Lock jaw bone to its closed rest pose while idle, or release immediately for speech/cutscenes. */
inline void ApplyIdleMouthSuppression(
    TrackedPedSlot& slot,
    bool suppressIdleMouth,
    bool allowJawOpen,
    SyncSnapshot& outSnap
) {
    if (suppressIdleMouth && g_mouthDiagModels.insert(slot.modelHash).second) {
        Mat34V diagRest{};
        const bool diagRestOk = SafeReadJawRestLocal(slot.skel, slot.jawSkelIndex, diagRest);
        std::ostringstream diagOss;
        diagOss << "[MouthDiag] model=0x" << std::hex << slot.modelHash << std::dec
                << " jawIdx=" << slot.jawSkelIndex << " parentIdx=" << slot.jawParentSkelIndex
                << " numBones=" << slot.skel.numBones
                << " allowOpen=" << (allowJawOpen ? 1 : 0)
                << " restOk=" << (diagRestOk ? 1 : 0)
                << " cutPlay=" << (CallMouthNative0(kNativeCutsceneIsPlaying) ? 1 : 0)
                << " cutAct=" << (CallMouthNative0(kNativeCutsceneIsActive) ? 1 : 0)
                << " conv=" << (CallMouthNative0(kNativeScriptedConvOngoing) ? 1 : 0)
                << " phone=" << (CallMouthNative0(kNativePhoneCallOngoing) ? 1 : 0)
                << " anySp=" << (CallMouthNative1(kNativeSpeechAnyPlaying, slot.pedHandle) ? 1 : 0)
                << " ambSp=" << (CallMouthNative1(kNativeSpeechAmbientPlaying, slot.pedHandle) ? 1 : 0)
                << " scrSp=" << (CallMouthNative1(kNativeSpeechScriptedPlaying, slot.pedHandle) ? 1 : 0);
        WriteLog(diagOss.str());
    }
    if (!suppressIdleMouth || slot.jawSkelIndex < 0 || slot.jawParentSkelIndex < 0) {
        ReleaseIdleFacialMood(slot);
        slot.jawWasOpen = false;
        return;
    }
    if (static_cast<uint32_t>(slot.jawSkelIndex) >= slot.skel.numBones ||
        static_cast<uint32_t>(slot.jawParentSkelIndex) >= slot.skel.numBones) {
        return;
    }
    if (allowJawOpen) {
        ReleaseIdleFacialMood(slot);
        if (!slot.jawWasOpen) {
            slot.jawWasOpen = true;
            if (slot.jawLoggedActive) {
                std::ostringstream oss;
                oss << "[Mouth] Released jaw lock for speech/cutscene/phone model=0x"
                    << std::hex << slot.modelHash << std::dec;
                WriteLog(oss.str());
            }
        }
        return;
    }
    if (slot.jawWasOpen) {
        slot.jawWasOpen = false;
        if (slot.jawLoggedActive) {
            std::ostringstream oss;
            oss << "[Mouth] Re-locked idle jaw model=0x"
                << std::hex << slot.modelHash << std::dec;
            WriteLog(oss.str());
        }
    }

    // Again every second: the game puts its own mood back after tasks
    const ULONGLONG moodNow = GetTickCount64();
    if (moodNow - slot.jawMoodMs >= 1000u) {
        slot.jawMoodMs = moodNow;
        SetIdleFacialMood(slot.pedHandle, kClosedMouthMood);
    }

    Mat34V restLoc{};
    if (!SafeReadJawRestLocal(slot.skel, slot.jawSkelIndex, restLoc)) return;

    Mat34V parentObjMtx{};
    const bool haveAnimParent = TryReadVrcAnimParentObj(
        reinterpret_cast<uint64_t>(slot.skel.crSkeleton),
        slot.jawParentSkelIndex,
        parentObjMtx);
    if (!haveAnimParent &&
        !SafeReadMat34(
            reinterpret_cast<uint64_t>(slot.skel.objectMatrices) +
                static_cast<uint64_t>(slot.jawParentSkelIndex) * sizeof(Mat34V),
            parentObjMtx)) {
        return;
    }
    if (!IsValidMat34(parentObjMtx)) return;

    const Mat34V closedObjMat = MulMat34(parentObjMtx, restLoc);
    if (!IsValidMat34(closedObjMat)) return;

    SafeWriteBoneMatricesOnly(slot.skel, slot.jawSkelIndex, restLoc, closedObjMat);
    if (outSnap.count < kMaxSyncNodes) {
        outSnap.boneIdx[outSnap.count] = slot.jawSkelIndex;
        outSnap.parentBoneIdx[outSnap.count] = slot.jawParentSkelIndex;
        outSnap.writeDefault[outSnap.count] = 0;
        outSnap.localMat[outSnap.count] = restLoc;
        outSnap.simParentValid[outSnap.count] = 0;
        outSnap.count++;
    }

    slot.jawLoggedActive = true;
    if (g_mouthLoggedModels.insert(slot.modelHash).second) {
        std::ostringstream oss;
        oss << "[Mouth] Idle jaw lock active ped=0x" << std::hex
            << reinterpret_cast<uintptr_t>(slot.pedAddr)
            << " model=0x" << slot.modelHash << std::dec
            << " jawIdx=" << slot.jawSkelIndex
            << " parentIdx=" << slot.jawParentSkelIndex;
        WriteLog(oss.str());
    }
}

}  // namespace gtav_physbones
