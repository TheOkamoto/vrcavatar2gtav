// Offline end to end test of the cloth in the Enhanced (standalone: tools/handoff/enhanced/cloth_host_test.bat): the REAL Legacy U2RClothPlayer (solver thread
// included) fed with a synthetic skeleton that sits in this process's memory in the layout of the game (a matrix = four columns of four floats), on the REAL
// cloth sheets of an avatar, while the ped stands, runs at 4 m/s and stops; its offsets go through the Enhanced morph host and must give, bit for bit, what the
// Legacy's whole-mesh composition gives. Skeleton lookup (the PhysBones resolver) is the next piece and is not part of this test.
#include <chrono>
#include <cmath>
#include <cstdio>
#include <fstream>
#include <iterator>
#include <random>

#include "u2r_morph_host_gen9.hpp"
#include "../../scripts/vtoon_asi/u2r/u2r_cloth_runtime.hpp"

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
// rigid inverse of a 3x4 matrix (rotation transposed, translation turned back)
u2r_cloth::Mat34 Inverse(const u2r_cloth::Mat34& matrix) {
    u2r_cloth::Mat34 out;
    for (int row = 0; row < 3; ++row)
        for (int col = 0; col < 3; ++col) out.cell[row * 4 + col] = matrix.cell[col * 4 + row];
    for (int row = 0; row < 3; ++row)
        out.cell[row * 4 + 3] = -(out.cell[row * 4 + 0] * matrix.cell[3] + out.cell[row * 4 + 1] * matrix.cell[7] + out.cell[row * 4 + 2] * matrix.cell[11]);
    return out;
}
// the game's layout: raw[column * 4 + row]
void WriteGameMatrix(float* raw, const u2r_cloth::Mat34& matrix) {
    for (int col = 0; col < 4; ++col) {
        for (int row = 0; row < 3; ++row) raw[col * 4 + row] = matrix.cell[row * 4 + col];
        raw[col * 4 + 3] = col == 3 ? 1.0f : 0.0f;
    }
}
U2RShapeValues Pose(const U2RMorphSet& set) {
    U2RShapeValues values;
    for (size_t index = 0; index < set.shapes.size(); index += 5)
        if (set.shapes[index].name.empty() || set.shapes[index].name[0] != '@') values[set.shapes[index].name] = {70.0f, 1.0f};
    return values;
}
}  // namespace

int main(int argc, char** argv) {
    const std::string path = argc > 1 ? argv[1] : "H:\\vrc2gtav_rebuild_test\\after9\\builder\\enhanced_build\\npcs\\player_one\\5_rpf_package\\animator_runtime\\u2r_morph.bin";
    std::ifstream file(path, std::ios::binary);
    const std::string bytes((std::istreambuf_iterator<char>(file)), {});
    U2RMorphSet set;
    if (bytes.empty() || !ParseU2RMorphFile(bytes, set) || set.cloths.empty()) {
        std::fprintf(stderr, "no cloth in %s\n", path.c_str());
        return 1;
    }
    size_t particles = 0;
    for (const auto& sheet : set.cloths) particles += sheet.particles.size();
    std::printf("%s: %zu cloth sheets, %zu particles, %u avatar vertices\n", path.c_str(), set.cloths.size(), particles, set.vertexCount);

    // the skeleton in memory: one slot per distinct bone tag of the sheets, at its rest pose (the inverse of its inverse bind)
    std::vector<uint32_t> tags;
    for (const auto& sheet : set.cloths)
        for (const auto& bone : sheet.bones)
            if (std::find(tags.begin(), tags.end(), bone.tag) == tags.end()) tags.push_back(bone.tag);
    std::vector<u2r_cloth::Mat34> rest(tags.size());
    for (const auto& sheet : set.cloths)
        for (const auto& bone : sheet.bones) rest[std::find(tags.begin(), tags.end(), bone.tag) - tags.begin()] = Inverse(bone.inverseBind);
    std::vector<float> objectMats(tags.size() * 16u), pedMatrix(16u);
    gtav_vtoon::U2RClothPose pose;
    // the model hash comes from the NAME OF THE AVATAR FOLDER in the Legacy (U2RMorphRuntime::LoadAll), not from the file: pedName is empty in the .bin
    const uint32_t model = gtav_vtoon::U2RJoaat(argc > 2 ? argv[2] : "player_one");
    pose.model = model;
    pose.objectMats = reinterpret_cast<uint64_t>(objectMats.data());
    pose.pedMatrix = reinterpret_cast<uint64_t>(pedMatrix.data());
    pose.boneCount = static_cast<uint32_t>(tags.size());
    for (size_t index = 0; index < tags.size(); ++index) pose.boneByTag[tags[index]] = static_cast<int>(index);

    // the mesh the avatar draws, through the sidecar, and the host that composes it
    std::mt19937 random(4242);
    std::vector<int32_t> ids(set.vertexCount);
    for (uint32_t id = 0; id < set.vertexCount; ++id) ids[id] = static_cast<int32_t>(id);
    std::shuffle(ids.begin(), ids.end(), random);
    u2r_gen9::Sidecar written;
    u2r_gen9::Mesh mesh;
    mesh.indices = 57999;
    mesh.stride = 72;
    mesh.vertexCount = set.vertexCount;
    mesh.bytes = mesh.vertexCount * 72u;
    mesh.vertexIds = ids;
    mesh.original.resize(mesh.bytes);
    std::uniform_real_distribution<float> position(-1.0f, 1.0f);
    for (uint32_t vertex = 0; vertex < mesh.vertexCount; ++vertex) {
        float xyz[3] = {position(random), position(random), position(random)};
        std::memcpy(&mesh.original[size_t(vertex) * 72], xyz, sizeof(xyz));
        for (uint32_t at = 12; at < 72; ++at) mesh.original[size_t(vertex) * 72 + at] = static_cast<uint8_t>(random());
    }
    written.meshes = {mesh};
    const auto encoded = u2r_gen9::Write(written);
    u2r_gen9::Sidecar sidecar;
    std::string error;
    Expect(u2r_gen9::Parse(encoded.data(), encoded.size(), sidecar, error, set.vertexCount), "sidecar parses");
    Host host(set, sidecar);
    std::vector<uint8_t> pool = sidecar.meshes[0].original;
    const auto values = Pose(set);

    gtav_vtoon::U2RClothPlayer player;
    const std::vector<char> hidden(set.cloths.size(), 0);
    const double ticksPerSecond = 1000.0;
    const long long frameTicks = 1000 / 60 + 1;  // ~16.7 ms
    const float seconds = 1.0f / 60.0f;
    double advanceMicros = 0, hostMicros = 0, solveMillis = 0;
    size_t clothFrames = 0, written_bytes = 0, runBytes = 0, runFrames = 0;
    float maxStill = 0, maxRun = 0, maxStopped = 0, maxLate = 0;  // maxLate: the last 15 frames after stopping
    long long ticks = 1000;
    const int still = 60, run = 120, stop = 90;
    for (int frame = 0; frame < still + run + stop; ++frame) {
        ticks += frameTicks;
        const bool running = frame >= still && frame < still + run;
        const float travelled = running ? 4.0f * seconds * float(frame - still + 1) : (frame >= still + run ? 4.0f * seconds * float(run) : 0.0f);
        u2r_cloth::Mat34 ped;  // identity turn, the ped walks along +Y
        ped.cell[0] = ped.cell[5] = ped.cell[10] = 1.0f;
        ped.cell[7] = travelled;
        WriteGameMatrix(pedMatrix.data(), ped);
        const float bob = running ? 0.03f * std::sin(6.2831853f * 2.5f * float(frame - still) * seconds) : 0.0f;
        for (size_t index = 0; index < tags.size(); ++index) {
            u2r_cloth::Mat34 bone = rest[index];
            bone.cell[11] += bob;
            WriteGameMatrix(&objectMats[index * 16u], bone);
        }
        const auto before = std::chrono::steady_clock::now();
        const bool have = player.Advance(set.cloths, hidden, model, pose, ticks, ticksPerSecond, set.vertexCount);
        advanceMicros += std::chrono::duration<double, std::micro>(std::chrono::steady_clock::now() - before).count();
        if (!have) continue;  // the solver answers one frame late
        ++clothFrames;
        solveMillis += player.SolveMillis();
        const std::vector<float>& offsets = player.Offsets();
        float largest = 0;
        bool finite = offsets.size() == size_t(set.vertexCount) * 3u;
        for (float value : offsets) {
            finite = finite && std::isfinite(value);
            largest = (std::max)(largest, std::fabs(value));
        }
        Expect(finite, "the cloth offsets are finite and one triple per avatar vertex");
        (frame < still ? maxStill : running ? maxRun : maxStopped) = (std::max)(frame < still ? maxStill : running ? maxRun : maxStopped, largest);
        if (frame >= still + run + stop - 15) maxLate = (std::max)(maxLate, largest);
        const auto hostBefore = std::chrono::steady_clock::now();
        const auto updates = host.Evaluate(values, &offsets, {frame * double(seconds), true, true});
        hostMicros += std::chrono::duration<double, std::micro>(std::chrono::steady_clock::now() - hostBefore).count();
        for (const Update& update : updates) {
            written_bytes += update.bytes.size();
            if (running) runBytes += update.bytes.size();
            for (const Run& r : update.runs) std::memcpy(pool.data() + size_t(r.first) * 72, update.bytes.data() + r.at, size_t(r.count) * 72);
        }
        if (running && !updates.empty()) ++runFrames;
        const auto truth = Compose(sidecar.meshes[0], host.Moved(), host.Hidden(), &offsets, &host.Loops(0), &host.Poses());
        if (!(pool == truth)) {
            Expect(false, "the pool written by the cloth runs equals the whole-mesh composition (Legacy)");
            break;
        }
    }
    std::printf("solver: still max %.4f m, running max %.4f m, after stopping max %.4f m (swing), last 15 frames max %.4f m\n", maxStill, maxRun, maxStopped, maxLate);
    std::printf("per frame: Advance %.1f us on the calling thread, solve %.3f ms on its own thread, host %.1f us; running frames wrote %.0f KB each\n",
                advanceMicros / (still + run + stop), solveMillis / double(clothFrames ? clothFrames : 1), hostMicros / double(clothFrames ? clothFrames : 1),
                runFrames ? double(runBytes) / double(runFrames) / 1024.0 : 0.0);
    Expect(clothFrames > 100, "the solver answered on most frames");
    Expect(maxRun > 0.005f && maxRun < 1.0f, "running moves the cloth by a believable amount (5 mm to 1 m)");
    Expect(maxRun > maxStill * 2.0f, "running moves the cloth more than standing still");
    Expect(maxLate < maxStopped * 0.5f, "after the sudden stop the swing dies down: the last frames are under half of the swing");
    Expect(written_bytes > 0, "the cloth produced writes");
    Expect(advanceMicros / (still + run + stop) < 2000.0, "the calling thread spends well under 2 ms per frame on the cloth");
    std::printf("%s (%d failures)\n", failures ? "FAILED" : "OK: cloth host end to end", failures);
    return failures ? 2 : 0;
}
