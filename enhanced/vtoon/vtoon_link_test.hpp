// Offline WARP check of the normal-map path: every tangent-frame pixel shader must link with a vertex shader laid
// out like the game's, and the overlay mask must receive the normal perturbed by the map.
// Include after vtoon_live.hpp. A link failure silently fell back to the shader without normal maps in game.
#pragma once
#include <cmath>
#include <cstdio>
#include <cstring>
#include <vector>
#include "vtoon_link_test_vs.inc"
#include "vtoon_link_alpha_vs.inc"
#include "vtoon_mask_tbn_test.inc"

namespace vtoon_link_test {
using Microsoft::WRL::ComPtr;

inline ComPtr<ID3D12Resource> Buffer(ID3D12Device* device, UINT64 bytes, D3D12_HEAP_TYPE type,
                                     D3D12_RESOURCE_STATES state, D3D12_RESOURCE_FLAGS flags = D3D12_RESOURCE_FLAG_NONE) {
    D3D12_HEAP_PROPERTIES heap{};
    heap.Type = type;
    D3D12_RESOURCE_DESC desc{};
    desc.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
    desc.Width = bytes;
    desc.Height = desc.DepthOrArraySize = desc.MipLevels = 1;
    desc.SampleDesc.Count = 1;
    desc.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
    desc.Flags = flags;
    ComPtr<ID3D12Resource> out;
    device->CreateCommittedResource(&heap, D3D12_HEAP_FLAG_NONE, &desc, state, nullptr, IID_PPV_ARGS(&out));
    return out;
}

inline HRESULT Pipeline(ID3D12Device* device, ID3D12RootSignature* root, const void* pixel, SIZE_T pixelSize,
                        ComPtr<ID3D12PipelineState>& out, D3D12_SHADER_BYTECODE vertex = {g_linkVs, sizeof(g_linkVs)}) {
    D3D12_GRAPHICS_PIPELINE_STATE_DESC desc{};
    desc.pRootSignature = root;
    desc.VS = vertex;
    desc.PS = {pixel, pixelSize};
    desc.RasterizerState.FillMode = D3D12_FILL_MODE_SOLID;
    desc.RasterizerState.CullMode = D3D12_CULL_MODE_NONE;
    desc.SampleMask = UINT_MAX;
    desc.PrimitiveTopologyType = D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE;
    desc.NumRenderTargets = 4;
    for (UINT idx = 0; idx < 4; ++idx) desc.RTVFormats[idx] = DXGI_FORMAT_R16G16B16A16_FLOAT;
    desc.SampleDesc.Count = 1;
    return device->CreateGraphicsPipelineState(&desc, IID_PPV_ARGS(&out));
}

// The same, with the colour writes on (the pipelines above write nothing): for the draws whose pixels the test reads back
inline HRESULT WritingPipeline(ID3D12Device* device, ID3D12RootSignature* root, const void* pixel, SIZE_T pixelSize,
                               ComPtr<ID3D12PipelineState>& out) {
    D3D12_GRAPHICS_PIPELINE_STATE_DESC desc{};
    desc.pRootSignature = root;
    desc.VS = {g_linkVs, sizeof(g_linkVs)};
    desc.PS = {pixel, pixelSize};
    desc.RasterizerState.FillMode = D3D12_FILL_MODE_SOLID;
    desc.RasterizerState.CullMode = D3D12_CULL_MODE_NONE;
    desc.SampleMask = UINT_MAX;
    desc.BlendState.RenderTarget[0].RenderTargetWriteMask = D3D12_COLOR_WRITE_ENABLE_ALL;
    desc.PrimitiveTopologyType = D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE;
    desc.NumRenderTargets = 4;
    for (UINT idx = 0; idx < 4; ++idx) desc.RTVFormats[idx] = DXGI_FORMAT_R16G16B16A16_FLOAT;
    desc.SampleDesc.Count = 1;
    return device->CreateGraphicsPipelineState(&desc, IID_PPV_ARGS(&out));
}

inline float HalfToFloat(UINT half) {
    const UINT sign = (half >> 15) & 1u, exponent = (half >> 10) & 31u, mantissa = half & 1023u;
    const float value = exponent ? std::ldexp(float(mantissa + 1024u), int(exponent) - 25)
                                 : std::ldexp(float(mantissa), -24);
    return sign ? -value : value;
}

inline bool CheckNormalMaps(ID3D12Device* device) {
    // the game's root signature has exactly three descriptor tables (Extend refuses any other shape); the shaders read the atlas and the
    // game cbuffers: misc and lighting globals (b5, b6) and, for the wetness of the mask pass, the matrices (b2), ped constants (b7) and
    // water (b9). Table 0 holds the textures: the atlas and the four sun-shadow cascades (t14); table 1 the cbuffers: b2..b9 like a ped
    // draw does, a spare one and the sun shadow constants (b16); table 2 the comparison sampler of the cascades (s10, space 1), which
    // the translucent shader reads the way the game's own does, and the bindless sampler array of the game (s0, space 2) the wounds read.
    // Table 0 also holds the damage texture (t8) the wounds of the game's ped shader are looked up in.
    D3D12_DESCRIPTOR_RANGE textures[3]{}, buffers[3]{}, samplers[2]{};
    textures[0] = {D3D12_DESCRIPTOR_RANGE_TYPE_SRV, 1, 0, 1, 0};
    textures[1] = {D3D12_DESCRIPTOR_RANGE_TYPE_SRV, 1, 14, 0, D3D12_DESCRIPTOR_RANGE_OFFSET_APPEND};
    textures[2] = {D3D12_DESCRIPTOR_RANGE_TYPE_SRV, 1, 8, 0, D3D12_DESCRIPTOR_RANGE_OFFSET_APPEND};
    buffers[0] = {D3D12_DESCRIPTOR_RANGE_TYPE_CBV, 8, 2, 0, 0};
    buffers[1] = {D3D12_DESCRIPTOR_RANGE_TYPE_CBV, 1, 10, 0, D3D12_DESCRIPTOR_RANGE_OFFSET_APPEND};
    buffers[2] = {D3D12_DESCRIPTOR_RANGE_TYPE_CBV, 1, 16, 0, D3D12_DESCRIPTOR_RANGE_OFFSET_APPEND};
    samplers[0] = {D3D12_DESCRIPTOR_RANGE_TYPE_SAMPLER, 1, 10, 1, 0};
    samplers[1] = {D3D12_DESCRIPTOR_RANGE_TYPE_SAMPLER, UINT_MAX, 0, 2, D3D12_DESCRIPTOR_RANGE_OFFSET_APPEND};
    D3D12_ROOT_PARAMETER params[3]{};
    const D3D12_DESCRIPTOR_RANGE* tables[3]{textures, buffers, samplers};
    const UINT counts[3]{3, 3, 2};
    for (UINT idx = 0; idx < 3; ++idx) {
        params[idx].ParameterType = D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE;
        params[idx].DescriptorTable = {counts[idx], tables[idx]};
    }
    D3D12_ROOT_SIGNATURE_DESC rootDesc{3, params, 0, nullptr, D3D12_ROOT_SIGNATURE_FLAG_NONE};
    ComPtr<ID3DBlob> blob, error;
    ComPtr<ID3D12RootSignature> root;
    if (FAILED(D3D12SerializeRootSignature(&rootDesc, D3D_ROOT_SIGNATURE_VERSION_1, &blob, &error)) ||
        FAILED(vtoon_gen9::Extend(device, blob->GetBufferPointer(), blob->GetBufferSize(), &root))) return false;

    ComPtr<ID3D12PipelineState> parity, forward, mask, maskTbn, maskTilted, parityWounds, maskWounds, parityWoundsDraw;
    const HRESULT linked[7]{
        Pipeline(device, root.Get(), g_parityTbn, sizeof(g_parityTbn), parity),
        Pipeline(device, root.Get(), g_forwardTbn, sizeof(g_forwardTbn), forward,
                 {g_linkAlphaVs, sizeof(g_linkAlphaVs)}),
        Pipeline(device, root.Get(), g_maskOnly, sizeof(g_maskOnly), mask),
        Pipeline(device, root.Get(), g_maskOnlyTbn, sizeof(g_maskOnlyTbn), maskTbn),
        Pipeline(device, root.Get(), g_maskTbnTest, sizeof(g_maskTbnTest), maskTilted),
        // the variants that carry the game's blood and wounds read TEXCOORD7 after the tangent frame, t8, b3 and the bindless samplers
        Pipeline(device, root.Get(), g_parityTbnDamage, sizeof(g_parityTbnDamage), parityWounds),
        Pipeline(device, root.Get(), g_maskOnlyTbnDamage, sizeof(g_maskOnlyTbnDamage), maskWounds)};
    std::printf("tangent shaders link with the game's vertex layouts: parity=%d forward=%d mask=%d maskTbn=%d parityWounds=%d maskWounds=%d\n",
                int(SUCCEEDED(linked[0])), int(SUCCEEDED(linked[1])), int(SUCCEEDED(linked[2])), int(SUCCEEDED(linked[3])),
                int(SUCCEEDED(linked[5])), int(SUCCEEDED(linked[6])));
    if (FAILED(WritingPipeline(device, root.Get(), g_parityTbnDamage, sizeof(g_parityTbnDamage), parityWoundsDraw))) return false;
    for (HRESULT result : linked)
        if (FAILED(result)) return false;

    // one 4x4 normal map tilted along the tangent, and a detail strip that stays neutral
    std::vector<uint8_t> tilted(8u + 4u * 4u * 4u), strip(8u + 4u * 4u * 2u * 4u, 0u);
    const UINT mainHeader[2]{4u, 4u}, stripHeader[2]{4u, 2u};
    std::memcpy(tilted.data(), mainHeader, 8u);
    std::memcpy(strip.data(), stripHeader, 8u);
    for (size_t idx = 0u; idx < 16u; ++idx) {
        tilted[8u + idx * 4u + 0u] = 190u;
        tilted[8u + idx * 4u + 1u] = 128u;
        tilted[8u + idx * 4u + 2u] = 255u;
        tilted[8u + idx * 4u + 3u] = 255u;
    }
    if (FAILED(vtoon_gen9::UploadBumpMaps(device, tilted.data(), tilted.size(), strip.data(), strip.size()))) return false;

    constexpr UINT kAtlas = 2048u;
    D3D12_HEAP_PROPERTIES heap{};
    heap.Type = D3D12_HEAP_TYPE_DEFAULT;
    D3D12_RESOURCE_DESC texture{};
    texture.Dimension = D3D12_RESOURCE_DIMENSION_TEXTURE2D;
    texture.Width = texture.Height = kAtlas;
    texture.DepthOrArraySize = texture.MipLevels = 1;
    texture.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
    texture.SampleDesc.Count = 1;
    ComPtr<ID3D12Resource> atlas;
    if (FAILED(device->CreateCommittedResource(&heap, D3D12_HEAP_FLAG_NONE, &texture, D3D12_RESOURCE_STATE_COPY_DEST,
                                               nullptr, IID_PPV_ARGS(&atlas)))) return false;
    const UINT64 atlasBytes = UINT64(kAtlas) * kAtlas * 4u;
    const UINT64 panelBytes = 4ull * (1536 * 512 + 2048 * 2048 + 1024 * 512);
    const UINT64 maskBytes = 256u + 4u * 4u * 32u;
    auto staging = Buffer(device, atlasBytes, D3D12_HEAP_TYPE_UPLOAD, D3D12_RESOURCE_STATE_GENERIC_READ);
    auto panels = Buffer(device, panelBytes, D3D12_HEAP_TYPE_UPLOAD, D3D12_RESOURCE_STATE_GENERIC_READ);
    auto entries = Buffer(device, maskBytes, D3D12_HEAP_TYPE_DEFAULT, D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
                          D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
    auto readback = Buffer(device, maskBytes, D3D12_HEAP_TYPE_READBACK, D3D12_RESOURCE_STATE_COPY_DEST);
    if (!staging || !panels || !entries || !readback) return false;
    // t8: a 1x1 texture of pure blood, copied in the same list as the atlas
    D3D12_RESOURCE_DESC damageDesc = texture;
    damageDesc.Width = damageDesc.Height = 1u;
    ComPtr<ID3D12Resource> damageTex;
    if (FAILED(device->CreateCommittedResource(&heap, D3D12_HEAP_FLAG_NONE, &damageDesc, D3D12_RESOURCE_STATE_COPY_DEST,
                                               nullptr, IID_PPV_ARGS(&damageTex)))) return false;
    auto damageStaging = Buffer(device, 256u, D3D12_HEAP_TYPE_UPLOAD, D3D12_RESOURCE_STATE_GENERIC_READ);
    if (!damageStaging) return false;
    {
        void* texel{};
        if (FAILED(damageStaging->Map(0, nullptr, &texel))) return false;
        const uint8_t blood[4]{255u, 0u, 0u, 0u};
        std::memset(texel, 0, 256u);
        std::memcpy(texel, blood, 4u);
        damageStaging->Unmap(0, nullptr);
    }
    void* cpu{};
    if (FAILED(staging->Map(0, nullptr, &cpu))) return false;
    std::memset(cpu, 0x80, size_t(atlasBytes));
    staging->Unmap(0, nullptr);
    if (FAILED(panels->Map(0, nullptr, &cpu))) return false;
    std::memset(cpu, 0, size_t(panelBytes));
    panels->Unmap(0, nullptr);

    // Heap of views: slots 0 to 2 are table 0 (the atlas, the cascades of t14 and the damage texture t8), slots 3..12 the ten cbuffers of table 1, slots 13..22 the same ten with a ped without wounds in b9 (the control). The sampler of
    // table 2 lives in a heap of its own: a sampler table cannot point into a CBV/SRV/UAV heap.
    constexpr UINT kViewSlots = 23u, kCbufferFirstSlot = 3u, kCleanFirstSlot = 13u;
    D3D12_DESCRIPTOR_HEAP_DESC heapDesc{D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV, kViewSlots,
                                        D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE, 0};
    D3D12_DESCRIPTOR_HEAP_DESC samplerHeapDesc{D3D12_DESCRIPTOR_HEAP_TYPE_SAMPLER, 2u, D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE, 0};
    ComPtr<ID3D12DescriptorHeap> views, samplerHeap;
    D3D12_COMMAND_QUEUE_DESC queueDesc{};
    ComPtr<ID3D12CommandQueue> queue;
    ComPtr<ID3D12CommandAllocator> allocator;
    ComPtr<ID3D12GraphicsCommandList> list;
    ComPtr<ID3D12Fence> fence;
    if (FAILED(device->CreateDescriptorHeap(&heapDesc, IID_PPV_ARGS(&views))) ||
        FAILED(device->CreateDescriptorHeap(&samplerHeapDesc, IID_PPV_ARGS(&samplerHeap))) ||
        FAILED(device->CreateCommandQueue(&queueDesc, IID_PPV_ARGS(&queue))) ||
        FAILED(device->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT, IID_PPV_ARGS(&allocator))) ||
        FAILED(device->CreateCommandList(0, D3D12_COMMAND_LIST_TYPE_DIRECT, allocator.Get(), nullptr, IID_PPV_ARGS(&list))) ||
        FAILED(device->CreateFence(0, D3D12_FENCE_FLAG_NONE, IID_PPV_ARGS(&fence)))) return false;
    device->CreateShaderResourceView(atlas.Get(), nullptr, views->GetCPUDescriptorHandleForHeapStart());
    const UINT step = device->GetDescriptorHandleIncrementSize(D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV);
    {   // t14, the cascades: a typed null view (no pixel of these tests reads it)
        D3D12_SHADER_RESOURCE_VIEW_DESC cascades{};
        cascades.Format = DXGI_FORMAT_R32_FLOAT;
        cascades.ViewDimension = D3D12_SRV_DIMENSION_TEXTURE2D;
        cascades.Shader4ComponentMapping = D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;
        cascades.Texture2D.MipLevels = 1;
        D3D12_CPU_DESCRIPTOR_HANDLE handle = views->GetCPUDescriptorHandleForHeapStart();
        handle.ptr += SIZE_T(step);
        device->CreateShaderResourceView(nullptr, &cascades, handle);
        D3D12_SHADER_RESOURCE_VIEW_DESC damageView = cascades;  // t8, the damage texture of the game: one texel of pure blood (r 1, g 0, b 0, a 0)
        damageView.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
        handle.ptr += SIZE_T(step);
        device->CreateShaderResourceView(damageTex.Get(), &damageView, handle);
        D3D12_SAMPLER_DESC bindless{};  // the first sampler of the game's bindless array (s0, space 2): the index in b3 is 0 here
        bindless.Filter = D3D12_FILTER_MIN_MAG_MIP_LINEAR;
        bindless.AddressU = bindless.AddressV = bindless.AddressW = D3D12_TEXTURE_ADDRESS_MODE_CLAMP;
        bindless.MaxLOD = D3D12_FLOAT32_MAX;
        D3D12_CPU_DESCRIPTOR_HANDLE bindlessSlot = samplerHeap->GetCPUDescriptorHandleForHeapStart();
        bindlessSlot.ptr += SIZE_T(device->GetDescriptorHandleIncrementSize(D3D12_DESCRIPTOR_HEAP_TYPE_SAMPLER));
        device->CreateSampler(&bindless, bindlessSlot);
        D3D12_SAMPLER_DESC comparison{};  // s10: the comparison sampler of the cascades
        comparison.Filter = D3D12_FILTER_COMPARISON_MIN_MAG_LINEAR_MIP_POINT;
        comparison.AddressU = comparison.AddressV = comparison.AddressW = D3D12_TEXTURE_ADDRESS_MODE_CLAMP;
        comparison.ComparisonFunc = D3D12_COMPARISON_FUNC_LESS_EQUAL;
        comparison.MaxLOD = D3D12_FLOAT32_MAX;
        device->CreateSampler(&comparison, samplerHeap->GetCPUDescriptorHandleForHeapStart());
    }
    // the mask shader reads the game's matrices, ped constants and water (b2, b7, b9): a zeroed buffer means a dry ped
    auto gameConstants = Buffer(device, 256u, D3D12_HEAP_TYPE_UPLOAD, D3D12_RESOURCE_STATE_GENERIC_READ);
    if (!gameConstants) return false;
    {
        void* constants{};
        if (FAILED(gameConstants->Map(0, nullptr, &constants))) return false;
        std::memset(constants, 0, 256u);
        gameConstants->Unmap(0, nullptr);
    }
    // b9 of a ped with a wound (the 8th buffer of the table, b2 + 7): 18 vectors, so index 16 is inside; the blood is (0.5, 0.25, 0), the ped's damage weight 1
    auto pedConstants = Buffer(device, 512u, D3D12_HEAP_TYPE_UPLOAD, D3D12_RESOURCE_STATE_GENERIC_READ);
    if (!pedConstants) return false;
    {
        void* constants{};
        if (FAILED(pedConstants->Map(0, nullptr, &constants))) return false;
        auto* floats = static_cast<float*>(constants);
        std::memset(constants, 0, 512u);
        floats[6 * 4 + 0] = 0.5f;
        floats[6 * 4 + 1] = 0.25f;
        floats[16 * 4 + 0] = 1.0f;
        pedConstants->Unmap(0, nullptr);
    }
    auto cleanPedConstants = Buffer(device, 512u, D3D12_HEAP_TYPE_UPLOAD, D3D12_RESOURCE_STATE_GENERIC_READ);  // the same ped with the damage weight 0
    if (!cleanPedConstants) return false;
    {
        void* constants{};
        if (FAILED(cleanPedConstants->Map(0, nullptr, &constants))) return false;
        std::memset(constants, 0, 512u);
        static_cast<float*>(constants)[6 * 4 + 0] = 0.5f;
        cleanPedConstants->Unmap(0, nullptr);
    }
    for (UINT slot = kCbufferFirstSlot; slot < kViewSlots; ++slot) {
        const bool clean = slot >= kCleanFirstSlot;
        const bool pedSlot = slot == kCbufferFirstSlot + 7u || slot == kCleanFirstSlot + 7u;
        ID3D12Resource* source = pedSlot ? (clean ? cleanPedConstants.Get() : pedConstants.Get()) : gameConstants.Get();
        D3D12_CONSTANT_BUFFER_VIEW_DESC view{source->GetGPUVirtualAddress(), pedSlot ? 512u : 256u};
        D3D12_CPU_DESCRIPTOR_HANDLE handle = views->GetCPUDescriptorHandleForHeapStart();
        handle.ptr += SIZE_T(slot) * step;
        device->CreateConstantBufferView(&view, handle);
    }

    D3D12_TEXTURE_COPY_LOCATION source{}, target{};
    source.pResource = staging.Get();
    source.Type = D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;
    source.PlacedFootprint.Footprint = {DXGI_FORMAT_R8G8B8A8_UNORM, kAtlas, kAtlas, 1, kAtlas * 4u};
    target.pResource = atlas.Get();
    list->CopyTextureRegion(&target, 0, 0, 0, &source, nullptr);
    D3D12_TEXTURE_COPY_LOCATION damageSource{}, damageTarget{};
    damageSource.pResource = damageStaging.Get();
    damageSource.Type = D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;
    damageSource.PlacedFootprint.Footprint = {DXGI_FORMAT_R8G8B8A8_UNORM, 1u, 1u, 1, 256u};
    damageTarget.pResource = damageTex.Get();
    list->CopyTextureRegion(&damageTarget, 0, 0, 0, &damageSource, nullptr);
    D3D12_RESOURCE_BARRIER barrier{};
    barrier.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    barrier.Transition = {atlas.Get(), 0, D3D12_RESOURCE_STATE_COPY_DEST, D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE};
    list->ResourceBarrier(1, &barrier);
    barrier.Transition = {damageTex.Get(), 0, D3D12_RESOURCE_STATE_COPY_DEST, D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE};
    list->ResourceBarrier(1, &barrier);

    // same order as HLSL cbuffer Scene: viewBack, outdoor, viewRight, hour, flags, bumpiness, bumpMode, mask size
    const float one = 1.0f, noon = 12.0f;
    UINT scene[16]{};
    std::memcpy(&scene[2], &one, 4u);
    std::memcpy(&scene[3], &one, 4u);
    std::memcpy(&scene[4], &one, 4u);
    std::memcpy(&scene[7], &noon, 4u);
    scene[8] = 1u;
    std::memcpy(&scene[9], &one, 4u);
    std::memcpy(&scene[12], &one, 4u);
    scene[13] = 3u;
    scene[14] = 4u | (4u << 16);

    ID3D12DescriptorHeap* heaps[]{views.Get(), samplerHeap.Get()};
    list->SetDescriptorHeaps(2, heaps);
    list->SetGraphicsRootSignature(root.Get());
    list->SetGraphicsRootDescriptorTable(0, views->GetGPUDescriptorHandleForHeapStart());
    D3D12_GPU_DESCRIPTOR_HANDLE cbvTables = views->GetGPUDescriptorHandleForHeapStart();
    cbvTables.ptr += UINT64(step) * kCbufferFirstSlot;
    list->SetGraphicsRootDescriptorTable(1, cbvTables);
    list->SetGraphicsRootDescriptorTable(2, samplerHeap->GetGPUDescriptorHandleForHeapStart());
    list->SetGraphicsRootShaderResourceView(3, panels->GetGPUVirtualAddress());
    list->SetGraphicsRoot32BitConstants(4, 16, scene, 0);
    list->SetGraphicsRootShaderResourceView(5, vtoon_gen9::bumpMaps.mainNormal->GetGPUVirtualAddress());
    list->SetGraphicsRootShaderResourceView(6, vtoon_gen9::bumpMaps.bumpSecond->GetGPUVirtualAddress());
    list->SetGraphicsRootUnorderedAccessView(8, entries->GetGPUVirtualAddress());
    // the mask shader reads the avatar profile (root SRV 10): one avatar with id 1 and all-zero material values, as the ASI uploads it
    std::vector<uint8_t> profile((vtoon_gen9::kProfileHeaderWords + 4u + vtoon_gen9::kProfileBlockWords) * 4u, 0u);
    const uint32_t profileHead[8] = {vtoon_gen9::kProfileMagic, 1u, vtoon_gen9::kProfileFields, vtoon_gen9::kProfileSlots, 16u, 16u, 16u, 16u};
    std::memcpy(profile.data(), profileHead, sizeof(profileHead));
    const uint32_t firstId = 1u;
    std::memcpy(profile.data() + vtoon_gen9::kProfileHeaderWords * 4u, &firstId, 4u);
    if (FAILED(vtoon_gen9::UploadProfiles(device, profile.data(), profile.size())) || !vtoon_gen9::profileBuffer) return false;
    list->SetGraphicsRootShaderResourceView(10, vtoon_gen9::profileBuffer->GetGPUVirtualAddress());
    const D3D12_VIEWPORT viewport{0.0f, 0.0f, 4.0f, 4.0f, 0.0f, 1.0f};
    list->RSSetViewports(1, &viewport);
    list->IASetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
    // left half with the normal-map mask, right half with the plain one
    const D3D12_RECT left{0, 0, 2, 4}, right{2, 0, 3, 4};  // pixel column 3 is for the wounded mask alone (no two draws write one entry)
    list->RSSetScissorRects(1, &left);
    list->SetPipelineState(maskTilted.Get());
    list->DrawInstanced(3, 1, 0, 0);
    list->RSSetScissorRects(1, &right);
    list->SetPipelineState(mask.Get());
    list->DrawInstanced(3, 1, 0, 0);
    // the mask with the wounds on pixel (3, 3), whose coordinates the test vertex shader gives a wound (blood in the texture, the weight of the ped 1)
    const D3D12_RECT wounded{3, 3, 4, 4}, woundedClean{3, 2, 4, 3};
    list->RSSetScissorRects(1, &wounded);
    list->SetPipelineState(maskWounds.Get());
    list->DrawInstanced(3, 1, 0, 0);
    // the control: the same mask and wound coordinates with a ped whose damage weight is 0 (table 1 of the second copy): the colour stays the atlas's
    D3D12_GPU_DESCRIPTOR_HANDLE cleanTables = views->GetGPUDescriptorHandleForHeapStart();
    cleanTables.ptr += UINT64(step) * kCleanFirstSlot;
    list->SetGraphicsRootDescriptorTable(1, cleanTables);
    list->RSSetScissorRects(1, &woundedClean);
    list->DrawInstanced(3, 1, 0, 0);
    // the replay with the wounds (the overlay on: the colour it writes for the lights of the game is the atlas colour squared and back): the blood pixel, then the control
    D3D12_RESOURCE_DESC targetDesc = texture;
    targetDesc.Width = targetDesc.Height = 4u;
    targetDesc.Format = DXGI_FORMAT_R16G16B16A16_FLOAT;
    targetDesc.Flags = D3D12_RESOURCE_FLAG_ALLOW_RENDER_TARGET;
    ComPtr<ID3D12Resource> targets[4];
    ComPtr<ID3D12DescriptorHeap> targetHeap;
    D3D12_DESCRIPTOR_HEAP_DESC targetHeapDesc{D3D12_DESCRIPTOR_HEAP_TYPE_RTV, 4u, D3D12_DESCRIPTOR_HEAP_FLAG_NONE, 0};
    if (FAILED(device->CreateDescriptorHeap(&targetHeapDesc, IID_PPV_ARGS(&targetHeap)))) return false;
    const UINT targetStep = device->GetDescriptorHandleIncrementSize(D3D12_DESCRIPTOR_HEAP_TYPE_RTV);
    D3D12_CPU_DESCRIPTOR_HANDLE targetViews[4];
    for (UINT idx = 0; idx < 4; ++idx) {
        if (FAILED(device->CreateCommittedResource(&heap, D3D12_HEAP_FLAG_NONE, &targetDesc, D3D12_RESOURCE_STATE_RENDER_TARGET,
                                                   nullptr, IID_PPV_ARGS(&targets[idx])))) return false;
        targetViews[idx] = targetHeap->GetCPUDescriptorHandleForHeapStart();
        targetViews[idx].ptr += SIZE_T(idx) * targetStep;
        device->CreateRenderTargetView(targets[idx].Get(), nullptr, targetViews[idx]);
        const float black[4]{0.f, 0.f, 0.f, 0.f};
        list->ClearRenderTargetView(targetViews[idx], black, 0, nullptr);
    }
    auto targetReadback = Buffer(device, 4u * 256u, D3D12_HEAP_TYPE_READBACK, D3D12_RESOURCE_STATE_COPY_DEST);
    if (!targetReadback) return false;
    list->OMSetRenderTargets(4, targetViews, FALSE, nullptr);
    list->SetGraphicsRoot32BitConstant(4, 1u << 10, 15);  // reservedTwo bit 10: the overlay is on, the replay writes the unlit colour
    list->SetPipelineState(parityWoundsDraw.Get());
    const D3D12_RECT replayClean{1, 0, 2, 1}, replayWounded{0, 0, 1, 1};
    list->RSSetScissorRects(1, &replayClean);  // still on the table of the ped without wounds
    list->DrawInstanced(3, 1, 0, 0);
    list->SetGraphicsRootDescriptorTable(1, cbvTables);
    list->RSSetScissorRects(1, &replayWounded);
    list->DrawInstanced(3, 1, 0, 0);
    barrier.Transition = {targets[0].Get(), 0, D3D12_RESOURCE_STATE_RENDER_TARGET, D3D12_RESOURCE_STATE_COPY_SOURCE};
    list->ResourceBarrier(1, &barrier);
    D3D12_TEXTURE_COPY_LOCATION replaySource{}, replayCopy{};
    replaySource.pResource = targets[0].Get();
    replayCopy.pResource = targetReadback.Get();
    replayCopy.Type = D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;
    replayCopy.PlacedFootprint.Footprint = {DXGI_FORMAT_R16G16B16A16_FLOAT, 4u, 4u, 1, 256u};
    list->CopyTextureRegion(&replayCopy, 0, 0, 0, &replaySource, nullptr);
    barrier.Transition = {entries.Get(), 0, D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_STATE_COPY_SOURCE};
    list->ResourceBarrier(1, &barrier);
    list->CopyBufferRegion(readback.Get(), 0, entries.Get(), 0, maskBytes);
    if (FAILED(list->Close())) return false;
    ID3D12CommandList* lists[]{list.Get()};
    queue->ExecuteCommandLists(1, lists);
    if (FAILED(queue->Signal(fence.Get(), 1))) return false;
    HANDLE done = CreateEventW(nullptr, FALSE, FALSE, nullptr);
    fence->SetEventOnCompletion(1, done);
    const DWORD waited = WaitForSingleObject(done, 20000);
    CloseHandle(done);
    if (waited != WAIT_OBJECT_0 || FAILED(readback->Map(0, nullptr, &cpu))) return false;
    const auto* words = static_cast<const UINT*>(cpu);
    // entry words: base, depth, meta, luminance, uv.x, uv.y, normal xy, normal z
    const UINT* withMap = words + 64u;
    const UINT* plain = words + 64u + 2u * 8u;
    const float tiltX = HalfToFloat(withMap[6] & 0xFFFFu), tiltZ = HalfToFloat(withMap[7] & 0xFFFFu);
    const float flatX = HalfToFloat(plain[6] & 0xFFFFu), flatZ = HalfToFloat(plain[7] & 0xFFFFu);
    // the control and the replay: read below with the mask (same fence)
    // entry of pixel (3, 3): the packed colour is the blood (r 128, g 64, b 0, a one level off at most) and not the grey atlas texel the plain mask keeps
    const UINT woundedColour = words[64u + 15u * 8u] & 0xFFFFFFu;
    const UINT plainColour = plain[0] & 0xFFFFFFu;
    const UINT cleanColour = words[64u + 11u * 8u] & 0xFFFFFFu;  // pixel (3, 2): the mask with wound coordinates and a ped without wounds
    readback->Unmap(0, nullptr);  // after the last read of the mapped words
    void* replayWords{};
    if (FAILED(targetReadback->Map(0, nullptr, &replayWords))) return false;
    const auto* texels = static_cast<const uint16_t*>(replayWords);
    float bloodPixel[3], cleanPixel[3];
    for (UINT channel = 0; channel < 3; ++channel) {
        bloodPixel[channel] = HalfToFloat(texels[channel]);        // pixel (0, 0): 4 half channels per pixel
        cleanPixel[channel] = HalfToFloat(texels[4u + channel]);   // pixel (1, 0)
    }
    targetReadback->Unmap(0, nullptr);
    const bool replayOk = std::fabs(bloodPixel[0] - 0.5f) < 0.02f && std::fabs(bloodPixel[1] - 0.25f) < 0.02f && bloodPixel[2] < 0.02f &&
                          std::fabs(cleanPixel[0] - 0.5f) < 0.02f && std::fabs(cleanPixel[1] - 0.5f) < 0.02f && std::fabs(cleanPixel[2] - 0.5f) < 0.02f;
    std::printf("replay with the wounds writes the blood (%.3f %.3f %.3f) and, for a ped without wounds, the atlas (%.3f %.3f %.3f)=%d\n",
                bloodPixel[0], bloodPixel[1], bloodPixel[2], cleanPixel[0], cleanPixel[1], cleanPixel[2], int(replayOk));
    const bool woundOk = std::abs(int(woundedColour & 0xFFu) - 128) <= 1 && std::abs(int((woundedColour >> 8) & 0xFFu) - 64) <= 1 &&
                         (woundedColour >> 16) == 0u && plainColour == 0x808080u && cleanColour == 0x808080u && replayOk;
    std::printf("overlay mask carries the blood of the game's damage texture=%d (packed %06X, plain %06X)\n", int(woundOk), woundedColour, plainColour);
    const bool ok = tiltX > 0.4f && tiltZ > 0.8f && tiltZ < 0.95f && std::fabs(flatX) < 0.01f && flatZ > 0.99f && woundOk;
    std::printf("overlay mask normal follows the map=%d (x=%.3f z=%.3f, without map x=%.3f z=%.3f)\n",
                int(ok), tiltX, tiltZ, flatX, flatZ);
    // the draws above ran after the frame-id test counted the debug layer's errors: count again, with the profile bound
    ComPtr<ID3D12InfoQueue> messages;
    if (SUCCEEDED(device->QueryInterface(IID_PPV_ARGS(&messages)))) {
        UINT64 errors = 0;
        for (UINT64 i = 0; i < messages->GetNumStoredMessages(); ++i) {
            SIZE_T length = 0;
            messages->GetMessage(i, nullptr, &length);
            std::vector<uint8_t> storage(length);
            auto* message = reinterpret_cast<D3D12_MESSAGE*>(storage.data());
            if (FAILED(messages->GetMessage(i, message, &length)) || message->Severity > D3D12_MESSAGE_SEVERITY_ERROR) continue;
            std::printf("D3D12: %s\n", message->pDescription);
            ++errors;
        }
        std::printf("debug layer errors after the normal-map draws=%llu\n", static_cast<unsigned long long>(errors));
        if (errors) return false;
    }
    return ok;
}
}  // namespace vtoon_link_test
