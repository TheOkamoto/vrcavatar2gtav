#pragma once
#include <d3d12.h>
#include <wrl/client.h>

namespace vtoon_dx12 {

// Private shader ABI. A Gen9 adapter must translate resources into this table.
// The caller owns descriptor and upload allocations until its queue fence completes.
constexpr UINT kBufferCount = 14;   // b0..b13
constexpr UINT kTextureCount = 25;  // t0..t24
constexpr UINT kTableSize = kBufferCount + kTextureCount;
constexpr DXGI_FORMAT kMaskFormat = DXGI_FORMAT_R32G32B32A32_FLOAT;

enum class Pass { Cutout, Standard, Overlay, Alpha, Probe, Count };

inline HRESULT CreateRoot(ID3D12Device* device, ID3D12RootSignature** root) {
    const D3D12_DESCRIPTOR_RANGE ranges[] = {
        {D3D12_DESCRIPTOR_RANGE_TYPE_CBV, kBufferCount, 0, 0, 0},
        {D3D12_DESCRIPTOR_RANGE_TYPE_SRV, kTextureCount, 0, 0, kBufferCount}
    };
    D3D12_ROOT_PARAMETER table{};
    table.ParameterType = D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE;
    table.DescriptorTable = {_countof(ranges), ranges};
    table.ShaderVisibility = D3D12_SHADER_VISIBILITY_PIXEL;

    constexpr UINT slots[] = {0, 3, 4, 5, 13, 14, 15};
    D3D12_STATIC_SAMPLER_DESC samplers[_countof(slots)]{};
    for (UINT idx = 0; idx < _countof(slots); ++idx) {
        auto& sampler = samplers[idx];
        const UINT slot = slots[idx];
        sampler.ShaderRegister = slot;
        sampler.ShaderVisibility = D3D12_SHADER_VISIBILITY_PIXEL;
        sampler.Filter = slot == 15 ? D3D12_FILTER_COMPARISON_MIN_MAG_LINEAR_MIP_POINT
                                    : D3D12_FILTER_MIN_MAG_MIP_LINEAR;
        sampler.AddressU = sampler.AddressV = sampler.AddressW =
            slot == 14 ? D3D12_TEXTURE_ADDRESS_MODE_WRAP : D3D12_TEXTURE_ADDRESS_MODE_CLAMP;
        sampler.MaxAnisotropy = 1;
        sampler.ComparisonFunc = D3D12_COMPARISON_FUNC_LESS_EQUAL;
        sampler.MaxLOD = D3D12_FLOAT32_MAX;
    }
    D3D12_ROOT_SIGNATURE_DESC desc{1, &table, _countof(samplers), samplers,
                                   D3D12_ROOT_SIGNATURE_FLAG_ALLOW_INPUT_ASSEMBLER_INPUT_LAYOUT};
    Microsoft::WRL::ComPtr<ID3DBlob> blob;
    HRESULT result = D3D12SerializeRootSignature(&desc, D3D_ROOT_SIGNATURE_VERSION_1, &blob, nullptr);
    if (FAILED(result)) return result;
    return device->CreateRootSignature(0, blob->GetBufferPointer(), blob->GetBufferSize(), IID_PPV_ARGS(root));
}

// Supply compatible VS bytecode, input layout, depth, rasterization and target formats.
// G-buffer passes append the VToon tag/depth/UV target. Overlay replaces only tagged
// pixels. Forward uses straight alpha and keeps the destination alpha channel.
inline HRESULT CreatePipeline(ID3D12Device* device, ID3D12RootSignature* root, Pass pass,
                              D3D12_GRAPHICS_PIPELINE_STATE_DESC desc, D3D12_SHADER_BYTECODE pixel,
                              ID3D12PipelineState** output) {
    const bool geometry = pass == Pass::Cutout || pass == Pass::Standard;
    if (desc.SampleDesc.Count != 1 || desc.NumRenderTargets != (geometry ? 4u : 1u)) return E_INVALIDARG;
    desc.pRootSignature = root;
    desc.PS = pixel;
    desc.CachedPSO = {};
    if (geometry) desc.RTVFormats[desc.NumRenderTargets++] = kMaskFormat;
    desc.BlendState = {};
    auto& blend = desc.BlendState.RenderTarget[0];
    blend.BlendEnable = pass == Pass::Alpha;
    blend.SrcBlend = blend.BlendEnable ? D3D12_BLEND_SRC_ALPHA : D3D12_BLEND_ONE;
    blend.DestBlend = blend.BlendEnable ? D3D12_BLEND_INV_SRC_ALPHA : D3D12_BLEND_ZERO;
    blend.BlendOp = D3D12_BLEND_OP_ADD;
    blend.SrcBlendAlpha = blend.BlendEnable ? D3D12_BLEND_ZERO : D3D12_BLEND_ONE;
    blend.DestBlendAlpha = blend.BlendEnable ? D3D12_BLEND_ONE : D3D12_BLEND_ZERO;
    blend.BlendOpAlpha = D3D12_BLEND_OP_ADD;
    blend.LogicOp = D3D12_LOGIC_OP_NOOP;
    blend.RenderTargetWriteMask = D3D12_COLOR_WRITE_ENABLE_ALL;
    return device->CreateGraphicsPipelineState(&desc, IID_PPV_ARGS(output));
}

inline void BindPass(ID3D12GraphicsCommandList* list, ID3D12RootSignature* root,
                     ID3D12PipelineState* pipeline, ID3D12DescriptorHeap* heap,
                     D3D12_GPU_DESCRIPTOR_HANDLE table) {
    list->SetPipelineState(pipeline);
    list->SetGraphicsRootSignature(root);
    list->SetDescriptorHeaps(1, &heap);
    list->SetGraphicsRootDescriptorTable(0, table);
}

} // namespace vtoon_dx12
