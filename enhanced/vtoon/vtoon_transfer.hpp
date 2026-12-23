#pragma once
// Generic D3D12 deferred-light transfer helper for VTOON_FORWARD.
// Zero hardcoded avatar/material/scene IDs. Uses root SRV/UAV so GTA V's bindless heaps stay untouched.
#include <d3d12.h>
#include <wrl/client.h>
#include <atomic>
#include <cstdint>
#include <mutex>
#include <unordered_map>

namespace vtoon_gen9 {
using Microsoft::WRL::ComPtr;

// Same value as kMaskHeaderBytes in vtoon_mask_layout.hlsli.
constexpr UINT kMaskHeaderBytes = 256u;
struct TransferState {
    ComPtr<ID3D12Resource> maskBuf;
    ComPtr<ID3D12Resource> litCopyBuf;
    UINT capacityW{};
    UINT capacityH{};
    UINT litPitch{};
    // Overlay draws recorded so far. Only feeds the GPU-side frame id written after each one.
    std::atomic<UINT> litFrames{0};
    // GetTickCount64 of the last overlay draw recorded (0 = none yet): the translucent pass uses it to know that the overlay is not running
    std::atomic<ULONGLONG> lastOverlayMs{0};
    // translucent draws that kept their own light because the overlay was absent (diagnostic)
    std::atomic<UINT> skippedAbsentDraws{0};
    std::atomic<bool> ready{false};
    std::atomic<bool> loggedFirst{false};
    std::atomic<UINT> copyCount{0};
    std::atomic<UINT> deferredDraws{0};
    std::atomic<UINT> deferredPipelines{0};
    std::atomic<UINT> deferredHitsA{0};
    std::atomic<UINT> deferredHitsB{0};
    std::mutex resMutex;

    struct RtvEntry {
        ID3D12Resource* resource{};
        DXGI_FORMAT format{DXGI_FORMAT_UNKNOWN};
        UINT width{};
        UINT height{};
        UINT samples{};
        bool registeredNotifier{};
    };
    std::mutex rtvMutex;
    std::unordered_map<SIZE_T, RtvEntry> rtvMap;
    std::unordered_map<ID3D12Resource*, UINT> resRefCount;
};

inline TransferState g_transfer{};
inline void (STDMETHODCALLTYPE* originalCreateRtv)(
    ID3D12Device*, ID3D12Resource*, const D3D12_RENDER_TARGET_VIEW_DESC*, D3D12_CPU_DESCRIPTOR_HANDLE);

inline void STDMETHODCALLTYPE OnRtvResourceDestroyed(void* context) {
    auto* dead = static_cast<ID3D12Resource*>(context);
    std::lock_guard<std::mutex> lock(g_transfer.rtvMutex);
    for (auto it = g_transfer.rtvMap.begin(); it != g_transfer.rtvMap.end(); ) {
        if (it->second.resource == dead) it = g_transfer.rtvMap.erase(it);
        else ++it;
    }
    g_transfer.resRefCount.erase(dead);
}

inline void STDMETHODCALLTYPE HookCreateRtv(
    ID3D12Device* device, ID3D12Resource* resource,
    const D3D12_RENDER_TARGET_VIEW_DESC* desc, D3D12_CPU_DESCRIPTOR_HANDLE handle) {
    originalCreateRtv(device, resource, desc, handle);
    if (g_gbufTrack.load(std::memory_order_relaxed)) TrackGbufRtv(resource, desc, handle);
    if (!resource || !handle.ptr) return;
    const auto resDesc = resource->GetDesc();
    if (resDesc.Dimension != D3D12_RESOURCE_DIMENSION_TEXTURE2D ||
        resDesc.Width == 0 || resDesc.Height == 0 ||
        resDesc.Width > 3840 || resDesc.Height > 2160) {
        std::lock_guard<std::mutex> lock(g_transfer.rtvMutex);
        g_transfer.rtvMap.erase(handle.ptr);
        return;
    }
    const DXGI_FORMAT fmt = (desc && desc->Format != DXGI_FORMAT_UNKNOWN) ? desc->Format : resDesc.Format;
    if (fmt != DXGI_FORMAT_R16G16B16A16_FLOAT) {
        std::lock_guard<std::mutex> lock(g_transfer.rtvMutex);
        g_transfer.rtvMap.erase(handle.ptr);
        return;
    }
    std::lock_guard<std::mutex> lock(g_transfer.rtvMutex);
    auto& entry = g_transfer.rtvMap[handle.ptr];
    entry.resource = resource;
    entry.format = fmt;
    entry.width = UINT(resDesc.Width);
    entry.height = resDesc.Height;
    entry.samples = resDesc.SampleDesc.Count;
    if (g_transfer.resRefCount.find(resource) == g_transfer.resRefCount.end()) {
        ComPtr<ID3DDestructionNotifier> notifier;
        if (SUCCEEDED(resource->QueryInterface(IID_PPV_ARGS(&notifier)))) {
            UINT cookie = 0;
            if (SUCCEEDED(notifier->RegisterDestructionCallback(OnRtvResourceDestroyed, resource, &cookie))) {
                g_transfer.resRefCount[resource] = cookie;
                entry.registeredNotifier = true;
            }
        }
    } else {
        entry.registeredNotifier = true;
    }
}

inline HRESULT InitTransferBuffers(ID3D12Device* device, UINT width = 1920, UINT height = 1080) {
    if (!device || width == 0 || height == 0 || width > 3840 || height > 2160) return E_INVALIDARG;
    std::lock_guard<std::mutex> lock(g_transfer.resMutex);
    if (g_transfer.maskBuf && g_transfer.litCopyBuf &&
        g_transfer.capacityW >= width && g_transfer.capacityH >= height) {
        return S_OK;
    }
    const UINT newW = (width > g_transfer.capacityW) ? width : g_transfer.capacityW;
    const UINT newH = (height > g_transfer.capacityH) ? height : g_transfer.capacityH;
    const UINT rowPitch = (newW * 8u + 255u) & ~255u;

    D3D12_HEAP_PROPERTIES heap{};
    heap.Type = D3D12_HEAP_TYPE_DEFAULT;
    heap.CreationNodeMask = heap.VisibleNodeMask = 1;

    D3D12_RESOURCE_DESC maskDesc{};
    maskDesc.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
    maskDesc.Width = kMaskHeaderBytes + UINT64(newW) * UINT64(newH) * 32ull;
    maskDesc.Height = 1;
    maskDesc.DepthOrArraySize = 1;
    maskDesc.SampleDesc.Count = 1;
    maskDesc.MipLevels = 1;
    maskDesc.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
    maskDesc.Flags = D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS;

    D3D12_RESOURCE_DESC litDesc = maskDesc;
    litDesc.Width = UINT64(rowPitch) * UINT64(newH);
    litDesc.Flags = D3D12_RESOURCE_FLAG_NONE;
    // Committed resources start zeroed: frame id 0 and no valid entry (tags are never 0).
    ComPtr<ID3D12Resource> nextMask, nextLit;
    HRESULT hr = device->CreateCommittedResource(&heap, D3D12_HEAP_FLAG_NONE, &maskDesc,
        D3D12_RESOURCE_STATE_UNORDERED_ACCESS, nullptr, IID_PPV_ARGS(&nextMask));
    if (FAILED(hr)) return hr;
    hr = device->CreateCommittedResource(&heap, D3D12_HEAP_FLAG_NONE, &litDesc,
        D3D12_RESOURCE_STATE_COPY_DEST, nullptr, IID_PPV_ARGS(&nextLit));
    if (FAILED(hr)) return hr;

    g_transfer.maskBuf = nextMask;
    g_transfer.litCopyBuf = nextLit;
    g_transfer.litFrames.store(0u, std::memory_order_release);
    g_transfer.capacityW = newW;
    g_transfer.capacityH = newH;
    g_transfer.litPitch = rowPitch;
    g_transfer.ready.store(true, std::memory_order_release);
    return S_OK;
}

inline bool LookupHdrRt0(SIZE_T rtvPtr, ID3D12Resource*& outRes, UINT& outW, UINT& outH) {
    outRes = nullptr;
    outW = 0;
    outH = 0;
    if (!rtvPtr) return false;
    std::lock_guard<std::mutex> lock(g_transfer.rtvMutex);
    auto it = g_transfer.rtvMap.find(rtvPtr);
    if (it == g_transfer.rtvMap.end()) return false;
    const auto& e = it->second;
    if (!e.resource || !e.registeredNotifier || e.samples != 1 || e.format != DXGI_FORMAT_R16G16B16A16_FLOAT)
        return false;
    if (e.width > g_transfer.capacityW || e.height > g_transfer.capacityH) return false;
    outRes = e.resource;
    outW = e.width;
    outH = e.height;
    return true;
}

inline void RecordBeginForwardXfer(ID3D12GraphicsCommandList* list, ID3D12Resource* maskRes,
                                   ID3D12Resource* litRes, ID3D12Resource* rt0, UINT width, UINT height) {
    D3D12_RESOURCE_BARRIER pre[2]{};
    pre[0].Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    pre[0].Transition = {rt0, 0, D3D12_RESOURCE_STATE_RENDER_TARGET, D3D12_RESOURCE_STATE_COPY_SOURCE};
    pre[1].Type = D3D12_RESOURCE_BARRIER_TYPE_UAV;
    pre[1].UAV = {maskRes};
    list->ResourceBarrier(2, pre);

    D3D12_TEXTURE_COPY_LOCATION src{};
    src.pResource = rt0;
    src.Type = D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;
    src.SubresourceIndex = 0;

    D3D12_TEXTURE_COPY_LOCATION dst{};
    dst.pResource = litRes;
    dst.Type = D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;
    dst.PlacedFootprint.Offset = 0;
    dst.PlacedFootprint.Footprint.Format = DXGI_FORMAT_R16G16B16A16_FLOAT;
    dst.PlacedFootprint.Footprint.Width = width;
    dst.PlacedFootprint.Footprint.Height = height;
    dst.PlacedFootprint.Footprint.Depth = 1;
    dst.PlacedFootprint.Footprint.RowPitch = g_transfer.litPitch;

    D3D12_BOX box{0, 0, 0, width, height, 1};
    list->CopyTextureRegion(&dst, 0, 0, 0, &src, &box);

    D3D12_RESOURCE_BARRIER post[2]{};
    post[0].Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    post[0].Transition = {rt0, 0, D3D12_RESOURCE_STATE_COPY_SOURCE, D3D12_RESOURCE_STATE_RENDER_TARGET};
    post[1].Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    post[1].Transition = {litRes, 0, D3D12_RESOURCE_STATE_COPY_DEST, D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE};
    list->ResourceBarrier(2, post);
    g_transfer.copyCount.fetch_add(1, std::memory_order_relaxed);
    g_transfer.loggedFirst.store(true, std::memory_order_relaxed);
}

inline void RecordEndForwardXfer(ID3D12GraphicsCommandList* list, ID3D12Resource* litRes) {
    D3D12_RESOURCE_BARRIER back{};
    back.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    back.Transition = {litRes, 0, D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE, D3D12_RESOURCE_STATE_COPY_DEST};
    list->ResourceBarrier(1, &back);
}

inline void RecordMaskBeginRead(ID3D12GraphicsCommandList* list, ID3D12Resource* curMask) {
    if (!curMask) return;
    D3D12_RESOURCE_BARRIER barriers[2]{};
    barriers[0].Type = D3D12_RESOURCE_BARRIER_TYPE_UAV;
    barriers[0].UAV = {curMask};
    barriers[1].Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    barriers[1].Transition = {
        curMask, D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES,
        D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE};
    list->ResourceBarrier(2, barriers);
}

// Closes the overlay read and advances the frame id on the GPU timeline, so every mask write
// executed after this point belongs to the next frame, whenever its list was recorded.
// The overlay is absent when none was recorded for this long (under water the game lights the scene with another pipeline, the ini can
// switch it off): the last frame it lit is then old, its mask entries sit where the character used to be, and the lit scene is the game's.
constexpr ULONGLONG kOverlayAbsentMs = 250;  // 4 fps: a slow frame is not an absent overlay
// A stamp newer than the clock sample is another thread recording an overlay between the two reads: that overlay is as present as it gets.
inline bool OverlayAbsent(ULONGLONG nowMs, ULONGLONG lastMs) {
    if (lastMs == 0) return true;
    return nowMs >= lastMs && nowMs - lastMs > kOverlayAbsentMs;
}
inline void RecordMaskEndRead(ID3D12GraphicsCommandList* list, ID3D12Resource* curMask) {
    if (!curMask) return;
    ComPtr<ID3D12GraphicsCommandList2> immediate;
    const bool canAdvance = SUCCEEDED(list->QueryInterface(IID_PPV_ARGS(&immediate)));
    D3D12_RESOURCE_BARRIER back{};
    back.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    back.Transition = {
        curMask, D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES,
        D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE,
        canAdvance ? D3D12_RESOURCE_STATE_COPY_DEST : D3D12_RESOURCE_STATE_UNORDERED_ACCESS};
    list->ResourceBarrier(1, &back);
    if (!canAdvance) return;
    // stamped only when the header can advance: the stamp says "the last lit frame is recent", which is false if this overlay cannot write it
    g_transfer.lastOverlayMs.store(GetTickCount64(), std::memory_order_relaxed);
    const UINT lit = g_transfer.litFrames.fetch_add(1u, std::memory_order_relaxed);
    const D3D12_GPU_VIRTUAL_ADDRESS header = curMask->GetGPUVirtualAddress();
    // { kMaskCurrentFrame, kMaskLitFrame }
    const D3D12_WRITEBUFFERIMMEDIATE_PARAMETER words[2]{{header, lit + 1u}, {header + 4u, lit}};
    immediate->WriteBufferImmediate(2, words, nullptr);
    back.Transition.StateBefore = D3D12_RESOURCE_STATE_COPY_DEST;
    back.Transition.StateAfter = D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
    list->ResourceBarrier(1, &back);
}

inline void NoteDeferredDraw() {
    g_transfer.deferredDraws.fetch_add(1, std::memory_order_relaxed);
}

} // namespace vtoon_gen9
