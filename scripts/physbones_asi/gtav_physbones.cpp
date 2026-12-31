/*
 * gtav_physbones.cpp
 * ==================
 * Layer 5 (ScriptHookV Entrypoint & Multi-Ped Scheduler): Discovers eligible
 * protagonists, story NPCs, and street pedestrians in the GTA V world,
 * resolves per-ped custom PhysBone / Blink bone indices, hot-reloads
 * `GTAVPhysBones.ini`, drives per-frame physics & blink solving, and publishes
 * snapshots to the sub-frame worker thread.
 *
 * Layered C++ Architecture:
 *   - Layer 1 (`gtav_physbones_math.hpp`):     constants, ScriptHookV API, math
 *   - Layer 2 (`gtav_physbones_config.hpp`):   structs, logging, INI parser
 *   - Layer 3 (`gtav_physbones_skeleton.hpp`): SEH guards, RAGE crSkeleton, sync
 *   - Layer 4 (`gtav_physbones_solver.hpp`):   Verlet + Advanced stiffness & blink
 *   - Layer 5 (`gtav_physbones.cpp`):          world ped scanner & DllMain fiber
 */

#include "gtav_physbones_solver.hpp"
#include "gtav_physbones_viewpoint.hpp"
#include "u2r_constraints.hpp"
#include "u2r_idle_mouth.hpp"
#include "u2r_skeleton_share.hpp"

// The block the cloth of VToonTrace.asi (Enhanced) reads the skeleton of the player ped from (see where it is published): at file scope so a frame without the player can
// clear it. It reads nothing back and changes nothing in this plugin; a build with no reader just writes 48 bytes.
static u2r_share::Share g_skeletonShare;
static bool g_skeletonShareTried = false;
static bool g_skeletonPublished = false;  // something is published and has to be cleared when the player ped is gone
static void ClearSkeletonShare() {
    if (!g_skeletonPublished) return;
    g_skeletonShare.Clear(GetTickCount64());
    g_skeletonPublished = false;
}

#include <atomic>
#include <sstream>
#include <string>
#include <unordered_map>
#include <vector>

namespace gtav_physbones {

// ---------------------------------------------------------------------------
// Per-Ped Bone Index Resolution & World Candidate Discovery
// ---------------------------------------------------------------------------
/** Resolve skeleton bone indices for all active chains and blink profiles on `ped`. */
bool ResolveChainBoneIndices(
    int ped,
    uint32_t pedModelHash,
    std::vector<PhysBoneChain>& chains,
    std::vector<BlinkProfile>& blinkProfiles,
    ProbeRefBone& outRefA,
    ProbeRefBone& outRefB
) {
    bool changed = false;
    ProbeRefBone nextRefA{};
    ProbeRefBone nextRefB{};
    std::vector<ProbeRefBone> modelRootRefs;
    std::vector<ProbeRefBone> modelAllRefs;
    std::vector<ProbeRefBone> wildcardRootRefs;
    std::vector<ProbeRefBone> wildcardAllRefs;

    for (size_t chain_idx = 0; chain_idx < chains.size(); ++chain_idx) {
        PhysBoneChain& chain_ref = chains[chain_idx];
        int nextParent = CallGetPedBoneIndex(ped, chain_ref.parentBoneTag);
        if (nextParent != chain_ref.parentSkelIndex) {
            changed = true;
            chain_ref.parentSkelIndex = nextParent;
        }
        for (ColliderCfg& collider_cfg : chain_ref.colliders) {
            const int resolvedCollider = CallGetPedBoneIndex(ped, collider_cfg.boneTag);
            if (resolvedCollider != collider_cfg.skelIndex) {
                changed = true;
                collider_cfg.skelIndex = resolvedCollider;
            }
        }
        bool isModelMatch = (pedModelHash != 0U && chain_ref.modelHash == pedModelHash);
        for (size_t node_idx = 0; node_idx < chain_ref.bones.size(); ++node_idx) {
            BoneNodeCfg& bone_node = chain_ref.bones[node_idx];
            int resolved = CallGetPedBoneIndex(ped, bone_node.tag);
            if (resolved < 0 && !bone_node.name.empty()) {
                resolved = CallGetEntityBoneIndexByName(ped, bone_node.name.c_str());
            }
            if (resolved != bone_node.skelIndex) {
                changed = true;
                bone_node.skelIndex = resolved;
            }
            if (resolved >= 0) {
                ProbeRefBone candidate{resolved, bone_node.localPos};
                if (isModelMatch) {
                    if (node_idx == 0) modelRootRefs.push_back(candidate);
                    modelAllRefs.push_back(candidate);
                } else {
                    if (node_idx == 0) wildcardRootRefs.push_back(candidate);
                    wildcardAllRefs.push_back(candidate);
                }
            }
        }
    }

    for (BlinkProfile& blink_prof : blinkProfiles) {
        for (BlinkBoneNode& bone_node : blink_prof.bones) {
            int resolved = CallGetPedBoneIndex(ped, bone_node.tag);
            if (resolved < 0 && !bone_node.name.empty()) {
                resolved = CallGetEntityBoneIndexByName(ped, bone_node.name.c_str());
            }
            int resolvedParent = CallGetPedBoneIndex(ped, bone_node.parentTag);
            if (resolvedParent < 0) {
                if (bone_node.parentTag == 65068) {
                    resolvedParent = CallGetEntityBoneIndexByName(ped, "FACIAL_facialRoot");
                } else {
                    for (const BlinkBoneNode& candidate : blink_prof.bones) {
                        if (candidate.tag == bone_node.parentTag && !candidate.name.empty()) {
                            resolvedParent =
                                CallGetEntityBoneIndexByName(ped, candidate.name.c_str());
                            break;
                        }
                    }
                }
            }
            if (resolved != bone_node.skelIndex || resolvedParent != bone_node.parentSkelIndex) {
                changed = true;
                bone_node.skelIndex = resolved;
                bone_node.parentSkelIndex = resolvedParent;
            }
        }
    }

    const std::vector<ProbeRefBone>& refSource =
        (modelRootRefs.size() >= 2) ? modelRootRefs :
        (modelAllRefs.size() >= 2) ? modelAllRefs :
        (wildcardRootRefs.size() >= 2) ? wildcardRootRefs :
        (!modelAllRefs.empty()) ? modelAllRefs : wildcardAllRefs;
    if (!refSource.empty()) {
        nextRefA = refSource[0];
        for (size_t idx = 1; idx < refSource.size(); ++idx) {
            if (refSource[idx].skelIndex != nextRefA.skelIndex) {
                nextRefB = refSource[idx];
                break;
            }
        }
    }
    if (outRefA.skelIndex != nextRefA.skelIndex || outRefB.skelIndex != nextRefB.skelIndex) {
        changed = true;
    }
    outRefA = nextRefA;
    outRefB = nextRefB;
    return changed;
}

void LogBoneIndexChange(const TrackedPedSlot& slot) {
    std::ostringstream oss;
    oss << "[INFO] Bone indices changed ped=0x"
        << std::hex << reinterpret_cast<uintptr_t>(slot.pedAddr)
        << " model=0x" << slot.modelHash << std::dec;
    int activeCount = 0;
    for (const auto& chain_ref : slot.chains) {
        if (chain_ref.parentSkelIndex < 0 || chain_ref.bones.empty() ||
            chain_ref.bones[0].skelIndex < 0) {
            continue;
        }
        ++activeCount;
        oss << " | " << chain_ref.name << " parent=" << chain_ref.parentSkelIndex << " nodes=[";
        for (size_t idx = 0; idx < chain_ref.bones.size(); ++idx) {
            if (idx > 0) oss << ",";
            oss << chain_ref.bones[idx].skelIndex;
        }
        oss << "]";
    }
    oss << " (active=" << activeCount << "/" << slot.chains.size() << ")";
    const BlinkProfile* blink_prof =
        FindMatchingBlinkProfile(slot.blinkProfiles, slot.modelHash);
    if (blink_prof != nullptr) {
        oss << " | Blink(" << blink_prof->model << ",max=" << blink_prof->maxBlink << ") nodes=[";
        for (size_t idx = 0; idx < blink_prof->bones.size(); ++idx) {
            if (idx > 0) oss << ",";
            oss << blink_prof->bones[idx].skelIndex
                << "(p=" << blink_prof->bones[idx].parentSkelIndex << ")";
        }
        oss << "]";
    } else {
        oss << " | Blink=none(profiles=" << slot.blinkProfiles.size() << ")";
    }
    WriteLog(oss.str());
}

/** Check whether `ped` carries at least one configured PhysBone or Blink bone. */
bool HasCustomChainBones(int ped, uint32_t pedModelHash, bool& outHasHead) {
    outHasHead = false;
    if (FindViewProfile(pedModelHash) != nullptr) {  // an avatar with a viewpoint is tracked even without chains
        outHasHead = CallGetPedBoneIndex(ped, kSkelHeadTag) >= 0;
        return outHasHead;
    }
    if (g_cfg.chains.empty() && g_cfg.blinkProfiles.empty() && g_cfg.constraints.empty() &&
        !ShouldSuppressIdleMouth(g_cfg, pedModelHash)) {
        return false;
    }
    if (CallGetPedBoneIndex(ped, kSkelHeadTag) < 0) return false;
    outHasHead = true;
    for (const auto& chain_ref : g_cfg.chains) {
        if (chain_ref.modelHash != 0U && chain_ref.modelHash != pedModelHash) continue;
        if (chain_ref.bones.empty()) continue;
        int rootTag = chain_ref.bones[0].tag;
        if (rootTag != 0) {
            if (CallGetPedBoneIndex(ped, rootTag) >= 0) {
                return true;
            }
        } else if (!chain_ref.bones[0].name.empty()) {
            if (CallGetEntityBoneIndexByName(ped, chain_ref.bones[0].name.c_str()) >= 0) {
                return true;
            }
        }
    }
    const BlinkProfile* blink_prof =
        FindMatchingBlinkProfile(g_cfg.blinkProfiles, pedModelHash);
    if (blink_prof != nullptr &&
        (blink_prof->modelHash == pedModelHash || blink_prof->model == "all")) {
        const BlinkBoneNode& bone_node = blink_prof->bones[0];
        if (bone_node.tag != 0 && CallGetPedBoneIndex(ped, bone_node.tag) >= 0) {
            return true;
        }
    }
    if (ShouldSuppressIdleMouth(g_cfg, pedModelHash)) {
        int jawIdx = -1;
        int jawParentIdx = -1;
        ResolveJawBoneIndices(ped, jawIdx, jawParentIdx);
        if (jawIdx >= 0 && jawParentIdx >= 0) return true;
    }
    for (const ConstraintCfg& con : g_cfg.constraints) {
        if (con.modelHash != 0U && con.modelHash != pedModelHash) continue;
        if (ResolveConstraintTag(ped, con.tag, con.name) >= 0) return true;
    }
    return false;
}

/** Check eligibility with per-model negative caching so ambient traffic stays cheap. */
bool IsEligiblePhysBonePed(int ped, bool bypassNegCache, int scanTick, uint32_t& outModelHash) {
    static std::unordered_map<uint32_t, int> s_negModelCooldownTick;
    outModelHash = CallGetEntityModel(ped);
    if (!bypassNegCache && outModelHash != 0) {
        auto cache_iter = s_negModelCooldownTick.find(outModelHash);
        if (cache_iter != s_negModelCooldownTick.end() && scanTick < cache_iter->second) {
            return false;
        }
    }
    bool hasHead = false;
    bool eligible = HasCustomChainBones(ped, outModelHash, hasHead);
    if (outModelHash != 0) {
        if (eligible) {
            s_negModelCooldownTick.erase(outModelHash);
        } else if (hasHead) {
            if (s_negModelCooldownTick.size() > 512) {
                s_negModelCooldownTick.clear();
            }
            s_negModelCooldownTick[outModelHash] = scanTick + 180;
        }
    }
    return eligible;
}

int CollectCandidatePeds(
    int* outHandles,
    uint8_t** outAddrs,
    uint32_t* outModels,
    int maxOut
) {
    static int s_scanTick = 0;
    ++s_scanTick;
    int count = 0;
    auto tryAdd = [&](int ped, bool bypassNegCache) {
        if (count >= maxOut || ped == 0 || !CallDoesEntityExist(ped)) return;
        uint8_t* addr = g_shv.getEntityAddress(ped);
        if (!IsCanonicalUserPtr(reinterpret_cast<uint64_t>(addr))) return;
        for (int idx = 0; idx < count; ++idx) {
            if (outAddrs[idx] == addr) return;
        }
        uint32_t modelHash = 0;
        if (!IsEligiblePhysBonePed(ped, bypassNegCache, s_scanTick, modelHash)) return;
        outHandles[count] = ped;
        outAddrs[count] = addr;
        outModels[count] = modelHash;
        count++;
    };

    tryAdd(CallPlayerPedId(), true);

    if (g_shv.worldGetAllPeds && count < maxOut) {
        int worldPeds[kMaxWorldPedsScan]{};
        int found = g_shv.worldGetAllPeds(worldPeds, kMaxWorldPedsScan);
        for (int idx = 0; idx < found && count < maxOut; ++idx) {
            tryAdd(worldPeds[idx], false);
        }
    }
    return count;
}

void LogSkeletonResolution(const TrackedPedSlot& slot, bool isReResolve) {
    std::ostringstream oss;
    oss << (isReResolve ? "[INFO] Re-resolved ped=0x" : "[INFO] Resolved ped=0x")
        << std::hex << reinterpret_cast<uintptr_t>(slot.pedAddr)
        << " model=0x" << slot.modelHash
        << " crSkeleton=0x" << reinterpret_cast<uintptr_t>(slot.skel.crSkeleton)
        << " skelData=0x" << slot.skel.skelDataPtr
        << " hop=" << std::dec << slot.skel.hopCount
        << " off=(0x" << std::hex << slot.skel.off1
        << ",0x" << slot.skel.off2
        << ",0x" << slot.skel.off3 << ")"
        << " defTransOff=0x" << slot.skel.defaultTransformsOff
        << " boneDataOff=0x" << slot.skel.boneDataOff
        << " boneDataRotOff=0x" << slot.skel.boneDataRotOff
        << std::dec << " numBones=" << slot.skel.numBones
        << " headIdx=" << slot.skel.headIndex;
    int activeCount = 0;
    for (const auto& chain_ref : slot.chains) {
        if (chain_ref.parentSkelIndex < 0 || chain_ref.bones.empty() ||
            chain_ref.bones[0].skelIndex < 0) {
            continue;
        }
        ++activeCount;
        oss << " | " << chain_ref.name << " parent=" << chain_ref.parentSkelIndex << " nodes=[";
        for (size_t idx = 0; idx < chain_ref.bones.size(); ++idx) {
            if (idx > 0) oss << ",";
            oss << chain_ref.bones[idx].skelIndex;
        }
        oss << "]";
    }
    oss << " (active=" << activeCount << "/" << slot.chains.size() << ")";
    const BlinkProfile* blink_prof =
        FindMatchingBlinkProfile(slot.blinkProfiles, slot.modelHash);
    if (blink_prof != nullptr) {
        oss << " | Blink(" << blink_prof->model << ",max=" << blink_prof->maxBlink << ") nodes=[";
        for (size_t idx = 0; idx < blink_prof->bones.size(); ++idx) {
            if (idx > 0) oss << ",";
            oss << blink_prof->bones[idx].skelIndex
                << "(p=" << blink_prof->bones[idx].parentSkelIndex << ")";
        }
        oss << "]";
    } else {
        oss << " | Blink=none(profiles=" << slot.blinkProfiles.size() << ")";
    }
    WriteLog(oss.str());
}

// The game folder can sit on a slow disk, where one file query takes over 100 ms: the INI is watched from
// its own thread, never from the game's
std::atomic<bool> g_iniChanged{false};

DWORD WINAPI IniWatchThreadProc(LPVOID /*unused*/) {
    const std::string iniPath = g_baseDir + "\\GTAVPhysBones.ini";
    WIN32_FILE_ATTRIBUTE_DATA attr{};
    FILETIME seenTime{};
    if (GetFileAttributesExA(iniPath.c_str(), GetFileExInfoStandard, &attr)) seenTime = attr.ftLastWriteTime;
    for (;;) {
        Sleep(500);
        if (GetFileAttributesExA(iniPath.c_str(), GetFileExInfoStandard, &attr) &&
            CompareFileTime(&attr.ftLastWriteTime, &seenTime) != 0) {
            seenTime = attr.ftLastWriteTime;
            g_iniChanged.store(true);
        }
    }
}

// ---------------------------------------------------------------------------
// ScriptHookV Fiber Main Loop
// ---------------------------------------------------------------------------
void ScriptMain() {
    std::string iniPath = g_baseDir + "\\GTAVPhysBones.ini";
    if (!LoadIniConfig(iniPath, g_cfg) || !g_cfg.enabled) {
        WriteLog("[WARN] GTAVPhysBones.ini missing or disabled at: " + iniPath);
        return;
    }

    static HANDLE iniWatcher = CreateThread(nullptr, 0, IniWatchThreadProc, nullptr, 0, nullptr);
    (void)iniWatcher;

    {
        std::ostringstream initOss;
        initOss << "[INIT] GTAVPhysBones loaded ini=" << iniPath
                << " target=" << g_cfg.targetPedModel
                << " hash=0x" << std::hex << g_cfg.targetModelHash
                << std::dec << " chains=" << g_cfg.chains.size()
                << " blinks=" << g_cfg.blinkProfiles.size()
                << " mouths=" << g_cfg.mouthProfiles.size()
                << " constraints=" << g_cfg.constraints.size()
                << " velScale=" << g_cfg.velocityScale
                << " collisions=" << (g_cfg.collisionsEnabled ? 1 : 0)
                << " worldScan=" << (g_shv.worldGetAllPeds ? 1 : 0);
        WriteLog(initOss.str());
    }

    std::vector<TrackedPedSlot> slots(kMaxTrackedPeds);
    bool gizmoKeyWasDown = false;

    LARGE_INTEGER freq{}, lastTime{}, curTime{};
    QueryPerformanceFrequency(&freq);
    QueryPerformanceCounter(&lastTime);

    while (true) {
        g_shv.scriptWait(0);
        ReloadViewProfilesIfChanged();
        const bool gizmoKeyDown = (GetAsyncKeyState(VK_F9) & 0x8000) != 0;
        if (gizmoKeyDown && !gizmoKeyWasDown) {
            g_cfg.debugGizmos = !g_cfg.debugGizmos;
            WriteLog(std::string("[INFO] Debug gizmos ") + (g_cfg.debugGizmos ? "on" : "off"));
        }
        gizmoKeyWasDown = gizmoKeyDown;
        if (g_iniChanged.exchange(false)) {
            PluginConfig nextCfg;
            if (LoadIniConfig(iniPath, nextCfg) && nextCfg.enabled) {
                ClearSyncSnapshot();
                g_cfg = std::move(nextCfg);
                InterlockedExchange(&g_parentResetCount, 0);  // the counters of the log belong to the limits that were in force
                InterlockedExchange(&g_parentRejectCount, 0);
                g_blinkLoggedModels.clear();
                g_mouthLoggedModels.clear();
                g_mouthDiagModels.clear();
                g_constraintLoggedModels.clear();
                for (auto& slot : slots) {
                    ResetTrackedSlot(slot);  // the new ini may have the mouth lock off
                }
                std::ostringstream relOss;
                relOss << "[INIT] Hot-reloaded ini=" << iniPath
                       << " chains=" << g_cfg.chains.size()
                       << " blinks=" << g_cfg.blinkProfiles.size()
                       << " mouths=" << g_cfg.mouthProfiles.size()
                       << " constraints=" << g_cfg.constraints.size();
                WriteLog(relOss.str());
            }
        }
        QueryPerformanceCounter(&curTime);
        float delta_time = static_cast<float>(curTime.QuadPart - lastTime.QuadPart) /
                           static_cast<float>(freq.QuadPart);
        lastTime = curTime;
        bool resetAllChains = false;
        if (delta_time <= 0.0f || delta_time > 0.25f) {
            resetAllChains = true;
            delta_time = 1.0f / 60.0f;
        }
        delta_time *= GetVrcAnimGameTimeScale();
        static bool s_loggedBridge = false;
        if (!s_loggedBridge && InterlockedCompareExchange(&g_vrcAnimBridgeHitCount, 0, 0) > 0) {
            s_loggedBridge = true;
            WriteLog("[INFO] VToon smooth anim pose bridge active (60Hz fixed-step PhysBones)");
        }

        int candHandles[kMaxTrackedPeds]{};
        uint8_t* candAddrs[kMaxTrackedPeds]{};
        uint32_t candModels[kMaxTrackedPeds]{};
        int candCount = CollectCandidatePeds(candHandles, candAddrs, candModels, kMaxTrackedPeds);
        if (candCount == 0) {
            ClearSkeletonShare();  // no ped at all: a reader must not go on trusting the last matrices
            ReleaseViewCamera();
            ClearSyncSnapshot();
            for (auto& slot : slots) {
                ResetTrackedSlot(slot);
            }
            continue;
        }

        for (auto& slot : slots) {
            slot.seenThisFrame = false;
        }

        int matchedSlotIdx[kMaxTrackedPeds]{};
        for (int cand_idx = 0; cand_idx < candCount; ++cand_idx) {
            matchedSlotIdx[cand_idx] = -1;
            for (int slot_idx = 0; slot_idx < kMaxTrackedPeds; ++slot_idx) {
                if (slots[slot_idx].occupied && slots[slot_idx].pedAddr == candAddrs[cand_idx] &&
                    slots[slot_idx].pedHandle == candHandles[cand_idx] &&
                    slots[slot_idx].modelHash == candModels[cand_idx]) {
                    slots[slot_idx].seenThisFrame = true;
                    if (resetAllChains) {
                        slots[slot_idx].lastSolvedValid = false;
                        for (auto& chain_ref : slots[slot_idx].chains) {
                            chain_ref.initialized = false;
                        }
                    }
                    matchedSlotIdx[cand_idx] = slot_idx;
                    break;
                }
            }
        }

        for (int cand_idx = 0; cand_idx < candCount; ++cand_idx) {
            if (matchedSlotIdx[cand_idx] >= 0) continue;
            int targetIdx = -1;
            for (int slot_idx = 0; slot_idx < kMaxTrackedPeds; ++slot_idx) {
                if (!slots[slot_idx].occupied) {
                    targetIdx = slot_idx;
                    break;
                }
            }
            if (targetIdx < 0) {
                for (int slot_idx = 0; slot_idx < kMaxTrackedPeds; ++slot_idx) {
                    if (!slots[slot_idx].seenThisFrame) {
                        targetIdx = slot_idx;
                        break;
                    }
                }
            }
            if (targetIdx < 0) continue;

            TrackedPedSlot& slot = slots[targetIdx];
            ResetTrackedSlot(slot);
            slot.occupied = true;
            slot.seenThisFrame = true;
            slot.pedHandle = candHandles[cand_idx];
            slot.pedAddr = candAddrs[cand_idx];
            slot.modelHash = candModels[cand_idx];
            slot.chains = SelectChainsForModel(g_cfg.chains, slot.modelHash);
            slot.blinkProfiles = g_cfg.blinkProfiles;
            slot.constraints = SelectConstraintsForModel(g_cfg.constraints, slot.modelHash);
            matchedSlotIdx[cand_idx] = targetIdx;
        }

        for (int slot_idx = 0; slot_idx < kMaxTrackedPeds; ++slot_idx) {
            if (slots[slot_idx].occupied && !slots[slot_idx].seenThisFrame) {
                ResetTrackedSlot(slots[slot_idx]);
            }
        }

        const int playerPedHandle = CallPlayerPedId();
        bool viewCamOnScreen = false;
        bool playerPublished = false;  // the skeleton of the player went to the shared block in THIS frame
        static SyncSnapshotList nextSyncList{};
        nextSyncList.slotCount = 0;
        for (int slot_idx = 0; slot_idx < kMaxTrackedPeds; ++slot_idx) {
            nextSyncList.slots[slot_idx].active = false;
            nextSyncList.slots[slot_idx].count = 0;
        }
        static uint32_t frameNumber = 0u;
        constexpr uint32_t kReindexPeriodFrames = 30u;
        // the last simulation of each slot, re-applied on the frames a far ped does not simulate
        static SyncSnapshot lastSolved[kMaxTrackedPeds]{};
        const bool farSimEnabled = g_cfg.farSimDistanceMid > 0.0f || g_cfg.farSimDistanceFar > 0.0f;
        const Vec3 renderedCam = farSimEnabled ? ShvVec3(kNativeGetFinalRenderedCamCoord) : Vec3{};
        static uint32_t farSimSolved = 0u, farSimReused = 0u;
        ++frameNumber;
        for (int slot_idx = 0; slot_idx < kMaxTrackedPeds; ++slot_idx) {
            TrackedPedSlot& slot = slots[slot_idx];
            if (!slot.occupied || !slot.seenThisFrame) continue;

            if (slot.hasSkel) {
                // Indices come with the skeleton, which is validated below every frame, so they are only asked again now
                // and then, one ped at a time: doing it for every ped every frame cost more than the simulation (the
                // chains meant for any avatar are looked up by name on a ped that lacks their bones)
                const bool reindex = (frameNumber + static_cast<uint32_t>(slot_idx)) % kReindexPeriodFrames == 0u;
                if (reindex) {
                    ResolveJawBoneIndices(slot.pedHandle, slot.jawSkelIndex, slot.jawParentSkelIndex);
                    ResolveConstraintBoneIndices(slot.pedHandle, slot.constraints);
                }
                if (reindex && ResolveChainBoneIndices(
                        slot.pedHandle, slot.modelHash, slot.chains, slot.blinkProfiles, slot.refA, slot.refB)) {
                    LogBoneIndexChange(slot);
                    slot.hasSkel = false;
                    slot.lastSolvedValid = false;
                    slot.skel = ResolvedSkeleton{};
                    slot.heavyScanCooldown = 0;
                    for (auto& chain_ref : slot.chains) chain_ref.initialized = false;
                } else if (!IsResolvedSkeletonStillValid(
                               slot.pedHandle, slot.pedAddr, slot.skel, slot.refA, slot.refB)) {
                    slot.hasSkel = false;
                    slot.lastSolvedValid = false;
                    slot.skel = ResolvedSkeleton{};
                    slot.heavyScanCooldown = 0;
                    for (auto& chain_ref : slot.chains) chain_ref.initialized = false;
                }
            }

            if (!slot.hasSkel) {
                int headIdx = CallGetPedBoneIndex(slot.pedHandle, kSkelHeadTag);
                ResolveChainBoneIndices(
                    slot.pedHandle, slot.modelHash, slot.chains, slot.blinkProfiles, slot.refA, slot.refB);
                ResolveJawBoneIndices(slot.pedHandle, slot.jawSkelIndex, slot.jawParentSkelIndex);
                ResolveConstraintBoneIndices(slot.pedHandle, slot.constraints);
                bool allowHeavy = (slot.heavyScanCooldown <= 0);
                if (!TryResolvePedSkeleton(
                        slot.pedHandle, headIdx, slot.refA, slot.refB, allowHeavy, slot.skel)) {
                    if (allowHeavy) {
                        slot.heavyScanCooldown = kRescanCooldownFrames;
                        if (!slot.loggedFailure) {
                            std::ostringstream errOss;
                            errOss << "[WARN] Failed to resolve crSkeleton for ped=0x" << std::hex
                                   << reinterpret_cast<uintptr_t>(slot.pedAddr)
                                   << " model=0x" << slot.modelHash
                                   << std::dec << " headIdx=" << headIdx;
                            WriteLog(errOss.str());
                            DumpPedPointerDiagnostics(
                                slot.pedAddr,
                                CallGetEntityCoords(slot.pedHandle),
                                CallGetPedBoneCoords(slot.pedHandle, kSkelHeadTag),
                                slot.refA,
                                slot.refB);
                            slot.loggedFailure = true;
                        }
                    } else {
                        --slot.heavyScanCooldown;
                    }
                    continue;
                }

                static uint64_t skeletonGenerations = 0;  // only the script thread resolves skeletons
                slot.skel.generation = ++skeletonGenerations;
                slot.hasSkel = true;
                slot.heavyScanCooldown = 0;
                slot.loggedFailure = false;
                for (auto& chain_ref : slot.chains) chain_ref.initialized = false;

                bool isReResolve = (slot.lastLoggedCrSkeleton != nullptr);
                LogSkeletonResolution(slot, isReResolve);
                slot.lastLoggedCrSkeleton = slot.skel.crSkeleton;
                slot.lastLoggedNumBones = slot.skel.numBones;
            }

            Mat34V entMtx{};
            if (!GetLiveEntityMatrix(reinterpret_cast<uint64_t>(slot.pedAddr), slot.skel, entMtx)) {
                slot.hasSkel = false;
                slot.lastSolvedValid = false;
                slot.skel = ResolvedSkeleton{};
                continue;
            }

            if (slot.pedHandle == playerPedHandle) {
                viewCamOnScreen = UpdateFirstPersonView(slot, entMtx);
                // The cloth of VToonTrace.asi (Enhanced) reads the skeleton of the player ped from here: one small block of named shared memory, written once per
                // frame. It reads nothing back and changes nothing in this plugin; a build with no reader just writes 48 bytes.
                if (!g_skeletonShareTried) {
                    g_skeletonShareTried = true;
                    g_skeletonShare.Open(true);
                }
                g_skeletonShare.Publish(slot.modelHash, slot.skel.numBones, reinterpret_cast<uint64_t>(slot.skel.objectMatrices),
                                        reinterpret_cast<uint64_t>(slot.skel.parentEntityMtx), GetTickCount64());
                g_skeletonPublished = true;
                playerPublished = true;
            }

            if (nextSyncList.slotCount < kMaxTrackedPeds) {
                SyncSnapshot& outSnap = nextSyncList.slots[nextSyncList.slotCount];
                slot.pendingSimDelta += delta_time;
                int simPeriod = 1;
                if (farSimEnabled && slot.pedHandle != playerPedHandle) {
                    const float camDx = entMtx.col3[0] - renderedCam.coord_x;
                    const float camDy = entMtx.col3[1] - renderedCam.coord_y;
                    const float camDz = entMtx.col3[2] - renderedCam.coord_z;
                    simPeriod = FarSimPeriodFrames(g_cfg, std::sqrt(camDx * camDx + camDy * camDy + camDz * camDz));
                }
                // slots are staggered so the far peds do not all simulate on the same frame
                const bool simulateNow = simPeriod <= 1 || !slot.lastSolvedValid ||
                    lastSolved[slot_idx].crSkeleton != reinterpret_cast<uint64_t>(slot.skel.crSkeleton) ||
                    (frameNumber + static_cast<uint32_t>(slot_idx)) % static_cast<uint32_t>(simPeriod) == 0u;
                if (simulateNow) {
                    UpdatePedChainsAndBuildSync(slot, entMtx, slot.pendingSimDelta, outSnap);
                    slot.pendingSimDelta = 0.0f;
                    if (simPeriod > 1) {
                        lastSolved[slot_idx] = outSnap;
                        slot.lastSolvedValid = true;
                        ++farSimSolved;
                    } else {
                        slot.lastSolvedValid = false;
                    }
                } else {
                    outSnap = lastSolved[slot_idx];
                    ++farSimReused;
                }
                EvaluatePedConstraintsAndSync(slot, outSnap);
                const bool suppressIdleMouth = ShouldSuppressIdleMouth(g_cfg, slot.modelHash);
                const bool allowJawOpen = suppressIdleMouth
                    ? ShouldAllowMouthOpenForContext(slot.pedHandle, slot.pedHandle == playerPedHandle)
                    : true;
                ApplyIdleMouthSuppression(slot, suppressIdleMouth, allowJawOpen, outSnap);
                if (g_cfg.debugGizmos) DrawPedGizmos(slot);
                outSnap.active = (outSnap.count > 0);
                if (outSnap.active) {
                    nextSyncList.slotCount++;
                }
            }
        }

        if (!playerPublished) ClearSkeletonShare();  // the player is not a candidate, or its skeleton could not be resolved or read: the block must not go on pointing to the last one (audit 66 final: Opus 7, Codex 6)
        if (!viewCamOnScreen) ReleaseViewCamera();
        if (frameNumber % 1800u == 0u) {  // the parent bone refused as "reset" (see parent_reset_dot): only written when it happened, the log stays lean
            const LONG refused = InterlockedExchange(&g_parentResetCount, 0);
            if (refused > 0) WriteLog("[PERF] parent bone refused as reset in " + std::to_string(refused) + " bone writes in the last 1800 frames (parent_reset_dot " + std::to_string(g_cfg.parentResetDot) + ")");
            const LONG held = InterlockedExchange(&g_parentRejectCount, 0);
            if (held > 0) WriteLog("[PERF] parent bone held for " + std::to_string(held) + " chain ticks in the last 1800 frames (parent_reject_rot_dot " + std::to_string(g_cfg.parentRejectRotDot) + ")");
        }
        if (farSimEnabled && frameNumber % 1800u == 0u) {
            WriteLog("[PERF] far peds: " + std::to_string(farSimSolved) + " simulations, " + std::to_string(farSimReused) + " reused results in the last 1800 frames");
            farSimSolved = farSimReused = 0u;
        }
        PublishSyncSnapshotList(nextSyncList);
    }
}

}  // namespace gtav_physbones

// ---------------------------------------------------------------------------
// DLL Lifecycle Entry Point
// ---------------------------------------------------------------------------
extern "C" __declspec(dllexport) void U2RApplyPhysBonesNow() {
    gtav_physbones::ApplySyncFromHook();
}

// The sync thread sleeps for two seconds after every apply from the hook. A host that applies from its hook only for a while (the Enhanced, while a dance plays) calls this
// when it stops, so the thread takes the chains back at once instead of leaving them without a writer.
extern "C" __declspec(dllexport) void U2RReleasePhysBonesHook() {
    InterlockedExchange64(&gtav_physbones::g_lastHookApplyMs, 0);
}

// A host that follows the pose jobs of the peds (the Enhanced) calls this right after EACH job with the argument of the job (its first words point into the object matrices of the ped):
// the chains of that ped are written now, and the 1 ms thread leaves that ped alone for two seconds after the last call. The peds whose jobs nobody follows stay with the thread.
extern "C" __declspec(dllexport) void U2RApplyPhysBonesForJob(uint64_t jobArgument) {
    gtav_physbones::ApplySyncForJob(jobArgument);
}

BOOL APIENTRY DllMain(HMODULE hInstance, DWORD reason, LPVOID /*reserved*/) {
    if (reason == DLL_PROCESS_ATTACH) {
        DisableThreadLibraryCalls(hInstance);
        gtav_physbones::g_selfModule = hInstance;
        char pathBuf[MAX_PATH]{};
        GetModuleFileNameA(hInstance, pathBuf, MAX_PATH);
        std::string fullPath(pathBuf);
        size_t slash = fullPath.find_last_of("\\/");
        gtav_physbones::g_baseDir = (slash != std::string::npos) ? fullPath.substr(0, slash) : ".";
        // One session per log, like GTAVVToon.log: appending forever reached megabytes.
        std::ofstream(gtav_physbones::g_baseDir + "\\GTAVPhysBones.log", std::ios::trunc);

        InitializeCriticalSection(&gtav_physbones::g_syncLock);
        gtav_physbones::g_stopSyncThread = 0;
        gtav_physbones::g_syncThread =
            CreateThread(nullptr, 0, gtav_physbones::SyncThreadProc, nullptr, 0, nullptr);

        if (gtav_physbones::g_shv.Bind()) {
            gtav_physbones::g_shv.scriptRegister(hInstance, gtav_physbones::ScriptMain);
        }
    } else if (reason == DLL_PROCESS_DETACH) {
        InterlockedExchange(&gtav_physbones::g_stopSyncThread, 1);
        if (gtav_physbones::g_syncThread) {
            WaitForSingleObject(gtav_physbones::g_syncThread, 500);
            CloseHandle(gtav_physbones::g_syncThread);
            gtav_physbones::g_syncThread = nullptr;
        }
        DeleteCriticalSection(&gtav_physbones::g_syncLock);
        if (gtav_physbones::g_shv.scriptUnregister) {
            gtav_physbones::g_shv.scriptUnregister(hInstance);
        }
    }
    return TRUE;
}
