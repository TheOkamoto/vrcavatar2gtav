#pragma once
/*
 * gtav_physbones_config.hpp
 * =========================
 * Layer 2 (Configuration & Runtime State): Plugin configuration structures,
 * thread-shared sync snapshot descriptors, tracked ped slots, logging helper,
 * and GTAVPhysBones.ini parser supporting per-model scoping and `[Blink_*]`.
 */

#include "gtav_physbones_math.hpp"
#include "gtav_physbones_parent_guard.hpp"

#include <cstdlib>
#include <fstream>
#include <set>
#include <sstream>
#include <string>
#include <vector>

namespace gtav_physbones {

// ---------------------------------------------------------------------------
// Configuration & Simulation State Structs
// ---------------------------------------------------------------------------
/** Rest-pose geometry and angular cone constraints for one bone in a chain. */
struct BoneNodeCfg {
    std::string name;
    int tag = 0;
    int skelIndex = -1;
    float maxAngleDeg = 50.0f;
    int joints = 1;  // Unity joints the segment starting at this bone stands for
    Vec3 localPos{};
    Quat localRot{0.0f, 0.0f, 0.0f, 1.0f};
    Vec3 limitAxisLocal{0.0f, 1.0f, 0.0f};
};

/** One VRCPhysBoneCollider a chain collides with, placed in the frame of the skeleton bone `boneTag`. */
struct ColliderCfg {
    std::string name;
    int boneTag = 0;
    int skelIndex = -1;
    int shape = 0;  // 0 sphere, 1 capsule, 2 plane (a half space, normal along `axis`)
    float radius = 0.0f;
    float height = 0.0f;
    Vec3 pos{};
    Vec3 axis{0.0f, 0.0f, 1.0f};
    bool inside = false;  // keeps the chain inside the shape instead of outside
    bool bonesAsSpheres = false;
};

/** A collider placed for one rendered frame, in the frame of the matrix given to PlaceCollider: the simulation frame for the solver, the world for the gizmos. */
struct ColliderWorld {
    int shape = 0;
    Vec3 pointA{};  // sphere centre, capsule end, plane point
    Vec3 pointB{};  // capsule end, plane normal
    float radius = 0.0f;
    bool inside = false;
    bool bonesAsSpheres = false;
};

constexpr int kMaxCollidersPerChain = 24;
constexpr int kMaxRadiusCurveSamples = 16;

/** Another hairstyle on the same bones: its own rest strand and physics, used while the menu shows it. */
struct ChainVariant {
    std::string object;  // name of the menu object that shows this hairstyle (lower case)
    float pull = 0.2f, spring = 0.35f, stiffness = 0.2f, gravity = 0.0f, gravityFalloff = 0.0f, immobile = 0.3f;
    float maxAngleX = 50.0f, maxAngleZ = 45.0f;
    int immobileType = 0, integrationType = 0, limitType = 1, version = 0;
    std::vector<BoneNodeCfg> bones;
    std::vector<float> segLengths;
};

/** Full VRChat VRCPhysBone chain parameters and live Verlet integration buffers. */
struct PhysBoneChain {
    std::string name;
    std::string model;
    uint32_t modelHash = 0U;
    int parentBoneTag = kSkelHeadTag;
    int parentSkelIndex = -1;
    int version = 0;  // VRCPhysBone component version: 0 = 1.0, 1 = 1.1
    int integrationType = 0;
    float pull = 0.2f;
    float spring = 0.35f;
    float stiffness = 0.2f;
    float gravity = 0.0f;
    float gravityFalloff = 0.0f;
    float immobile = 0.3f;
    int immobileType = 0;  // VRChat: 0 = All Motion, 1 = World (the avatar's own animation still moves the chain)
    int limitType = 1;
    float maxAngleX = 50.0f;
    float maxAngleZ = 45.0f;
    int isAnimated = 1;
    float collisionRadius = 0.0f;  // PhysBone radius in GTA metres (0: the bones are points)
    std::vector<float> collisionCurve;  // multiplier along the chain, evenly spaced (empty: constant)
    std::vector<ColliderCfg> colliders;
    bool collidedLast = false;  // a collider pushed the chain during the latest fixed steps (debug gizmos)
    bool hasGoodParent = false;  // the parent bone matrix of the previous accepted tick (see UpdatePedChainsAndBuildSync)
    Vec3 goodParentPos{};
    Quat goodParentRot{0.0f, 0.0f, 0.0f, 1.0f};
    int parentRejectStreak = 0;
    std::vector<BoneNodeCfg> bones;
    std::vector<std::string> toggleObjects;  // objects that hide the hairstyle these bones were made for
    std::vector<ChainVariant> variants;
    int activeVariant = -1;
    ChainVariant authored;  // the chain's own parameters while a variant overrides them

    // Runtime Verlet state: world axes, relative to TrackedPedSlot::simOrigin (see RebaseToSimOrigin in the solver)
    bool initialized = false;
    float stepAccum = 0.0f;
    Vec3 prevEntWorldPos{};
    Vec3 prevRootWorldPos{};
    Vec3 lastFrameEnt{};  // entity position seen by the previous rendered frame
    Vec3 smoothedRootVel{};
    std::vector<Vec3> prevPosePos;
    std::vector<Vec3> lastFramePose;   // pose seen by the previous rendered frame
    std::vector<Vec3> prevStepOffset;  // node - root after the two latest fixed steps
    std::vector<Vec3> curStepOffset;
    std::vector<Vec3> worldPos;
    std::vector<Vec3> prevWorldPos;
    std::vector<float> segLengths;
    // what is drawn of a very short chain is smoothed (SmoothShortChainOffsets in the solver): its offsets from the root in the frame of the parent bone, after each of the two stages
    std::vector<Vec3> smoothFirst;
    std::vector<Vec3> smoothSecond;
    bool smoothReady = false;
    float contactWeight = 0.0f;  // 1 while a collider holds the chain: it is drawn as simulated, not smoothed (the simulation solved the collider and the cone limit on the right side)
};

/** Rest-pose and closed-eyelid delta transform for one native/custom blink bone. */
struct BlinkBoneNode {
    std::string name;
    int tag = 0;
    int parentTag = 0;
    int skelIndex = -1;
    int parentSkelIndex = -1;
    Vec3 localPos{};
    Quat localRot{0.0f, 0.0f, 0.0f, 1.0f};
    Vec3 deltaPos{};
    Quat deltaRot{0.0f, 0.0f, 0.0f, 1.0f};
};

/** Per-model eye blink timing parameters and bone target list (`[Blink_*]`). */
struct BlinkProfile {
    std::string model = "all";
    uint32_t modelHash = 0;
    bool enabled = true;
    float minInterval = 2.6f;
    float maxInterval = 6.0f;
    float blinkDuration = 0.25f;
    float doubleBlinkChance = 0.18f;
    float maxBlink = 1.0f;
    std::vector<BlinkBoneNode> bones;
};

/** Per-ped eye blink state machine timer and PRNG seed. */
struct BlinkRuntimeState {
    bool initialized = false;
    bool blinking = false;
    bool doubleBlinkPending = false;
    float waitTimer = 0.0f;
    float nextDelay = 2.2f;
    float blinkElapsed = 0.0f;
    uint32_t rngState = 0x9E3779B9U;
};

/** Per-ped idle mouth suppression setting parsed from `[Mouth_*]`. */
struct MouthProfile {
    std::string model = "all";
    uint32_t modelHash = 0;
    bool disableIdleOpen = false;
};

constexpr int kMaxConstraintSources = 8;

/** One weighted source reference for a runtime constraint node. */
struct ConstraintSourceCfg {
    std::string name;
    int tag = 0;
    int parentTag = 0;
    int skelIndex = -1;
    int parentSkelIndex = -1;
    float weight = 0.0f;
    Vec3 restObjPos{};
    Quat restObjRot{0.0f, 0.0f, 0.0f, 1.0f};
    Quat restLocalRot{0.0f, 0.0f, 0.0f, 1.0f};
};

/** Runtime Unity/VRChat Constraint definition parsed from `[Constraint_*]`. */
struct ConstraintCfg {
    std::string model = "all";
    uint32_t modelHash = 0;
    std::string name;
    int tag = 0;
    std::string parentName;
    int parentTag = 0;
    int skelIndex = -1;
    int parentSkelIndex = -1;
    int kind = 0;  // 0 rotation, 1 parent, 2 position, 3 aim, 4 lookat
    float globalWeight = 1.0f;
    int axesMask = 63;
    bool solveLocal = false;
    Vec3 restLocalPos{};
    Quat restLocalRot{0.0f, 0.0f, 0.0f, 1.0f};
    Vec3 restObjPos{};
    Quat restObjRot{0.0f, 0.0f, 0.0f, 1.0f};
    Vec3 aimDirObj{0.0f, 0.0f, 1.0f};
    std::vector<ConstraintSourceCfg> sources;
};

/** Parsed contents of GTAVPhysBones.ini (general knobs, chains, blink profiles). */
struct PluginConfig {
    bool enabled = true;
    std::string targetPedModel = "player_zero";
    uint32_t targetModelHash = 0;
    float velocityScale = 1.0f;
    float maxDeltaTime = 0.05f;
    // Cosine below which the live parent bone of a chain counts as 'reset by the game' (a half-done pose, ~180 degrees off) and the chain is
    // written against the parent it was simulated from. The look-at IK of the head can turn it 45 degrees and more on its own (a camera low on the
    // ground). `parent_reset_dot` in [General] changes it; the default only rejects a real flip (the Legacy used 0.7, which that IK passes: see
    // gtav_physbones_parent_guard.hpp).
    float parentResetDot = kParentResetDotDefault;
    // Same idea for the step check of the solver: the parent bone of a chain is held for up to 3 ticks when it turned by more than this (absolute
    // dot product of the two rotation quaternions) between two ticks. `parent_reject_rot_dot` in [General] changes it (the Legacy used 0.8, about 74 degrees).
    float parentRejectRotDot = kParentRejectRotDotDefault;
    bool debugGizmos = false;  // draws colliders and colliding chains in the world (F9 or `debug_gizmos = 1`)
    bool collisionsEnabled = true;  // `collisions = 0` in [General] switches the VRCPhysBoneCollider push-out off
    bool debugTrace = false;  // `debug_trace = 1` writes GTAVPhysBonesTrace.csv: one row per chain and tick
    bool disableIdleMouthDefault = false;
    // Peds far from the rendered camera are simulated less often (their last result is re-applied every frame, relative
    // to the live parent, so nothing freezes): every 2nd frame from `far_sim_distance_mid` metres, every 4th from
    // `far_sim_distance_far`. 0 turns a step off; both 0 simulates every ped every frame.
    float farSimDistanceMid = 30.0f;
    float farSimDistanceFar = 70.0f;
    std::vector<PhysBoneChain> chains;
    std::vector<BlinkProfile> blinkProfiles;
    std::vector<MouthProfile> mouthProfiles;
    std::vector<ConstraintCfg> constraints;
    // What is DRAWN of every chain goes through two exponential stages of at least this many seconds (in the frame of the parent bone: see SmoothShortChainOffsets in the solver). The skeleton of
    // the game is updated in steps and every bone shares a vibration of ~0.1 mm between 3 and 15 Hz that the soft springs of the hair turn into 0.5 to 1.7 mm at the tips; 30 ms keeps the slow swing
    // (1 to 3 Hz at about 90%) and takes about 40% off that band. `draw_smoothing_ms` in [General] changes it; 0 turns the smoothing off: every chain is drawn as it was simulated, bit for bit (above 0, the very short chains are smoothed longer).
    float drawSmoothSeconds = 0.03f;
};

/** How many frames between two simulations of a ped `distance` metres from the camera (1 = every frame). */
inline int FarSimPeriodFrames(const PluginConfig& cfg, float distance) {
    if (cfg.farSimDistanceFar > 0.0f && distance >= cfg.farSimDistanceFar) return 4;
    if (cfg.farSimDistanceMid > 0.0f && distance >= cfg.farSimDistanceMid) return 2;
    return 1;
}

/** Reference bone index + expected rest local position for RAGE skeleton fingerprinting. */
struct ProbeRefBone {
    int skelIndex = -1;
    Vec3 expectedLocalPos{};
};

/** Resolved pointers and structure offsets into a ped's live `rage::crSkeleton`. */
struct ResolvedSkeleton {
    uint8_t* pedAddr = nullptr;
    uint8_t* crSkeleton = nullptr;
    uint64_t skelDataPtr = 0;
    Mat34V* parentEntityMtx = nullptr;
    Mat34V* localMatrices = nullptr;
    Mat34V* objectMatrices = nullptr;
    Mat34V* defaultTransforms = nullptr;
    uint8_t* boneDataArray = nullptr;
    int defaultTransformsOff = -1;
    int boneDataOff = -1;
    int boneDataRotOff = -1;
    int boneDataStride = 0x50;
    uint32_t numBones = 0;
    int headIndex = -1;
    int hopCount = 0;
    int off1 = -1;
    int off2 = -1;
    int off3 = -1;
    uint64_t generation = 0;  // one more for every skeleton the plugin resolves: told apart from another ped that took the same addresses (see gtav_physbones_job_owner.hpp)
};

/** Lock-free-friendly snapshot applied continuously by the sub-frame sync worker thread. */
struct SyncSnapshot {
    bool active = false;
    uint64_t crSkeleton = 0;
    uint64_t skelDataPtr = 0;
    uint64_t localMatrices = 0;
    uint64_t objectMatrices = 0;
    uint64_t defaultTransforms = 0;
    uint64_t boneDataArray = 0;
    int boneDataStride = 0x50;
    int boneDataRotOff = -1;
    uint32_t numBones = 0;
    int refIdxA = -1;
    Vec3 refPosA{};
    float parentResetDot = kParentResetDotDefault;  // the limit of ParentLooksReset, copied by the script thread: the threads that apply never read g_cfg (the ini reload swaps it)
    int count = 0;
    int boneIdx[kMaxSyncNodes]{};
    int parentBoneIdx[kMaxSyncNodes]{};
    uint8_t writeDefault[kMaxSyncNodes]{};
    Mat34V localMat[kMaxSyncNodes]{};
    Quat localQuat[kMaxSyncNodes]{};
    Vec3 simParentPos[kMaxSyncNodes]{};  // object-space parent position the chain was simulated from (debug trace)
    Mat34V simParentObj[kMaxSyncNodes]{};  // the validated parent matrix of the chain's first node (see SafeApplySyncSnapshot)
    uint8_t simParentValid[kMaxSyncNodes]{};
    uint64_t skelGeneration = 0;  // `generation` of the resolved skeleton of the slot
};

/** Batch of active sync snapshots across all tracked peds (`<= kMaxTrackedPeds`). */
struct SyncSnapshotList {
    int slotCount = 0;
    SyncSnapshot slots[kMaxTrackedPeds]{};
};

/** Runtime tracking state for one active ped in the game world. */
struct TrackedPedSlot {
    float pendingSimDelta = 0.0f;  // frame time since the chains were last simulated (far peds skip frames)
    bool lastSolvedValid = false;  // the cached result of the last simulation (see g_lastSolved) can be reused
    bool occupied = false;
    bool seenThisFrame = false;
    bool hasSkel = false;
    int pedHandle = 0;
    uint8_t* pedAddr = nullptr;
    uint32_t modelHash = 0;
    ResolvedSkeleton skel{};
    ProbeRefBone refA{};
    ProbeRefBone refB{};
    std::vector<PhysBoneChain> chains;
    std::vector<ColliderWorld> debugColliders;  // placed colliders of the latest frame, only filled while gizmos are on
    std::vector<BlinkProfile> blinkProfiles;
    BlinkRuntimeState blinkState{};
    std::vector<ConstraintCfg> constraints;
    int jawSkelIndex = -1;
    int jawParentSkelIndex = -1;
    bool jawWasOpen = false;
    bool jawLoggedActive = false;
    ULONGLONG jawMoodMs = 0;  // when the closed-mouth mood was last set (0: the game's own)
    uint8_t* lastLoggedCrSkeleton = nullptr;
    uint32_t lastLoggedNumBones = 0;
    bool loggedFailure = false;
    int heavyScanCooldown = 0;
    // The chains simulate relative to this point near the ped (world axes), not to the world's origin: see RebaseToSimOrigin in the solver.
    Vec3 simOrigin{};
    bool simOriginSet = false;
};

inline PluginConfig g_cfg{};
inline std::set<uint32_t> g_blinkLoggedModels;  // models whose procedural blink already reported itself in the log

// ---------------------------------------------------------------------------
// Logging & INI Parsing
// ---------------------------------------------------------------------------
/** Append a diagnostic line to `<ASI dir>\GTAVPhysBones.log`. */
inline void WriteLog(const std::string& line) {
    if (g_baseDir.empty()) return;
    std::ofstream logFile(g_baseDir + "\\GTAVPhysBones.log", std::ios::app);
    if (logFile.is_open()) {
        logFile << line << "\n";
    }
}

/** Appended to `<ASI dir>\\GTAVPhysBonesTrace.csv` while `debug_trace = 1` (capped, flushed in small batches). */
inline void WriteTrace(const std::string& line) {
    static std::ofstream traceFile;
    static long rowCount = 0;
    if (g_baseDir.empty() || rowCount > 600000) return;
    if (!traceFile.is_open()) {
        traceFile.open(g_baseDir + "\\GTAVPhysBonesTrace.csv", std::ios::trunc);
        if (!traceFile.is_open()) {
            rowCount = 1000000;
            return;
        }
    }
    traceFile << line << "\n";
    if ((++rowCount & 7) == 0) traceFile.flush();
}

/** What the apply pass saw since the trace last read it: simulated parent vs the parent the game holds right now. */
struct ApplyTraceStats {
    int applyCount = 0;
    int bridgeCount = 0;
    float simVsLiveMax = 0.0f;
    float simVsLiveSum = 0.0f;
    float bridgeVsLiveMax = 0.0f;
};
inline ApplyTraceStats g_applyTrace{};

inline std::string Trim(const std::string& str_in) {
    size_t start = str_in.find_first_not_of(" \t\r\n");
    if (start == std::string::npos) return "";
    size_t end = str_in.find_last_not_of(" \t\r\n");
    return str_in.substr(start, end - start + 1);
}

inline Vec3 ParseVec3(const std::string& val_str, Vec3 default_vec) {
    std::stringstream stream_in(val_str);
    std::string item;
    float coords[3]{default_vec.coord_x, default_vec.coord_y, default_vec.coord_z};
    int idx = 0;
    while (idx < 3 && std::getline(stream_in, item, ',')) {
        coords[idx++] = static_cast<float>(std::atof(Trim(item).c_str()));
    }
    return {coords[0], coords[1], coords[2]};
}

inline Quat ParseQuat(const std::string& val_str) {
    std::stringstream stream_in(val_str);
    std::string item;
    float coords[4]{0.0f, 0.0f, 0.0f, 1.0f};
    int idx = 0;
    while (idx < 4 && std::getline(stream_in, item, ',')) {
        coords[idx++] = static_cast<float>(std::atof(Trim(item).c_str()));
    }
    return QuatNorm({coords[0], coords[1], coords[2], coords[3]});
}

/** `toggle_objects` and `variant_<n>_*` of a [Chain_*] section; false for any other key. */
inline bool ParseVariantKey(PhysBoneChain& chain_ref, const std::string& key, const std::string& val) {
    if (key == "toggle_objects") {
        std::stringstream names(val);
        for (std::string token; std::getline(names, token, '|');) chain_ref.toggleObjects.push_back(Trim(token));
        return true;
    }
    if (key == "variant_count") return true;
    if (key.rfind("variant_", 0) != 0) return false;
    const size_t under = key.find('_', 8);
    const int number = under == std::string::npos ? -1 : std::atoi(key.substr(8, under - 8).c_str());
    if (number < 0 || number >= 8) return true;
    if (number >= static_cast<int>(chain_ref.variants.size())) chain_ref.variants.resize(number + 1);
    ChainVariant& variant = chain_ref.variants[number];
    const std::string sub = key.substr(under + 1);
    const float num = static_cast<float>(std::atof(val.c_str()));
    if (sub == "object") variant.object = val;
    else if (sub == "pull") variant.pull = num;
    else if (sub == "spring") variant.spring = num;
    else if (sub == "stiffness") variant.stiffness = num;
    else if (sub == "gravity") variant.gravity = num;
    else if (sub == "gravity_falloff") variant.gravityFalloff = num;
    else if (sub == "immobile") variant.immobile = num;
    else if (sub == "max_angle_x") variant.maxAngleX = num;
    else if (sub == "max_angle_z") variant.maxAngleZ = num;
    else if (sub == "immobile_type") variant.immobileType = static_cast<int>(num);
    else if (sub == "integration_type") variant.integrationType = static_cast<int>(num);
    else if (sub == "limit_type") variant.limitType = static_cast<int>(num);
    else if (sub == "version") variant.version = static_cast<int>(num);
    else if (sub.rfind("bone_", 0) == 0 && sub != "bone_count") {
        const size_t split = sub.find('_', 5);
        const int bone = split == std::string::npos ? -1 : std::atoi(sub.substr(5, split - 5).c_str());
        if (bone < 0 || bone >= kMaxBonesPerChain) return true;
        if (bone >= static_cast<int>(variant.bones.size())) variant.bones.resize(bone + 1);
        const std::string field = sub.substr(split + 1);
        if (field == "local_pos") variant.bones[bone].localPos = ParseVec3(val, {0.0f, 0.0f, 0.0f});
        else if (field == "local_rot") variant.bones[bone].localRot = ParseQuat(val);
        else if (field == "limit_axis") variant.bones[bone].limitAxisLocal = VecNorm(ParseVec3(val, {0.0f, 1.0f, 0.0f}));
    }
    return true;
}

/**
 * Load and validate `GTAVPhysBones.ini`, precomputing rest segment lengths
 * and JOAAT model hashes for both `[Chain_*]` and `[Blink_*]` sections.
 */
inline bool LoadIniConfig(const std::string& iniPath, PluginConfig& outCfg) {
    std::ifstream file(iniPath);
    if (!file.is_open()) {
        return false;
    }
    outCfg = PluginConfig{};
    std::string line;
    std::string currentSection;
    int activeChainIdx = -1;
    int activeBlinkIdx = -1;
    int activeMouthIdx = -1;
    int activeConIdx = -1;

    while (std::getline(file, line)) {
        std::string trimmed = Trim(line);
        if (trimmed.empty() || trimmed[0] == ';' || trimmed[0] == '#') continue;
        if (trimmed.front() == '[' && trimmed.back() == ']') {
            currentSection = trimmed.substr(1, trimmed.size() - 2);
            if (currentSection.rfind("Chain_", 0) == 0) {
                outCfg.chains.emplace_back();
                activeChainIdx = static_cast<int>(outCfg.chains.size()) - 1;
                activeBlinkIdx = -1;
                activeMouthIdx = -1;
                activeConIdx = -1;
            } else if (currentSection.rfind("Blink_", 0) == 0) {
                outCfg.blinkProfiles.emplace_back();
                activeBlinkIdx = static_cast<int>(outCfg.blinkProfiles.size()) - 1;
                activeChainIdx = -1;
                activeMouthIdx = -1;
                activeConIdx = -1;
            } else if (currentSection.rfind("Mouth_", 0) == 0) {
                outCfg.mouthProfiles.emplace_back();
                activeMouthIdx = static_cast<int>(outCfg.mouthProfiles.size()) - 1;
                activeChainIdx = -1;
                activeBlinkIdx = -1;
                activeConIdx = -1;
            } else if (currentSection.rfind("Constraint_", 0) == 0) {
                outCfg.constraints.emplace_back();
                activeConIdx = static_cast<int>(outCfg.constraints.size()) - 1;
                activeChainIdx = -1;
                activeBlinkIdx = -1;
                activeMouthIdx = -1;
            } else {
                activeChainIdx = -1;
                activeBlinkIdx = -1;
                activeMouthIdx = -1;
                activeConIdx = -1;
            }
            continue;
        }
        size_t eqPos = trimmed.find('=');
        if (eqPos == std::string::npos) continue;
        std::string key = Trim(trimmed.substr(0, eqPos));
        std::string val = Trim(trimmed.substr(eqPos + 1));

        if (currentSection == "General") {
            if (key == "enabled") outCfg.enabled = (std::atoi(val.c_str()) != 0);
            else if (key == "target_ped_model") outCfg.targetPedModel = val;
            else if (key == "velocity_scale") {
                outCfg.velocityScale = static_cast<float>(std::atof(val.c_str()));
            } else if (key == "max_delta_time") {
                outCfg.maxDeltaTime = static_cast<float>(std::atof(val.c_str()));
            } else if (key == "draw_smoothing_ms") {
                float millis = 0.0f;
                if (ParseUnitLimit(val.c_str(), 0.0f, 200.0f, millis)) outCfg.drawSmoothSeconds = millis * 0.001f;  // a bad value keeps the default
            } else if (key == "parent_reset_dot") {
                ParseUnitLimit(val.c_str(), -1.0f, 1.0f, outCfg.parentResetDot);  // a bad value keeps the default
            } else if (key == "parent_reject_rot_dot") {
                ParseUnitLimit(val.c_str(), 0.0f, 1.0f, outCfg.parentRejectRotDot);
            } else if (key == "debug_gizmos") {
                outCfg.debugGizmos = (std::atoi(val.c_str()) != 0);
            } else if (key == "collisions") {
                outCfg.collisionsEnabled = (std::atoi(val.c_str()) != 0);
            } else if (key == "debug_trace") {
                outCfg.debugTrace = (std::atoi(val.c_str()) != 0);
            } else if (key == "disable_idle_mouth_open") {
                outCfg.disableIdleMouthDefault = (std::atoi(val.c_str()) != 0);
            } else if (key == "far_sim_distance_mid") {
                outCfg.farSimDistanceMid = static_cast<float>(std::atof(val.c_str()));
                if (outCfg.farSimDistanceMid < 0.0f) outCfg.farSimDistanceMid = 0.0f;
            } else if (key == "far_sim_distance_far") {
                outCfg.farSimDistanceFar = static_cast<float>(std::atof(val.c_str()));
                if (outCfg.farSimDistanceFar < 0.0f) outCfg.farSimDistanceFar = 0.0f;
            }
        } else if (activeChainIdx >= 0) {
            PhysBoneChain& chain_ref = outCfg.chains[activeChainIdx];
            if (key == "name") chain_ref.name = val;
            else if (key == "model") chain_ref.model = val;
            else if (ParseVariantKey(chain_ref, key, val)) {}
            else if (key == "parent_bone_tag") chain_ref.parentBoneTag = std::atoi(val.c_str());
            else if (key == "bone_count") {
                int count = std::atoi(val.c_str());
                if (count > 0 && count <= kMaxBonesPerChain) chain_ref.bones.resize(count);
            } else if (key == "integration_type") {
                chain_ref.integrationType = std::atoi(val.c_str());
            } else if (key == "pull") {
                chain_ref.pull = static_cast<float>(std::atof(val.c_str()));
            } else if (key == "spring") {
                chain_ref.spring = static_cast<float>(std::atof(val.c_str()));
            } else if (key == "stiffness") {
                chain_ref.stiffness = static_cast<float>(std::atof(val.c_str()));
            } else if (key == "version") {
                chain_ref.version = std::atoi(val.c_str());
            } else if (key == "gravity") {
                chain_ref.gravity = static_cast<float>(std::atof(val.c_str()));
            } else if (key == "gravity_falloff") {
                chain_ref.gravityFalloff = static_cast<float>(std::atof(val.c_str()));
            } else if (key == "immobile_type") {
                chain_ref.immobileType = std::atoi(val.c_str());
            } else if (key == "immobile") {
                chain_ref.immobile = static_cast<float>(std::atof(val.c_str()));
            } else if (key == "limit_type") {
                chain_ref.limitType = std::atoi(val.c_str());
            } else if (key == "max_angle_x") {
                chain_ref.maxAngleX = static_cast<float>(std::atof(val.c_str()));
            } else if (key == "max_angle_z") {
                chain_ref.maxAngleZ = static_cast<float>(std::atof(val.c_str()));
            } else if (key == "is_animated") {
                chain_ref.isAnimated = std::atoi(val.c_str());
            } else if (key == "collision_radius") {
                const float radius_val = static_cast<float>(std::atof(val.c_str()));
                chain_ref.collisionRadius = (radius_val > 0.0f && radius_val < 10.0f) ? radius_val : 0.0f;
            } else if (key == "collision_radius_curve") {
                std::stringstream curve_in(val);
                std::string token;
                chain_ref.collisionCurve.clear();
                while (std::getline(curve_in, token, ',') &&
                       chain_ref.collisionCurve.size() < static_cast<size_t>(kMaxRadiusCurveSamples)) {
                    const float sample = static_cast<float>(std::atof(Trim(token).c_str()));
                    chain_ref.collisionCurve.push_back(sample > 0.0f && sample < 100.0f ? sample : 0.0f);
                }
            } else if (key == "collider_count") {
                const int count = std::atoi(val.c_str());
                if (count > 0 && count <= kMaxCollidersPerChain) chain_ref.colliders.resize(count);
            } else if (key.rfind("collider_", 0) == 0) {
                const size_t under = key.find('_', 9);
                if (under != std::string::npos) {
                    const int cIdx = std::atoi(key.substr(9, under - 9).c_str());
                    const std::string subKey = key.substr(under + 1);
                    if (cIdx >= 0 && cIdx < kMaxCollidersPerChain) {
                        if (cIdx >= static_cast<int>(chain_ref.colliders.size())) chain_ref.colliders.resize(cIdx + 1);
                        ColliderCfg& collider = chain_ref.colliders[cIdx];
                        if (subKey == "name") collider.name = val;
                        else if (subKey == "bone_tag") collider.boneTag = std::atoi(val.c_str());
                        else if (subKey == "shape") collider.shape = std::atoi(val.c_str());
                        else if (subKey == "radius") collider.radius = static_cast<float>(std::atof(val.c_str()));
                        else if (subKey == "height") collider.height = static_cast<float>(std::atof(val.c_str()));
                        else if (subKey == "pos") collider.pos = ParseVec3(val, {0.0f, 0.0f, 0.0f});
                        else if (subKey == "axis") collider.axis = VecNorm(ParseVec3(val, {0.0f, 0.0f, 1.0f}));
                        else if (subKey == "inside") collider.inside = std::atoi(val.c_str()) != 0;
                        else if (subKey == "bones_as_spheres") collider.bonesAsSpheres = std::atoi(val.c_str()) != 0;
                    }
                }
            } else if (key.rfind("bone_", 0) == 0) {
                size_t under = key.find('_', 5);
                if (under != std::string::npos) {
                    int bIdx = std::atoi(key.substr(5, under - 5).c_str());
                    std::string subKey = key.substr(under + 1);
                    if (bIdx >= 0 && bIdx < kMaxBonesPerChain) {
                        if (bIdx >= static_cast<int>(chain_ref.bones.size())) {
                            chain_ref.bones.resize(bIdx + 1);
                        }
                        BoneNodeCfg& bone_node = chain_ref.bones[bIdx];
                        if (subKey == "name") bone_node.name = val;
                        else if (subKey == "tag") bone_node.tag = std::atoi(val.c_str());
                        else if (subKey == "max_angle") {
                            bone_node.maxAngleDeg = static_cast<float>(std::atof(val.c_str()));
                        } else if (subKey == "joints") {
                            bone_node.joints = std::atoi(val.c_str());
                        } else if (subKey == "local_pos") {
                            bone_node.localPos = ParseVec3(val, {0.0f, 0.0f, 0.0f});
                        } else if (subKey == "local_rot") {
                            bone_node.localRot = ParseQuat(val);
                        } else if (subKey == "limit_axis") {
                            bone_node.limitAxisLocal =
                                VecNorm(ParseVec3(val, {0.0f, 1.0f, 0.0f}));
                        }
                    }
                }
            }
        } else if (activeBlinkIdx >= 0) {
            BlinkProfile& blink_prof = outCfg.blinkProfiles[activeBlinkIdx];
            if (key == "model") blink_prof.model = val;
            else if (key == "enabled") blink_prof.enabled = (std::atoi(val.c_str()) != 0);
            else if (key == "min_interval") {
                blink_prof.minInterval = static_cast<float>(std::atof(val.c_str()));
            } else if (key == "max_interval") {
                blink_prof.maxInterval = static_cast<float>(std::atof(val.c_str()));
            } else if (key == "blink_duration") {
                blink_prof.blinkDuration = static_cast<float>(std::atof(val.c_str()));
            } else if (key == "double_blink_chance") {
                blink_prof.doubleBlinkChance = static_cast<float>(std::atof(val.c_str()));
            } else if (key == "max_blink") {
                blink_prof.maxBlink = static_cast<float>(std::atof(val.c_str()));
            } else if (key == "bone_count") {
                int count = std::atoi(val.c_str());
                if (count > 0 && count <= kMaxBlinkBonesPerProfile) blink_prof.bones.resize(count);
            } else if (key.rfind("bone_", 0) == 0) {
                size_t under = key.find('_', 5);
                if (under != std::string::npos) {
                    int bIdx = std::atoi(key.substr(5, under - 5).c_str());
                    std::string subKey = key.substr(under + 1);
                    if (bIdx >= 0 && bIdx < kMaxBlinkBonesPerProfile) {
                        if (bIdx >= static_cast<int>(blink_prof.bones.size())) {
                            blink_prof.bones.resize(bIdx + 1);
                        }
                        BlinkBoneNode& bone_node = blink_prof.bones[bIdx];
                        if (subKey == "name") bone_node.name = val;
                        else if (subKey == "tag") bone_node.tag = std::atoi(val.c_str());
                        else if (subKey == "parent_tag") {
                            bone_node.parentTag = std::atoi(val.c_str());
                        } else if (subKey == "local_pos") {
                            bone_node.localPos = ParseVec3(val, {0.0f, 0.0f, 0.0f});
                        } else if (subKey == "local_rot") {
                            bone_node.localRot = ParseQuat(val);
                        } else if (subKey == "delta_pos") {
                            bone_node.deltaPos = ParseVec3(val, {0.0f, 0.0f, 0.0f});
                        } else if (subKey == "delta_rot") {
                            bone_node.deltaRot = QuatNorm(ParseQuat(val));
                        }
                    }
                }
            }
        } else if (activeMouthIdx >= 0) {
            MouthProfile& mouth_prof = outCfg.mouthProfiles[activeMouthIdx];
            if (key == "model") mouth_prof.model = val;
            else if (key == "disable_idle_open") {
                mouth_prof.disableIdleOpen = (std::atoi(val.c_str()) != 0);
            }
        } else if (activeConIdx >= 0) {
            ConstraintCfg& con_cfg = outCfg.constraints[activeConIdx];
            if (key == "model") con_cfg.model = val;
            else if (key == "name") con_cfg.name = val;
            else if (key == "tag") con_cfg.tag = std::atoi(val.c_str());
            else if (key == "parent_name") con_cfg.parentName = val;
            else if (key == "parent_tag") con_cfg.parentTag = std::atoi(val.c_str());
            else if (key == "kind") con_cfg.kind = std::atoi(val.c_str());
            else if (key == "global_weight") con_cfg.globalWeight = static_cast<float>(std::atof(val.c_str()));
            else if (key == "axes_mask") con_cfg.axesMask = std::atoi(val.c_str());
            else if (key == "solve_local") con_cfg.solveLocal = (std::atoi(val.c_str()) != 0);
            else if (key == "rest_local_pos") con_cfg.restLocalPos = ParseVec3(val, {0.0f, 0.0f, 0.0f});
            else if (key == "rest_local_rot") con_cfg.restLocalRot = ParseQuat(val);
            else if (key == "rest_obj_pos") con_cfg.restObjPos = ParseVec3(val, {0.0f, 0.0f, 0.0f});
            else if (key == "rest_obj_rot") con_cfg.restObjRot = ParseQuat(val);
            else if (key == "aim_dir_obj") con_cfg.aimDirObj = VecNorm(ParseVec3(val, {0.0f, 0.0f, 1.0f}));
            else if (key == "source_count") {
                const int cnt = std::atoi(val.c_str());
                if (cnt > 0 && cnt <= kMaxConstraintSources) con_cfg.sources.resize(cnt);
            } else if (key.rfind("src_", 0) == 0) {
                const size_t under = key.find('_', 4);
                if (under != std::string::npos) {
                    const int sIdx = std::atoi(key.substr(4, under - 4).c_str());
                    const std::string subKey = key.substr(under + 1);
                    if (sIdx >= 0 && sIdx < kMaxConstraintSources) {
                        if (sIdx >= static_cast<int>(con_cfg.sources.size())) con_cfg.sources.resize(sIdx + 1);
                        ConstraintSourceCfg& src = con_cfg.sources[sIdx];
                        if (subKey == "name") src.name = val;
                        else if (subKey == "tag") src.tag = std::atoi(val.c_str());
                        else if (subKey == "parent_tag") src.parentTag = std::atoi(val.c_str());
                        else if (subKey == "weight") src.weight = static_cast<float>(std::atof(val.c_str()));
                        else if (subKey == "rest_pos") src.restObjPos = ParseVec3(val, {0.0f, 0.0f, 0.0f});
                        else if (subKey == "rest_rot") src.restObjRot = ParseQuat(val);
                        else if (subKey == "rest_local_rot") src.restLocalRot = ParseQuat(val);
                    }
                }
            }
        }
    }

    outCfg.targetModelHash = JoaatLower(outCfg.targetPedModel);
    for (PhysBoneChain& chain_ref : outCfg.chains) {
        chain_ref.modelHash =
            (chain_ref.model.empty() || chain_ref.model == "all") ? 0U : JoaatLower(chain_ref.model);
        size_t nodeCount = chain_ref.bones.size();
        chain_ref.segLengths.assign(nodeCount > 1 ? nodeCount - 1 : 0, 0.03f);
        for (size_t idx = 0; idx + 1 < nodeCount; ++idx) {
            chain_ref.segLengths[idx] = VecLen(chain_ref.bones[idx + 1].localPos);
        }
        for (ChainVariant& variant : chain_ref.variants) {
            if (variant.bones.size() > nodeCount) variant.bones.resize(nodeCount);  // simulated in the chain's buffers
            const size_t count = variant.bones.size();
            variant.segLengths.assign(count > 1 ? count - 1 : 0, 0.03f);
            for (size_t idx = 0; idx + 1 < count; ++idx) variant.segLengths[idx] = VecLen(variant.bones[idx + 1].localPos);
            for (size_t idx = 0; idx < count && nodeCount > 0; ++idx) {
                const BoneNodeCfg& own = chain_ref.bones[idx < nodeCount ? idx : nodeCount - 1];
                variant.bones[idx].maxAngleDeg = own.maxAngleDeg;
            }
        }
        chain_ref.prevPosePos.assign(nodeCount, {0.0f, 0.0f, 0.0f});
        chain_ref.worldPos.assign(nodeCount, {0.0f, 0.0f, 0.0f});
        chain_ref.prevWorldPos.assign(nodeCount, {0.0f, 0.0f, 0.0f});
    }
    for (BlinkProfile& blink_prof : outCfg.blinkProfiles) {
        blink_prof.modelHash = (blink_prof.model.empty() || blink_prof.model == "all")
                                   ? 0U
                                   : JoaatLower(blink_prof.model);
        if (blink_prof.minInterval < 0.4f) blink_prof.minInterval = 0.4f;
        if (blink_prof.maxInterval < blink_prof.minInterval) {
            blink_prof.maxInterval = blink_prof.minInterval + 0.5f;
        }
        if (blink_prof.blinkDuration < 0.08f) blink_prof.blinkDuration = 0.08f;
        if (blink_prof.maxBlink < 0.0f) blink_prof.maxBlink = 0.0f;
        if (blink_prof.maxBlink > 1.5f) blink_prof.maxBlink = 1.5f;
    }
    for (MouthProfile& mouth_prof : outCfg.mouthProfiles) {
        mouth_prof.modelHash = (mouth_prof.model.empty() || mouth_prof.model == "all")
                                   ? 0U
                                   : JoaatLower(mouth_prof.model);
    }
    for (ConstraintCfg& con_cfg : outCfg.constraints) {
        con_cfg.modelHash = (con_cfg.model.empty() || con_cfg.model == "all")
                                ? 0U
                                : JoaatLower(con_cfg.model);
    }
    return !outCfg.chains.empty() || !outCfg.blinkProfiles.empty() ||
           !outCfg.mouthProfiles.empty() || !outCfg.constraints.empty() ||
           outCfg.disableIdleMouthDefault;
}

/**
 * Chains that drive a model: its own, plus the ownerless ones. Custom bone tags are short hashes, so a leftover
 * chain with no owner can resolve to a bone of this model; it never takes a tag the model's own chains use.
 */
inline std::vector<PhysBoneChain> SelectChainsForModel(const std::vector<PhysBoneChain>& all, uint32_t pedModelHash) {
    std::set<int> ownTags;
    for (const PhysBoneChain& chain_ref : all) {
        if (pedModelHash == 0U || chain_ref.modelHash != pedModelHash) continue;
        for (const BoneNodeCfg& bone_node : chain_ref.bones) ownTags.insert(bone_node.tag);
    }
    std::vector<PhysBoneChain> picked;
    for (const PhysBoneChain& chain_ref : all) {
        bool wanted = chain_ref.modelHash == pedModelHash;
        if (!wanted && chain_ref.modelHash == 0U) {
            wanted = true;
            for (const BoneNodeCfg& bone_node : chain_ref.bones) wanted = wanted && ownTags.count(bone_node.tag) == 0;
        }
        if (wanted) picked.push_back(chain_ref);
    }
    return picked;
}

inline std::vector<ConstraintCfg> SelectConstraintsForModel(
    const std::vector<ConstraintCfg>& all,
    uint32_t pedModelHash
) {
    std::vector<ConstraintCfg> picked;
    for (const ConstraintCfg& con : all) {
        if (con.modelHash == pedModelHash || con.modelHash == 0U) {
            picked.push_back(con);
        }
    }
    return picked;
}

}  // namespace gtav_physbones
