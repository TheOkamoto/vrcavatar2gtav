// Offline WARP + debug layer test for Group A (pool lifetime, gone-mesh pruning, resync on return at same address,
// concurrent OnDraw, device filter, honest written/copiedBytes counters).
#include "vtoon_m2_gpu_test_rig.hpp"

using m2rig::Check;  // the DX() macro of the rig calls it

#include <atomic>
#include <cstdarg>
#include <filesystem>
#include <fstream>
#include <mutex>
#include <thread>
#include <vector>

#include "u2r_morph_gen9_runtime.hpp"

namespace {
int failureCount = 0;
std::mutex logMutex;
std::vector<std::string> logLines;

void CaptureLog(const char* format, ...) {
    char buffer[512]{};
    va_list args;
    va_start(args, format);
    std::vsnprintf(buffer, sizeof(buffer), format, args);
    va_end(args);
    std::lock_guard<std::mutex> hold(logMutex);
    logLines.emplace_back(buffer);
}

void Expect(bool condition, const char* what) {
    if (!condition) {
        std::printf("FAIL %s\n", what);
        ++failureCount;
    }
}

void WaitIdle(m2rig::Rig& rig) {
    DX(rig.queue->Signal(rig.fence.Get(), ++rig.fenceValue));
    HANDLE done = CreateEventW(nullptr, FALSE, FALSE, nullptr);
    DX(rig.fence->SetEventOnCompletion(rig.fenceValue, done));
    WaitForSingleObject(done, 60000);
    CloseHandle(done);
}

ComPtr<ID3D12Resource> CustomPool(ID3D12Device* device, uint64_t bytes) {
    D3D12_HEAP_PROPERTIES heap{};
    heap.Type = D3D12_HEAP_TYPE_CUSTOM;
    heap.CPUPageProperty = D3D12_CPU_PAGE_PROPERTY_NOT_AVAILABLE;
    heap.MemoryPoolPreference = D3D12_MEMORY_POOL_L0;  // valid on WARP (UMA) and discrete GPUs
    D3D12_RESOURCE_DESC desc{};
    desc.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
    desc.Width = bytes;
    desc.Height = desc.DepthOrArraySize = desc.MipLevels = 1;
    desc.SampleDesc.Count = 1;
    desc.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
    ComPtr<ID3D12Resource> resource;
    DX(device->CreateCommittedResource(&heap, D3D12_HEAP_FLAG_NONE, &desc, D3D12_RESOURCE_STATE_COMMON, nullptr, IID_PPV_ARGS(&resource)));
    return resource;
}

template <class Value>
void AppendPod(std::string& out, const Value& value) {
    out.append(reinterpret_cast<const char*>(&value), sizeof(value));
}

// Writes a valid synthetic avatar with 1 toggle (@cloak, default off), 1 blendshape (smile) and 1 looping track.
u2r_gen9::Mesh WriteSyntheticAvatar(const std::filesystem::path& folder, uint32_t indices, uint32_t vertexCount) {
    std::filesystem::create_directories(folder);
    std::string morph;
    morph.append("U2RM", 4);
    AppendPod(morph, uint32_t{1u});           // version
    AppendPod(morph, vertexCount);            // vertexCount
    AppendPod(morph, uint32_t{2u});           // shapeCount
    for (uint32_t vertex = 0; vertex < vertexCount; ++vertex) {
        const float pos[3] = {float(vertex) * 0.01f, 1.0f, 0.0f};
        AppendPod(morph, pos);
    }
    // Shape 0: toggle "@cloak" defaultWeight = 0.0f (hidden by default) covering vertices [0, 8)
    const std::string toggleName = "@cloak";
    AppendPod(morph, static_cast<uint16_t>(toggleName.size()));
    morph.append(toggleName);
    AppendPod(morph, 0.0f);
    AppendPod(morph, uint32_t{8u});
    for (uint32_t id = 0; id < 8u; ++id) AppendPod(morph, id);
    for (uint32_t id = 0; id < 8u; ++id) {
        const float zero[3] = {0.0f, 0.0f, 0.0f};
        AppendPod(morph, zero);
    }
    // Shape 1: blendshape "body.smile" defaultWeight = 100.0f moving vertices [8, 16) by +0.5 on X
    const std::string smileName = "body.smile";
    AppendPod(morph, static_cast<uint16_t>(smileName.size()));
    morph.append(smileName);
    AppendPod(morph, 100.0f);
    AppendPod(morph, uint32_t{8u});
    for (uint32_t id = 8u; id < 16u; ++id) AppendPod(morph, id);
    for (uint32_t id = 8u; id < 16u; ++id) {
        const float delta[3] = {0.5f, 0.0f, 0.0f};
        AppendPod(morph, delta);
    }
    // LOOP section: moves vertices [16, 24) continuously over time
    morph.append("LOOP", 4);
    AppendPod(morph, uint32_t{1u});   // trackCount
    AppendPod(morph, 0.5f);           // period
    AppendPod(morph, uint32_t{2u});   // sampleCount
    const float sampleOne[7] = {0.0f, 0.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.0f};
    const float sampleTwo[7] = {0.0f, 0.0f, 0.0f, 1.0f, 0.25f, 0.0f, 0.0f};
    AppendPod(morph, sampleOne);
    AppendPod(morph, sampleTwo);
    AppendPod(morph, uint32_t{8u});
    for (uint32_t id = 16u; id < 24u; ++id) AppendPod(morph, id);
    for (uint32_t id = 16u; id < 24u; ++id) AppendPod(morph, 1.0f);

    std::ofstream morphOut(folder / "u2r_morph.bin", std::ios::binary);
    morphOut.write(morph.data(), static_cast<std::streamsize>(morph.size()));

    u2r_gen9::Mesh mesh;
    mesh.indices = indices;
    mesh.stride = 72u;
    mesh.vertexCount = vertexCount;
    mesh.bytes = vertexCount * 72u;
    mesh.vertexIds.resize(vertexCount);
    mesh.original.assign(mesh.bytes, 0x5Au);
    for (uint32_t vertex = 0; vertex < vertexCount; ++vertex) {
        mesh.vertexIds[vertex] = static_cast<int32_t>(vertex);
        const float pos[3] = {float(vertex) * 0.01f, 1.0f, 0.0f};
        std::memcpy(&mesh.original[size_t(vertex) * 72u], pos, sizeof(pos));
    }
    u2r_gen9::Sidecar sidecar;
    sidecar.meshes = {mesh};
    const auto encoded = u2r_gen9::Write(sidecar);
    std::ofstream sidecarOut(folder / "u2r_gen9_vertices.bin", std::ios::binary);
    sidecarOut.write(reinterpret_cast<const char*>(encoded.data()), static_cast<std::streamsize>(encoded.size()));
    return mesh;
}
}  // namespace

int main() {
    try {
        const auto root = std::filesystem::temp_directory_path() / ("u2r_group_a_" + std::to_string(GetCurrentProcessId()));
        std::filesystem::remove_all(root);
        const u2r_gen9::Mesh mesh = WriteSyntheticAvatar(root / "player_zero", 12345u, 64u);

        m2rig::Rig rig;
        m2rig::Setup(rig);
        const uint64_t poolBytes = 4ull << 20;
        const uint64_t sliceOffset = 4096u;
        auto poolMain = CustomPool(rig.device.Get(), poolBytes);
        auto upload = rig.Buffer(mesh.bytes, D3D12_HEAP_TYPE_UPLOAD, D3D12_RESOURCE_STATE_GENERIC_READ);
        auto readback = rig.Buffer(mesh.bytes, D3D12_HEAP_TYPE_READBACK, D3D12_RESOURCE_STATE_COPY_DEST);

        auto refillPool = [&](ID3D12Resource* targetPool) {
            void* mapped = nullptr;
            DX(upload->Map(0, nullptr, &mapped));
            std::memcpy(mapped, mesh.original.data(), mesh.bytes);
            upload->Unmap(0, nullptr);
            rig.Begin();
            rig.list->CopyBufferRegion(targetPool, sliceOffset, upload.Get(), 0, mesh.bytes);
            rig.Run();
        };
        auto readSlice = [&](ID3D12Resource* targetPool) {
            rig.Begin();
            rig.list->CopyBufferRegion(readback.Get(), 0, targetPool, sliceOffset, mesh.bytes);
            rig.Run();
            void* mapped = nullptr;
            D3D12_RANGE range{0, mesh.bytes};
            DX(readback->Map(0, &range, &mapped));
            std::vector<uint8_t> out(mesh.bytes);
            std::memcpy(out.data(), mapped, mesh.bytes);
            readback->Unmap(0, nullptr);
            return out;
        };

        refillPool(poolMain.Get());

        u2r_morph_rt::Runtime runtime;
        Expect(runtime.Load(root.string() + "\\", &CaptureLog) == 1u, "one synthetic avatar loads");
        runtime.SetDevice(rig.device.Get());

        // 1. Device filter check: a second WARP device must not match.
        ComPtr<IDXGIFactory4> factory;
        ComPtr<IDXGIAdapter> warp;
        ComPtr<ID3D12Device> foreignDevice;
        DX(CreateDXGIFactory1(IID_PPV_ARGS(&factory)));
        DX(factory->EnumWarpAdapter(IID_PPV_ARGS(&warp)));
        DX(D3D12CreateDevice(warp.Get(), D3D_FEATURE_LEVEL_11_0, IID_PPV_ARGS(&foreignDevice)));
        Expect(runtime.MatchesDevice(rig.device.Get()), "game device matches");
        // (a second D3D12CreateDevice on the same adapter returns the SAME device object, so a foreign device is a pointer of another object)
        Expect(!runtime.MatchesDevice(reinterpret_cast<ID3D12Device*>(static_cast<uintptr_t>(0x1000))) && !runtime.MatchesDevice(nullptr), "foreign device is rejected");

        // 2. Absent avatar produces zero copies and honest counters stay 0.
        runtime.OnPresent();
        Expect(runtime.Inject() == nullptr, "absent mesh produces no command list");
        Expect(runtime.WrittenUpdates() == 0u && runtime.CopiedBytes() == 0u, "counters stay zero when no mesh is visible");

        // 3. Register poolMain, bind mesh, hold GPU behind a gate fence, then push 20 extra pools (forcing eviction past kMaxPools = 16)
        //    and drop our external ref to a secondary pool while in flight.
        const uint64_t mainAddr = poolMain->GetGPUVirtualAddress() + sliceOffset;
        runtime.OnResource(poolMain.Get(), poolBytes, D3D12_HEAP_TYPE_CUSTOM);
        runtime.OnDraw(mesh.indices, mesh.stride, mesh.bytes, mainAddr);

        ComPtr<ID3D12Fence> gate;
        DX(rig.device->CreateFence(0, D3D12_FENCE_FLAG_NONE, IID_PPV_ARGS(&gate)));
        DX(rig.queue->Wait(gate.Get(), 1));

        gtav_vtoon::U2RShapeValues smileValues;  // what the animator publishes: the factor is (weight - defaultWeight) / 100, and the mesh already carries the default 100, so 200 moves it by the whole delta
        smileValues["body.smile"] = {200.0f, 1.0f};
        gtav_vtoon::VToonNativeInvoker noNatives;
        runtime.Publish("player_zero", smileValues, noNatives);
        runtime.OnPresent();
        ID3D12CommandList* list = runtime.Inject();
        Expect(list != nullptr, "visible mesh records GPU copy");
        if (list) {
            ID3D12CommandList* lists[] = {list};
            rig.queue->ExecuteCommandLists(1, lists);
            runtime.Submitted(rig.queue.Get());
        }
        std::vector<ComPtr<ID3D12Resource>> spares;  // held on the side of the "game": a buffer nobody but the list holds is released at once (OnlyOurs), so these keep the eviction exercised
        for (int extra = 0; extra < 20; ++extra) {
            spares.push_back(CustomPool(rig.device.Get(), poolBytes));
            runtime.OnResource(spares.back().Get(), poolBytes, D3D12_HEAP_TYPE_CUSTOM);
        }
        // poolMain is still visible and in flight behind gate; another frame while gated must stay valid.
        runtime.OnDraw(mesh.indices, mesh.stride, mesh.bytes, mainAddr);
        runtime.OnPresent();
        if (ID3D12CommandList* second = runtime.Inject()) {
            ID3D12CommandList* lists[] = {second};
            rig.queue->ExecuteCommandLists(1, lists);
            runtime.Submitted(rig.queue.Get());
        }
        DX(gate->Signal(1));
        WaitIdle(rig);
        Expect(rig.Errors("group_a_eviction") == 0u, "zero debug layer errors after 20 extra pools and gated submission");

        const auto posed = readSlice(poolMain.Get());
        float hiddenX = 0.0f;
        float smileX = 0.0f;
        std::memcpy(&hiddenX, &posed[0], sizeof(hiddenX));
        std::memcpy(&smileX, &posed[size_t(8u) * 72u], sizeof(smileX));
        Expect(std::isnan(hiddenX), "toggled-off vertex is hidden (NaN) in pool");
        Expect(std::fabs(smileX - (8.0f * 0.01f + 0.5f)) < 1e-4f, "blendshape vertex moved in pool");

        // 4. Stop drawing for 4 presented frames: mesh goes gone, Inject returns nullptr, counters do not advance.
        const size_t writtenBefore = runtime.WrittenUpdates();
        const uint64_t bytesBefore = runtime.CopiedBytes();
        Sleep(150);  // gone means no draw for three presents AND for 100 ms (frame generation presents a drawn frame several times)
        for (int quiet = 0; quiet < 4; ++quiet) {
            runtime.OnPresent();
            if (ID3D12CommandList* trailing = runtime.Inject()) {
                ID3D12CommandList* lists[] = {trailing};
                rig.queue->ExecuteCommandLists(1, lists);
                runtime.Submitted(rig.queue.Get());
            }
        }
        WaitIdle(rig);
        const size_t writtenAfterGone = runtime.WrittenUpdates();
        const uint64_t bytesAfterGone = runtime.CopiedBytes();
        runtime.OnPresent();
        Expect(runtime.Inject() == nullptr, "gone mesh after 4 frames without draw emits no command list");
        Expect(runtime.WrittenUpdates() == writtenAfterGone && runtime.CopiedBytes() == bytesAfterGone, "counters do not increase while mesh is gone");
        (void)writtenBefore;
        (void)bytesBefore;

        // 5. Game streams the mesh back into the SAME address with converted originals -> OnDraw must trigger full resync.
        refillPool(poolMain.Get());
        runtime.OnResource(poolMain.Get(), poolBytes, D3D12_HEAP_TYPE_CUSTOM);
        runtime.OnDraw(mesh.indices, mesh.stride, mesh.bytes, mainAddr);
        runtime.OnPresent();
        ID3D12CommandList* resyncList = runtime.Inject();
        Expect(resyncList != nullptr, "returning at the same address schedules a full resync");
        if (resyncList) {
            ID3D12CommandList* lists[] = {resyncList};
            rig.queue->ExecuteCommandLists(1, lists);
            runtime.Submitted(rig.queue.Get());
            WaitIdle(rig);
        }
        const auto restored = readSlice(poolMain.Get());
        std::memcpy(&hiddenX, &restored[0], sizeof(hiddenX));
        std::memcpy(&smileX, &restored[size_t(8u) * 72u], sizeof(smileX));
        Expect(std::isnan(hiddenX), "resync at same address hides toggled-off vertices again");
        Expect(std::fabs(smileX - (8.0f * 0.01f + 0.5f)) < 1e-4f, "resync at same address restores blendshape offset");

        // 6. Concurrent OnDraw from 8 threads for a new pool address -> exactly one log line.
        auto poolNext = CustomPool(rig.device.Get(), poolBytes);
        runtime.OnResource(poolNext.Get(), poolBytes, D3D12_HEAP_TYPE_CUSTOM);
        const uint64_t nextAddr = poolNext->GetGPUVirtualAddress() + sliceOffset;
        {
            std::lock_guard<std::mutex> hold(logMutex);
            logLines.clear();
        }
        std::vector<std::thread> workers;
        for (int worker = 0; worker < 8; ++worker) {
            workers.emplace_back([&]() { runtime.OnDraw(mesh.indices, mesh.stride, mesh.bytes, nextAddr); });
        }
        for (auto& worker : workers) worker.join();
        size_t bindLogs = 0;
        {
            std::lock_guard<std::mutex> hold(logMutex);
            for (const std::string& line : logLines)
                if (line.find("is at pool") != std::string::npos) ++bindLogs;
        }
        Expect(bindLogs == 1u, "8 concurrent OnDraw calls log the new binding exactly once");

        // 7. The same mesh key in two avatars (the same avatar installed in two peds): neither may write, or the bytes of one land in the mesh of the other.
        {
            const auto twinRoot = std::filesystem::temp_directory_path() / ("u2r_group_a_twins_" + std::to_string(GetCurrentProcessId()));
            std::filesystem::remove_all(twinRoot);
            const u2r_gen9::Mesh first = WriteSyntheticAvatar(twinRoot / "player_zero", 12345u, 64u);
            WriteSyntheticAvatar(twinRoot / "player_one", 12345u, 64u);
            u2r_morph_rt::Runtime twins;
            Expect(twins.Load(twinRoot.string() + "\\", &CaptureLog) == 2u, "two avatars with the same mesh key both load");
            twins.SetDevice(rig.device.Get());
            twins.OnResource(poolMain.Get(), poolBytes, D3D12_HEAP_TYPE_CUSTOM);
            twins.OnPresent();  // the clock of the presents starts first: a draw before the first present binds nothing (audit 68 round 4)
            twins.OnDraw(first.indices, first.stride, first.bytes, mainAddr);
            twins.OnPresent();
            Expect(twins.Inject() == nullptr, "a mesh key shared by two avatars is written for neither");
            Expect(twins.WrittenUpdates() == 0u && twins.CopiedBytes() == 0u, "nothing is counted as written for the shared key");
            std::filesystem::remove_all(twinRoot);
        }

        // 8. Audit 66 round 4 (Opus 1, agy 1): an update made while the mesh was written to, taken by Inject after the writing window (50 ms) but before the binding window (100 ms)
        //    ran out, used to be dropped for good (the host believed it written) and the mesh came back without a rewrite. It must come back whole.
        {
            auto poolLate = CustomPool(rig.device.Get(), poolBytes);
            refillPool(poolLate.Get());
            u2r_morph_rt::Runtime late;
            Expect(late.Load(root.string() + "\\", &CaptureLog) == 1u, "the avatar loads for the writing window test");
            late.SetDevice(rig.device.Get());
            late.OnResource(poolLate.Get(), poolBytes, D3D12_HEAP_TYPE_CUSTOM);
            const uint64_t lateAddr = poolLate->GetGPUVirtualAddress() + sliceOffset;
            gtav_vtoon::VToonNativeInvoker lateNatives;
            auto step = [&](float smile) {  // draw, evaluate, write, wait for the GPU
                gtav_vtoon::U2RShapeValues values;
                values["body.smile"] = {smile, 1.0f};
                late.Publish("player_zero", values, lateNatives);
                late.OnDraw(mesh.indices, mesh.stride, mesh.bytes, lateAddr);
                late.OnPresent();
                if (ID3D12CommandList* list = late.Inject()) {
                    ID3D12CommandList* lists[] = {list};
                    rig.queue->ExecuteCommandLists(1, lists);
                    late.Submitted(rig.queue.Get());
                    WaitIdle(rig);
                }
            };
            step(200.0f);
            step(200.0f);
            // the new pose is evaluated while the mesh is written to ...
            gtav_vtoon::U2RShapeValues newer;
            newer["body.smile"] = {250.0f, 1.0f};
            late.Publish("player_zero", newer, lateNatives);
            late.OnDraw(mesh.indices, mesh.stride, mesh.bytes, lateAddr);
            late.OnPresent();
            Sleep(70);  // ... and Inject takes it between the writing window and the binding window (four presents have gone by too: the frame rule alone no longer holds the mesh)
            for (int quiet = 0; quiet < 4; ++quiet) late.OnPresent();
            ID3D12CommandList* stale = late.Inject();
            if (stale) {
                ID3D12CommandList* lists[] = {stale};
                rig.queue->ExecuteCommandLists(1, lists);
                late.Submitted(rig.queue.Get());
                WaitIdle(rig);
            }
            Expect(stale == nullptr, "a mesh not drawn for 70 ms is not written");
            step(250.0f);  // the mesh is drawn again inside the binding window
            step(250.0f);
            const auto lateBytes = readSlice(poolLate.Get());
            float lateSmile = 0.0f;
            std::memcpy(&lateSmile, &lateBytes[size_t(8u) * 72u], sizeof(lateSmile));
            Expect(std::fabs(lateSmile - (8.0f * 0.01f + 0.75f)) < 1e-4f, "the update dropped inside the window between writing and binding comes back whole");
        }

        // 9. Audit 66 final (Codex 4): the game reuses the range of a mesh it stopped drawing for another mesh. The first one is still inside its writing window with an
        //    update waiting: the update must not land on the second.
        {
            const auto overlapRoot = std::filesystem::temp_directory_path() / ("u2r_group_a_overlap_" + std::to_string(GetCurrentProcessId()));
            std::filesystem::remove_all(overlapRoot);
            const u2r_gen9::Mesh meshA = WriteSyntheticAvatar(overlapRoot / "player_zero", 12345u, 64u);
            const u2r_gen9::Mesh meshB = WriteSyntheticAvatar(overlapRoot / "player_one", 22222u, 48u);
            auto poolOverlap = CustomPool(rig.device.Get(), poolBytes);
            refillPool(poolOverlap.Get());
            u2r_morph_rt::Runtime overlap;
            Expect(overlap.Load(overlapRoot.string() + "\\", &CaptureLog) == 2u, "two avatars of different keys load for the overlap test");
            overlap.SetDevice(rig.device.Get());
            overlap.OnResource(poolOverlap.Get(), poolBytes, D3D12_HEAP_TYPE_CUSTOM);
            const uint64_t addrA = poolOverlap->GetGPUVirtualAddress() + sliceOffset;
            const uint64_t addrB = addrA + uint64_t(16) * meshA.stride;  // inside the bytes of A
            gtav_vtoon::U2RShapeValues smile;
            smile["body.smile"] = {250.0f, 1.0f};
            gtav_vtoon::VToonNativeInvoker overlapNatives;
            overlap.Publish("player_zero", smile, overlapNatives);
            overlap.Publish("player_one", smile, overlapNatives);  // the second avatar is evaluated too: it gets its image when it is drawn
            overlap.OnDraw(meshA.indices, meshA.stride, meshA.bytes, addrA);
            overlap.OnPresent();  // an update of A is waiting
            overlap.OnDraw(meshB.indices, meshB.stride, meshB.bytes, addrB);  // B takes over the bytes
            overlap.OnPresent();
            const size_t writtenBefore = overlap.WrittenUpdates();
            if (ID3D12CommandList* list = overlap.Inject()) {
                ID3D12CommandList* lists[] = {list};
                rig.queue->ExecuteCommandLists(1, lists);
                overlap.Submitted(rig.queue.Get());
                WaitIdle(rig);
            }
            Expect(overlap.WrittenUpdates() - writtenBefore == 1u, "exactly one update is written: the one of the mesh that holds the bytes now");  // audit 66 final: Codex 8
            const auto after = readSlice(poolOverlap.Get());
            Expect(std::memcmp(after.data(), mesh.original.data(), size_t(16) * 72u) == 0, "the bytes only the first mesh held keep what they had: its waiting update was dropped");
            float lastX = 0.0f;  // vertex 30 of the second mesh = vertex 46 of the first: the first would put x = 0.46 there, the second puts 0.30, nothing written leaves the sentinel
            std::memcpy(&lastX, &after[(size_t(16) + 30u) * 72u], sizeof(lastX));
            Expect(std::fabs(lastX - 0.30f) < 1e-4f, "the second mesh got its own image in the bytes it holds");
            std::filesystem::remove_all(overlapRoot);
        }
        // 10. Audit 66 final (Codex 4): a mesh that is NOT written (its key belongs to two avatars) is drawn over the bytes of a mesh that is written. The written one must let go
        //     of them: its waiting update does not land on the new mesh.
        {
            const auto twinRoot = std::filesystem::temp_directory_path() / ("u2r_group_a_twin_" + std::to_string(GetCurrentProcessId()));
            std::filesystem::remove_all(twinRoot);
            const u2r_gen9::Mesh meshA = WriteSyntheticAvatar(twinRoot / "player_zero", 12345u, 64u);
            const u2r_gen9::Mesh twinOne = WriteSyntheticAvatar(twinRoot / "player_one", 31337u, 48u);
            WriteSyntheticAvatar(twinRoot / "player_two", 31337u, 48u);  // the same key as player_one: neither is written
            auto poolTwin = CustomPool(rig.device.Get(), poolBytes);
            refillPool(poolTwin.Get());
            u2r_morph_rt::Runtime twin;
            Expect(twin.Load(twinRoot.string() + "\\", &CaptureLog) == 3u, "three avatars load for the twin key test");
            twin.SetDevice(rig.device.Get());
            twin.OnResource(poolTwin.Get(), poolBytes, D3D12_HEAP_TYPE_CUSTOM);
            const uint64_t addrA = poolTwin->GetGPUVirtualAddress() + sliceOffset;
            const uint64_t addrTwin = addrA + uint64_t(16) * meshA.stride;  // inside the bytes of A
            gtav_vtoon::U2RShapeValues smile;
            smile["body.smile"] = {250.0f, 1.0f};
            gtav_vtoon::VToonNativeInvoker twinNatives;
            twin.Publish("player_zero", smile, twinNatives);
            twin.OnDraw(meshA.indices, meshA.stride, meshA.bytes, addrA);
            twin.OnPresent();  // an update of A is waiting
            twin.OnDraw(twinOne.indices, twinOne.stride, twinOne.bytes, addrTwin);  // the mesh nobody writes takes over those bytes
            twin.OnPresent();
            const size_t writtenBefore = twin.WrittenUpdates();
            if (ID3D12CommandList* list = twin.Inject()) {
                ID3D12CommandList* lists[] = {list};
                rig.queue->ExecuteCommandLists(1, lists);
                twin.Submitted(rig.queue.Get());
                WaitIdle(rig);
            }
            Expect(twin.WrittenUpdates() == writtenBefore, "nothing is written over the bytes a mesh that is not written has taken");
            std::filesystem::remove_all(twinRoot);
        }
        // 11. Audit 66 round 5 (Opus): two meshes in one evaluation. One of them stops being drawn: ITS update is dropped (and a whole rewrite is asked for), the update of the
        //     mesh that is still drawn is written in the same call, and the one that was dropped comes back whole when it is drawn again.
        {
            const auto pairRoot = std::filesystem::temp_directory_path() / ("u2r_group_a_pair_" + std::to_string(GetCurrentProcessId()));
            std::filesystem::remove_all(pairRoot);
            const u2r_gen9::Mesh meshA = WriteSyntheticAvatar(pairRoot / "player_zero", 12345u, 64u);
            const u2r_gen9::Mesh meshB = WriteSyntheticAvatar(pairRoot / "player_one", 22222u, 48u);
            auto poolPair = CustomPool(rig.device.Get(), poolBytes);
            refillPool(poolPair.Get());
            u2r_morph_rt::Runtime pair;
            Expect(pair.Load(pairRoot.string() + "\\", &CaptureLog) == 2u, "two avatars load for the two mesh test");
            pair.SetDevice(rig.device.Get());
            pair.OnResource(poolPair.Get(), poolBytes, D3D12_HEAP_TYPE_CUSTOM);
            const uint64_t offsetB = sliceOffset + 8192u;
            const uint64_t addrA = poolPair->GetGPUVirtualAddress() + sliceOffset;
            const uint64_t addrB = poolPair->GetGPUVirtualAddress() + offsetB;
            gtav_vtoon::VToonNativeInvoker pairNatives;
            auto publishBoth = [&](float smile) {
                gtav_vtoon::U2RShapeValues values;
                values["body.smile"] = {smile, 1.0f};
                pair.Publish("player_zero", values, pairNatives);
                pair.Publish("player_one", values, pairNatives);
            };
            auto injectAndWait = [&]() {
                ID3D12CommandList* list = pair.Inject();
                if (list) {
                    ID3D12CommandList* lists[] = {list};
                    rig.queue->ExecuteCommandLists(1, lists);
                    pair.Submitted(rig.queue.Get());
                    WaitIdle(rig);
                }
                return list != nullptr;
            };
            auto smileAt = [&](uint64_t offset, uint64_t bytes) {  // x of vertex 8 of the mesh that starts at `offset`
                rig.Begin();
                rig.list->CopyBufferRegion(readback.Get(), 0, poolPair.Get(), offset, bytes);
                rig.Run();
                void* mapped = nullptr;
                D3D12_RANGE range{0, bytes};
                DX(readback->Map(0, &range, &mapped));
                float value = 0.0f;
                std::memcpy(&value, static_cast<const uint8_t*>(mapped) + size_t(8u) * 72u, sizeof(value));
                readback->Unmap(0, nullptr);
                return value;
            };
            auto drawBoth = [&]() {
                pair.OnDraw(meshA.indices, meshA.stride, meshA.bytes, addrA);
                pair.OnDraw(meshB.indices, meshB.stride, meshB.bytes, addrB);
                pair.OnPresent();
            };
            for (int round = 0; round < 2; ++round) {
                publishBoth(200.0f);
                drawBoth();
                injectAndWait();
            }
            Expect(std::fabs(smileAt(sliceOffset, meshA.bytes) - (8.0f * 0.01f + 0.5f)) < 1e-4f, "the first mesh is posed before the test starts");
            Expect(std::fabs(smileAt(offsetB, meshB.bytes) - (8.0f * 0.01f + 0.5f)) < 1e-4f, "the second mesh is posed before the test starts");
            publishBoth(250.0f);  // the new pose of both is evaluated while both are drawn
            drawBoth();
            Sleep(70);
            for (int quiet = 0; quiet < 4; ++quiet) pair.OnPresent();
            pair.OnDraw(meshA.indices, meshA.stride, meshA.bytes, addrA);  // only the first one is drawn again
            pair.OnPresent();
            Expect(injectAndWait(), "the mesh that is drawn is written even though its neighbour is not");
            Expect(std::fabs(smileAt(sliceOffset, meshA.bytes) - (8.0f * 0.01f + 0.75f)) < 1e-4f, "the mesh that is drawn has the new pose");
            Expect(std::fabs(smileAt(offsetB, meshB.bytes) - (8.0f * 0.01f + 0.5f)) < 1e-4f, "the mesh that is not drawn is not written");
            for (int round = 0; round < 2; ++round) {
                publishBoth(250.0f);
                drawBoth();
                injectAndWait();
            }
            Expect(std::fabs(smileAt(offsetB, meshB.bytes) - (8.0f * 0.01f + 0.75f)) < 1e-4f, "the update dropped for the second mesh comes back whole when it is drawn again");
            std::filesystem::remove_all(pairRoot);
        }
        // 10b. Audit 66 final (Codex 2, Opus 3): B (not written) is drawn at X, then A (written) is bound at X, then B comes back to X. The address B remembered is the same, but the bytes
        //      belong to A now: B drawn again must free them.
        {
            const auto againRoot = std::filesystem::temp_directory_path() / ("u2r_group_a_again_" + std::to_string(GetCurrentProcessId()));
            std::filesystem::remove_all(againRoot);
            const u2r_gen9::Mesh meshA = WriteSyntheticAvatar(againRoot / "player_zero", 12345u, 64u);
            const u2r_gen9::Mesh twinOne = WriteSyntheticAvatar(againRoot / "player_one", 31337u, 48u);
            WriteSyntheticAvatar(againRoot / "player_two", 31337u, 48u);
            auto poolAgain = CustomPool(rig.device.Get(), poolBytes);
            refillPool(poolAgain.Get());
            u2r_morph_rt::Runtime again;
            Expect(again.Load(againRoot.string() + "\\", &CaptureLog) == 3u, "three avatars load for the returning twin test");
            again.SetDevice(rig.device.Get());
            again.OnResource(poolAgain.Get(), poolBytes, D3D12_HEAP_TYPE_CUSTOM);
            const uint64_t where = poolAgain->GetGPUVirtualAddress() + sliceOffset;
            gtav_vtoon::U2RShapeValues smile;
            smile["body.smile"] = {250.0f, 1.0f};
            gtav_vtoon::VToonNativeInvoker againNatives;
            again.Publish("player_zero", smile, againNatives);
            again.OnDraw(twinOne.indices, twinOne.stride, twinOne.bytes, where);  // the mesh nobody writes is here first
            again.OnPresent();
            again.OnDraw(meshA.indices, meshA.stride, meshA.bytes, where);        // a mesh that is written takes the bytes
            again.OnPresent();                                                    // an update of A is waiting
            again.OnDraw(twinOne.indices, twinOne.stride, twinOne.bytes, where);  // and the one nobody writes comes back to the same address
            again.OnPresent();
            const size_t writtenBefore = again.WrittenUpdates();
            if (ID3D12CommandList* list = again.Inject()) {
                ID3D12CommandList* lists[] = {list};
                rig.queue->ExecuteCommandLists(1, lists);
                again.Submitted(rig.queue.Get());
                WaitIdle(rig);
            }
            Expect(again.WrittenUpdates() == writtenBefore, "the mesh that came back to the same address is not written over");
            const auto untouched = readSlice(poolAgain.Get());
            Expect(std::memcmp(untouched.data(), mesh.original.data(), mesh.bytes) == 0, "the bytes stay as the game made them");
            std::filesystem::remove_all(againRoot);
        }
        // 12. Audit 66 final (Codex 3): a bind that comes while the list Inject handed out is not submitted yet waits for it, so the copies never meet the new owner of the bytes.
        {
            auto poolWait = CustomPool(rig.device.Get(), poolBytes);
            refillPool(poolWait.Get());
            u2r_morph_rt::Runtime waiter;
            Expect(waiter.Load(root.string() + "\\", &CaptureLog) == 1u, "the avatar loads for the submission test");
            waiter.SetDevice(rig.device.Get());
            waiter.OnResource(poolWait.Get(), poolBytes, D3D12_HEAP_TYPE_CUSTOM);
            waiter.SetSubmitWaitMillis(5000);  // long: the test decides when the list is submitted
            const uint64_t first = poolWait->GetGPUVirtualAddress() + sliceOffset;
            const uint64_t second = first + 16384u;
            gtav_vtoon::U2RShapeValues smile;
            smile["body.smile"] = {250.0f, 1.0f};
            gtav_vtoon::VToonNativeInvoker waitNatives;
            waiter.Publish("player_zero", smile, waitNatives);
            waiter.OnDraw(mesh.indices, mesh.stride, mesh.bytes, first);
            waiter.OnPresent();
            ID3D12CommandList* list = waiter.Inject();  // checked and recorded, not submitted
            Expect(list != nullptr, "the update of the bound mesh is recorded");
            std::atomic<bool> started{false}, finished{false};
            std::thread rebinder([&]() {
                started = true;
                waiter.OnDraw(mesh.indices, mesh.stride, mesh.bytes, second);  // the game moves the mesh
                finished = true;
            });
            while (!started) std::this_thread::yield();
            Sleep(150);
            Expect(!finished, "the bind waits while the list is in flight");
            Expect(waiter.ClaimSubmission(), "the list that nobody cancelled is claimed by the thread that submits it");
            if (list) {
                ID3D12CommandList* lists[] = {list};
                rig.queue->ExecuteCommandLists(1, lists);
                waiter.Submitted(rig.queue.Get());
                WaitIdle(rig);
            }
            rebinder.join();
            Expect(finished, "the bind goes on after the list is submitted");

            // 12b. (Codex 1, third round) the thread that submits is stopped for longer than the deadline: the bind CANCELS the list instead of going on beside it. The list is not
            //      executed, and the mesh gets its whole image again at the address it has now.
            auto readAt = [&](uint64_t offset) {
                float value = 0.0f;
                rig.Begin();
                rig.list->CopyBufferRegion(readback.Get(), 0, poolWait.Get(), offset, mesh.bytes);
                rig.Run();
                void* mapped = nullptr;
                D3D12_RANGE range{0, mesh.bytes};
                DX(readback->Map(0, &range, &mapped));
                std::memcpy(&value, static_cast<const uint8_t*>(mapped) + size_t(8u) * 72u, sizeof(value));
                readback->Unmap(0, nullptr);
                return value;
            };
            waiter.OnPresent();
            if (ID3D12CommandList* settled = waiter.Inject()) {  // whatever the rebind left to write is written and waited for first
                if (waiter.ClaimSubmission()) {
                    ID3D12CommandList* lists[] = {settled};
                    rig.queue->ExecuteCommandLists(1, lists);
                    waiter.Submitted(rig.queue.Get());
                    WaitIdle(rig);
                }
            }
            const float before = readAt(sliceOffset + 16384u);
            gtav_vtoon::U2RShapeValues stronger;
            stronger["body.smile"] = {275.0f, 1.0f};
            waiter.Publish("player_zero", stronger, waitNatives);
            waiter.OnDraw(mesh.indices, mesh.stride, mesh.bytes, second);
            waiter.OnPresent();
            waiter.SetSubmitWaitMillis(30);
            ID3D12CommandList* stale = waiter.Inject();
            Expect(stale != nullptr, "the stronger pose is recorded");
            const uint64_t third = first + 32768u;
            std::atomic<bool> movedOn{false};
            std::thread mover([&]() {
                waiter.OnDraw(mesh.indices, mesh.stride, mesh.bytes, third);  // waits 30 ms, then cancels the list and binds
                movedOn = true;
            });
            for (int tries = 0; tries < 400 && !movedOn; ++tries) Sleep(5);
            mover.join();
            Expect(movedOn, "the bind goes on when the deadline passes");
            Expect(!waiter.ClaimSubmission(), "the list that the bind cancelled is not claimed");
            waiter.Cancelled();
            Expect(std::fabs(readAt(sliceOffset + 16384u) - before) < 1e-6f, "the cancelled list never ran: the old range holds what it held");
            waiter.OnPresent();
            if (ID3D12CommandList* again = waiter.Inject()) {
                if (waiter.ClaimSubmission()) {
                    ID3D12CommandList* lists[] = {again};
                    rig.queue->ExecuteCommandLists(1, lists);
                    waiter.Submitted(rig.queue.Get());
                    WaitIdle(rig);
                }
            }
            Expect(std::fabs(readAt(sliceOffset + 32768u) - (8.0f * 0.01f + 0.875f)) < 1e-4f, "the mesh got its whole image at the new address");
        }
        Expect(rig.Errors("group_a_final") == 0u, "zero debug layer errors overall");

        std::filesystem::remove_all(root);
        std::printf("%s (%d failures)\n", failureCount ? "FAILED" : "OK: group A runtime lifetime", failureCount);
        return failureCount ? 2 : 0;
    } catch (const std::exception& failure) {
        std::fprintf(stderr, "test failed: %s\n", failure.what());
        return 1;
    }
}
