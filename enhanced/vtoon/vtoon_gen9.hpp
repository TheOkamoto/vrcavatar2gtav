#pragma once
// Gen9 Story Mode: append private root arguments without replacing the game's heaps.
#include <array>
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <atomic>
#include <d3d12.h>
#include <wrl/client.h>

namespace vtoon_gen9 {
using Microsoft::WRL::ComPtr;
using Signature = ID3D12RootSignature;
using List = ID3D12GraphicsCommandList;
using Handle = D3D12_GPU_DESCRIPTOR_HANDLE;
struct Tables {
    Signature* signature{};
    Handle gpu[3]{};
    void Bind(Signature* next) {
        if (signature != next) *this = Tables{next};
    }
    bool Complete(Signature* expected) const {
        return signature && signature == expected && gpu[0].ptr && gpu[1].ptr && gpu[2].ptr;
    }
    bool CompleteDeferred(Signature* expected) const {
        return signature && signature == expected && gpu[0].ptr && gpu[1].ptr;
    }
};
inline void (STDMETHODCALLTYPE* setRoot)(List*, Signature*);
inline void (STDMETHODCALLTYPE* setTable)(List*, UINT, Handle);
inline void (STDMETHODCALLTYPE* setHeaps)(List*, UINT, ID3D12DescriptorHeap* const*);

struct Lighting {
    float back[3], outdoor, right[3], time;
    UINT allowUntagged{};
    float alphaBoost{1.f};
    UINT unityHair{1}, layer{};
    float bumpiness{1.f};
    UINT bumpMode{3}, reservedOne{}, reservedTwo{};
};
static_assert(sizeof(Lighting) == 16 * sizeof(float));
// Camera angles and clock are sampled in the script, never from a render callback.
// Store a single consistent packet to avoid tearing across threads.
inline std::atomic<UINT64> frame{};
// Lens of the camera that rendered the last frame, sampled by the script thread like the angles above: screen heights per metre
// of view depth per unit of reversed-Z depth, 0.5 / (tan(fov / 2) * near). 0 while the lens is unknown or odd.
inline std::atomic<float> outlineLens{};
// 1 / tan(fov / 2) of that same camera: the projection scale the fur fins are moved with in clip space. 0 while the lens is unknown or odd.
inline std::atomic<float> cameraProjection{};
// Metres the rendered camera sits below the water surface (0 above it or when unknown), sampled by the script thread. The overlay
// scales the sun and the ambient down with it, the way the game's own lighting is dark under water.
inline std::atomic<float> cameraDepth{};
// Depth of the camera under the water from GET_WATER_HEIGHT: 0 unless the native found water and the numbers are sane; capped at 200 m.
inline float UnderwaterDepth(bool foundWater, float waterHeight, float cameraZ) {
    if (!foundWater || !std::isfinite(waterHeight) || !std::isfinite(cameraZ)) return 0.f;
    const float depth = waterHeight - cameraZ;
    return depth > 0.f ? (depth < 200.f ? depth : 200.f) : 0.f;
}
// Positive float as the 15 value bits of a half (sign bit dropped), for the free upper bits of the overlay flags; 0 when it does not fit.
inline UINT HalfBitsFromFloat(float value) {
    if (!(value > 0.f) || !std::isfinite(value)) return 0u;
    if (value >= 65504.f) return 0x7BFFu;
    UINT bits{};
    std::memcpy(&bits, &value, sizeof(bits));
    const int exponent = int((bits >> 23) & 0xFFu) - 127 + 15;
    if (exponent <= 0) return 0u;
    UINT half = (UINT(exponent) << 10) | ((bits >> 13) & 0x3FFu);
    if ((bits & 0x1000u) && half < 0x7BFFu) ++half; // round to nearest
    return half;
}
inline UINT64 Pack(float pitch, float yaw, unsigned minutes, bool outside) {
    auto angle = [](float degrees) {
        return UINT64(int(std::round(std::remainder(degrees,360.f) * 100.f)) + 18000);
    };
    return angle(pitch) | (angle(yaw) << 16) | (UINT64(minutes) << 32) |
        (UINT64(outside) << 48) | (1ull << 49);
}
inline Lighting Decode(UINT64 word) {
    auto radians = [](UINT64 v) { return (int(v & 65535) - 18000) * 0.000174532925f; };
    const float pitch = radians(word), yaw = radians(word >> 16);
    const float s = std::sin(yaw), c = std::cos(yaw), cp = std::cos(pitch);
    return {{s*cp, -c*cp, -std::sin(pitch)}, float((word >> 48) & 1),
            {c,s,0.f}, float((word >> 32) & 65535) / 60.f};
}
// True once the buffers that the draw hooks bind (profiles, panels, normal maps, emission, fur) are in the GPU. The hooks of D3D12 go in BEFORE these loads (a 5400 rpm disk takes tens of seconds to
// read them, and a plugin that hooks after the game has created its pipelines sees none of them: no VToon for the whole session), so until this is set every draw hook leaves the game's draw alone.
inline std::atomic<bool> g_assetsReady{false};
inline ComPtr<ID3D12Resource> masks;
// true when the last upload (UploadBytesBuffer, Upload of the panels) left its data in GPU memory (a failed copy keeps the upload heap copy, which still works)
inline std::atomic<bool> lastUploadInGpuMemory{false};

// Copies `staging` (an upload heap buffer) into a buffer of the default heap through a queue of its own and waits for it. The shaders read these
// buffers per pixel, with scattered 2D accesses (the fur noise, the bump maps, the panels): out of an upload heap every read crosses the PCIe
// bus, which made a fin pass cost 100+ ms a frame. Returns null when anything fails, so the caller keeps the staging buffer.
inline ComPtr<ID3D12Resource> CopyToGpuMemory(ID3D12Device* device, ID3D12Resource* staging, UINT64 bytes) {
    D3D12_HEAP_PROPERTIES heap{};
    heap.Type = D3D12_HEAP_TYPE_DEFAULT;
    heap.CreationNodeMask = heap.VisibleNodeMask = 1;
    D3D12_RESOURCE_DESC desc{};
    desc.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
    desc.Width = bytes;
    desc.Height = desc.SampleDesc.Count = 1;
    desc.DepthOrArraySize = desc.MipLevels = 1;
    desc.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
    ComPtr<ID3D12Resource> gpuBuffer;
    if (FAILED(device->CreateCommittedResource(&heap, D3D12_HEAP_FLAG_NONE, &desc, D3D12_RESOURCE_STATE_COPY_DEST, nullptr, IID_PPV_ARGS(&gpuBuffer)))) return {};
    D3D12_COMMAND_QUEUE_DESC queueDesc{};
    queueDesc.Type = D3D12_COMMAND_LIST_TYPE_DIRECT;
    ComPtr<ID3D12CommandQueue> queue;
    ComPtr<ID3D12CommandAllocator> allocator;
    ComPtr<ID3D12GraphicsCommandList> list;
    ComPtr<ID3D12Fence> fence;
    if (FAILED(device->CreateCommandQueue(&queueDesc, IID_PPV_ARGS(&queue))) ||
        FAILED(device->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT, IID_PPV_ARGS(&allocator))) ||
        FAILED(device->CreateCommandList(0, D3D12_COMMAND_LIST_TYPE_DIRECT, allocator.Get(), nullptr, IID_PPV_ARGS(&list))) ||
        FAILED(device->CreateFence(0, D3D12_FENCE_FLAG_NONE, IID_PPV_ARGS(&fence)))) return {};
    HANDLE done = CreateEventW(nullptr, FALSE, FALSE, nullptr);  // before anything is submitted: a failure after the submit cannot be undone
    if (!done) return {};
    list->CopyBufferRegion(gpuBuffer.Get(), 0, staging, 0, bytes);
    D3D12_RESOURCE_BARRIER barrier{};
    barrier.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    barrier.Transition.pResource = gpuBuffer.Get();
    barrier.Transition.Subresource = D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
    barrier.Transition.StateBefore = D3D12_RESOURCE_STATE_COPY_DEST;
    barrier.Transition.StateAfter = D3D12_RESOURCE_STATE_GENERIC_READ;
    list->ResourceBarrier(1, &barrier);
    if (FAILED(list->Close())) { CloseHandle(done); return {}; }
    ID3D12CommandList* lists[] = {list.Get()};
    queue->ExecuteCommandLists(1, lists);
    const bool finished = SUCCEEDED(queue->Signal(fence.Get(), 1)) && SUCCEEDED(fence->SetEventOnCompletion(1, done)) &&
                          WaitForSingleObject(done, 20000) == WAIT_OBJECT_0 && fence->GetCompletedValue() == 1;  // a removed device completes with UINT64_MAX
    CloseHandle(done);
    if (!finished) {
        // The copy may still be running and D3D12 holds no references for work in flight, so nothing it touches may be released: the objects
        // are leaked on purpose (a few objects, once, on a path that should never run). The staging buffer outlives the copy as the fallback.
        queue.Detach();
        allocator.Detach();
        list.Detach();
        fence.Detach();
        gpuBuffer.Detach();
        return {};
    }
    return gpuBuffer;
}

inline constexpr SIZE_T kPanelBankBytes = 4ull * (1536 * 512 + 2048 * 2048 + 1024 * 512); // LUT + shadow mask + MatCap of one avatar
inline HRESULT Upload(ID3D12Device* device, const void* data, SIZE_T bytes) {
    const SIZE_T bankBytes = kPanelBankBytes;
    if (!data || bytes < bankBytes || (bytes % bankBytes) != 0) return E_INVALIDARG;
    D3D12_HEAP_PROPERTIES heap{};
    heap.Type = D3D12_HEAP_TYPE_UPLOAD;
    heap.CreationNodeMask = heap.VisibleNodeMask = 1;
    D3D12_RESOURCE_DESC d{};
    d.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
    d.Width = bytes;
    d.Height = d.SampleDesc.Count = 1;
    d.DepthOrArraySize = d.MipLevels = 1;
    d.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
    ComPtr<ID3D12Resource> staging;
    HRESULT result = device->CreateCommittedResource(&heap,D3D12_HEAP_FLAG_NONE,&d,
        D3D12_RESOURCE_STATE_GENERIC_READ,nullptr,IID_PPV_ARGS(&staging));
    if (FAILED(result)) return result;
    D3D12_RANGE empty{};
    void* cpu{};
    result = staging->Map(0,&empty,&cpu);
    if (FAILED(result)) return result;
    std::memcpy(cpu,data,bytes);
    staging->Unmap(0,nullptr);
    ComPtr<ID3D12Resource> gpuCopy = CopyToGpuMemory(device,staging.Get(),bytes);
    lastUploadInGpuMemory.store(gpuCopy != nullptr);
    masks = gpuCopy ? gpuCopy : staging;
    return S_OK;
}

inline char lastExtendErr[256]{};
inline HRESULT Extend(ID3D12Device* device, const void* blob, SIZE_T size, Signature** target) {
    ComPtr<ID3D12VersionedRootSignatureDeserializer> reader;
    HRESULT hr = D3D12CreateVersionedRootSignatureDeserializer(blob,size,IID_PPV_ARGS(&reader));
    if (FAILED(hr)) return hr;
    const D3D12_VERSIONED_ROOT_SIGNATURE_DESC* source{};
    hr = reader->GetRootSignatureDescAtVersion(D3D_ROOT_SIGNATURE_VERSION_1_1,&source);
    if (FAILED(hr)) return hr;
    auto expanded = *source;
    auto& d = expanded.Desc_1_1;
    if (d.NumParameters != 3) return E_INVALIDARG;
    D3D12_ROOT_PARAMETER1 params[13]{};
    for (UINT i = 0; i < 3; ++i) {
        if (d.pParameters[i].ParameterType != D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE) return E_INVALIDARG;
        params[i] = d.pParameters[i];
    }
    params[3].ParameterType = D3D12_ROOT_PARAMETER_TYPE_SRV;
    params[3].Descriptor = {0,3,D3D12_ROOT_DESCRIPTOR_FLAG_DATA_STATIC};
    params[4].ParameterType = D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;
    params[4].Constants = {0,3,UINT(sizeof(Lighting)/4)};
    params[5].ParameterType = D3D12_ROOT_PARAMETER_TYPE_SRV;
    params[5].Descriptor = {1,3,D3D12_ROOT_DESCRIPTOR_FLAG_DATA_STATIC};
    params[6].ParameterType = D3D12_ROOT_PARAMETER_TYPE_SRV;
    params[6].Descriptor = {2,3,D3D12_ROOT_DESCRIPTOR_FLAG_DATA_STATIC};
    params[7].ParameterType = D3D12_ROOT_PARAMETER_TYPE_SRV;
    params[7].Descriptor = {3,3,D3D12_ROOT_DESCRIPTOR_FLAG_DATA_VOLATILE};
    params[8].ParameterType = D3D12_ROOT_PARAMETER_TYPE_UAV;
    params[8].Descriptor = {0,3,D3D12_ROOT_DESCRIPTOR_FLAG_DATA_VOLATILE};
    params[9].ParameterType = D3D12_ROOT_PARAMETER_TYPE_SRV; // blinking / scrolling emission for the translucent pass (vtoon_emission_gen9.hlsli)
    params[9].Descriptor = {4,3,D3D12_ROOT_DESCRIPTOR_FLAG_DATA_STATIC};
    params[10].ParameterType = D3D12_ROOT_PARAMETER_TYPE_SRV; // per-avatar material profiles (vtoon_profile_data.hlsli)
    params[10].Descriptor = {5,3,D3D12_ROOT_DESCRIPTOR_FLAG_DATA_STATIC};
    params[3].ShaderVisibility = params[4].ShaderVisibility =
        params[5].ShaderVisibility = params[6].ShaderVisibility =
        params[7].ShaderVisibility = params[8].ShaderVisibility = params[9].ShaderVisibility =
        params[10].ShaderVisibility = D3D12_SHADER_VISIBILITY_PIXEL;
    params[11].ParameterType = D3D12_ROOT_PARAMETER_TYPE_SRV; // lilToon Fur data (vtoon_fur_data.hlsli): read by the geometry shader too, so every stage sees it
    params[11].Descriptor = {6,3,D3D12_ROOT_DESCRIPTOR_FLAG_DATA_STATIC};
    params[11].ShaderVisibility = D3D12_SHADER_VISIBILITY_ALL;
    params[12].ParameterType = D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS; // the camera projection of the fin pass (FurDraw in vtoon_fur_gs.hlsl)
    params[12].Constants = {1,3,4};
    params[12].ShaderVisibility = D3D12_SHADER_VISIBILITY_ALL;
    d.NumParameters = 13;
    d.pParameters = params;
    // The Gen9 sampler table is bindless. Use a private static sampler for atlas mips.
    D3D12_STATIC_SAMPLER_DESC samplers[9]{};
    if (d.NumStaticSamplers > 8) return E_INVALIDARG;
    if (d.NumStaticSamplers) std::copy_n(d.pStaticSamplers, d.NumStaticSamplers, samplers);
    auto& sm = samplers[d.NumStaticSamplers++];
    sm.Filter = D3D12_FILTER_ANISOTROPIC;
    sm.MaxAnisotropy = 4;
    sm.AddressU = sm.AddressV = sm.AddressW = D3D12_TEXTURE_ADDRESS_MODE_CLAMP;
    sm.ComparisonFunc = D3D12_COMPARISON_FUNC_ALWAYS;
    sm.MaxLOD = D3D12_FLOAT32_MAX;
    sm.ShaderVisibility = D3D12_SHADER_VISIBILITY_PIXEL;
    sm.RegisterSpace = 3;
    d.pStaticSamplers = samplers;
    ComPtr<ID3DBlob> serialized, errorBlob;
    hr = D3D12SerializeVersionedRootSignature(&expanded,&serialized,&errorBlob);
    if (FAILED(hr)) {
        if (errorBlob && errorBlob->GetBufferPointer())
            std::snprintf(lastExtendErr, sizeof(lastExtendErr), "%.*s",
                int((std::min)(SIZE_T(250), errorBlob->GetBufferSize())),
                static_cast<const char*>(errorBlob->GetBufferPointer()));
        return hr;
    }
    return device->CreateRootSignature(0,serialized->GetBufferPointer(),serialized->GetBufferSize(),IID_PPV_ARGS(target));
}
inline HRESULT ExtendDeferred(ID3D12Device* device, const void* blob, SIZE_T size, Signature** target, bool withProbeUav = false) {
    ComPtr<ID3D12VersionedRootSignatureDeserializer> reader;
    HRESULT hr = D3D12CreateVersionedRootSignatureDeserializer(blob, size, IID_PPV_ARGS(&reader));
    if (FAILED(hr)) return hr;
    const D3D12_VERSIONED_ROOT_SIGNATURE_DESC* source{};
    hr = reader->GetRootSignatureDescAtVersion(D3D_ROOT_SIGNATURE_VERSION_1_1, &source);
    if (FAILED(hr)) return hr;
    auto expanded = *source;
    auto& d = expanded.Desc_1_1;
    if (d.NumParameters != 2) return E_INVALIDARG;
    D3D12_ROOT_PARAMETER1 params[8]{};
    for (UINT i = 0; i < 2; ++i) {
        if (d.pParameters[i].ParameterType != D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE) return E_INVALIDARG;
        params[i] = d.pParameters[i];
    }
    params[2].ParameterType = D3D12_ROOT_PARAMETER_TYPE_SRV;
    params[2].Descriptor = {0, 3, D3D12_ROOT_DESCRIPTOR_FLAG_DATA_STATIC};
    params[3].ParameterType = D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;
    params[3].Constants = {0, 3, UINT(sizeof(Lighting) / 4)};
    params[4].ParameterType = D3D12_ROOT_PARAMETER_TYPE_SRV;
    params[4].Descriptor = {3, 3, D3D12_ROOT_DESCRIPTOR_FLAG_DATA_VOLATILE};
    params[5].ParameterType = D3D12_ROOT_PARAMETER_TYPE_SRV; // blinking / scrolling emission (vtoon_emission_gen9.hlsli)
    params[5].Descriptor = {4, 3, D3D12_ROOT_DESCRIPTOR_FLAG_DATA_STATIC};
    params[6].ParameterType = D3D12_ROOT_PARAMETER_TYPE_SRV; // per-avatar material profiles (vtoon_profile_data.hlsli)
    params[6].Descriptor = {5, 3, D3D12_ROOT_DESCRIPTOR_FLAG_DATA_STATIC};
    for (UINT i = 2; i < 7; ++i) params[i].ShaderVisibility = D3D12_SHADER_VISIBILITY_PIXEL;
    d.NumParameters = 7;
    if (withProbeUav) {
        params[7].ParameterType = D3D12_ROOT_PARAMETER_TYPE_UAV;
        params[7].Descriptor = {0, 3, D3D12_ROOT_DESCRIPTOR_FLAG_DATA_VOLATILE};
        params[7].ShaderVisibility = D3D12_SHADER_VISIBILITY_PIXEL;
        d.NumParameters = 8;
    }
    d.pParameters = params;
    D3D12_STATIC_SAMPLER_DESC samplers[9]{};
    if (d.NumStaticSamplers > 8) return E_INVALIDARG;
    if (d.NumStaticSamplers) std::copy_n(d.pStaticSamplers, d.NumStaticSamplers, samplers);
    auto& sm = samplers[d.NumStaticSamplers++];
    sm.Filter = D3D12_FILTER_MIN_MAG_MIP_LINEAR;
    sm.AddressU = sm.AddressV = sm.AddressW = D3D12_TEXTURE_ADDRESS_MODE_CLAMP;
    sm.ComparisonFunc = D3D12_COMPARISON_FUNC_ALWAYS;
    sm.MaxLOD = D3D12_FLOAT32_MAX;
    sm.ShaderVisibility = D3D12_SHADER_VISIBILITY_PIXEL;
    sm.RegisterSpace = 3;
    d.pStaticSamplers = samplers;
    ComPtr<ID3DBlob> serialized, errorBlob;
    hr = D3D12SerializeVersionedRootSignature(&expanded, &serialized, &errorBlob);
    if (FAILED(hr)) {
        if (errorBlob && errorBlob->GetBufferPointer())
            std::snprintf(lastExtendErr, sizeof(lastExtendErr), "%.*s",
                int((std::min)(SIZE_T(250), errorBlob->GetBufferSize())),
                static_cast<const char*>(errorBlob->GetBufferPointer()));
        return hr;
    }
    return device->CreateRootSignature(0, serialized->GetBufferPointer(), serialized->GetBufferSize(), IID_PPV_ARGS(target));
}
inline void Rebind(List* list, Signature* signature, const Tables& tables) {
    setRoot(list,signature);
    for (UINT i = 0; i < 3; ++i) setTable(list,i,tables.gpu[i]);
}
inline void RebindDeferred(List* list, Signature* signature, const Tables& tables) {
    setRoot(list, signature);
    for (UINT i = 0; i < 2; ++i) setTable(list, i, tables.gpu[i]);
}
} // namespace vtoon_gen9
