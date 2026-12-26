// Offline test of u2r_morph_host_gen9.hpp on a REAL u2r_morph.bin (standalone: tools/handoff/enhanced/morph_host_test.bat, run for the NiS and for the Shinra).
// No GPU. The meshes are synthetic (ids shuffled, seam duplicates, vertices with id -1) built through the sidecar format, so its round trip is part of the test.
// The truth every fast path is compared with is the Legacy's slow path: Compose of the whole mesh + the loops (U2RMorphRuntime::Upload).
#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <fstream>
#include <iterator>
#include <random>

#include "u2r_morph_host_gen9.hpp"

namespace {
using namespace u2r_morph_gen9;
using gtav_vtoon::U2RMorphSet;
using gtav_vtoon::U2RShapeValues;
int failures = 0;
void Expect(bool condition, const char* what) {
    if (!condition) {
        std::printf("FAIL %s\n", what);
        ++failures;
    }
}
U2RShapeValues Pose(const U2RMorphSet& set, int which) {
    U2RShapeValues values;
    size_t toggle = 0;
    for (size_t index = 0; index < set.shapes.size(); ++index) {
        const std::string& name = set.shapes[index].name;
        if (!name.empty() && name[0] == '@') {
            const bool off = which == 0 ? toggle < 4 : (toggle >= 2 && toggle < 8);
            values[name] = {off ? 0.0f : 100.0f, 1.0f};
            ++toggle;
        } else if ((which == 0 && index % 5 == 0) || (which == 1 && index % 7 == 0)) {
            values[name] = {which == 0 ? 70.0f : 40.0f, 1.0f};
        }
    }
    return values;
}
// the GPU copy of the runs, on the CPU
void ApplyUpdate(std::vector<uint8_t>& pool, const Update& update, uint32_t stride) {
    for (const Run& run : update.runs) std::memcpy(pool.data() + size_t(run.first) * stride, update.bytes.data() + run.at, size_t(run.count) * stride);
}
bool Same(const std::vector<uint8_t>& left, const std::vector<uint8_t>& right) { return left.size() == right.size() && !std::memcmp(left.data(), right.data(), left.size()); }
size_t UpdateBytes(const std::vector<Update>& updates) {
    size_t total = 0;
    for (const Update& update : updates) total += update.bytes.size();
    return total;
}
}  // namespace

int main(int argc, char** argv) {
    const std::string path = argc > 1 ? argv[1] : "H:\\vrc2gtav_rebuild_test\\after9\\builder\\enhanced_build\\npcs\\player_one\\5_rpf_package\\animator_runtime\\u2r_morph.bin";
    std::ifstream file(path, std::ios::binary);
    const std::string bytes((std::istreambuf_iterator<char>(file)), {});
    U2RMorphSet set;
    if (bytes.empty() || !ParseU2RMorphFile(bytes, set)) {
        std::fprintf(stderr, "cannot read %s\n", path.c_str());
        return 1;
    }
    size_t clothVertices = 0;
    for (char flag : set.cloth) clothVertices += flag != 0;
    std::printf("%s: %u avatar vertices, %zu shapes, %zu loop tracks, %zu vertices moved by a cloth\n", set.pedName.c_str(), set.vertexCount, set.shapes.size(), set.loops.size(),
                clothVertices);
    std::mt19937 random(777);
    auto make = [&](uint32_t indices, uint32_t stride, std::vector<int32_t> ids) {
        u2r_gen9::Mesh mesh;
        mesh.indices = indices;
        mesh.stride = stride;
        mesh.vertexCount = static_cast<uint32_t>(ids.size());
        mesh.bytes = mesh.vertexCount * stride;
        mesh.vertexIds = std::move(ids);
        std::uniform_real_distribution<float> position(-1.0f, 1.0f);
        mesh.original.resize(mesh.bytes);
        for (uint32_t vertex = 0; vertex < mesh.vertexCount; ++vertex) {
            float xyz[3] = {position(random), position(random), position(random)};
            std::memcpy(&mesh.original[size_t(vertex) * stride], xyz, sizeof(xyz));
            for (uint32_t at = 12; at < stride; ++at) mesh.original[size_t(vertex) * stride + at] = static_cast<uint8_t>(random());
        }
        return mesh;
    };
    std::vector<int32_t> big(set.vertexCount);
    for (uint32_t id = 0; id < set.vertexCount; ++id) big[id] = static_cast<int32_t>(id);
    std::shuffle(big.begin(), big.end(), random);
    for (uint32_t extra = 0; extra < set.vertexCount / 5; ++extra) big.push_back(static_cast<int32_t>(random() % set.vertexCount));
    for (int extra = 0; extra < 30; ++extra) big.push_back(-1);
    std::vector<int32_t> few;  // not `small`: windows.h defines it as a macro
    for (int index = 0; index < 500; ++index) few.push_back(index % 11 == 0 ? -1 : static_cast<int32_t>(random() % set.vertexCount));
    u2r_gen9::Sidecar written;
    written.meshes = {make(57999, 72, big), make(6870, 64, few)};
    const auto encoded = u2r_gen9::Write(written);
    u2r_gen9::Sidecar sidecar;
    std::string error;
    Expect(u2r_gen9::Parse(encoded.data(), encoded.size(), sidecar, error, set.vertexCount), "the sidecar of the test parses against the morph set");

    Host host(set, sidecar);
    std::vector<std::vector<uint8_t>> pool;  // what the "game" holds per mesh
    for (const auto& mesh : sidecar.meshes) pool.push_back(mesh.original);
    // the slow path of the Legacy for the state the host is in now, and the check that the pool written by runs agrees with it
    auto agrees = [&](const std::vector<float>* cloth, const char* what) {
        for (size_t mesh = 0; mesh < pool.size(); ++mesh) {
            const auto truth = Compose(sidecar.meshes[mesh], host.Moved(), host.Hidden(), cloth, &host.Loops(mesh), &host.Poses());
            Expect(Same(pool[mesh], host.Applied(mesh)), "the pool written by runs equals what the host believes it holds");
            Expect(Same(pool[mesh], truth), what);
        }
    };
    auto apply = [&](const std::vector<Update>& updates) {
        for (const Update& update : updates) ApplyUpdate(pool[update.mesh], update, sidecar.meshes[update.mesh].stride);
    };

    // 1. poses A -> B -> A with the clock running: the fast path agrees with the slow one every time and the toggles go back
    std::vector<uint8_t> afterFirst;
    const int sequence[3] = {0, 1, 0};
    for (int step = 0; step < 3; ++step) {
        const auto updates = host.Evaluate(Pose(set, sequence[step]), nullptr, {0.25 * step, false, true});
        Expect(!updates.empty(), "a pose with weights changes at least one mesh");
        apply(updates);
        agrees(nullptr, "pose: the runs agree with the whole-mesh composition (Compose + loops)");
        if (step == 0) afterFirst = pool[0];
        if (step == 2) Expect(Same(pool[0], afterFirst) || host.Animated(), "back to pose A gives pose A exactly (reversible)");
        std::printf("step %d (pose %c): %zu meshes updated, %zu bytes\n", step, sequence[step] == 0 ? 'A' : 'B', updates.size(), UpdateBytes(updates));
    }
    // 2. the clock alone: only the runs of the looping parts are composed and written, and the result is the whole-mesh composition at that time
    if (host.Animated()) {
        size_t smallest = ~size_t(0), largest = 0;
        for (double seconds : {0.0, 0.37, 1.05, 2.5, 7.77}) {
            const auto updates = host.Evaluate(Pose(set, 0), nullptr, {seconds, false, true});
            apply(updates);
            agrees(nullptr, "loops: the moved runs agree with the whole-mesh composition at that time");
            for (const Update& update : updates) {
                const auto moved = gtav_vtoon::U2RMovedRuns(sidecar.meshes[update.mesh].vertexIds, set.cloth, host.Loops(update.mesh));
                for (const Run& run : update.runs) {
                    bool inside = false;
                    for (const auto& range : moved) inside = inside || (run.first >= range.first && run.first + run.count <= range.second);
                    Expect(inside, "a run written for the clock lies inside the moved runs of the mesh");
                }
            }
            const size_t written = UpdateBytes(updates);
            smallest = (std::min)(smallest, written);
            largest = (std::max)(largest, written);
        }
        std::printf("loops: %zu to %zu bytes written per frame (a whole mesh is %zu)\n", smallest, largest, size_t(sidecar.meshes[0].bytes) + sidecar.meshes[1].bytes);
        Expect(largest < (sidecar.meshes[0].bytes + sidecar.meshes[1].bytes) / 4, "a frame of the loops writes a small part of the meshes");
    } else {
        std::printf("loops: this avatar has none\n");
    }
    // 3. cloth: new offsets on the vertices a cloth moves; the fast path (only the cloth runs) equals the whole-mesh composition
    if (clothVertices) {
        std::vector<float> cloth(static_cast<size_t>(set.vertexCount) * 3u, 0.0f);
        for (uint32_t id = 0; id < set.vertexCount; ++id)
            if (set.cloth[id]) cloth[id * 3u + 1] = 0.01f * float(1 + id % 13);
        const auto updates = host.Evaluate(Pose(set, 0), &cloth, {9.0, true, true});
        apply(updates);
        agrees(&cloth, "cloth: the cloth runs agree with the whole-mesh composition");
        std::printf("cloth: %zu bytes written for a new simulation result\n", UpdateBytes(updates));
        Expect(UpdateBytes(updates) > 0, "a new cloth result is written");
        for (const Update& update : updates)
            Expect(update.bytes.size() < sidecar.meshes[update.mesh].bytes / 2 + 1, "a cloth frame writes only a part of the mesh");
    } else {
        std::printf("cloth: this avatar has none\n");
    }
    // 4. an avatar that is not the active one keeps its weights (it only loops and drapes)
    {
        Host other(set, sidecar);
        other.Evaluate(Pose(set, 0), nullptr, {0.0, false, true});
        const auto hiddenBefore = other.Hidden();
        other.Evaluate(Pose(set, 1), nullptr, {1.0, false, false});
        Expect(other.Hidden() == hiddenBefore, "an inactive avatar does not take the weights of the animator");
        Host fresh(set, sidecar);
        fresh.Evaluate(Pose(set, 1), nullptr, {0.0, false, false});  // never active: the default weights, not the pose it was offered
        Host reference(set, sidecar);
        reference.Evaluate(U2RShapeValues{}, nullptr, {0.0, false, true});
        Expect(fresh.Hidden() == reference.Hidden(), "an avatar that was never active holds the default weights");
    }
    // 5. nothing moves: no loops and the weights unchanged -> nothing returned, and cheap
    {
        Host quiet(set, sidecar);
        quiet.Evaluate(Pose(set, 0), nullptr, {0.0, false, true});
        const auto start = std::chrono::steady_clock::now();
        size_t returned = 0;
        for (int frame = 0; frame < 500; ++frame) returned += quiet.Evaluate(Pose(set, 0), nullptr, {frame * 0.016, false, true}).size();
        const double perFrame = std::chrono::duration<double, std::micro>(std::chrono::steady_clock::now() - start).count() / 500.0;
        std::printf("a frame with nothing to write: %.1f microseconds (%s)\n", perFrame, quiet.Animated() ? "loops composed every frame" : "no loops, nothing composed");
        Expect(quiet.Animated() || returned == 0, "no loops and no change: nothing returned");
        Expect(perFrame < 2000.0, "a frame costs well under 2 ms");
    }
    // 6. only the position is ever written
    bool others = true;
    for (size_t mesh = 0; mesh < pool.size(); ++mesh)
        for (uint32_t vertex = 0; vertex < sidecar.meshes[mesh].vertexCount && others; ++vertex)
            others = !std::memcmp(&pool[mesh][size_t(vertex) * sidecar.meshes[mesh].stride + 12], &sidecar.meshes[mesh].original[size_t(vertex) * sidecar.meshes[mesh].stride + 12],
                                  sidecar.meshes[mesh].stride - 12);
    Expect(others, "only the positions are ever written: the other fields of every vertex stay as converted");
    std::printf("%s (%d failures)\n", failures ? "FAILED" : "OK: morph host", failures);
    return failures ? 2 : 0;
}
