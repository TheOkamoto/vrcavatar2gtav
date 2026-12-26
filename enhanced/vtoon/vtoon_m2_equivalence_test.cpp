// M2 offline experiment 5 (never part of the plugin build): the chain "the CPU composes like the Legacy, a GPU copy writes the moved runs into the pool" checked
// against the Legacy on the REAL u2r_morph.bin of an avatar (shapes, toggles, vertex ids). Factors, Offsets and U2RHiddenVertices are the Legacy's own functions
// (reached through the friend struct the Enhanced conversion already uses); Compose below mirrors U2RMorphRuntime::Compose line by line. The mesh is synthetic (the
// real vertices need the builder environment): the buffer vertices map to the avatar ids in a shuffled order with seam duplicates and vertices that are no
// avatar vertex at all (id -1). Three poses in a row (A, B, A again) prove the in-place rewrite also GOES BACK, which is what makes toggles reversible.
#include "vtoon_m2_gpu_test_rig.hpp"

#include <algorithm>
#include <cmath>
#include <fstream>
#include <iterator>
#include <limits>
#include <random>

#include "../../scripts/vtoon_asi/u2r/u2r_animator_runtime.hpp"

namespace gtav_vtoon {
struct U2RStartupPose {
    static void Evaluate(const U2RMorphSet& set, const U2RShapeValues& values, std::vector<float>& moved, std::vector<char>& hidden, size_t& active) {
        const auto factors = U2RMorphRuntime::Factors(set, values);
        moved = U2RMorphRuntime::Offsets(set, factors);
        hidden = U2RHiddenVertices(set, factors);
        active = 0;
        for (float factor : factors) active += factor != 0.0f;
    }
};
}  // namespace gtav_vtoon

using m2rig::Check;  // the DX() macro of the rig calls it unqualified

namespace {
using gtav_vtoon::U2RMorphSet;
using gtav_vtoon::U2RShapeValue;
using gtav_vtoon::U2RShapeValues;
using gtav_vtoon::U2RStartupPose;
constexpr UINT kStride = 72, kSliceOffset = 4096;

// the same lines as U2RMorphRuntime::Compose (no cloth, no loops)
std::vector<uint8_t> Compose(const std::vector<uint8_t>& base, const std::vector<int32_t>& ids, const std::vector<float>& moved, const std::vector<char>& hidden) {
    std::vector<uint8_t> bytes = base;
    const float gone = U2RHiddenCoord();
    for (size_t vertex = 0; vertex < ids.size(); ++vertex) {
        const int32_t vertexId = ids[vertex];
        if (vertexId < 0) continue;
        uint8_t* place = bytes.data() + vertex * kStride;
        float xyz[3];
        std::memcpy(xyz, place, sizeof(xyz));
        for (size_t axis = 0; axis < 3u; ++axis) {
            const size_t slot = static_cast<size_t>(vertexId) * 3u + axis;
            xyz[axis] = hidden[static_cast<size_t>(vertexId)] ? gone : xyz[axis] + moved[slot];
        }
        std::memcpy(place, xyz, sizeof(xyz));
    }
    return bytes;
}

struct Run { size_t first, count; };

// runs of buffer vertices whose bytes differ between what the pool holds and what must be there, gaps of up to 16 vertices merged
std::vector<Run> ChangedRuns(const std::vector<uint8_t>& applied, const std::vector<uint8_t>& wanted) {
    std::vector<Run> runs;
    const size_t vertices = applied.size() / kStride;
    for (size_t vertex = 0; vertex < vertices; ++vertex) {
        if (!std::memcmp(applied.data() + vertex * kStride, wanted.data() + vertex * kStride, kStride)) continue;
        if (!runs.empty() && vertex - (runs.back().first + runs.back().count) <= 16) runs.back().count = vertex + 1 - runs.back().first;
        else runs.push_back({vertex, 1});
    }
    return runs;
}

U2RShapeValues Pose(const U2RMorphSet& set, int which) {
    U2RShapeValues values;
    size_t toggle = 0;
    for (size_t index = 0; index < set.shapes.size(); ++index) {
        const std::string& name = set.shapes[index].name;
        if (!name.empty() && name[0] == '@') {
            const bool off = which == 0 ? toggle < 4 : (toggle >= 2 && toggle < 8);  // weight < 50 -> factor 1 -> hidden
            values[name] = {off ? 0.0f : 100.0f, 1.0f};
            ++toggle;
        } else if ((which == 0 && index % 5 == 0) || (which == 1 && index % 7 == 0)) {
            values[name] = {which == 0 ? 70.0f : 40.0f, 1.0f};
        }
    }
    return values;
}
}  // namespace

int main(int argc, char** argv) {
    try {
        const std::string path = argc > 1 ? argv[1] : "H:\\vrc2gtav_rebuild_test\\after9\\builder\\enhanced_build\\npcs\\player_one\\5_rpf_package\\animator_runtime\\u2r_morph.bin";
        std::ifstream file(path, std::ios::binary);
        const std::string bytes((std::istreambuf_iterator<char>(file)), {});
        U2RMorphSet set;
        if (bytes.empty() || !ParseU2RMorphFile(bytes, set)) {
            std::fprintf(stderr, "cannot read the morph file %s\n", path.c_str());
            return 1;
        }
        size_t toggles = 0;
        for (const auto& shape : set.shapes) toggles += !shape.name.empty() && shape.name[0] == '@';
        std::printf("%s: %u avatar vertices, %zu shapes (%zu toggles)\n", set.pedName.c_str(), set.vertexCount, set.shapes.size(), toggles);

        // the synthetic mesh: every id once in a shuffled order, ~20% seam duplicates, 50 vertices that belong to no shape
        std::mt19937 random(12345);
        std::vector<int32_t> ids(set.vertexCount);
        for (uint32_t id = 0; id < set.vertexCount; ++id) ids[id] = static_cast<int32_t>(id);
        std::shuffle(ids.begin(), ids.end(), random);
        for (uint32_t extra = 0; extra < set.vertexCount / 5; ++extra) ids.push_back(static_cast<int32_t>(random() % set.vertexCount));
        for (int extra = 0; extra < 50; ++extra) ids.push_back(-1);
        const size_t vertices = ids.size();
        std::vector<uint8_t> base(vertices * kStride);
        std::uniform_real_distribution<float> position(-1.0f, 1.0f);
        for (size_t vertex = 0; vertex < vertices; ++vertex) {
            float xyz[3] = {position(random), position(random), position(random)};
            std::memcpy(&base[vertex * kStride], xyz, sizeof(xyz));
            for (size_t at = 12; at < kStride; ++at) base[vertex * kStride + at] = static_cast<uint8_t>(random());
        }

        m2rig::Rig rig;
        m2rig::Setup(rig);
        const UINT64 poolSize = kSliceOffset + UINT64(vertices) * kStride;
        std::vector<uint8_t> pool(poolSize);
        for (size_t at = 0; at < kSliceOffset; ++at) pool[at] = static_cast<uint8_t>(at * 13u + 5u);  // other meshes of the game's pool
        std::memcpy(&pool[kSliceOffset], base.data(), base.size());
        auto gpuPool = rig.Buffer(poolSize, D3D12_HEAP_TYPE_DEFAULT, D3D12_RESOURCE_STATE_COMMON);
        auto upload = rig.Buffer(poolSize, D3D12_HEAP_TYPE_UPLOAD, D3D12_RESOURCE_STATE_GENERIC_READ);
        auto readback = rig.Buffer(poolSize, D3D12_HEAP_TYPE_READBACK, D3D12_RESOURCE_STATE_COPY_DEST);
        void* mapped = nullptr;
        DX(upload->Map(0, nullptr, &mapped));
        std::memcpy(mapped, pool.data(), poolSize);
        upload->Unmap(0, nullptr);
        rig.Begin();
        rig.list->CopyBufferRegion(gpuPool.Get(), 0, upload.Get(), 0, poolSize);
        rig.Run();

        std::vector<uint8_t> applied = base;  // what the pool holds for this mesh, mirrored on the CPU like Tracked::original
        std::vector<uint8_t> afterFirst;
        int failures = 0;
        const int sequence[3] = {0, 1, 0};
        for (int step = 0; step < 3; ++step) {
            std::vector<float> moved;
            std::vector<char> hidden;
            size_t active = 0;
            U2RStartupPose::Evaluate(set, Pose(set, sequence[step]), moved, hidden, active);
            const auto wanted = Compose(base, ids, moved, hidden);
            const auto runs = ChangedRuns(applied, wanted);
            size_t copied = 0, nan = 0, shifted = 0;
            for (const Run& run : runs) copied += run.count * kStride;
            for (size_t vertex = 0; vertex < vertices; ++vertex) {
                float xyz[3];
                std::memcpy(xyz, &wanted[vertex * kStride], sizeof(xyz));
                nan += std::isnan(xyz[0]);
                shifted += std::memcmp(&wanted[vertex * kStride], &base[vertex * kStride], 12) != 0 && !std::isnan(xyz[0]);
            }
            std::memcpy(&pool[kSliceOffset], wanted.data(), wanted.size());
            DX(upload->Map(0, nullptr, &mapped));
            std::memcpy(mapped, pool.data(), poolSize);
            upload->Unmap(0, nullptr);
            rig.Begin();
            for (const Run& run : runs) {
                const UINT64 at = kSliceOffset + UINT64(run.first) * kStride;
                rig.list->CopyBufferRegion(gpuPool.Get(), at, upload.Get(), at, UINT64(run.count) * kStride);
            }
            rig.Run();
            applied = wanted;
            // read the whole pool back and compare it with what the CPU says it must hold
            rig.Begin();
            rig.list->CopyBufferRegion(readback.Get(), 0, gpuPool.Get(), 0, poolSize);
            rig.Run();
            D3D12_RANGE range{0, size_t(poolSize)};
            DX(readback->Map(0, &range, &mapped));
            const bool exact = !std::memcmp(mapped, pool.data(), poolSize);
            readback->Unmap(0, nullptr);
            const bool trivial = active == 0 || (shifted == 0 && nan == 0);
            std::printf("step %d (pose %c): %zu shapes active | %zu vertices moved, %zu hidden (NaN) | %zu runs, %zu of %zu bytes copied (%.1f%%) | pool %s\n", step,
                        sequence[step] == 0 ? 'A' : 'B', active, shifted, nan, runs.size(), copied, wanted.size(), 100.0 * double(copied) / double(wanted.size()),
                        exact ? "exactly as composed" : "DIFFERENT");
            if (!exact) ++failures;
            if (trivial) { std::printf("  the pose did nothing: the test proves nothing for it\n"); ++failures; }
            if (step == 0) afterFirst = wanted;
            if (step == 2 && wanted != afterFirst) { std::printf("  going back to pose A did not give the first result\n"); ++failures; }
        }
        std::printf("\n%s\n", failures ? "FAILED" : "OK: the Legacy composition, written in place by runs, is exact, and it goes back to an earlier pose");
        return failures ? 2 : 0;
    } catch (const std::exception& failure) {
        std::fprintf(stderr, "test failed: %s\n", failure.what());
        return 1;
    }
}
