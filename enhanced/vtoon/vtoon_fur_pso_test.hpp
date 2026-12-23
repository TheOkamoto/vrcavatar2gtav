#pragma once
// Creates the fur pipelines on WARP the way BuildPedFur does in game: the real ped vertex shader (the dump of the game's own shader), a root
// signature shaped like the game's (three descriptor tables visible to every stage, covering what these shaders declare; the RTS0 part of
// the dump is not the root signature the game binds), extended by vtoon_gen9::Extend, our geometry shader and each pixel shader of the fin
// and mask passes. A pixel shader whose inputs or resources the geometry shader or the root signature cannot satisfy is refused with
// E_INVALIDARG in game, the mask pipeline is then missing and the fin draw is switched off: the fur vanishes without any other sign.
// The dump is optional (staging\enhanced_vtoon\native_dump, written by the VTOON_NATIVE_DUMP build); without it the check is skipped.
#include <cstdio>
#include <cstring>
#include <fstream>
#include <vector>

static std::vector<uint8_t> ReadWholeFile(const char* path) {
    std::ifstream file(path, std::ios::binary);
    return std::vector<uint8_t>((std::istreambuf_iterator<char>(file)), std::istreambuf_iterator<char>());
}
// the bytes of one part of a DXBC container (0 length when it has none)
static std::pair<const uint8_t*, uint32_t> ContainerPart(const std::vector<uint8_t>& blob, const char (&fourcc)[5]) {
    if (blob.size() < 32 || std::memcmp(blob.data(), "DXBC", 4) != 0) return {nullptr, 0};
    uint32_t count{};
    std::memcpy(&count, blob.data() + 28, 4);
    for (uint32_t index = 0; index < count && 32 + 4 * index + 4 <= blob.size(); ++index) {
        uint32_t offset{};
        std::memcpy(&offset, blob.data() + 32 + 4 * index, 4);
        uint32_t size{};
        if (offset + 8 > blob.size()) break;
        std::memcpy(&size, blob.data() + offset + 4, 4);
        if (std::memcmp(blob.data() + offset, fourcc, 4) == 0 && offset + 8 + size <= blob.size()) return {blob.data() + offset + 8, size};
    }
    return {nullptr, 0};
}
static void PrintDeviceMessages(ID3D12Device* device) {
    Microsoft::WRL::ComPtr<ID3D12InfoQueue> messages;
    if (FAILED(device->QueryInterface(IID_PPV_ARGS(&messages)))) return;
    for (UINT64 index = 0; index < messages->GetNumStoredMessages(); ++index) {
        SIZE_T length = 0;
        messages->GetMessage(index, nullptr, &length);
        std::vector<uint8_t> storage(length);
        auto* message = reinterpret_cast<D3D12_MESSAGE*>(storage.data());
        if (SUCCEEDED(messages->GetMessage(index, message, &length)) && message->Severity <= D3D12_MESSAGE_SEVERITY_ERROR)
            std::printf("  D3D12: %s\n", message->pDescription);
    }
    messages->ClearStoredMessages();
}
static bool CheckFurPipelines(ID3D12Device* device) {
    using Microsoft::WRL::ComPtr;
    const std::vector<uint8_t> vertexShader = ReadWholeFile("native_dump\\vtoon_native_65358D10FECB8982.dxil");
    if (vertexShader.empty() || !ContainerPart(vertexShader, "DXIL").first) {
        std::puts("SKIP fur pipelines: no dump of the game's ped vertex shader (native_dump)");
        return true;
    }
    D3D12_DESCRIPTOR_RANGE constantRanges[2] = {{D3D12_DESCRIPTOR_RANGE_TYPE_CBV, 16, 0, 0, D3D12_DESCRIPTOR_RANGE_OFFSET_APPEND},
                                                {D3D12_DESCRIPTOR_RANGE_TYPE_CBV, 1, 14, 1, D3D12_DESCRIPTOR_RANGE_OFFSET_APPEND}};
    D3D12_DESCRIPTOR_RANGE textureRanges[2] = {{D3D12_DESCRIPTOR_RANGE_TYPE_SRV, 16, 0, 0, D3D12_DESCRIPTOR_RANGE_OFFSET_APPEND},
                                               {D3D12_DESCRIPTOR_RANGE_TYPE_SRV, 4, 0, 1, D3D12_DESCRIPTOR_RANGE_OFFSET_APPEND}};
    D3D12_DESCRIPTOR_RANGE samplerRanges[1] = {{D3D12_DESCRIPTOR_RANGE_TYPE_SAMPLER, 8, 0, 0, D3D12_DESCRIPTOR_RANGE_OFFSET_APPEND}};
    D3D12_ROOT_PARAMETER tables[3]{};
    tables[0].ParameterType = tables[1].ParameterType = tables[2].ParameterType = D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE;
    tables[0].DescriptorTable = {2, constantRanges};
    tables[1].DescriptorTable = {2, textureRanges};
    tables[2].DescriptorTable = {1, samplerRanges};
    D3D12_ROOT_SIGNATURE_DESC gameLikeRoot{3, tables, 0, nullptr, D3D12_ROOT_SIGNATURE_FLAG_ALLOW_INPUT_ASSEMBLER_INPUT_LAYOUT};
    ComPtr<ID3DBlob> rootBlob;
    ComPtr<ID3D12RootSignature> root;
    if (FAILED(D3D12SerializeRootSignature(&gameLikeRoot, D3D_ROOT_SIGNATURE_VERSION_1, &rootBlob, nullptr)) ||
        FAILED(vtoon_gen9::Extend(device, rootBlob->GetBufferPointer(), rootBlob->GetBufferSize(), &root))) {
        std::puts("FAIL fur pipelines: the game-like root signature does not extend");
        return false;
    }
    const D3D12_INPUT_ELEMENT_DESC layout[] = {
        {"POSITION", 0, DXGI_FORMAT_R32G32B32_FLOAT, 0, 0, D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA, 0},
        {"BLENDWEIGHT", 0, DXGI_FORMAT_R8G8B8A8_UNORM, 0, 12, D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA, 0},
        {"BLENDINDICES", 0, DXGI_FORMAT_R8G8B8A8_UINT, 0, 16, D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA, 0},
        {"TEXCOORD", 0, DXGI_FORMAT_R32G32_FLOAT, 0, 20, D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA, 0},
        {"TEXCOORD", 1, DXGI_FORMAT_R32G32_FLOAT, 0, 28, D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA, 0},
        {"NORMAL", 0, DXGI_FORMAT_R32G32B32_FLOAT, 0, 36, D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA, 0},
        {"TANGENT", 0, DXGI_FORMAT_R32G32B32A32_FLOAT, 0, 48, D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA, 0},
        {"COLOR", 0, DXGI_FORMAT_R8G8B8A8_UNORM, 0, 64, D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA, 0},
        {"COLOR", 1, DXGI_FORMAT_R8G8B8A8_UNORM, 0, 68, D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA, 0}};
    struct Variant { const char* name; D3D12_SHADER_BYTECODE pixel; bool mask; bool required; };
    const Variant variants[] = {
        {"fin G-buffer pixel shader", {vtoon_live::g_pedGBufferFur, sizeof(vtoon_live::g_pedGBufferFur)}, false, true},
        {"mask pixel shader (control)", {::g_maskOnly, sizeof(::g_maskOnly)}, true, false},
        {"mask pixel shader with fur", {vtoon_live::g_maskOnlyFur, sizeof(vtoon_live::g_maskOnlyFur)}, true, true},
        {"mask pixel shader with normal maps (control)", {::g_maskOnlyTbn, sizeof(::g_maskOnlyTbn)}, true, false},
        {"mask pixel shader with normal maps and fur", {vtoon_live::g_maskOnlyTbnFur, sizeof(vtoon_live::g_maskOnlyTbnFur)}, true, true}};
    bool allGood = true;
    for (const Variant& variant : variants) {
        D3D12_GRAPHICS_PIPELINE_STATE_DESC desc{};
        desc.pRootSignature = root.Get();
        desc.VS = {vertexShader.data(), vertexShader.size()};
        desc.GS = {vtoon_live::g_furGs, sizeof(vtoon_live::g_furGs)};
        desc.PS = variant.pixel;
        desc.InputLayout = {layout, _countof(layout)};
        desc.PrimitiveTopologyType = D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE;
        desc.RasterizerState.FillMode = D3D12_FILL_MODE_SOLID;
        desc.RasterizerState.CullMode = D3D12_CULL_MODE_NONE;
        desc.RasterizerState.DepthClipEnable = TRUE;
        desc.DepthStencilState.DepthEnable = TRUE;
        desc.DepthStencilState.DepthWriteMask = variant.mask ? D3D12_DEPTH_WRITE_MASK_ZERO : D3D12_DEPTH_WRITE_MASK_ALL;
        desc.DepthStencilState.DepthFunc = variant.mask ? D3D12_COMPARISON_FUNC_EQUAL : D3D12_COMPARISON_FUNC_GREATER;
        desc.DepthStencilState.FrontFace = desc.DepthStencilState.BackFace = {D3D12_STENCIL_OP_KEEP, D3D12_STENCIL_OP_KEEP, D3D12_STENCIL_OP_KEEP, D3D12_COMPARISON_FUNC_ALWAYS};
        desc.BlendState.IndependentBlendEnable = TRUE;
        for (auto& target : desc.BlendState.RenderTarget) {
            target.SrcBlend = target.SrcBlendAlpha = D3D12_BLEND_ONE;
            target.DestBlend = target.DestBlendAlpha = D3D12_BLEND_ZERO;
            target.BlendOp = target.BlendOpAlpha = D3D12_BLEND_OP_ADD;
            target.LogicOp = D3D12_LOGIC_OP_NOOP;
            target.RenderTargetWriteMask = variant.mask ? 0 : D3D12_COLOR_WRITE_ENABLE_ALL;
        }
        desc.SampleMask = UINT_MAX;
        desc.NumRenderTargets = 5;  // what the game's ped pass has: four 8-bit targets and the motion vectors
        for (UINT index = 0; index < 4; ++index) desc.RTVFormats[index] = DXGI_FORMAT_B8G8R8A8_UNORM;
        desc.RTVFormats[4] = DXGI_FORMAT_R16G16_FLOAT;
        desc.DSVFormat = DXGI_FORMAT_D32_FLOAT_S8X24_UINT;
        desc.SampleDesc.Count = 1;
        ComPtr<ID3D12PipelineState> pipeline;
        const HRESULT status = device->CreateGraphicsPipelineState(&desc, IID_PPV_ARGS(&pipeline));
        std::printf("fur pipeline %-46s HRESULT=%08lX%s\n", variant.name, static_cast<unsigned long>(status), SUCCEEDED(status) ? "" : "  <-- refused");
        if (FAILED(status)) PrintDeviceMessages(device);
        if (FAILED(status) && variant.required) allGood = false;
    }
    if (allGood) std::puts("PASS WARP fur pipelines: the fin pass and both mask variants are accepted with the game's root signature");
    return allGood;
}
