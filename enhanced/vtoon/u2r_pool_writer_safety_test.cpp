// Offline WARP + debug layer test for Group B:
//   1) Writer::Record never returns an empty command list when no target has a pool.
//   2) Failed queue->Signal quarantines the in-flight slot (never resets its allocator), stops injection, and logs once.
//   3) pending_ is bounded at 64 MB, drops overflow, and ForceRewrite restores the pool even when returning to original bytes.
#include "vtoon_m2_gpu_test_rig.hpp"

using m2rig::Check;  // the DX() macro of the rig calls it

#include <atomic>
#include <cstdarg>
#include <filesystem>
#include <fstream>
#include <mutex>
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
    heap.MemoryPoolPreference = D3D12_MEMORY_POOL_L0;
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

// Wraps a real WARP queue and forces Signal() to fail, simulating a broken GPU signal while commands are still in flight.
class FailingSignalQueue final : public ID3D12CommandQueue {
public:
    explicit FailingSignalQueue(ID3D12CommandQueue* inner) : inner_(inner) {}
    HRESULT STDMETHODCALLTYPE QueryInterface(REFIID riid, void** object) override { return inner_->QueryInterface(riid, object); }
    ULONG STDMETHODCALLTYPE AddRef() override { return ++refs_; }
    ULONG STDMETHODCALLTYPE Release() override { return --refs_; }
    HRESULT STDMETHODCALLTYPE GetPrivateData(REFGUID guid, UINT* size, void* data) override { return inner_->GetPrivateData(guid, size, data); }
    HRESULT STDMETHODCALLTYPE SetPrivateData(REFGUID guid, UINT size, const void* data) override { return inner_->SetPrivateData(guid, size, data); }
    HRESULT STDMETHODCALLTYPE SetPrivateDataInterface(REFGUID guid, const IUnknown* data) override { return inner_->SetPrivateDataInterface(guid, data); }
    HRESULT STDMETHODCALLTYPE SetName(LPCWSTR name) override { return inner_->SetName(name); }
    HRESULT STDMETHODCALLTYPE GetDevice(REFIID riid, void** device) override { return inner_->GetDevice(riid, device); }
    void STDMETHODCALLTYPE UpdateTileMappings(ID3D12Resource* resource, UINT regions, const D3D12_TILED_RESOURCE_COORDINATE* start,
                                              const D3D12_TILE_REGION_SIZE* sizes, ID3D12Heap* heap, UINT ranges, const D3D12_TILE_RANGE_FLAGS* flags,
                                              const UINT* offsets, const UINT* counts, D3D12_TILE_MAPPING_FLAGS mapFlags) override {
        inner_->UpdateTileMappings(resource, regions, start, sizes, heap, ranges, flags, offsets, counts, mapFlags);
    }
    void STDMETHODCALLTYPE CopyTileMappings(ID3D12Resource* dst, const D3D12_TILED_RESOURCE_COORDINATE* dstCoord, ID3D12Resource* src,
                                            const D3D12_TILED_RESOURCE_COORDINATE* srcCoord, const D3D12_TILE_REGION_SIZE* size,
                                            D3D12_TILE_MAPPING_FLAGS flags) override {
        inner_->CopyTileMappings(dst, dstCoord, src, srcCoord, size, flags);
    }
    void STDMETHODCALLTYPE ExecuteCommandLists(UINT count, ID3D12CommandList* const* lists) override { inner_->ExecuteCommandLists(count, lists); }
    void STDMETHODCALLTYPE SetMarker(UINT metadata, const void* data, UINT size) override { inner_->SetMarker(metadata, data, size); }
    void STDMETHODCALLTYPE BeginEvent(UINT metadata, const void* data, UINT size) override { inner_->BeginEvent(metadata, data, size); }
    void STDMETHODCALLTYPE EndEvent() override { inner_->EndEvent(); }
    HRESULT STDMETHODCALLTYPE Signal(ID3D12Fence*, UINT64) override { return DXGI_ERROR_DEVICE_REMOVED; }
    HRESULT STDMETHODCALLTYPE Wait(ID3D12Fence* fence, UINT64 value) override { return inner_->Wait(fence, value); }
    HRESULT STDMETHODCALLTYPE GetTimestampFrequency(UINT64* freq) override { return inner_->GetTimestampFrequency(freq); }
    HRESULT STDMETHODCALLTYPE GetClockCalibration(UINT64* gpu, UINT64* cpu) override { return inner_->GetClockCalibration(gpu, cpu); }
    D3D12_COMMAND_QUEUE_DESC STDMETHODCALLTYPE GetDesc() override { return inner_->GetDesc(); }

private:
    ID3D12CommandQueue* inner_{};
    std::atomic<ULONG> refs_{1};
};

template <class Value>
void AppendPod(std::string& out, const Value& value) {
    out.append(reinterpret_cast<const char*>(&value), sizeof(value));
}

u2r_gen9::Mesh WriteHeavyLoopAvatar(const std::filesystem::path& folder, uint32_t indices, uint32_t vertexCount) {
    std::filesystem::create_directories(folder);
    std::string morph;
    morph.append("U2RM", 4);
    AppendPod(morph, uint32_t{1u});
    AppendPod(morph, vertexCount);
    AppendPod(morph, uint32_t{1u});  // 1 shape: body.stretch (default 100)
    for (uint32_t vertex = 0; vertex < vertexCount; ++vertex) {
        const float pos[3] = {float(vertex) * 0.001f, 0.5f, 0.0f};
        AppendPod(morph, pos);
    }
    const std::string shapeName = "body.stretch";
    AppendPod(morph, static_cast<uint16_t>(shapeName.size()));
    morph.append(shapeName);
    AppendPod(morph, 100.0f);
    AppendPod(morph, uint32_t{4u});
    for (uint32_t id = 0; id < 4u; ++id) AppendPod(morph, id);
    for (uint32_t id = 0; id < 4u; ++id) {
        const float delta[3] = {0.75f, 0.0f, 0.0f};
        AppendPod(morph, delta);
    }
    // Loop moves every vertex >= 4 so each frame writes ~288 KB (4000 * 72 bytes).
    morph.append("LOOP", 4);
    AppendPod(morph, uint32_t{1u});
    AppendPod(morph, 0.2f);
    AppendPod(morph, uint32_t{2u});
    const float sampleOne[7] = {0.0f, 0.0f, 0.0f, 1.0f, 0.0f, 0.0f, 0.0f};
    const float sampleTwo[7] = {0.0f, 0.0f, 0.0f, 1.0f, 0.1f, 0.0f, 0.0f};
    AppendPod(morph, sampleOne);
    AppendPod(morph, sampleTwo);
    const uint32_t loopCount = vertexCount - 4u;
    AppendPod(morph, loopCount);
    for (uint32_t id = 4u; id < vertexCount; ++id) AppendPod(morph, id);
    for (uint32_t id = 4u; id < vertexCount; ++id) AppendPod(morph, 1.0f);

    std::ofstream morphOut(folder / "u2r_morph.bin", std::ios::binary);
    morphOut.write(morph.data(), static_cast<std::streamsize>(morph.size()));

    u2r_gen9::Mesh mesh;
    mesh.indices = indices;
    mesh.stride = 72u;
    mesh.vertexCount = vertexCount;
    mesh.bytes = vertexCount * 72u;
    mesh.vertexIds.resize(vertexCount);
    mesh.original.assign(mesh.bytes, 0x33u);
    for (uint32_t vertex = 0; vertex < vertexCount; ++vertex) {
        mesh.vertexIds[vertex] = static_cast<int32_t>(vertex);
        const float pos[3] = {float(vertex) * 0.001f, 0.5f, 0.0f};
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
        m2rig::Rig rig;
        m2rig::Setup(rig);

        // 1. Writer::Record returns nullptr (no empty command list, no slot consumed) when no target has a pool.
        {
            u2r_pool_writer::Writer writer;
            Expect(writer.Init(rig.device.Get(), 1ull << 20), "writer initializes");
            u2r_morph_gen9::Update update;
            update.mesh = 0u;
            update.runs = {{0u, 2u, 0u}};
            update.bytes.assign(144u, 0x11u);
            const std::vector<u2r_pool_writer::Target> emptyTargets = {{}};
            Expect(writer.Record({update}, emptyTargets) == nullptr, "Record returns nullptr when target has no pool");
            Expect(!writer.TooBig() && !writer.Failed(), "missing pool is neither TooBig nor Failed");
            Expect(writer.LastCopiedUpdates() == 0u && writer.LastCopiedBytes() == 0u, "zero copied metrics on empty target");
            auto validPool = rig.Buffer(4096u, D3D12_HEAP_TYPE_DEFAULT, D3D12_RESOURCE_STATE_COMMON);
            const std::vector<u2r_pool_writer::Target> realTargets = {{validPool.Get(), 0u, 72u}};
            ID3D12CommandList* validList = writer.Record({update}, realTargets);
            Expect(validList != nullptr, "slot remains free after skipped empty target");
            if (validList) {
                ID3D12CommandList* lists[] = {validList};
                rig.queue->ExecuteCommandLists(1, lists);
                Expect(writer.Submitted(rig.queue.Get()), "valid submission succeeds");
                WaitIdle(rig);
            }
        }

        const auto root = std::filesystem::temp_directory_path() / ("u2r_group_b_" + std::to_string(GetCurrentProcessId()));
        std::filesystem::remove_all(root);
        const u2r_gen9::Mesh mesh = WriteHeavyLoopAvatar(root / "player_one", 23456u, 4004u);
        const uint64_t poolBytes = 4ull << 20;
        const uint64_t sliceOffset = 4096u;
        auto pool = CustomPool(rig.device.Get(), poolBytes);
        auto upload = rig.Buffer(mesh.bytes, D3D12_HEAP_TYPE_UPLOAD, D3D12_RESOURCE_STATE_GENERIC_READ);
        auto readback = rig.Buffer(mesh.bytes, D3D12_HEAP_TYPE_READBACK, D3D12_RESOURCE_STATE_COPY_DEST);
        {
            void* mapped = nullptr;
            DX(upload->Map(0, nullptr, &mapped));
            std::memcpy(mapped, mesh.original.data(), mesh.bytes);
            upload->Unmap(0, nullptr);
            rig.Begin();
            rig.list->CopyBufferRegion(pool.Get(), sliceOffset, upload.Get(), 0, mesh.bytes);
            rig.Run();
        }
        const uint64_t meshAddr = pool->GetGPUVirtualAddress() + sliceOffset;

        // 2. Backlog cap (64 MB): nobody takes the updates, so the evaluation is held back (nothing is thrown away), and once the copies resume the pool ends up in the pose of the host.
        {
            u2r_morph_rt::Runtime runtime;
            Expect(runtime.Load(root.string() + "\\", &CaptureLog) == 1u, "loop avatar loads for cap test");
            runtime.SetDevice(rig.device.Get());
            runtime.OnResource(pool.Get(), poolBytes, D3D12_HEAP_TYPE_CUSTOM);
            runtime.OnPresent();  // the clock of the presents starts first: a draw before the first present binds nothing (audit 68 round 4)
            runtime.OnDraw(mesh.indices, mesh.stride, mesh.bytes, meshAddr);
            runtime.OnPresent();
            ID3D12CommandList* firstList = runtime.Inject();
            Expect(firstList != nullptr, "initial pose writes to pool");
            if (firstList) {
                ID3D12CommandList* lists[] = {firstList};
                rig.queue->ExecuteCommandLists(1, lists);
                runtime.Submitted(rig.queue.Get());
                WaitIdle(rig);
            }
            // Now publish shape value = 0 (back to original position for vertices 0..3) and run 350 frames without Inject (> 64 MB).
            gtav_vtoon::U2RShapeValues zeroPose;
            zeroPose["body.stretch"] = {0.0f, 1.0f};
            gtav_vtoon::VToonNativeInvoker dummyNatives;
            runtime.SetPresentDriven(true);
            runtime.Publish("player_one", zeroPose, dummyNatives);
            for (int frame = 0; frame < 350; ++frame) {
                runtime.OnDraw(mesh.indices, mesh.stride, mesh.bytes, meshAddr);
                runtime.OnPresent();
                Expect(runtime.WaitingBytes() <= (80ull << 20), "waiting bytes stay at the 64 MB cap plus at most one frame of updates (the evaluation is held back)");
                Sleep(1);
            }
            Expect(runtime.WaitingBytes() >= (48ull << 20), "the evaluation stopped at the cap instead of throwing updates away");
            // Resume injection: the queue drains in order (what the host believed it wrote is what the pool holds: nothing was dropped), then a few more frames settle the pose.
            for (int round = 0; round < 1200 && runtime.WaitingBytes() > 0; ++round) {
                runtime.OnDraw(mesh.indices, mesh.stride, mesh.bytes, meshAddr);
                runtime.OnPresent();
                if (ID3D12CommandList* list = runtime.Inject()) {
                    ID3D12CommandList* lists[] = {list};
                    rig.queue->ExecuteCommandLists(1, lists);
                    runtime.Submitted(rig.queue.Get());
                    WaitIdle(rig);
                }
            }
            Expect(runtime.WaitingBytes() == 0u, "the waiting updates were all written once the copies resumed");
            ID3D12CommandList* recovery = nullptr;
            for (int round = 0; round < 8; ++round) {
                runtime.OnDraw(mesh.indices, mesh.stride, mesh.bytes, meshAddr);
                runtime.OnPresent();
                if (ID3D12CommandList* list = runtime.Inject()) {
                    recovery = list;
                    ID3D12CommandList* lists[] = {list};
                    rig.queue->ExecuteCommandLists(1, lists);
                    runtime.Submitted(rig.queue.Get());
                    WaitIdle(rig);
                }
            }
            Expect(recovery != nullptr, "the frames after the backlog still write");
            rig.Begin();
            rig.list->CopyBufferRegion(readback.Get(), 0, pool.Get(), sliceOffset, mesh.bytes);
            rig.Run();
            void* mapped = nullptr;
            D3D12_RANGE range{0, mesh.bytes};
            DX(readback->Map(0, &range, &mapped));
            float vertexZeroX = 0.0f;
            std::memcpy(&vertexZeroX, mapped, sizeof(vertexZeroX));
            readback->Unmap(0, nullptr);
            // weight 0 with a default of 100 is factor (0 - 100) / 100 = -1: the vertex sits at original - 0.75, the pose the host holds after the whole backlog was written
            Expect(std::fabs(vertexZeroX - (-0.75f)) < 1e-4f, "after the backlog drained the pool holds the pose the host believes (vertex 0 at original - 0.75)");
        }

        // 3. Failed Signal quarantines the in-flight slot behind a gate, logs once, and disables further injection.
        {
            std::lock_guard<std::mutex> hold(logMutex);
            logLines.clear();
        }
        {
            u2r_morph_rt::Runtime runtime;
            Expect(runtime.Load(root.string() + "\\", &CaptureLog) == 1u, "loop avatar loads for signal failure test");
            runtime.SetDevice(rig.device.Get());
            runtime.OnResource(pool.Get(), poolBytes, D3D12_HEAP_TYPE_CUSTOM);
            runtime.OnPresent();  // the clock of the presents starts first: a draw before the first present binds nothing (audit 68 round 4)
            runtime.OnDraw(mesh.indices, mesh.stride, mesh.bytes, meshAddr);

            ComPtr<ID3D12Fence> gate;
            DX(rig.device->CreateFence(0, D3D12_FENCE_FLAG_NONE, IID_PPV_ARGS(&gate)));
            DX(rig.queue->Wait(gate.Get(), 1));

            runtime.OnPresent();
            ID3D12CommandList* gatedList = runtime.Inject();
            Expect(gatedList != nullptr, "first list recorded before failing Signal");
            FailingSignalQueue brokenQueue(rig.queue.Get());
            if (gatedList) {
                ID3D12CommandList* lists[] = {gatedList};
                rig.queue->ExecuteCommandLists(1, lists);
                runtime.Submitted(&brokenQueue);  // Signal fails while GPU is still blocked behind gate
            }
            Expect(runtime.InjectionDisabled(), "failed Signal disables injection");
            for (int attempt = 0; attempt < 10; ++attempt) {
                runtime.OnDraw(mesh.indices, mesh.stride, mesh.bytes, meshAddr);
                runtime.OnPresent();
                Expect(runtime.Inject() == nullptr, "no further command list recorded after Signal failure");
            }
            DX(gate->Signal(1));
            WaitIdle(rig);
            size_t signalLogs = 0;
            {
                std::lock_guard<std::mutex> hold(logMutex);
                for (const std::string& line : logLines)
                    if (line.find("Signal failed") != std::string::npos) ++signalLogs;
            }
            Expect(signalLogs == 1u, "Signal failure is logged exactly once");
        }

        Expect(rig.Errors("group_b_final") == 0u, "zero debug layer errors (no allocator reset while in flight)");
        std::filesystem::remove_all(root);
        std::printf("%s (%d failures)\n", failureCount ? "FAILED" : "OK: group B writer safety", failureCount);
        return failureCount ? 2 : 0;
    } catch (const std::exception& failure) {
        std::fprintf(stderr, "test failed: %s\n", failure.what());
        return 1;
    }
}
