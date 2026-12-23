#pragma once
// Diagnostic only (ped_compare = 1): which render-target resources the game binds for the G-buffer, so a replacement of the opaque ped pixel
// shader can be checked against the native one. Nothing here runs unless g_gbufTrack is set at start-up.
#include <atomic>
#include <mutex>
#include <unordered_map>
#include <d3d12.h>
#include <wrl/client.h>

namespace vtoon_gen9 {
// The render targets of the last OMSetRenderTargets of a command list, kept to put them back after drawing somewhere else.
struct PedRt {
    D3D12_CPU_DESCRIPTOR_HANDLE color[8]{};
    D3D12_CPU_DESCRIPTOR_HANDLE depth{};
    UINT count{};
    bool contiguous{}, hasDepth{};
};
inline void NoteTargets(PedRt& out, UINT count, const D3D12_CPU_DESCRIPTOR_HANDLE* colors, BOOL contiguous,
                        const D3D12_CPU_DESCRIPTOR_HANDLE* depth) {
    out = PedRt{};
    out.count = count > 8u ? 8u : count;
    out.contiguous = contiguous != FALSE;
    if (colors) {
        const UINT keep = out.count == 0 ? 0u : (out.contiguous ? 1u : out.count);  // one handle names the whole range when contiguous
        for (UINT i = 0; i < keep; ++i) out.color[i] = colors[i];
    }
    out.hasDepth = depth != nullptr;
    if (depth) out.depth = *depth;
}

struct GbufRtv {
    Microsoft::WRL::ComPtr<ID3D12Resource> resource;
    DXGI_FORMAT format{};
};
inline std::atomic<bool> g_gbufTrack{false};
inline std::mutex g_gbufMutex;
inline std::unordered_map<SIZE_T, GbufRtv> g_gbufRtv;
inline void TrackGbufRtv(ID3D12Resource* resource, const D3D12_RENDER_TARGET_VIEW_DESC* desc, D3D12_CPU_DESCRIPTOR_HANDLE handle) {
    if (!handle.ptr) return;
    if (!resource) {  // a null view: whatever was remembered for the handle is stale
        std::lock_guard<std::mutex> lock(g_gbufMutex);
        g_gbufRtv.erase(handle.ptr);
        return;
    }
    const auto resDesc = resource->GetDesc();
    const DXGI_FORMAT format = (desc && desc->Format != DXGI_FORMAT_UNKNOWN) ? desc->Format : resDesc.Format;
    std::lock_guard<std::mutex> lock(g_gbufMutex);
    // the comparator copies subresource 0 whole: only typed, single-mip, single-slice, single-sample textures qualify
    if (resDesc.Dimension != D3D12_RESOURCE_DIMENSION_TEXTURE2D || resDesc.SampleDesc.Count != 1 || resDesc.MipLevels != 1 ||
        resDesc.DepthOrArraySize != 1 || resDesc.Format != format ||
        (format != DXGI_FORMAT_B8G8R8A8_UNORM && format != DXGI_FORMAT_R16G16_FLOAT)) {
        g_gbufRtv.erase(handle.ptr);
        return;
    }
    g_gbufRtv[handle.ptr] = GbufRtv{resource, format};
}
inline ID3D12Resource* FindGbufRtv(SIZE_T ptr, DXGI_FORMAT& format) {
    std::lock_guard<std::mutex> lock(g_gbufMutex);
    const auto it = g_gbufRtv.find(ptr);
    if (it == g_gbufRtv.end()) return nullptr;
    format = it->second.format;
    return it->second.resource.Get();
}
}  // namespace vtoon_gen9
