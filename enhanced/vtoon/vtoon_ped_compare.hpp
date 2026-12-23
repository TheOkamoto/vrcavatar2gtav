// Diagnostic (ped_compare = 1 or 2): E2/E3 of replacing the game's opaque ped pixel shader. Up to kPedShots times, a while after the first avatar draw
// and then every few seconds (the scene moves between avatars, body and face shots), the replica
// pixel shader (vtoon_ped_replica_a.hlsl) draws the same mesh into five scratch render targets right after the game's native shader, and the
// five native targets and the five replica targets are copied to a read-back buffer and written to files for ped_compare.py to measure.
// Included inside namespace vtoon_live, after BuildPreview's types and before the draw hook.
#include "vtoon_ped_replica_a.inc"
#include "vtoon_ped_gbuffer_a.inc"
#include <string>

inline constexpr UINT kPedShots = 8;
struct PedCompare {
    std::atomic<UINT> state{0};  // 0 idle, 1 recording, 2 waiting for the GPU, 4 gave up, 5 finished
    std::atomic<ULONGLONG> firstSeen{0}, nextAt{0};
    ULONGLONG recordedAt{};
    std::atomic<List*> owner{nullptr};  // the command list that won this shot: only it may finish it
    UINT shot{};
    ID3D12Resource* real[5]{};  // mode 2: the native targets are copied after the replays, when the draw is over
    ComPtr<ID3D12DescriptorHeap> rtvHeap;
    ComPtr<ID3D12Resource> scratch[5], readback;
    D3D12_PLACED_SUBRESOURCE_FOOTPRINT foot[10]{};
    UINT64 rowBytes[10]{};
    UINT rows[10]{};
    DXGI_FORMAT format[5]{};
    UINT width{}, height{};
    UINT realWidth[5]{}, realHeight[5]{};  // what the scratch set was built for: every target, not only the first
    char note[96]{};
};
inline PedCompare g_pedCompare;
inline bool pedCompareOn{};
// 1: the standalone replica against the native targets right after the native draw (E2).
// 2: the avatar G-buffer shader (replica + avatar) against the targets the replays leave at the end of the draw (E3).
inline int pedCompareMode{};

// The replica as a pipeline of the same draw: the game's own state, the extended root, depth EQUAL without writing, no blend, every channel.
inline void BuildPedCompare(Device* device, const Graphics& original, const Pipeline& p, Preview& entry) {
    if (!pedCompareOn || !entry.extended || !(p.vertexKey == 0x65358D10FECB8982ull && p.pixelKey == 0x8569A4BA5A0C9DEEull)) return;
    Graphics copy = original;
    copy.CachedPSO = {};
    copy.pRootSignature = entry.extended.Get();
    copy.PS = pedCompareMode == 2 ? D3D12_SHADER_BYTECODE{g_pedGBufferA, sizeof(g_pedGBufferA)}
                                  : D3D12_SHADER_BYTECODE{g_pedReplicaA, sizeof(g_pedReplicaA)};
    copy.DepthStencilState = {};
    copy.DepthStencilState.DepthEnable = TRUE;
    copy.DepthStencilState.DepthWriteMask = D3D12_DEPTH_WRITE_MASK_ZERO;
    copy.DepthStencilState.DepthFunc = D3D12_COMPARISON_FUNC_EQUAL;
    copy.DepthStencilState.FrontFace = copy.DepthStencilState.BackFace = {
        D3D12_STENCIL_OP_KEEP, D3D12_STENCIL_OP_KEEP, D3D12_STENCIL_OP_KEEP, D3D12_COMPARISON_FUNC_ALWAYS};
    copy.BlendState = {};
    copy.BlendState.IndependentBlendEnable = TRUE;
    for (auto& target : copy.BlendState.RenderTarget) {
        target.SrcBlend = target.SrcBlendAlpha = D3D12_BLEND_ONE;
        target.DestBlend = target.DestBlendAlpha = D3D12_BLEND_ZERO;
        target.BlendOp = target.BlendOpAlpha = D3D12_BLEND_OP_ADD;
        target.LogicOp = D3D12_LOGIC_OP_NOOP;
        target.RenderTargetWriteMask = D3D12_COLOR_WRITE_ENABLE_ALL;
    }
    if (FAILED(originalCreate(device, &copy, IID_PPV_ARGS(&entry.pedCompare)))) entry.pedCompare.Reset();
}

// scratch targets with the real targets' size and formats, a descriptor heap for them and a read-back buffer for all ten
inline bool EnsurePedScratch(Device* device, ID3D12Resource* const* real) {
    auto& c = g_pedCompare;
    const auto first = real[0]->GetDesc();
    bool same = c.scratch[0] && c.readback && c.rtvHeap;
    for (UINT k = 0; k < 5 && same; ++k) {
        const auto desc = real[k]->GetDesc();
        same = c.scratch[k] && desc.Width == c.realWidth[k] && desc.Height == c.realHeight[k] && desc.Format == c.format[k];
    }
    if (same) return true;
    // build the new set from scratch and publish the sizes only when all of it exists: a failure half way leaves nothing to reuse
    c.width = c.height = 0;
    for (auto& r : c.scratch) r.Reset();
    c.readback.Reset();
    c.rtvHeap.Reset();
    D3D12_DESCRIPTOR_HEAP_DESC heapDesc{D3D12_DESCRIPTOR_HEAP_TYPE_RTV, 5, D3D12_DESCRIPTOR_HEAP_FLAG_NONE, 0};
    if (FAILED(device->CreateDescriptorHeap(&heapDesc, IID_PPV_ARGS(&c.rtvHeap)))) return false;
    const UINT increment = device->GetDescriptorHandleIncrementSize(D3D12_DESCRIPTOR_HEAP_TYPE_RTV);
    D3D12_HEAP_PROPERTIES heap{};
    heap.Type = D3D12_HEAP_TYPE_DEFAULT;
    UINT64 offset = 0;
    for (UINT k = 0; k < 5; ++k) {
        auto desc = real[k]->GetDesc();
        c.format[k] = desc.Format;
        c.realWidth[k] = UINT(desc.Width);
        c.realHeight[k] = desc.Height;
        desc.Flags = D3D12_RESOURCE_FLAG_ALLOW_RENDER_TARGET;
        desc.MipLevels = 1;
        desc.DepthOrArraySize = 1;
        desc.Layout = D3D12_TEXTURE_LAYOUT_UNKNOWN;
        if (FAILED(device->CreateCommittedResource(&heap, D3D12_HEAP_FLAG_NONE, &desc, D3D12_RESOURCE_STATE_RENDER_TARGET, nullptr,
                                                   IID_PPV_ARGS(&c.scratch[k])))) return false;
        D3D12_CPU_DESCRIPTOR_HANDLE view = c.rtvHeap->GetCPUDescriptorHandleForHeapStart();
        view.ptr += SIZE_T(k) * increment;
        device->CreateRenderTargetView(c.scratch[k].Get(), nullptr, view);
        for (UINT side = 0; side < 2; ++side) {  // 0..4 native, 5..9 replica
            const UINT j = k + side * 5u;
            UINT64 total = 0;
            device->GetCopyableFootprints(&desc, 0, 1, (offset + 511u) & ~511ull, &c.foot[j], &c.rows[j], &c.rowBytes[j], &total);
            offset = c.foot[j].Offset + UINT64(c.foot[j].Footprint.RowPitch) * c.rows[j];
        }
    }
    D3D12_HEAP_PROPERTIES back{};
    back.Type = D3D12_HEAP_TYPE_READBACK;
    D3D12_RESOURCE_DESC buffer{};
    buffer.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
    buffer.Width = offset;
    buffer.Height = buffer.DepthOrArraySize = buffer.MipLevels = 1;
    buffer.SampleDesc.Count = 1;
    buffer.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
    if (FAILED(device->CreateCommittedResource(&back, D3D12_HEAP_FLAG_NONE, &buffer, D3D12_RESOURCE_STATE_COPY_DEST, nullptr,
                                               IID_PPV_ARGS(&c.readback)))) return false;
    c.width = UINT(first.Width);
    c.height = first.Height;
    return true;
}

inline void BarrierStates(List* list, ID3D12Resource* const* items, UINT count, D3D12_RESOURCE_STATES from, D3D12_RESOURCE_STATES to) {
    D3D12_RESOURCE_BARRIER barriers[10]{};
    for (UINT i = 0; i < count; ++i) {
        barriers[i].Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
        barriers[i].Transition = {items[i], D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES, from, to};
    }
    list->ResourceBarrier(count, barriers);
}

// Copies images j0 .. j0+count-1 (0..4 native, 5..9 replica) into the read-back buffer, with the transitions around the copies.
inline void CopyPedTargets(List* list, ID3D12Resource* const* items, UINT count, UINT first) {
    auto& c = g_pedCompare;
    BarrierStates(list, items, count, D3D12_RESOURCE_STATE_RENDER_TARGET, D3D12_RESOURCE_STATE_COPY_SOURCE);
    for (UINT n = 0; n < count; ++n) {
        D3D12_TEXTURE_COPY_LOCATION dst{}, src{};
        dst.pResource = c.readback.Get();
        dst.Type = D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;
        dst.PlacedFootprint = c.foot[first + n];
        src.pResource = items[n];
        src.Type = D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;
        src.SubresourceIndex = 0;
        list->CopyTextureRegion(&dst, 0, 0, 0, &src, nullptr);
    }
    BarrierStates(list, items, count, D3D12_RESOURCE_STATE_COPY_SOURCE, D3D12_RESOURCE_STATE_RENDER_TARGET);
}

// Mode 2 only, after the replays: the real targets as the game's frame now has them.
inline void FinishPedCompare(List* list) {
    auto& c = g_pedCompare;
    if (pedCompareMode != 2 || c.state.load() != 1 || c.owner.load() != list || !c.real[0]) return;
    CopyPedTargets(list, c.real, 5, 0);
    c.recordedAt = GetTickCount64();
    c.owner.store(nullptr);
    c.state.store(2);
}

// Called from the draw hook right after the native draw and before any replay overwrites the native targets (extended root bound).
inline void RecordPedCompare(List* list, const Stats* info, const Preview& preview, Device* device,
                             UINT indices, UINT instances, UINT start, INT base, UINT first) {
    auto& c = g_pedCompare;
    if (!pedCompareOn || !preview.pedCompare || !info || !device) return;
    const ULONGLONG now = GetTickCount64();
    ULONGLONG unset = 0;
    c.firstSeen.compare_exchange_strong(unset, now);
    if (now - c.firstSeen.load() < 12000 || now < c.nextAt.load()) return;  // let the scene load, then one shot every few seconds
    UINT idle = 0;
    if (!c.state.compare_exchange_strong(idle, 1)) return;
    c.owner.store(list);
    for (auto& pending : c.real) pending = nullptr;
    const auto& rt = info->pedRt;
    ID3D12Resource* real[5]{};
    if (rt.count == 5 && rt.hasDepth) {
        const UINT increment = device->GetDescriptorHandleIncrementSize(D3D12_DESCRIPTOR_HEAP_TYPE_RTV);
        for (UINT k = 0; k < 5; ++k) {
            DXGI_FORMAT format{};
            const SIZE_T handle = rt.contiguous ? rt.color[0].ptr + SIZE_T(k) * increment : rt.color[k].ptr;
            real[k] = vtoon_gen9::FindGbufRtv(handle, format);
        }
    }
    if (!real[0] || !real[1] || !real[2] || !real[3] || !real[4] || !EnsurePedScratch(device, real)) {
        std::snprintf(c.note, sizeof(c.note), "targets or scratch unavailable (count=%u depth=%d)", rt.count, int(rt.hasDepth));
        c.owner.store(nullptr);
        c.state.store(4);
        return;
    }
    const UINT increment = device->GetDescriptorHandleIncrementSize(D3D12_DESCRIPTOR_HEAP_TYPE_RTV);
    const D3D12_CPU_DESCRIPTOR_HANDLE scratchBase = c.rtvHeap->GetCPUDescriptorHandleForHeapStart();
    const float zero[4]{};
    for (UINT k = 0; k < 5; ++k) {
        D3D12_CPU_DESCRIPTOR_HANDLE view = scratchBase;
        view.ptr += SIZE_T(k) * increment;
        list->ClearRenderTargetView(view, zero, 0, nullptr);
    }
    originalTargets(list, 5, &scratchBase, TRUE, &rt.depth);
    originalState(list, preview.pedCompare.Get());
    originalDraw(list, indices, instances, start, base, first);
    originalTargets(list, rt.count, rt.color, rt.contiguous, &rt.depth);
    ID3D12Resource* all[10];
    for (UINT k = 0; k < 5; ++k) { all[k] = real[k]; all[k + 5] = c.scratch[k].Get(); c.real[k] = real[k]; }
    if (pedCompareMode == 2) {
        // only the replica side now; FinishPedCompare copies the real targets once the replays are done
        CopyPedTargets(list, all + 5, 5, 5);
        c.recordedAt = now;
        return;  // state stays 1 until FinishPedCompare
    }
    CopyPedTargets(list, all, 10, 0);
    c.recordedAt = now;
    c.owner.store(nullptr);
    c.state.store(2);
}

// After the last shot nothing of the diagnostic stays alive: no render-target tracking, no scratch targets, no references to the game's.
inline void EndPedCompare() {
    auto& c = g_pedCompare;
    vtoon_gen9::g_gbufTrack.store(false);
    {
        std::lock_guard<std::mutex> lock(vtoon_gen9::g_gbufMutex);
        vtoon_gen9::g_gbufRtv.clear();
    }
    for (auto& r : c.scratch) r.Reset();
    c.readback.Reset();
    c.rtvHeap.Reset();
    c.width = c.height = 0;
}

// Worker thread: a few seconds later the GPU is long done, write the ten images as tightly packed rows next to the ASI.
inline void PollPedCompare(FILE* log, const std::wstring& folder) {
    auto& c = g_pedCompare;
    if (c.state.load() == 4) {
        std::fprintf(log, "ped_compare shot %u gave up: %s\n", c.shot, c.note);
        c.nextAt.store(GetTickCount64() + 5000);
        c.state.store(++c.shot < kPedShots ? 0u : 5u);  // the next avatar draw may have the targets
        if (c.shot >= kPedShots) EndPedCompare();
        return;
    }
    if (c.state.load() != 2 || GetTickCount64() - c.recordedAt < 4000) return;
    void* mapped{};
    if (FAILED(c.readback->Map(0, nullptr, &mapped))) { c.state.store(5); return; }
    std::fprintf(log, "ped_compare shot %u: mapping\n", c.shot);
    const auto* bytes = static_cast<const unsigned char*>(mapped);
    for (UINT j = 0; j < 10; ++j) {
        wchar_t name[64]{};
        swprintf_s(name, L"ped_cmp_%u_%s_%u.bin", c.shot, j < 5 ? L"real" : L"repl", j % 5);
        FILE* out{};
        if (_wfopen_s(&out, (folder + name).c_str(), L"wb") != 0 || !out) continue;
        for (UINT row = 0; row < c.rows[j]; ++row)
            std::fwrite(bytes + c.foot[j].Offset + UINT64(row) * c.foot[j].Footprint.RowPitch, 1, size_t(c.rowBytes[j]), out);
        std::fclose(out);
    }
    c.readback->Unmap(0, nullptr);
    FILE* info{};
    wchar_t infoName[48]{};
    swprintf_s(infoName, L"ped_cmp_%u_info.txt", c.shot);
    if (_wfopen_s(&info, (folder + infoName).c_str(), L"w") == 0 && info) {
        std::fprintf(info, "%u %u", c.width, c.height);
        for (UINT k = 0; k < 5; ++k) std::fprintf(info, " %u", unsigned(c.format[k]));
        std::fprintf(info, "\n");
        std::fclose(info);
    }
    std::fprintf(log, "ped_compare shot %u written: %ux%u\n", c.shot, c.width, c.height);
    c.nextAt.store(GetTickCount64() + 5000);
    c.state.store(++c.shot < kPedShots ? 0u : 5u);
    if (c.shot >= kPedShots) EndPedCompare();
}

// E4: the avatar G-buffer shader (vtoon_ped_gbuffer_a) takes the place of the game's draw of the standard ped, with the game's own state:
// depth, stencil, blend, rasterizer and formats untouched, only the pixel shader and the root signature changed. Off unless ped_replace = 1.
inline bool pedReplaceOn{};
inline void BuildPedMain(Device* device, const Graphics& original, const Pipeline& p, Preview& entry) {
    if (!pedReplaceOn || !entry.extended || p.lossy || !(p.vertexKey == 0x65358D10FECB8982ull && p.pixelKey == 0x8569A4BA5A0C9DEEull)) return;
    Graphics copy = original;
    copy.CachedPSO = {};
    copy.pRootSignature = entry.extended.Get();
    copy.PS = {g_pedGBufferA, sizeof(g_pedGBufferA)};
    if (FAILED(originalCreate(device, &copy, IID_PPV_ARGS(&entry.pedMain)))) entry.pedMain.Reset();
}
