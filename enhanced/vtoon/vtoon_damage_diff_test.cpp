// Differential check of the wounds the avatar's passes put on a colour (VToonPedDamage, vtoon_damage_gen9.hlsli) against the game's own opaque ped
// pixel shader, offline on WARP. The native DXIL is read from the folder named by VTOON_NATIVE_DUMP (it is the game's, so it is never in the
// repository). Both pixel shaders run on the game's own root signature (taken from the native vertex shader) with identical random constant
// buffers, textures and interpolants; the native shader's fade, detail, wetness, scale, rim and tattoo are switched off, damage is forced on and
// off in turn (blood and bruise, both signs of the zone, the rotated and the plain layout, the wound relief on and off), and the colour and
// the normal it writes are compared with the probe's (vtoon_damage_probe.hlsl).
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <d3d12.h>
#include <dxgi1_4.h>
#include <wrl/client.h>
#include <algorithm>
#include <cmath>
#include <cstdlib>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <map>
#include <random>
#include <string>
#include <vector>
#include "vtoon_damage_probe.inc"
#include "vtoon_ped_diff_vs.inc"

using Microsoft::WRL::ComPtr;
static const float kDegenerateNormal[3] = {0.3f, -0.5f, 0.81240384f};  // unit: 0.09 + 0.25 + 0.66 (the normal the degenerate cases give every corner)
constexpr UINT kSize = 64, kSamplers = 8, kCases = 1024, kDegenerate = 64;  // every combination of the ten binary flags, then cases with a tangent frame of no length

static std::vector<uint8_t> ReadAll(const std::string& path) {
    std::ifstream in(path, std::ios::binary);
    return std::vector<uint8_t>((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
}

static bool FindPart(const std::vector<uint8_t>& box, const char* name, const uint8_t*& data, size_t& size) {
    if (box.size() < 32 || std::memcmp(box.data(), "DXBC", 4) != 0) return false;
    uint32_t count{};
    std::memcpy(&count, box.data() + 28, 4);
    for (uint32_t i = 0; i < count; ++i) {
        uint32_t offset{};
        std::memcpy(&offset, box.data() + 32 + 4 * i, 4);
        if (offset + 8 > box.size() || std::memcmp(box.data() + offset, name, 4) != 0) continue;
        uint32_t length{};
        std::memcpy(&length, box.data() + offset + 4, 4);
        data = box.data() + offset + 8;
        size = length;
        return true;
    }
    return false;
}

struct Buf { ComPtr<ID3D12Resource> res; uint8_t* cpu{}; };
static Buf MakeUpload(ID3D12Device* device, UINT64 bytes) {
    D3D12_HEAP_PROPERTIES heap{D3D12_HEAP_TYPE_UPLOAD};
    D3D12_RESOURCE_DESC desc{D3D12_RESOURCE_DIMENSION_BUFFER, 0, bytes, 1, 1, 1, DXGI_FORMAT_UNKNOWN, {1, 0}, D3D12_TEXTURE_LAYOUT_ROW_MAJOR, D3D12_RESOURCE_FLAG_NONE};
    Buf b;
    device->CreateCommittedResource(&heap, D3D12_HEAP_FLAG_NONE, &desc, D3D12_RESOURCE_STATE_GENERIC_READ, nullptr, IID_PPV_ARGS(&b.res));
    void* p{};
    b.res->Map(0, nullptr, &p);
    b.cpu = static_cast<uint8_t*>(p);
    return b;
}

int main(int argc, char** argv) {
    char* envFolder = nullptr;
    size_t envLength = 0;
    _dupenv_s(&envFolder, &envLength, "VTOON_NATIVE_DUMP");
    const std::string folder = argc > 1 ? argv[1] : (envFolder ? envFolder : "");
    std::free(envFolder);
    const auto nativePs = folder.empty() ? std::vector<uint8_t>{} : ReadAll(folder + "\\vtoon_native_8569A4BA5A0C9DEE.dxil");
    const auto nativeVs = folder.empty() ? std::vector<uint8_t>{} : ReadAll(folder + "\\vtoon_native_65358D10FECB8982.dxil");
    if (nativePs.empty() || nativeVs.empty()) {
        if (folder.empty()) {
            std::puts("SKIP wounds differential test: set VTOON_NATIVE_DUMP to the folder with the game's vtoon_native_*.dxil");
            return 0;
        }
        std::printf("FAIL wounds differential: no vtoon_native_*.dxil in %s\n", folder.c_str());  // a folder that was asked for and is empty is not a pass
        return 21;
    }
    ComPtr<IDXGIFactory4> factory;
    ComPtr<IDXGIAdapter> adapter;
    ComPtr<ID3D12Device> device;
    if (FAILED(CreateDXGIFactory1(IID_PPV_ARGS(&factory))) || FAILED(factory->EnumWarpAdapter(IID_PPV_ARGS(&adapter))) ||
        FAILED(D3D12CreateDevice(adapter.Get(), D3D_FEATURE_LEVEL_11_0, IID_PPV_ARGS(&device)))) return 10;

    const uint8_t* rootData{};
    size_t rootSize{};
    if (!FindPart(nativeVs, "RTS0", rootData, rootSize)) { std::puts("FAIL no root signature in the native vertex shader"); return 11; }
    ComPtr<ID3D12RootSignature> root;
    HRESULT rootStatus = device->CreateRootSignature(0, rootData, rootSize, IID_PPV_ARGS(&root));
    if (FAILED(rootStatus)) rootStatus = device->CreateRootSignature(0, nativeVs.data(), nativeVs.size(), IID_PPV_ARGS(&root));  // the whole container
    if (FAILED(rootStatus)) { std::printf("FAIL CreateRootSignature %08lX (RTS0 %zu bytes)\n", rootStatus, rootSize); return 12; }
    ComPtr<ID3D12VersionedRootSignatureDeserializer> reader;
    const D3D12_VERSIONED_ROOT_SIGNATURE_DESC* versioned{};
    HRESULT readStatus = D3D12CreateVersionedRootSignatureDeserializer(rootData, rootSize, IID_PPV_ARGS(&reader));
    if (FAILED(readStatus)) readStatus = D3D12CreateVersionedRootSignatureDeserializer(nativeVs.data(), nativeVs.size(), IID_PPV_ARGS(&reader));
    if (SUCCEEDED(readStatus)) readStatus = reader->GetRootSignatureDescAtVersion(D3D_ROOT_SIGNATURE_VERSION_1_1, &versioned);
    if (FAILED(readStatus)) { std::printf("FAIL root signature deserializer %08lX\n", readStatus); return 13; }
    const auto& rd = versioned->Desc_1_1;
    if (rd.NumParameters != 3) { std::puts("FAIL unexpected root signature"); return 14; }

    // pipelines: the same test vertex shader, the native pixel shader and the probe
    auto makePso = [&](const void* ps, size_t size, ComPtr<ID3D12PipelineState>& out) {
        D3D12_GRAPHICS_PIPELINE_STATE_DESC d{};
        d.pRootSignature = root.Get();
        d.VS = {g_pedDiffVs, sizeof(g_pedDiffVs)};
        d.PS = {ps, size};
        d.RasterizerState = {D3D12_FILL_MODE_SOLID, D3D12_CULL_MODE_NONE, FALSE, 0, 0, 0, TRUE, FALSE, FALSE, 0, D3D12_CONSERVATIVE_RASTERIZATION_MODE_OFF};
        d.SampleMask = UINT_MAX;
        d.PrimitiveTopologyType = D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE;
        d.NumRenderTargets = 5;
        for (int k = 0; k < 4; ++k) d.RTVFormats[k] = DXGI_FORMAT_B8G8R8A8_UNORM;
        d.RTVFormats[4] = DXGI_FORMAT_R16G16_FLOAT;
        d.SampleDesc.Count = 1;
        d.BlendState.IndependentBlendEnable = TRUE;
        for (auto& rt : d.BlendState.RenderTarget) rt = {FALSE, FALSE, D3D12_BLEND_ONE, D3D12_BLEND_ZERO, D3D12_BLEND_OP_ADD, D3D12_BLEND_ONE, D3D12_BLEND_ZERO,
                                                         D3D12_BLEND_OP_ADD, D3D12_LOGIC_OP_NOOP, D3D12_COLOR_WRITE_ENABLE_ALL};
        return device->CreateGraphicsPipelineState(&d, IID_PPV_ARGS(&out));
    };
    ComPtr<ID3D12PipelineState> psoNative, psoProbe;
    HRESULT a = makePso(nativePs.data(), nativePs.size(), psoNative), b = makePso(g_damageProbe, sizeof(g_damageProbe), psoProbe);
    std::printf("pipelines: native %08lX probe %08lX\n", a, b);
    if (FAILED(a) || FAILED(b)) return 15;

    ComPtr<ID3D12CommandQueue> queue;
    ComPtr<ID3D12CommandAllocator> allocator;
    ComPtr<ID3D12GraphicsCommandList> list;
    ComPtr<ID3D12Fence> fence;
    D3D12_COMMAND_QUEUE_DESC qd{};
    device->CreateCommandQueue(&qd, IID_PPV_ARGS(&queue));
    device->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT, IID_PPV_ARGS(&allocator));
    device->CreateCommandList(0, D3D12_COMMAND_LIST_TYPE_DIRECT, allocator.Get(), nullptr, IID_PPV_ARGS(&list));
    list->Close();
    device->CreateFence(0, D3D12_FENCE_FLAG_NONE, IID_PPV_ARGS(&fence));
    UINT64 fenceValue = 0;
    auto submit = [&]() {
        ID3D12CommandList* lists[] = {list.Get()};
        queue->ExecuteCommandLists(1, lists);
        queue->Signal(fence.Get(), ++fenceValue);
        HANDLE ev = CreateEventW(nullptr, FALSE, FALSE, nullptr);
        fence->SetEventOnCompletion(fenceValue, ev);
        if (WaitForSingleObject(ev, 60000) != WAIT_OBJECT_0) { std::puts("FAIL wounds differential: the GPU did not finish"); std::exit(22); }
        CloseHandle(ev);
    };

    std::mt19937 rng(12345);

    // textures (random contents), uploaded once
    struct Tex { ComPtr<ID3D12Resource> res; D3D12_SHADER_RESOURCE_VIEW_DESC srv{}; };
    auto makeTex = [&](D3D12_RESOURCE_DIMENSION dim, UINT w, UINT h, UINT depth, DXGI_FORMAT fmt, UINT bytesPerPixel, bool array, bool neutralTattoo = false) {
        Tex t;
        D3D12_HEAP_PROPERTIES heap{D3D12_HEAP_TYPE_DEFAULT};
        D3D12_RESOURCE_DESC desc{dim, 0, w, h, UINT16(depth), 1, fmt, {1, 0}, D3D12_TEXTURE_LAYOUT_UNKNOWN, D3D12_RESOURCE_FLAG_NONE};
        device->CreateCommittedResource(&heap, D3D12_HEAP_FLAG_NONE, &desc, D3D12_RESOURCE_STATE_COPY_DEST, nullptr, IID_PPV_ARGS(&t.res));
        D3D12_PLACED_SUBRESOURCE_FOOTPRINT foot{};
        UINT rows{};
        UINT64 rowBytes{}, total{};
        device->GetCopyableFootprints(&desc, 0, 1, 0, &foot, &rows, &rowBytes, &total);
        Buf up = MakeUpload(device.Get(), total);
        for (UINT64 i = 0; i < total; ++i) up.cpu[i] = neutralTattoo ? uint8_t(i % 4 == 3 ? 128 : 0) : uint8_t(rng());  // neutral tattoo: black, alpha 128 (weight 1/255)
        (void)bytesPerPixel;
        allocator->Reset();
        list->Reset(allocator.Get(), nullptr);
        D3D12_TEXTURE_COPY_LOCATION dst{t.res.Get(), D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX, {}}, src{up.res.Get(), D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT, {}};
        src.PlacedFootprint = foot;
        list->CopyTextureRegion(&dst, 0, 0, 0, &src, nullptr);
        D3D12_RESOURCE_BARRIER bar{D3D12_RESOURCE_BARRIER_TYPE_TRANSITION, D3D12_RESOURCE_BARRIER_FLAG_NONE, {t.res.Get(), 0, D3D12_RESOURCE_STATE_COPY_DEST, D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE}};
        list->ResourceBarrier(1, &bar);
        list->Close();
        submit();
        t.srv.Format = fmt;
        t.srv.Shader4ComponentMapping = D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;
        if (dim == D3D12_RESOURCE_DIMENSION_TEXTURE3D) { t.srv.ViewDimension = D3D12_SRV_DIMENSION_TEXTURE3D; t.srv.Texture3D = {0, 1, 0.f}; }
        else if (array) { t.srv.ViewDimension = D3D12_SRV_DIMENSION_TEXTURE2DARRAY; t.srv.Texture2DArray = {0, 1, 0, 1, 0, 0.f}; }
        else { t.srv.ViewDimension = D3D12_SRV_DIMENSION_TEXTURE2D; t.srv.Texture2D = {0, 1, 0, 0.f}; }
        return t;
    };
    std::map<std::pair<UINT, UINT>, Tex> textures;  // (space, register)
    const std::pair<UINT, UINT> plain[] = {{0u, 7u}, {0u, 8u}, {1u, 0u}, {1u, 10u}, {1u, 11u}};
    for (const auto& key : plain)
        textures[key] = makeTex(D3D12_RESOURCE_DIMENSION_TEXTURE2D, 64, 64, 1, DXGI_FORMAT_R8G8B8A8_UNORM, 4, false);
    textures[{0, 7}] = makeTex(D3D12_RESOURCE_DIMENSION_TEXTURE2D, 64, 64, 1, DXGI_FORMAT_R8G8B8A8_UNORM, 4, false, true);  // t7, the tattoo: neutral, so a positive weight changes nothing but the damage
    textures[{0, 2}] = makeTex(D3D12_RESOURCE_DIMENSION_TEXTURE2D, 64, 64, 1, DXGI_FORMAT_R8_UNORM, 1, true);
    textures[{1, 9}] = makeTex(D3D12_RESOURCE_DIMENSION_TEXTURE3D, 16, 16, 17, DXGI_FORMAT_R8G8B8A8_UNORM, 4, false);

    // descriptor heaps following the game's tables, one constant buffer per (space, register)
    std::map<std::pair<UINT, UINT>, Buf> cbuffers;
    UINT slots = 0;
    for (UINT p = 1; p < 3; ++p) for (UINT r = 0; r < rd.pParameters[p].DescriptorTable.NumDescriptorRanges; ++r)
        slots += rd.pParameters[p].DescriptorTable.pDescriptorRanges[r].NumDescriptors;
    D3D12_DESCRIPTOR_HEAP_DESC hd{D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV, slots, D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE, 0};
    ComPtr<ID3D12DescriptorHeap> views, samplers;
    device->CreateDescriptorHeap(&hd, IID_PPV_ARGS(&views));
    D3D12_DESCRIPTOR_HEAP_DESC sd{D3D12_DESCRIPTOR_HEAP_TYPE_SAMPLER, kSamplers, D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE, 0};
    device->CreateDescriptorHeap(&sd, IID_PPV_ARGS(&samplers));
    const UINT viewStep = device->GetDescriptorHandleIncrementSize(D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV);
    const UINT sampStep = device->GetDescriptorHandleIncrementSize(D3D12_DESCRIPTOR_HEAP_TYPE_SAMPLER);
    for (UINT i = 0; i < kSamplers; ++i) {
        D3D12_SAMPLER_DESC s{};
        s.Filter = (i & 1) ? D3D12_FILTER_MIN_MAG_MIP_LINEAR : D3D12_FILTER_MIN_MAG_MIP_POINT;
        s.AddressU = s.AddressV = s.AddressW = (i & 2) ? D3D12_TEXTURE_ADDRESS_MODE_CLAMP : D3D12_TEXTURE_ADDRESS_MODE_WRAP;
        s.MaxLOD = D3D12_FLOAT32_MAX;
        s.ComparisonFunc = D3D12_COMPARISON_FUNC_ALWAYS;
        D3D12_CPU_DESCRIPTOR_HANDLE h = samplers->GetCPUDescriptorHandleForHeapStart();
        h.ptr += SIZE_T(i) * sampStep;
        device->CreateSampler(&s, h);
    }
    UINT tableStart[3]{}, cursor = 0;
    for (UINT p = 1; p < 3; ++p) {
        tableStart[p] = cursor;
        const auto& table = rd.pParameters[p].DescriptorTable;
        UINT offset = 0;
        for (UINT r = 0; r < table.NumDescriptorRanges; ++r) {
            const auto& range = table.pDescriptorRanges[r];
            if (range.OffsetInDescriptorsFromTableStart != D3D12_DESCRIPTOR_RANGE_OFFSET_APPEND) offset = range.OffsetInDescriptorsFromTableStart;
            for (UINT i = 0; i < range.NumDescriptors; ++i, ++offset) {
                D3D12_CPU_DESCRIPTOR_HANDLE h = views->GetCPUDescriptorHandleForHeapStart();
                h.ptr += SIZE_T(tableStart[p] + offset) * viewStep;
                const std::pair<UINT, UINT> key{range.RegisterSpace, range.BaseShaderRegister + i};
                if (range.RangeType == D3D12_DESCRIPTOR_RANGE_TYPE_CBV) {
                    cbuffers[key] = MakeUpload(device.Get(), 4096);
                    D3D12_CONSTANT_BUFFER_VIEW_DESC v{cbuffers[key].res->GetGPUVirtualAddress(), 4096};
                    device->CreateConstantBufferView(&v, h);
                } else if (range.RangeType == D3D12_DESCRIPTOR_RANGE_TYPE_SRV) {
                    auto it = textures.find(key);
                    if (it == textures.end()) { std::printf("FAIL no texture for t%u space%u\n", key.second, key.first); return 16; }
                    device->CreateShaderResourceView(it->second.res.Get(), &it->second.srv, h);
                }
            }
        }
        cursor = tableStart[p] + offset;
    }
    std::printf("root signature: tables of %u and %u descriptors, %zu constant buffers\n", tableStart[2] - tableStart[1], cursor - tableStart[2], cbuffers.size());

    // render target sets: [0] native, [1] probe
    ComPtr<ID3D12Resource> targets[2][5];
    ComPtr<ID3D12DescriptorHeap> rtvHeap;
    D3D12_DESCRIPTOR_HEAP_DESC rd2{D3D12_DESCRIPTOR_HEAP_TYPE_RTV, 10, D3D12_DESCRIPTOR_HEAP_FLAG_NONE, 0};
    device->CreateDescriptorHeap(&rd2, IID_PPV_ARGS(&rtvHeap));
    const UINT rtvStep = device->GetDescriptorHandleIncrementSize(D3D12_DESCRIPTOR_HEAP_TYPE_RTV);
    D3D12_HEAP_PROPERTIES defHeap{D3D12_HEAP_TYPE_DEFAULT};
    const DXGI_FORMAT formats[5] = {DXGI_FORMAT_B8G8R8A8_UNORM, DXGI_FORMAT_B8G8R8A8_UNORM, DXGI_FORMAT_B8G8R8A8_UNORM, DXGI_FORMAT_B8G8R8A8_UNORM, DXGI_FORMAT_R16G16_FLOAT};
    for (int s = 0; s < 2; ++s) for (int k = 0; k < 5; ++k) {
        D3D12_RESOURCE_DESC desc{D3D12_RESOURCE_DIMENSION_TEXTURE2D, 0, kSize, kSize, 1, 1, formats[k], {1, 0}, D3D12_TEXTURE_LAYOUT_UNKNOWN, D3D12_RESOURCE_FLAG_ALLOW_RENDER_TARGET};
        device->CreateCommittedResource(&defHeap, D3D12_HEAP_FLAG_NONE, &desc, D3D12_RESOURCE_STATE_RENDER_TARGET, nullptr, IID_PPV_ARGS(&targets[s][k]));
        D3D12_CPU_DESCRIPTOR_HANDLE h = rtvHeap->GetCPUDescriptorHandleForHeapStart();
        h.ptr += SIZE_T(s * 5 + k) * rtvStep;
        device->CreateRenderTargetView(targets[s][k].Get(), nullptr, h);
    }
    D3D12_HEAP_PROPERTIES backHeap{D3D12_HEAP_TYPE_READBACK};
    D3D12_RESOURCE_DESC backDesc{D3D12_RESOURCE_DIMENSION_BUFFER, 0, UINT64(kSize) * kSize * 4 * 10, 1, 1, 1, DXGI_FORMAT_UNKNOWN, {1, 0}, D3D12_TEXTURE_LAYOUT_ROW_MAJOR, D3D12_RESOURCE_FLAG_NONE};
    ComPtr<ID3D12Resource> readback;
    device->CreateCommittedResource(&backHeap, D3D12_HEAP_FLAG_NONE, &backDesc, D3D12_RESOURCE_STATE_COPY_DEST, nullptr, IID_PPV_ARGS(&readback));

    auto fillCase = [&](UINT n) {
        std::mt19937 local(2000 + n);
        auto lr = [&](float lo, float hi) { return lo + (hi - lo) * (float(local() & 0xFFFFFF) / float(0x1000000)); };
        // the last kDegenerate cases: damage and the relief on, tangent and bitangent of length 0, one normal for the four corners: the game's own shader gives NaN where
        // the relief gradient is 1 or more (normalize of a zero vector), the avatar's function must give back that normal, finite
        const bool degenerate = n >= kCases;
        const bool damage = degenerate || (n & 1), damageBump = degenerate || (n & 2), bloodRot = n & 4, negZ = n & 8, negW = n & 16, zeroWeight = (n & 32) && !degenerate;
        const bool smallZone = n & 64, bigStep = n & 128, farUv = n & 256, wholeRot = n & 512;
        // b3: sampler indices, b5: misc, b6: lighting, b7, b9: ped, b11, b12
        auto* b3 = reinterpret_cast<uint32_t*>(cbuffers[{0, 3}].cpu);
        for (int i = 0; i < 24; ++i) b3[i] = local() % kSamplers;
        auto* b5 = reinterpret_cast<float*>(cbuffers[{0, 5}].cpu);
        auto* b6 = reinterpret_cast<float*>(cbuffers[{0, 6}].cpu);
        auto* b7 = reinterpret_cast<float*>(cbuffers[{0, 7}].cpu);
        auto* b9 = reinterpret_cast<float*>(cbuffers[{0, 9}].cpu);
        auto* b11 = reinterpret_cast<float*>(cbuffers[{1, 11}].cpu);
        auto* b12 = reinterpret_cast<float*>(cbuffers[{1, 12}].cpu);
        for (int i = 0; i < 1024; ++i) { b5[i] = lr(0.0f, 1.0f); b6[i] = lr(0.0f, 1.0f); b7[i] = lr(0.0f, 1.0f); b9[i] = lr(0.0f, 1.0f); }
        for (int i = 0; i < 16; ++i) { b11[i] = lr(0.2f, 1.5f); b12[i] = lr(0.0f, 1.5f); }
        auto u32 = [](float* base, int index) { return reinterpret_cast<uint32_t*>(base) + index; };
        // no fade: the native shader drops nothing (every cell of the stipple at 1, the blue-noise mode off)
        for (int i = 0; i < 4; ++i) b5[i] = 1.0f;
        *u32(b5, 22 * 4 + 2) = local() & 0x3FFFFu;
        b5[15 * 4 + 0] = kSize; b5[15 * 4 + 1] = kSize;
        // ped shared: the damage weight is NEGATIVE with damage on (the native shader's tattoo is off then); detail, wetness and the scale are off
        const float weight = lr(0.2f, 1.0f);  // a positive weight turns the tattoo on: the tattoo texture of this test is neutral (below)
        b9[16 * 4 + 0] = damage ? ((local() & 1u) ? weight : -weight) : 0.0f;
        b9[16 * 4 + 1] = degenerate ? 1.5f : (damageBump ? ((local() & 1u) ? lr(0.2f, 1.5f) : -lr(0.2f, 1.5f)) : 0.0f);  // either sign: the shader only asks for != 0
        // the fraction that turns the blood is above 0.1: 0.5 and 0.125 turn it, 0 and 0.0625 do not
        b9[16 * 4 + 2] = (wholeRot ? 1.0f : 0.0f) + (bloodRot ? ((local() & 1u) ? 0.5f : 0.125f) : ((local() & 1u) ? 0.0625f : 0.0f));  // the integer part is the tattoo layout: it must not turn the blood
        b9[16 * 4 + 3] = lr(0.001f, 0.02f) + (bigStep ? 1.0f : 0.0f);
        b9[3 * 4 + 2] = 0.0f;
        b9[4 * 4 + 0] = 1.0f;
        // the interpolants of the four corners
        auto* corners = reinterpret_cast<float*>(cbuffers[{1, 14}].cpu);
        const float x[4] = {-1, 1, -1, 1}, y[4] = {1, 1, -1, -1};
        for (int c = 0; c < 4; ++c) {
            float* v = corners + c * 40;
            auto unit = [&](float* out) {
                float a = lr(-1, 1), b = lr(-1, 1), d = lr(-1, 1);
                const float len = std::sqrt(a * a + b * b + d * d) + 1e-4f;
                out[0] = a / len; out[1] = b / len; out[2] = d / len;
            };
            v[0] = x[c]; v[1] = y[c]; v[2] = 0.5f; v[3] = 1.0f;
            v[4] = lr(0, 1); v[5] = lr(0, 1); v[6] = 0.0f; v[7] = lr(0.5f, 1.5f);   // uv, wet (off), tattoo scale
            unit(v + 8); v[11] = lr(-0.5f, 0.5f);                                    // normal, tattoo offset
            if (degenerate) { v[8] = kDegenerateNormal[0]; v[9] = kDegenerateNormal[1]; v[10] = kDegenerateNormal[2]; }
            v[12] = lr(0, 1); v[13] = lr(0, 1); v[14] = lr(0, 1); v[15] = lr(0.3f, 1.0f);
            v[16] = lr(-1, 1); v[17] = lr(-1, 1); v[18] = lr(-1, 1); v[19] = 0;
            unit(v + 20); v[23] = 0; unit(v + 24); v[27] = 0;                        // tangent, bitangent
            if (degenerate) for (int idx = 20; idx < 28; ++idx) v[idx] = 0.0f;
            v[28] = farUv ? lr(-3, 6) : lr(0, 3); v[29] = farUv ? lr(-3, 6) : lr(0, 3);  // damage uv (the shader takes the fraction)
            const float zone = smallZone ? lr(0.01f, 0.12f) : lr(0.16f, 0.5f);       // the native shader tells a big zone from a small one at 0.15
            // a ped without wounds still has its damage zones: the weight of the ped alone must switch the block off (half of the cases without damage keep the zone)
            const bool zeroZone = zeroWeight && (smallZone || c == 1);  // all four corners (a zone weight of 0 all over with the ped's weight on) or only one
            v[30] = damage ? (zeroZone ? 0.0f : (negZ ? -zone : zone)) : (damageBump ? (negZ ? -zone : zone) : 0.0f);
            v[31] = negW ? -lr(0, 1) : lr(0, 1);
            v[32] = 0.0f; v[33] = 0.0f; v[34] = lr(0, 1); v[35] = 0;                  // colour terms: no rim, no bend towards the eye
            v[36] = lr(-200, 200); v[37] = lr(-200, 200); v[38] = lr(0, 1); v[39] = lr(0.5f, 2.0f);
        }
    };

    UINT64 mismatchPixels[5]{}, worstBytes[5]{}, oneStep[5]{}, degenerateWrong = 0;
    UINT casesWithDifference = 0;
    for (UINT n = 0; n < kCases + kDegenerate; ++n) {
        fillCase(n);
        allocator->Reset();
        list->Reset(allocator.Get(), nullptr);
        ID3D12DescriptorHeap* heaps[] = {views.Get(), samplers.Get()};
        list->SetDescriptorHeaps(2, heaps);
        // each side is cleared to its own colour, so a draw that covers nothing cannot look like two equal results
        const float clearNative[4] = {0.25f, 0.5f, 0.75f, 0.125f}, clearProbe[4] = {0.75f, 0.1f, 0.4f, 0.9f};
        for (int s = 0; s < 2; ++s) {
            D3D12_CPU_DESCRIPTOR_HANDLE rtv = rtvHeap->GetCPUDescriptorHandleForHeapStart();
            rtv.ptr += SIZE_T(s * 5) * rtvStep;
            for (int k = 0; k < 5; ++k) { D3D12_CPU_DESCRIPTOR_HANDLE h = rtv; h.ptr += SIZE_T(k) * rtvStep; list->ClearRenderTargetView(h, s == 0 ? clearNative : clearProbe, 0, nullptr); }
            list->SetGraphicsRootSignature(root.Get());
            D3D12_GPU_DESCRIPTOR_HANDLE g0 = samplers->GetGPUDescriptorHandleForHeapStart();
            D3D12_GPU_DESCRIPTOR_HANDLE g1 = views->GetGPUDescriptorHandleForHeapStart(), g2 = g1;
            g1.ptr += UINT64(tableStart[1]) * viewStep;
            g2.ptr += UINT64(tableStart[2]) * viewStep;
            list->SetGraphicsRootDescriptorTable(0, g0);
            list->SetGraphicsRootDescriptorTable(1, g1);
            list->SetGraphicsRootDescriptorTable(2, g2);
            list->OMSetRenderTargets(5, &rtv, TRUE, nullptr);
            D3D12_VIEWPORT vp{0, 0, float(kSize), float(kSize), 0, 1};
            D3D12_RECT sc{0, 0, LONG(kSize), LONG(kSize)};
            list->RSSetViewports(1, &vp);
            list->RSSetScissorRects(1, &sc);
            list->IASetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
            list->SetPipelineState(s == 0 ? psoNative.Get() : psoProbe.Get());
            list->DrawInstanced(6, 1, 0, 0);
        }
        ID3D12Resource* all[10];
        for (int s = 0; s < 2; ++s) for (int k = 0; k < 5; ++k) all[s * 5 + k] = targets[s][k].Get();
        D3D12_RESOURCE_BARRIER to[10], back[10];
        for (int i = 0; i < 10; ++i) {
            to[i] = {D3D12_RESOURCE_BARRIER_TYPE_TRANSITION, D3D12_RESOURCE_BARRIER_FLAG_NONE, {all[i], D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES, D3D12_RESOURCE_STATE_RENDER_TARGET, D3D12_RESOURCE_STATE_COPY_SOURCE}};
            back[i] = to[i];
            std::swap(back[i].Transition.StateBefore, back[i].Transition.StateAfter);
        }
        list->ResourceBarrier(10, to);
        for (int i = 0; i < 10; ++i) {
            D3D12_TEXTURE_COPY_LOCATION dst{readback.Get(), D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT, {}}, src{all[i], D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX, {}};
            dst.PlacedFootprint = {UINT64(i) * kSize * kSize * 4, {formats[i % 5], kSize, kSize, 1, kSize * 4}};
            list->CopyTextureRegion(&dst, 0, 0, 0, &src, nullptr);
        }
        list->ResourceBarrier(10, back);
        list->Close();
        submit();
        void* mapped{};
        readback->Map(0, nullptr, &mapped);
        const auto* bytes = static_cast<const uint8_t*>(mapped);
        bool different = false;
        if (n >= kCases) {  // degenerate case: only the probe is judged, its normal must be the one that came in (finite, unit), at every pixel
            auto decode = [](const uint8_t* texel, float* out) {
                const unsigned fine = texel[3];
                out[0] = float(texel[2]) + float((fine >> 5) & 7u) / 8.0f;
                out[1] = float(texel[1]) + float((fine >> 2) & 7u) / 8.0f;
                out[2] = float(texel[0]) + float(fine & 3u) / 4.0f;
            };
            const uint8_t* probeNormal = bytes + UINT64(5 + 1) * kSize * kSize * 4;
            for (UINT px = 0; px < kSize * kSize; ++px) {
                float got[3];
                decode(probeNormal + px * 4, got);
                // what the game's encoding gives that normal: the whole part goes to an 8-bit UNORM target as whole / 256 (a byte of whole * 255 / 256), the fraction to the alpha byte
                float want[3];
                for (int axis = 0; axis < 3; ++axis) {
                    const float scaled = kDegenerateNormal[axis] * 128.0f + 128.0f, whole = std::floor(scaled), steps = axis == 2 ? 4.0f : 8.0f;
                    want[axis] = std::floor(whole / 256.0f * 255.0f + 0.5f) + std::floor((scaled - whole) * steps) / steps;
                }
                const bool bad = std::fabs(got[0] - want[0]) > 0.3f || std::fabs(got[1] - want[1]) > 0.3f || std::fabs(got[2] - want[2]) > 0.6f;
                if (bad) {
                    ++degenerateWrong;
                    if (!different) std::printf("degenerate case %u pixel (%u,%u): probe normal %.2f %.2f %.2f\n", n, px % kSize, px / kSize, got[0], got[1], got[2]);
                    different = true;
                }
            }
            readback->Unmap(0, nullptr);
            if (different) ++casesWithDifference;
            continue;
        }
        for (int k = 0; k < 2; ++k) {
            const uint8_t* nat = bytes + UINT64(k) * kSize * kSize * 4;
            const uint8_t* rep = bytes + UINT64(5 + k) * kSize * kSize * 4;
            // The two shaders are the same algebra written in a different order, so a value a hair under a quantisation step in one can sit a
            // hair over it in the other. That is one step of the finest packing, not a different result: the albedo may differ by one
            // level, and the normal (8.3/8.3/8.2 bits) is compared decoded, within one of its fine steps.
            auto decodeNormal = [](const uint8_t* p, float* out) {
                const unsigned w = p[3];
                out[0] = float(p[2]) + float((w >> 5) & 7u) / 8.0f;  // memory order is B, G, R, A: the components are R, G, B, A
                out[1] = float(p[1]) + float((w >> 2) & 7u) / 8.0f;
                out[2] = float(p[0]) + float(w & 3u) / 4.0f;
            };
            for (UINT px = 0; px < kSize * kSize; ++px) {
                unsigned worst = 0;
                if (k == 1) {
                    float da[3], db[3];
                    decodeNormal(nat + px * 4, da);
                    decodeNormal(rep + px * 4, db);
                    if (std::fabs(da[0] - db[0]) > 0.13f || std::fabs(da[1] - db[1]) > 0.13f || std::fabs(da[2] - db[2]) > 0.26f) worst = 2u;
                    else if (da[0] != db[0] || da[1] != db[1] || da[2] != db[2]) ++oneStep[1];
                } else {
                    for (int c = 0; c < 3; ++c) worst = (std::max)(worst, unsigned(std::abs(int(nat[px * 4 + c]) - int(rep[px * 4 + c]))));
                    if (worst <= 1u) { oneStep[k] += worst; worst = 0; }  // one level of an 8-bit target: a value a hair either side of a step
                }
                if (worst) {
                    ++mismatchPixels[k];
                    worstBytes[k] = (std::max<UINT64>)(worstBytes[k], worst);
                    if (!different) {
                        different = true;
                        std::printf("case %u target %d pixel (%u,%u): native", n, k, px % kSize, px / kSize);
                        for (int c = 0; c < 4; ++c) std::printf(" %u", nat[px * 4 + c]);
                        std::printf(" probe");
                        for (int c = 0; c < 4; ++c) std::printf(" %u", rep[px * 4 + c]);
                        std::printf("\n");
                    }
                }
            }
        }
        readback->Unmap(0, nullptr);
        if (different) ++casesWithDifference;
    }
    std::printf("wounds differential: %u cases of %ux%u pixels, %u with a difference\n", kCases, kSize, kSize, casesWithDifference);
    bool fail = false;
    for (int k = 0; k < 2; ++k) {
        std::printf("  target %d: %llu pixels differ, largest difference %llu (%llu components one level apart)\n", k, mismatchPixels[k],
                    worstBytes[k], oneStep[k]);
        if (mismatchPixels[k]) fail = true;
    }
    std::printf("  degenerate tangent frame: %llu pixels without the normal that came in\n", degenerateWrong);
    if (degenerateWrong) fail = true;
    std::puts(fail ? "FAIL wounds differential" : "PASS wounds differential: the colour and the normal (decoded) within one quantisation step of the game's own shader, in every case");
    return fail ? 20 : 0;
}
