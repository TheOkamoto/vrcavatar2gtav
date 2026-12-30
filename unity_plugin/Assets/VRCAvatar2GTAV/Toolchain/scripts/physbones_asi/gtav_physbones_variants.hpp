#pragma once
/*
 * gtav_physbones_variants.hpp
 * ===========================
 * Hot swap of hairstyles on shared bones. The shown hairstyle and the ones the menu keeps hidden are weighted to the
 * same custom bones; when the menu switches, the chain is simulated with the other strand's own rest bones and
 * physics, and the result is written back relative to the pose the shared bones were skinned in.
 */
#include <algorithm>

#include "gtav_physbones_config.hpp"

namespace gtav_physbones {

/** FNV-1a of a lower case object name: what the animator publishes for each hidden object. */
inline uint32_t U2RObjectHash(const std::string& name) {
    uint32_t hash = 2166136261u;
    for (const char letter : name) hash = (hash ^ static_cast<uint8_t>(letter >= 'A' && letter <= 'Z' ? letter + 32 : letter)) * 16777619u;
    return hash;
}

/** The hidden objects the animator publishes for `model` (see vtoon_asi/u2r/u2r_hidden_objects.hpp). */
/** -1: nothing to read for this model right now (no animator yet, or a torn read). */
inline int ReadHiddenObjects(uint32_t model, uint32_t (&out)[96]) {
    struct Shared { uint32_t magic; volatile LONG seq; uint32_t model; uint32_t count; uint32_t hash[96]; };
    static const Shared* view = nullptr;
    static ULONGLONG probedMs = 0u;
    if (!view) {
        const ULONGLONG now = GetTickCount64();
        if (now - probedMs < 500u) return -1;
        probedMs = now;
        char name[80]{};
        std::snprintf(name, sizeof(name), "Local\\VRC2GTAV_HiddenObjects_%lu", GetCurrentProcessId());
        HANDLE mapping = OpenFileMappingA(FILE_MAP_READ, FALSE, name);
        if (!mapping) return -1;
        view = static_cast<const Shared*>(MapViewOfFile(mapping, FILE_MAP_READ, 0u, 0u, sizeof(Shared)));
        CloseHandle(mapping);
        if (!view) return -1;
    }
    const LONG before = view->seq;
    MemoryBarrier();
    if ((before & 1) != 0 || view->magic != 0x44484255u || view->model != model) return -1;
    const uint32_t count = view->count < 96u ? view->count : 96u;
    for (uint32_t index = 0; index < count; ++index) out[index] = view->hash[index];
    MemoryBarrier();
    return view->seq == before ? static_cast<int>(count) : -1;
}

/** The variant to simulate: its object is shown and the hairstyle the bones were made for is not. -1: the own one. */
inline int PickChainVariant(const PhysBoneChain& chain, const uint32_t* hidden, uint32_t hiddenCount) {
    auto isHidden = [&](const std::string& name) {
        return std::find(hidden, hidden + hiddenCount, U2RObjectHash(name)) != hidden + hiddenCount;
    };
    if (hiddenCount == 0u || std::none_of(chain.toggleObjects.begin(), chain.toggleObjects.end(), isHidden)) return -1;
    for (size_t number = 0; number < chain.variants.size(); ++number) {
        const ChainVariant& variant = chain.variants[number];
        if (variant.bones.size() >= 2 && !isHidden(variant.object)) return static_cast<int>(number);
    }
    return -1;
}

/** Puts a variant's physics on the chain (or the chain's own back) and restarts the simulation from the pose. */
inline void SelectChainVariant(PhysBoneChain& chain, int number) {
    if (number == chain.activeVariant || number >= static_cast<int>(chain.variants.size())) return;
    if (chain.activeVariant < 0) {
        ChainVariant& own = chain.authored;
        own.pull = chain.pull; own.spring = chain.spring; own.stiffness = chain.stiffness; own.gravity = chain.gravity;
        own.gravityFalloff = chain.gravityFalloff; own.immobile = chain.immobile; own.maxAngleX = chain.maxAngleX;
        own.maxAngleZ = chain.maxAngleZ; own.immobileType = chain.immobileType;
        own.integrationType = chain.integrationType; own.limitType = chain.limitType; own.version = chain.version;
        own.segLengths = chain.segLengths;
    }
    const ChainVariant& next = number < 0 ? chain.authored : chain.variants[number];
    chain.pull = next.pull; chain.spring = next.spring; chain.stiffness = next.stiffness; chain.gravity = next.gravity;
    chain.gravityFalloff = next.gravityFalloff; chain.immobile = next.immobile; chain.maxAngleX = next.maxAngleX;
    chain.maxAngleZ = next.maxAngleZ; chain.immobileType = next.immobileType;
    chain.integrationType = next.integrationType; chain.limitType = next.limitType; chain.version = next.version;
    chain.segLengths = next.segLengths;
    chain.activeVariant = number;
    chain.initialized = false;
}

/** The bones to simulate: the active variant's strand, else the chain's own. */
inline const std::vector<BoneNodeCfg>& SimulatedBones(const PhysBoneChain& chain) {
    return chain.activeVariant < 0 ? chain.bones : chain.variants[chain.activeVariant].bones;
}

/**
 * The vertices were skinned on the shared bones' rest pose, not on the variant's: each shared bone gets the rotation
 * its variant segment made from rest, about that segment's own pivot. `simPos`/`simRot` are the simulated variant
 * nodes in the simulation frame (world axes, origin near the ped: see TrackedPedSlot::simOrigin) and come back as the shared bones' transforms in that frame; returns how many.
 */
inline size_t RebindToSharedBones(const PhysBoneChain& chain, const Vec3& parentPos, const Quat& parentRot,
                                  Vec3* simPos, Quat* simRot, size_t simCount) {
    const std::vector<BoneNodeCfg>& strand = SimulatedBones(chain);
    const size_t count = chain.bones.size();
    Vec3 strandPos[kMaxBonesPerChain]{}, ownPos[kMaxBonesPerChain]{};
    Quat strandRot[kMaxBonesPerChain]{}, ownRot[kMaxBonesPerChain]{};
    auto restOf = [&](const std::vector<BoneNodeCfg>& bones, size_t total, Vec3* pos, Quat* rot) {
        Vec3 point = parentPos;
        Quat turn = parentRot;
        for (size_t idx = 0; idx < total; ++idx) {
            point = VecAdd(point, QuatRotateVec(turn, bones[idx].localPos));
            turn = QuatNorm(QuatMul(turn, bones[idx].localRot));
            pos[idx] = point;
            rot[idx] = turn;
        }
    };
    restOf(strand, simCount, strandPos, strandRot);
    restOf(chain.bones, count, ownPos, ownRot);
    Vec3 outPos[kMaxBonesPerChain]{};
    Quat outRot[kMaxBonesPerChain]{};
    for (size_t idx = 0; idx < count; ++idx) {
        const size_t node = idx < simCount ? idx : simCount - 1;
        const Quat turned = QuatNorm(QuatMul(simRot[node], QuatConj(strandRot[node])));
        outRot[idx] = QuatNorm(QuatMul(turned, ownRot[idx]));
        outPos[idx] = VecAdd(simPos[node], QuatRotateVec(turned, VecSub(ownPos[idx], strandPos[node])));
    }
    for (size_t idx = 0; idx < count; ++idx) {
        simPos[idx] = outPos[idx];
        simRot[idx] = outRot[idx];
    }
    return count;
}

}  // namespace gtav_physbones
