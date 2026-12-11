/*
 * u2r_variants_harness.cpp
 * ========================
 * Runs the hairstyle hot swap of gtav_physbones_variants.hpp on its own: parsing the INI keys, picking the variant
 * from the hidden objects, swapping the physics and writing the simulated strand back onto the shared bones.
 * Prints one `name=0/1` per check; test_suite_u2r_hotswap_layer.py reads them.
 */
#include <cstdio>

#include "gtav_physbones_variants.hpp"

using namespace gtav_physbones;

static bool Near(const Vec3& lhs, const Vec3& rhs) { return VecLen(VecSub(lhs, rhs)) < 1e-4f; }

int main() {
    PhysBoneChain chain;
    chain.pull = 0.2f;
    chain.segLengths = {0.1f};
    BoneNodeCfg first, second;
    first.localPos = {0.0f, 0.0f, 0.1f};
    second.localPos = {0.1f, 0.0f, 0.0f};
    chain.bones = {first, second};
    const char* keys[][2] = {
        {"toggle_objects", "hair a|head"}, {"variant_count", "1"}, {"variant_0_object", "hair b"},
        {"variant_0_pull", "0.7"}, {"variant_0_bone_count", "3"}, {"variant_0_bone_0_local_pos", "0, 0.2, 0.1"},
        {"variant_0_bone_1_local_pos", "0.05, 0, -0.1"}, {"variant_0_bone_2_local_pos", "0.05, 0, -0.1"},
    };
    bool parsed = true;
    for (const auto& key : keys) parsed = ParseVariantKey(chain, key[0], key[1]) && parsed;
    parsed = parsed && !ParseVariantKey(chain, "pull", "1") && chain.variants.size() == 1 &&
             chain.variants[0].bones.size() == 3 && chain.toggleObjects.size() == 2;
    std::printf("parsed=%d\n", parsed);
    if (!parsed) return 0;
    chain.variants[0].segLengths = {0.11f, 0.11f};

    const uint32_t hashA = U2RObjectHash("hair a"), hashB = U2RObjectHash("Hair B"), none[1] = {0u};
    const uint32_t hideA[1] = {hashA}, hideB[1] = {hashB}, hideBoth[2] = {hashA, hashB};
    std::printf("pick=%d\n", PickChainVariant(chain, none, 0u) == -1 && PickChainVariant(chain, hideB, 1u) == -1 &&
                                  PickChainVariant(chain, hideA, 1u) == 0 && PickChainVariant(chain, hideBoth, 2u) == -1);

    chain.initialized = true;
    SelectChainVariant(chain, 0);
    const bool swapped = chain.pull == 0.7f && !chain.initialized && SimulatedBones(chain).size() == 3 &&
                         chain.segLengths.size() == 2;
    chain.initialized = true;
    SelectChainVariant(chain, 0);
    const bool kept = chain.initialized;
    SelectChainVariant(chain, -1);
    std::printf("swap=%d\n", swapped && kept && chain.pull == 0.2f && chain.segLengths.size() == 1 &&
                                  SimulatedBones(chain).size() == 2);
    SelectChainVariant(chain, 0);

    // the strand at rest, then the whole of it turned about the parent: each shared bone must carry its vertices
    // exactly as the strand node it stands for would
    const Vec3 parentPos{1.0f, 2.0f, 3.0f};
    const float half = 0.35f;
    const Quat turns[2] = {{0.0f, 0.0f, 0.0f, 1.0f}, {std::sin(half), 0.0f, 0.0f, std::cos(half)}};
    bool rest = true, rigid = true;
    for (int pass = 0; pass < 2; ++pass) {
        const Quat turn = turns[pass];
        Vec3 strandPos[3], simPos[kMaxBonesPerChain], point = parentPos;
        Quat simRot[kMaxBonesPerChain];
        for (int node = 0; node < 3; ++node) {
            point = VecAdd(point, chain.variants[0].bones[node].localPos);
            strandPos[node] = point;
            simPos[node] = VecAdd(parentPos, QuatRotateVec(turn, VecSub(point, parentPos)));
            simRot[node] = turn;
        }
        const size_t count = RebindToSharedBones(chain, parentPos, turns[0], simPos, simRot, 3u);
        Vec3 own = parentPos;
        for (size_t bone = 0; bone < count; ++bone) {
            own = VecAdd(own, chain.bones[bone].localPos);
            const Vec3 vertex = VecAdd(own, {0.02f, 0.03f, 0.04f});
            const Vec3 moved = VecAdd(simPos[bone], QuatRotateVec(simRot[bone], VecSub(vertex, own)));
            const Vec3 wanted = VecAdd(parentPos, QuatRotateVec(turn, VecSub(vertex, parentPos)));
            (pass == 0 ? rest : rigid) = (pass == 0 ? rest : rigid) && count == 2u && Near(moved, wanted);
        }
    }
    std::printf("rest=%d\nrigid=%d\n", rest, rigid);
    return 0;
}
