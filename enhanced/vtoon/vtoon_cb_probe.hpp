#pragma once
// Read-only GPU constant-buffer capture helper for Enhanced DX12 `probe-cb` mode.
#include <atomic>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <d3d12.h>
#include <wrl/client.h>

namespace vtoon_gen9 {
using Microsoft::WRL::ComPtr;

constexpr UINT kCbProbeSlotBytes = 8192u;
constexpr UINT kCbProbeTotalBytes = kCbProbeSlotBytes * 2u;

struct CbProbeState {
    ComPtr<ID3D12Resource> gpuBuffer{};
    ComPtr<ID3D12Resource> readbackBuffer{};
    std::atomic<bool> copyIssuedOpaque{};
    std::atomic<bool> copyIssuedAlpha{};
    std::atomic<ULONGLONG> lastCaptureOpaqueMs{};
    std::atomic<ULONGLONG> lastCaptureAlphaMs{};
    bool dumpedOpaque{};
    bool dumpedAlpha{};
    UINT capturesDone{};
};

inline CbProbeState cbProbe{};

inline HRESULT InitCbProbe(ID3D12Device* device) {
    if (!device) return E_INVALIDARG;
    D3D12_RESOURCE_DESC desc{};
    desc.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
    desc.Width = kCbProbeTotalBytes;
    desc.Height = desc.SampleDesc.Count = 1u;
    desc.DepthOrArraySize = desc.MipLevels = 1u;
    desc.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;

    D3D12_HEAP_PROPERTIES defaultHeap{};
    defaultHeap.Type = D3D12_HEAP_TYPE_DEFAULT;
    defaultHeap.CreationNodeMask = defaultHeap.VisibleNodeMask = 1u;
    desc.Flags = D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS;
    HRESULT hr = device->CreateCommittedResource(
        &defaultHeap, D3D12_HEAP_FLAG_NONE, &desc,
        D3D12_RESOURCE_STATE_COMMON, nullptr, IID_PPV_ARGS(&cbProbe.gpuBuffer));
    if (FAILED(hr)) return hr;

    D3D12_HEAP_PROPERTIES readbackHeap{};
    readbackHeap.Type = D3D12_HEAP_TYPE_READBACK;
    readbackHeap.CreationNodeMask = readbackHeap.VisibleNodeMask = 1u;
    desc.Flags = D3D12_RESOURCE_FLAG_NONE;
    hr = device->CreateCommittedResource(
        &readbackHeap, D3D12_HEAP_FLAG_NONE, &desc,
        D3D12_RESOURCE_STATE_COPY_DEST, nullptr, IID_PPV_ARGS(&cbProbe.readbackBuffer));
    return hr;
}

inline HRESULT ExtendWithProbeUav(ID3D12Device* device, const void* blob, SIZE_T size, ID3D12RootSignature** target) {
    ComPtr<ID3D12VersionedRootSignatureDeserializer> reader;
    HRESULT hr = D3D12CreateVersionedRootSignatureDeserializer(blob, size, IID_PPV_ARGS(&reader));
    if (FAILED(hr)) return hr;
    const D3D12_VERSIONED_ROOT_SIGNATURE_DESC* source{};
    hr = reader->GetRootSignatureDescAtVersion(D3D_ROOT_SIGNATURE_VERSION_1_1, &source);
    if (FAILED(hr)) return hr;
    auto expanded = *source;
    auto& rootDesc = expanded.Desc_1_1;
    if (rootDesc.NumParameters != 3u) return E_INVALIDARG;
    D3D12_ROOT_PARAMETER1 params[5]{};
    for (UINT idx = 0u; idx < 3u; ++idx) {
        if (rootDesc.pParameters[idx].ParameterType != D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE) {
            return E_INVALIDARG;
        }
        params[idx] = rootDesc.pParameters[idx];
    }
    params[3].ParameterType = D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;
    params[3].Constants = {0u, 3u, 16u};
    params[3].ShaderVisibility = D3D12_SHADER_VISIBILITY_PIXEL;
    params[4].ParameterType = D3D12_ROOT_PARAMETER_TYPE_UAV;
    params[4].Descriptor = {0u, 3u, D3D12_ROOT_DESCRIPTOR_FLAG_DATA_VOLATILE};
    params[4].ShaderVisibility = D3D12_SHADER_VISIBILITY_PIXEL;
    rootDesc.NumParameters = 5u;
    rootDesc.pParameters = params;
    ComPtr<ID3DBlob> serialized;
    hr = D3D12SerializeVersionedRootSignature(&expanded, &serialized, nullptr);
    if (FAILED(hr)) return hr;
    return device->CreateRootSignature(0u, serialized->GetBufferPointer(), serialized->GetBufferSize(), IID_PPV_ARGS(target));
}

inline void RecordCbProbeCopy(ID3D12GraphicsCommandList* list, bool) {
    if (!cbProbe.gpuBuffer || !cbProbe.readbackBuffer) return;
    if (cbProbe.dumpedOpaque && cbProbe.dumpedAlpha) return;
    const ULONGLONG nowMs = GetTickCount64();
    ULONGLONG prevMs = cbProbe.lastCaptureOpaqueMs.load(std::memory_order_relaxed);
    if (nowMs - prevMs < 500ull) return;
    if (!cbProbe.lastCaptureOpaqueMs.compare_exchange_strong(prevMs, nowMs)) return;
    cbProbe.copyIssuedOpaque.store(true, std::memory_order_release);
    D3D12_RESOURCE_BARRIER toCopy{};
    toCopy.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    toCopy.Transition = {cbProbe.gpuBuffer.Get(), D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES,
                         D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_STATE_COPY_SOURCE};
    list->ResourceBarrier(1u, &toCopy);
    list->CopyBufferRegion(cbProbe.readbackBuffer.Get(), 0u, cbProbe.gpuBuffer.Get(), 0u, kCbProbeTotalBytes);
    D3D12_RESOURCE_BARRIER toUav = toCopy;
    toUav.Transition.StateBefore = D3D12_RESOURCE_STATE_COPY_SOURCE;
    toUav.Transition.StateAfter = D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
    list->ResourceBarrier(1u, &toUav);
}

inline void DumpCbProbeSlot(FILE* log, const uint8_t* rawSlot, const char* label, bool) {
    const uint32_t* header = reinterpret_cast<const uint32_t*>(rawSlot);
    if (header[0] != 2u) return;
    float hourVal{}, outdoorVal{};
    std::memcpy(&hourVal, &header[2], 4u);
    std::memcpy(&outdoorVal, &header[3], 4u);
    const float* cam = reinterpret_cast<const float*>(rawSlot + 16u);
    std::fprintf(log, "CBPROBE[%s] pass=%u hour=%.2f outdoor=%.1f back=(%.3f,%.3f,%.3f) right=(%.3f,%.3f,%.3f)\n",
        label, header[1], hourVal, outdoorVal, cam[0], cam[1], cam[2], cam[3], cam[4], cam[5]);
    struct Section { const char* name; UINT startVec; UINT countVec; };
    const Section sections[] = {
        {"b2_mtx", 3u, 16u},
        {"b5_misc", 19u, 32u},
        {"b6_light", 51u, 64u},
        {"b7", 115u, 16u},
        {"b9", 131u, 16u},
        {"b3", 147u, 16u},
    };
    const float* vecs = reinterpret_cast<const float*>(rawSlot);
    for (const auto& sec : sections) {
        for (UINT idx = 0u; idx < sec.countVec; ++idx) {
            const float* fv = vecs + (sec.startVec + idx) * 4u;
            const bool nonzero = (fv[0] != 0.f || fv[1] != 0.f || fv[2] != 0.f || fv[3] != 0.f);
            if (!nonzero) continue;
            std::fprintf(log, "  %s[%02u] = (%.5f, %.5f, %.5f, %.5f)\n",
                sec.name, idx, fv[0], fv[1], fv[2], fv[3]);
        }
    }
    std::fflush(log);
}

inline void PollCbProbeReadback(FILE* log) {
    if (!log || !cbProbe.readbackBuffer) return;
    if (cbProbe.dumpedOpaque && cbProbe.dumpedAlpha) return;
    D3D12_RANGE readRange{0u, kCbProbeTotalBytes};
    void* mapped{};
    if (FAILED(cbProbe.readbackBuffer->Map(0u, &readRange, &mapped)) || !mapped) return;
    const uint8_t* bytes = static_cast<const uint8_t*>(mapped);
    if (!cbProbe.dumpedOpaque && cbProbe.copyIssuedOpaque.load()) {
        uint32_t state = 0u;
        std::memcpy(&state, bytes, 4u);
        if (state == 2u) {
            DumpCbProbeSlot(log, bytes, "day_outdoor", false);
            cbProbe.dumpedOpaque = true;
        }
    }
    if (!cbProbe.dumpedAlpha && cbProbe.copyIssuedOpaque.load()) {
        uint32_t state = 0u;
        std::memcpy(&state, bytes + kCbProbeSlotBytes, 4u);
        if (state == 2u) {
            uint32_t tag = 0u;
            std::memcpy(&tag, bytes + kCbProbeSlotBytes + 4u, 4u);
            const char* label = (tag == 3u) ? "night_outdoor" : (tag == 4u) ? "night_interior" : "day_interior";
            DumpCbProbeSlot(log, bytes + kCbProbeSlotBytes, label, true);
            cbProbe.dumpedAlpha = true;
        }
    }
    D3D12_RANGE emptyRange{0u, 0u};
    cbProbe.readbackBuffer->Unmap(0u, &emptyRange);
}
} // namespace vtoon_gen9
