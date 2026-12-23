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
inline ComPtr<ID3D12Resource> masks;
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
    HRESULT result = device->CreateCommittedResource(&heap,D3D12_HEAP_FLAG_NONE,&d,
        D3D12_RESOURCE_STATE_GENERIC_READ,nullptr,IID_PPV_ARGS(&masks));
    if (FAILED(result)) return result;
    D3D12_RANGE empty{};
    void* cpu{};
    result = masks->Map(0,&empty,&cpu);
    if (FAILED(result)) return result;
    std::memcpy(cpu,data,bytes);
    masks->Unmap(0,nullptr);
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
    D3D12_ROOT_PARAMETER1 params[11]{};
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
    d.NumParameters = 11;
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
