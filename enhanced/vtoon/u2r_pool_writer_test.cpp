// Offline test of the pool writer (WARP + debug layer; standalone: tools/handoff/enhanced/pool_writer_test.bat): the morph host of the Enhanced on the REAL NiS
// morph (poses, cloth frames), its runs copied into a GPU pool by the three-slot ring writer while frames overlap, slots that are still busy making the caller keep
// its updates for the next frame, and the pool read back at the end must hold exactly what the host believes. Then the game "streams the mesh in again" (the pool
// is given the converted originals back), Invalidate is called, and the host must put every difference back.
#include "vtoon_m2_gpu_test_rig.hpp"

#include <algorithm>
#include <cmath>
#include <fstream>
#include <iterator>
#include <random>

#include "u2r_pool_writer_gen9.hpp"

using m2rig::Check;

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
void Idle(m2rig::Rig& rig) {
    DX(rig.queue->Signal(rig.fence.Get(), ++rig.fenceValue));
    HANDLE done = CreateEventW(nullptr, FALSE, FALSE, nullptr);
    DX(rig.fence->SetEventOnCompletion(rig.fenceValue, done));
    WaitForSingleObject(done, 60000);
    CloseHandle(done);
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
}  // namespace

int main(int argc, char** argv) {
    try {
        const std::string path = argc > 1 ? argv[1] : "H:\\vrc2gtav_rebuild_test\\after9\\builder\\enhanced_build\\npcs\\player_one\\5_rpf_package\\animator_runtime\\u2r_morph.bin";
        std::ifstream file(path, std::ios::binary);
        const std::string bytes((std::istreambuf_iterator<char>(file)), {});
        U2RMorphSet set;
        if (bytes.empty() || !ParseU2RMorphFile(bytes, set)) return 1;
        std::mt19937 random(99);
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
        std::vector<int32_t> few;
        for (int index = 0; index < 500; ++index) few.push_back(index % 11 == 0 ? -1 : static_cast<int32_t>(random() % set.vertexCount));
        u2r_gen9::Sidecar written;
        written.meshes = {make(57999, 72, big), make(6870, 64, few)};
        const auto encoded = u2r_gen9::Write(written);
        u2r_gen9::Sidecar sidecar;
        std::string error;
        Expect(u2r_gen9::Parse(encoded.data(), encoded.size(), sidecar, error, set.vertexCount), "the sidecar parses");
        Host host(set, sidecar);

        // the game's pool: junk of other meshes, then our two meshes at different offsets
        const uint64_t offsets[2] = {8192, 8192 + sidecar.meshes[0].bytes + 4096};
        const uint64_t poolSize = offsets[1] + sidecar.meshes[1].bytes + 8192;
        std::vector<uint8_t> cpuPool(poolSize);
        for (size_t at = 0; at < cpuPool.size(); ++at) cpuPool[at] = static_cast<uint8_t>(at * 13u + 5u);
        for (int mesh = 0; mesh < 2; ++mesh) std::memcpy(&cpuPool[offsets[mesh]], sidecar.meshes[mesh].original.data(), sidecar.meshes[mesh].bytes);
        const std::vector<uint8_t> junkReference = cpuPool;

        m2rig::Rig rig;
        m2rig::Setup(rig);
        auto pool = rig.Buffer(poolSize, D3D12_HEAP_TYPE_DEFAULT, D3D12_RESOURCE_STATE_COMMON);
        auto upload = rig.Buffer(poolSize, D3D12_HEAP_TYPE_UPLOAD, D3D12_RESOURCE_STATE_GENERIC_READ);
        auto readback = rig.Buffer(poolSize, D3D12_HEAP_TYPE_READBACK, D3D12_RESOURCE_STATE_COPY_DEST);
        void* mapped = nullptr;
        auto fill = [&](const std::vector<uint8_t>& content) {  // what the game does to fill (or refill) the pool
            DX(upload->Map(0, nullptr, &mapped));
            std::memcpy(mapped, content.data(), content.size());
            upload->Unmap(0, nullptr);
            rig.Begin();
            rig.list->CopyBufferRegion(pool.Get(), 0, upload.Get(), 0, poolSize);
            rig.Run();
        };
        fill(cpuPool);

        u2r_pool_writer::Writer writer;
        Expect(writer.Init(rig.device.Get(), 16ull * 1024 * 1024), "the writer initialises");
        const std::vector<u2r_pool_writer::Target> targets = {{pool.Get(), offsets[0], 72}, {pool.Get(), offsets[1], 64}};
        std::vector<Update> pending;
        size_t busy = 0, submitted = 0, totalBytes = 0;
        auto tryWrite = [&]() {
            if (pending.empty()) return;
            ID3D12CommandList* list = writer.Record(pending, targets);
            if (!list) {
                Expect(!writer.TooBig(), "the updates fit a slot");
                ++busy;
                return;  // keep them: the next frame sends them together with the new ones
            }
            ID3D12CommandList* lists[] = {list};
            rig.queue->ExecuteCommandLists(1, lists);
            Expect(writer.Submitted(rig.queue.Get()), "the fence is signalled after the list");
            for (const Update& update : pending) totalBytes += update.bytes.size();
            ++submitted;
            pending.clear();
        };
        auto push = [&](std::vector<Update>&& updates) {
            for (Update& update : updates) pending.push_back(std::move(update));
        };

        // poses A -> B -> A, then 200 frames of cloth offsets on the flagged vertices (a moving wave) while frames overlap on the GPU
        for (int step = 0; step < 3; ++step) {
            push(host.Evaluate(Pose(set, step == 1 ? 1 : 0), nullptr, {0.0, false, true}));
            tryWrite();
            Idle(rig);  // the big writes go one at a time: a whole mesh is 12 MB and a slot is 16
        }
        std::vector<float> cloth(static_cast<size_t>(set.vertexCount) * 3u, 0.0f);
        {  // the fence of the ring: the queue is held at a gate, so the first three slots stay busy; the fourth Record must be refused and its updates kept
            Microsoft::WRL::ComPtr<ID3D12Fence> gate;
            DX(rig.device->CreateFence(0, D3D12_FENCE_FLAG_NONE, IID_PPV_ARGS(&gate)));
            DX(rig.queue->Wait(gate.Get(), 1));
            size_t accepted = 0, refused = 0;
            for (int frame = 0; frame < 4; ++frame) {
                for (uint32_t id = 0; id < set.vertexCount; ++id)
                    if (set.cloth[id]) cloth[id * 3u + 2] = 0.01f * float(frame + 1);
                push(host.Evaluate(Pose(set, 0), &cloth, {frame * 0.1, true, true}));
                ID3D12CommandList* list = writer.Record(pending, targets);
                if (list) {
                    ID3D12CommandList* lists[] = {list};
                    rig.queue->ExecuteCommandLists(1, lists);
                    Expect(writer.Submitted(rig.queue.Get()), "submitted behind the gate");
                    pending.clear();
                    ++accepted;
                } else {
                    ++refused;
                }
            }
            Expect(accepted == 3 && refused == 1, "three slots are busy behind the gate: the fourth write is refused, never overwriting a slot the GPU still reads");
            Expect(!pending.empty(), "the refused updates are still there to be sent");
            DX(gate->Signal(1));  // release the GPU
            Idle(rig);
            tryWrite();  // now a slot is free
            Expect(pending.empty(), "once the GPU is past the gate the kept updates go out");
            Idle(rig);
            std::printf("fence: %zu accepted, %zu refused while the gate was closed, then everything was written\n", accepted, refused);
        }
        for (int frame = 0; frame < 200; ++frame) {
            for (uint32_t id = 0; id < set.vertexCount; ++id)
                if (set.cloth[id]) cloth[id * 3u + 1] = 0.05f * std::sin(0.2f * float(frame) + 0.01f * float(id));
            push(host.Evaluate(Pose(set, 0), &cloth, {frame / 60.0, true, true}));
            tryWrite();
        }
        for (int guard = 0; guard < 100 && !pending.empty(); ++guard) {  // the last frames' updates if a slot was busy
            Idle(rig);
            tryWrite();
        }
        Idle(rig);
        auto compareWith = [&](const char* what) {
            rig.Begin();
            rig.list->CopyBufferRegion(readback.Get(), 0, pool.Get(), 0, poolSize);
            rig.Run();
            D3D12_RANGE range{0, size_t(poolSize)};
            DX(readback->Map(0, &range, &mapped));
            const auto* gpu = static_cast<const uint8_t*>(mapped);
            bool meshesOk = true, junkOk = true;
            for (int mesh = 0; mesh < 2; ++mesh) meshesOk = meshesOk && !std::memcmp(gpu + offsets[mesh], host.Applied(mesh).data(), sidecar.meshes[mesh].bytes);
            for (size_t at = 0; at < poolSize; ++at) {
                const bool inside = (at >= offsets[0] && at < offsets[0] + sidecar.meshes[0].bytes) || (at >= offsets[1] && at < offsets[1] + sidecar.meshes[1].bytes);
                if (!inside && gpu[at] != junkReference[at]) junkOk = false;
            }
            readback->Unmap(0, nullptr);
            Expect(meshesOk, what);
            Expect(junkOk, "the bytes of the other meshes of the pool are untouched");
        };
        std::printf("%zu submissions, %zu frames kept for later because a slot was busy, %.1f MB copied\n", submitted, busy, double(totalBytes) / (1024.0 * 1024.0));
        compareWith("the GPU pool holds exactly what the host believes after poses and cloth frames");

        // the game streams the big mesh out and in again: the pool holds the converted originals, the host is told
        std::vector<uint8_t> streamed = junkReference;
        fill(streamed);
        Idle(rig);
        host.Invalidate(0);
        host.Invalidate(1);
        push(host.Evaluate(Pose(set, 0), &cloth, {99.0, true, true}));
        tryWrite();
        for (int guard = 0; guard < 100 && !pending.empty(); ++guard) {
            Idle(rig);
            tryWrite();
        }
        Idle(rig);
        compareWith("after Invalidate the host restores every difference the stream-in lost");
        std::printf("%s (%d failures)\n", failures ? "FAILED" : "OK: pool writer", failures);
        return failures ? 2 : 0;
    } catch (const std::exception& failure) {
        std::fprintf(stderr, "test failed: %s\n", failure.what());
        return 1;
    }
}
