// Standalone D3D12 regression. All CPU readback and synchronization stay in this test.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <dxgi1_6.h>
#include <d3dcompiler.h>
#include <array>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <cstdlib>
#include <fstream>
#include <stdexcept>
#include <vector>
#include "vtoon_constants.hpp"
#include "vtoon_pipeline.hpp"

using Microsoft::WRL::ComPtr;
using namespace vtoon_dx12;

namespace {
constexpr UINT kSide = 4;
constexpr UINT kStride = D3D12_TEXTURE_DATA_PITCH_ALIGNMENT;
constexpr UINT kImageBytes = kStride * kSide;
constexpr UINT kTableCount = 5;
enum Surface : UINT {
    Atlas, Lookup, Depth, Albedo, Normal, Specular, Occlusion, Mask,
    Lit, Shade, Other, Hair, Lenses, StandardNormal, StandardMask, Count
};

void Check(HRESULT result, const char* operation) {
    if (FAILED(result)) {
        std::fprintf(stderr, "%s: 0x%08lX\n", operation, result);
        throw std::runtime_error("Direct3D call failed");
    }
}
#define VERIFY_DX(call) Check((call), #call)

void Expect(float actual, float expected, const char* label, float tolerance = 0.001f) {
    if (!std::isfinite(actual) || std::abs(actual - expected) > tolerance) {
        std::fprintf(stderr, "%s: expected %.5f, got %.5f\n", label, expected, actual);
        throw std::runtime_error("pixel mismatch");
    }
}

struct Test {
    ComPtr<ID3D12Device> device;
    ComPtr<ID3D12CommandQueue> queue;
    ComPtr<ID3D12CommandAllocator> allocator;
    ComPtr<ID3D12GraphicsCommandList> list;
    ComPtr<ID3D12RootSignature> root;
    ComPtr<ID3D12DescriptorHeap> views, targets;
    ComPtr<ID3D12Resource> images[Count], readback;
    ComPtr<ID3D12PipelineState> pipelines[static_cast<UINT>(Pass::Count)];
    std::vector<ComPtr<ID3D12Resource>> uploads;
    UINT viewStep{}, targetStep{};

    D3D12_CPU_DESCRIPTOR_HANDLE Target(UINT index) const {
        auto handle = targets->GetCPUDescriptorHandleForHeapStart();
        handle.ptr += SIZE_T(index) * targetStep;
        return handle;
    }

    D3D12_CPU_DESCRIPTOR_HANDLE View(UINT table, UINT offset) const {
        auto handle = views->GetCPUDescriptorHandleForHeapStart();
        handle.ptr += SIZE_T(kTableSize * table + offset) * viewStep;
        return handle;
    }

    void Initialize(bool hardware) {
        ComPtr<IDXGIFactory4> factory;
        VERIFY_DX(CreateDXGIFactory1(IID_PPV_ARGS(&factory)));
        ComPtr<IDXGIAdapter1> adapter;
        if (hardware) {
            VERIFY_DX(factory->EnumAdapters1(0, &adapter));
        } else {
            VERIFY_DX(factory->EnumWarpAdapter(IID_PPV_ARGS(&adapter)));
        }
        DXGI_ADAPTER_DESC1 info{};
        VERIFY_DX(adapter->GetDesc1(&info));
        if (hardware && (info.Flags & DXGI_ADAPTER_FLAG_SOFTWARE))
            throw std::runtime_error("expected hardware adapter");
        std::printf("D3D12 adapter: %ls\n", info.Description);
        VERIFY_DX(D3D12CreateDevice(adapter.Get(), D3D_FEATURE_LEVEL_11_0, IID_PPV_ARGS(&device)));
        D3D12_COMMAND_QUEUE_DESC command{};
        VERIFY_DX(device->CreateCommandQueue(&command, IID_PPV_ARGS(&queue)));
        VERIFY_DX(device->CreateCommandAllocator(command.Type, IID_PPV_ARGS(&allocator)));
        VERIFY_DX(device->CreateCommandList(0, command.Type, allocator.Get(), nullptr, IID_PPV_ARGS(&list)));
        VERIFY_DX(CreateRoot(device.Get(), &root));

        D3D12_DESCRIPTOR_HEAP_DESC heap{D3D12_DESCRIPTOR_HEAP_TYPE_RTV, Count};
        VERIFY_DX(device->CreateDescriptorHeap(&heap, IID_PPV_ARGS(&targets)));
        targetStep = device->GetDescriptorHandleIncrementSize(heap.Type);
        heap = {D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV, kTableSize * kTableCount,
                D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE};
        VERIFY_DX(device->CreateDescriptorHeap(&heap, IID_PPV_ARGS(&views)));
        viewStep = device->GetDescriptorHandleIncrementSize(heap.Type);

        D3D12_VIEWPORT viewport{0, 0, kSide, kSide, 0, 1};
        D3D12_RECT rect{0, 0, kSide, kSide};
        list->RSSetViewports(1, &viewport);
        list->RSSetScissorRects(1, &rect);
        list->IASetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
    }

    void Pipeline(Pass pass, const wchar_t* vertexPath, const wchar_t* pixelPath) {
        std::printf("PSO: %ls\n", pixelPath);
        ComPtr<ID3DBlob> vertex, pixel;
        VERIFY_DX(D3DReadFileToBlob(vertexPath, &vertex));
        VERIFY_DX(D3DReadFileToBlob(pixelPath, &pixel));
        D3D12_GRAPHICS_PIPELINE_STATE_DESC desc{};
        desc.VS = {vertex->GetBufferPointer(), vertex->GetBufferSize()};
        desc.SampleMask = UINT_MAX;
        desc.RasterizerState.FillMode = D3D12_FILL_MODE_SOLID;
        desc.RasterizerState.CullMode = D3D12_CULL_MODE_NONE;
        desc.RasterizerState.DepthClipEnable = TRUE;
        desc.PrimitiveTopologyType = D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE;
        desc.NumRenderTargets = pass == Pass::Cutout || pass == Pass::Standard ? 4 : 1;
        for (UINT idx = 0; idx < desc.NumRenderTargets; ++idx) desc.RTVFormats[idx] = kMaskFormat;
        desc.SampleDesc.Count = 1;
        VERIFY_DX(CreatePipeline(device.Get(), root.Get(), pass, desc,
                                 {pixel->GetBufferPointer(), pixel->GetBufferSize()},
                                 &pipelines[static_cast<UINT>(pass)]));
    }

    ComPtr<ID3D12Resource> Allocate(D3D12_HEAP_TYPE type, const D3D12_RESOURCE_DESC& desc,
                                   D3D12_RESOURCE_STATES state) {
        D3D12_HEAP_PROPERTIES heap{type};
        heap.CreationNodeMask = heap.VisibleNodeMask = 1;
        ComPtr<ID3D12Resource> resource;
        VERIFY_DX(device->CreateCommittedResource(&heap, D3D12_HEAP_FLAG_NONE, &desc, state,
                                                  nullptr, IID_PPV_ARGS(&resource)));
        return resource;
    }

    ComPtr<ID3D12Resource> Buffer(UINT bytes, D3D12_HEAP_TYPE type) {
        D3D12_RESOURCE_DESC desc{D3D12_RESOURCE_DIMENSION_BUFFER, 0, bytes, 1, 1, 1,
                                 DXGI_FORMAT_UNKNOWN, {1, 0}, D3D12_TEXTURE_LAYOUT_ROW_MAJOR};
        return Allocate(type, desc, type == D3D12_HEAP_TYPE_UPLOAD ? D3D12_RESOURCE_STATE_GENERIC_READ
                                                                   : D3D12_RESOURCE_STATE_COPY_DEST);
    }

    void Transition(UINT index, D3D12_RESOURCE_STATES before, D3D12_RESOURCE_STATES after) {
        D3D12_RESOURCE_BARRIER barrier{};
        barrier.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
        barrier.Transition = {images[index].Get(), 0, before, after};
        list->ResourceBarrier(1, &barrier);
    }

    void Clear(UINT index, Row color, const D3D12_RECT* rect = nullptr) {
        const float values[] = {color.red, color.green, color.blue, color.alpha};
        list->ClearRenderTargetView(Target(index), values, rect ? 1 : 0, rect);
    }

    void PrepareImages() {
        readback = Buffer(Count * kImageBytes, D3D12_HEAP_TYPE_READBACK);
        for (UINT idx = 0; idx <= Lenses; ++idx) {
            D3D12_RESOURCE_DESC desc{D3D12_RESOURCE_DIMENSION_TEXTURE2D, 0, kSide, kSide, 1, 1,
                                     kMaskFormat, {1, 0}, D3D12_TEXTURE_LAYOUT_UNKNOWN,
                                     D3D12_RESOURCE_FLAG_ALLOW_RENDER_TARGET};
            images[idx] = Allocate(D3D12_HEAP_TYPE_DEFAULT, desc, D3D12_RESOURCE_STATE_RENDER_TARGET);
            device->CreateRenderTargetView(images[idx].Get(), nullptr, Target(idx));
            Clear(idx, {});
        }
        // Columns: opaque, quarter-alpha hair, transparent, opaque tinted material.
        D3D12_RECT hairColumn{1, 0, 2, 4}, emptyColumn{2, 0, 3, 4}, tintColumn{3, 0, 4, 4};
        D3D12_RECT occluder{0, 1, 1, 2};
        Clear(Atlas, {0.8f, 0.4f, 0.2f, 1});
        Clear(Atlas, {0.8f, 0.4f, 0.2f, 0.25f}, &hairColumn);
        Clear(Atlas, {}, &emptyColumn);
        Clear(Lookup, {0, 1, 1, 0});
        Clear(Lookup, {5.f / 15, 1, 1, 0}, &hairColumn);
        Clear(Lookup, {3.f / 15, 1, 1, 0}, &tintColumn);
        Clear(Depth, {0.75f, 0, 0, 0});
        Clear(Depth, {0.9f, 0, 0, 0}, &occluder);
        Clear(Hair, {0, 0, 1, 1});
        Clear(Lenses, {0, 0, 1, 1});
        // Shinano ER shares one transparent draw between hair and lenses.
        D3D12_RECT lens{3, 3, 4, 4};
        Clear(Atlas, {0.8f, 0.4f, 0.2f, 0.25f}, &lens);
        Clear(Lookup, {1, 1, 1, 0}, &lens);
        for (UINT idx = Atlas; idx <= Depth; ++idx)
            Transition(idx, D3D12_RESOURCE_STATE_RENDER_TARGET, D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE);
    }

    template<class Data>
    void Constants(UINT table, UINT slot, const Data& value) {
        constexpr UINT bytes = (sizeof(Data) + 255u) & ~255u;
        auto resource = Buffer(bytes, D3D12_HEAP_TYPE_UPLOAD);
        void* mapped{};
        D3D12_RANGE empty{};
        VERIFY_DX(resource->Map(0, &empty, &mapped));
        std::memcpy(mapped, &value, sizeof(Data));
        resource->Unmap(0, nullptr);
        D3D12_CONSTANT_BUFFER_VIEW_DESC desc{resource->GetGPUVirtualAddress(), bytes};
        device->CreateConstantBufferView(&desc, View(table, slot));
        uploads.push_back(resource);
    }

    void Texture(UINT table, UINT slot, UINT index) {
        device->CreateShaderResourceView(images[index].Get(), nullptr, View(table, kBufferCount + slot));
    }

    void Bindings(UINT table, bool overlay, bool reverseSun = false, float identity = 2) {
        for (UINT slot = 0; slot < kBufferCount; ++slot) device->CreateConstantBufferView(nullptr, View(table, slot));
        for (UINT slot = 0; slot < kTextureCount; ++slot) {
            D3D12_SHADER_RESOURCE_VIEW_DESC desc{};
            desc.Shader4ComponentMapping = D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;
            desc.Format = slot == 11 ? DXGI_FORMAT_R32G32_UINT : DXGI_FORMAT_R32_FLOAT;
            desc.ViewDimension = D3D12_SRV_DIMENSION_TEXTURE2D;
            desc.Texture2D.MipLevels = 1;
            if (slot == 22 || slot == 24) {
                desc.ViewDimension = D3D12_SRV_DIMENSION_TEXTURE2DARRAY;
                desc.Texture2DArray.ArraySize = 1;
            }
            device->CreateShaderResourceView(nullptr, &desc, View(table, kBufferCount + slot));
        }

        // Synthetic engine constants in the shared HLSL's input layout.
        Row matrices[16]{}, misc[16]{}, lighting[50]{}, ped[6]{}, sun[14]{};
        matrices[15] = {0, -1, 1, 1};
        misc[11] = {1, 1, 1, 0};
        misc[13].blue = 1;
        lighting[44] = {0.5f, 0.5f, 0.5f, 0};
        ped[4].red = 1;
        sun[1].blue = reverseSun ? 1.f : -1.f;
        sun[3] = {1, 1, 1, 0};
        Constants(table, 1, matrices);
        Constants(table, 2, misc);
        Constants(table, 3, lighting);
        Constants(table, 9, DrawConstants{{2, 0.5f, 1, 0}, {0, 0, kSide, 1}});
        Constants(table, 10, Row{1, 0, 0, 0.5f});
        Constants(table, 11, sun);
        Constants(table, 12, Row{1, 1, 0, 0}); // Only hair, with Unity's plain alpha.
        Constants(table, 13, ped);
        GlobalConstants global{};
        global.globalParams0 = {1, 1, 0.25f, 1};
        global.globalParams1 = {1, 1, 1, 1};
        global.charParams = {identity, 1, 1, 0};
        global.extraParams = {overlay ? 1.f : 0.f, 0, 0, 0};
        for (auto& material : global.activeMaterials) {
            material.colorTint = {1, 1, 1, 1};
            material.shadowColor = {0.25f, 0.25f, 0.25f, 0.6f};
            material.shadow2ndColor = {0.25f, 0.25f, 0.25f, 0.05f};
            material.tuningA = {1, 0, 0, 1};
            material.tuningB = {0, 1, 0, 1};
        }
        global.activeMaterials[3].colorTint.red = 0.5f;
        global.activeMaterials[5].flagsMisc.red = 5;
        global.activeMaterials[15].flagsMisc.red = 7;
        Constants(table, 7, global);
        Texture(table, 17, Lookup);
        if (overlay) {
            for (UINT idx = 0; idx < 4; ++idx) Texture(table, 7 + idx, Albedo + idx);
            Texture(table, 12, Depth);
            Texture(table, 16, Mask);
        } else {
            Texture(table, 0, Atlas);
            Texture(table, 3, Atlas);
            Texture(table, 4, Atlas);
        }
    }

    void Draw(Pass pass, UINT table, UINT index, UINT count = 1) {
        auto handle = views->GetGPUDescriptorHandleForHeapStart();
        handle.ptr += UINT64(table) * kTableSize * viewStep;
        BindPass(list.Get(), root.Get(), pipelines[static_cast<UINT>(pass)].Get(), views.Get(), handle);
        auto target = Target(index);
        list->OMSetRenderTargets(count, &target, TRUE, nullptr);
        list->DrawInstanced(3, 1, 0, 0);
    }

    void Copy(UINT index, UINT destination, D3D12_RESOURCE_STATES before) {
        Transition(index, before, D3D12_RESOURCE_STATE_COPY_SOURCE);
        D3D12_TEXTURE_COPY_LOCATION source{images[index].Get(), D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX};
        D3D12_TEXTURE_COPY_LOCATION output{readback.Get(), D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT};
        output.PlacedFootprint = {UINT64(destination) * kImageBytes, {kMaskFormat, kSide, kSide, 1, kStride}};
        list->CopyTextureRegion(&output, 0, 0, 0, &source, nullptr);
    }

    void Render() {
        Pipeline(Pass::Cutout, L"test_cutout.cso", L"vtoon_cutout.cso");
        Pipeline(Pass::Standard, L"test_standard.cso", L"vtoon_standard.cso");
        Pipeline(Pass::Overlay, L"test_overlay.cso", L"vtoon_overlay.cso");
        Pipeline(Pass::Alpha, L"test_alpha.cso", L"vtoon_alpha.cso");
        PrepareImages();
        Bindings(0, false);
        Bindings(1, true);
        Bindings(2, true, true);
        Bindings(3, true, false, 3);
        Bindings(4, false);
        Constants(4, 12, Row{2, 1, 0, 0}); // Non-hair with the same atlas.

        Draw(Pass::Standard, 0, Albedo, 5);
        for (UINT index : {Normal, Mask}) {
            Copy(index, index == Mask ? StandardMask : StandardNormal, D3D12_RESOURCE_STATE_RENDER_TARGET);
            Transition(index, D3D12_RESOURCE_STATE_COPY_SOURCE, D3D12_RESOURCE_STATE_RENDER_TARGET);
        }
        for (UINT idx = Albedo; idx <= Mask; ++idx) Clear(idx, {});
        Draw(Pass::Cutout, 0, Albedo, 5);
        for (UINT idx = Albedo; idx <= Mask; ++idx)
            Transition(idx, D3D12_RESOURCE_STATE_RENDER_TARGET, D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE);
        Draw(Pass::Overlay, 1, Lit);
        Draw(Pass::Overlay, 2, Shade);
        Draw(Pass::Overlay, 3, Other);
        Draw(Pass::Alpha, 0, Hair);
        Draw(Pass::Alpha, 4, Lenses);
        for (UINT idx = Albedo; idx <= Lenses; ++idx)
            Copy(idx, idx, idx <= Mask ? D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE : D3D12_RESOURCE_STATE_RENDER_TARGET);
        Submit();
    }

    // Optional integration fixture: top mip of a 2D BC3 DDS exported from a Gen9 YTD.
    void ProbeAtlas(const char* path, int expected) {
        std::ifstream stream(path, std::ios::binary);
        UINT header[32]{};
        if (!stream.read(reinterpret_cast<char*>(header), sizeof(header)) ||
            header[0] != 0x20534444 || header[1] != 124 || header[21] != 0x35545844 ||
            header[28] != 0 || header[3] != header[4] || header[3] < 16 ||
            header[3] > D3D12_REQ_TEXTURE2D_U_OR_V_DIMENSION || header[3] % 4 != 0)
            throw std::runtime_error("expected square DXT5 DDS");
        const UINT size = header[3];
        std::vector<char> blocks(size_t(size) * size);
        if (!stream.read(blocks.data(), blocks.size())) throw std::runtime_error("truncated BC3 mip");
        Pipeline(Pass::Probe, L"test_cutout.cso", L"vtoon_probe.cso");
        PrepareImages();
        Bindings(0, false);
        D3D12_RESOURCE_DESC desc{D3D12_RESOURCE_DIMENSION_TEXTURE2D, 0, size, size, 1, 1,
                                 DXGI_FORMAT_BC3_UNORM, {1, 0}, D3D12_TEXTURE_LAYOUT_UNKNOWN};
        auto atlas = Allocate(D3D12_HEAP_TYPE_DEFAULT, desc, D3D12_RESOURCE_STATE_COPY_DEST);
        D3D12_PLACED_SUBRESOURCE_FOOTPRINT layout{};
        UINT rows{};
        UINT64 pitch{}, total{};
        device->GetCopyableFootprints(&desc, 0, 1, 0, &layout, &rows, &pitch, &total);
        if (pitch * rows != blocks.size()) throw std::runtime_error("BC3 layout mismatch");
        auto upload = Buffer(static_cast<UINT>(total), D3D12_HEAP_TYPE_UPLOAD);
        void* mapped{};
        D3D12_RANGE empty{};
        VERIFY_DX(upload->Map(0, &empty, &mapped));
        for (UINT idx = 0; idx < rows; ++idx)
            std::memcpy(static_cast<char*>(mapped) + idx * layout.Footprint.RowPitch, blocks.data() + idx * pitch, pitch);
        upload->Unmap(0, nullptr);
        D3D12_TEXTURE_COPY_LOCATION source{upload.Get(), D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT};
        source.PlacedFootprint = layout;
        D3D12_TEXTURE_COPY_LOCATION output{atlas.Get(), D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX};
        list->CopyTextureRegion(&output, 0, 0, 0, &source, nullptr);
        D3D12_RESOURCE_BARRIER barrier{};
        barrier.Transition = {atlas.Get(), 0, D3D12_RESOURCE_STATE_COPY_DEST, D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE};
        list->ResourceBarrier(1, &barrier);
        device->CreateShaderResourceView(atlas.Get(), nullptr, View(0, kBufferCount));
        Draw(Pass::Probe, 0, Lit);
        Copy(Lit, Lit, D3D12_RESOURCE_STATE_RENDER_TARGET);
        Submit();

        VERIFY_DX(readback->Map(0, nullptr, &mapped));
        Row pixel;
        std::memcpy(&pixel, static_cast<char*>(mapped) + Lit * kImageBytes, sizeof(pixel));
        readback->Unmap(0, &empty);
        std::printf("BC3 %ux%u  %s  VToon ID %.0f (expected %d)\n", size, size, path, pixel.red, expected);
        Expect(pixel.alpha, 1, "probe coverage");
        Expect(pixel.red, static_cast<float>(expected), "character ID");
    }

    void Submit() {
        VERIFY_DX(list->Close());

        ComPtr<ID3D12Fence> fence;
        VERIFY_DX(device->CreateFence(0, D3D12_FENCE_FLAG_NONE, IID_PPV_ARGS(&fence)));
        ID3D12CommandList* work[] = {list.Get()};
        queue->ExecuteCommandLists(1, work);
        VERIFY_DX(queue->Signal(fence.Get(), 1));
        VERIFY_DX(fence->SetEventOnCompletion(1, nullptr));
        VERIFY_DX(device->GetDeviceRemovedReason());
    }

    void Validate() {
        void* mapped{};
        VERIFY_DX(readback->Map(0, nullptr, &mapped));
        std::array<unsigned char, Count * kImageBytes> pixels;
        std::memcpy(pixels.data(), mapped, pixels.size());
        D3D12_RANGE empty{};
        readback->Unmap(0, &empty);
        auto sample = [&](UINT target, UINT column = 0, UINT line = 0) {
            Row value;
            std::memcpy(&value, pixels.data() + target * kImageBytes + line * kStride + column * sizeof(Row), sizeof(Row));
            return value;
        };

        Expect(sample(Albedo).red, 0.8f, "diffuse");
        Expect(sample(Albedo, 1).alpha, 0, "cutout");
        Expect(sample(Normal).blue, 1, "normal");
        Expect(sample(Specular).red, 0, "native specular");
        Expect(sample(Occlusion).alpha, 0.51f, "SSS");
        Expect(sample(Mask).red, 2, "id");
        Expect(sample(Mask).green, 0.75f, "depth");
        Expect(sample(Mask, 3).blue, 0.875f, "atlas U");
        Expect(sample(Mask, 3).alpha, 0.125f, "atlas V");
        Expect(sample(Mask, 1).red, 0, "cutout mask");
        Expect(sample(StandardNormal).red, 204.f / 255, "normal map");
        Expect(sample(StandardMask).red, 2.1f, "packed specular");
        std::puts("PASS G-buffer: albedo, normal, specular, AO, mask, cutout");

        const float lit = sample(Lit).red;
        const float shaded = sample(Shade).red;
        std::printf("Overlay red: lit=%.5f shadow=%.5f tinted=%.5f\n", lit, shaded, sample(Lit, 3).red);
        Expect(lit, 0.64f * (0.5f + 0.72f / 1.16f), "lit");
        Expect(shaded, 0.25f * lit, "toon shadow");
        Expect(sample(Lit, 3).red, 0.5f * lit, "LUT tint");
        Expect(sample(Lit, 1).red, 0, "untagged");
        Expect(sample(Lit, 0, 1).red, 0, "occluded");
        Expect(sample(Other).red, 0, "other character");
        std::puts("PASS deferred: cel shadow, material LUT, occlusion, character filter");

        Expect(sample(Hair).blue, 1, "non-hair rejection");
        Expect(sample(Hair, 1).red, 0.25f * 0.64f * 0.5f * 0.975f, "hair source");
        Expect(sample(Hair, 1).blue, 0.75f + 0.25f * 0.04f * 0.5f * 0.975f, "hair destination");
        Expect(sample(Hair, 1).alpha, 1, "preserve destination alpha");
        Expect(sample(Hair, 2).blue, 1, "transparent");
        Expect(sample(Hair, 3, 3).blue, 1, "lens excluded from hair");
        Expect(sample(Lenses, 1).blue, 1, "hair excluded from lens pass");
        Expect(sample(Lenses, 2).blue, 1, "empty lens");
        const auto glass = sample(Lenses, 3, 3);
        if (!(glass.red > 0 && glass.blue > 0 && glass.blue < 1))
            throw std::runtime_error("expected translucent lens");
        Expect(glass.alpha, 1, "preserve lens destination alpha");
        std::puts("PASS forward: hair and lens separation, straight hair alpha, translucent lens");
    }
};
} // namespace

int main(int argc, char** argv) {
    try {
        int index = 1;
        bool hardware = index < argc && std::strcmp(argv[index], "--hardware") == 0;
        if (hardware) ++index;
        Test test;
        if (index == argc) {
            test.Initialize(hardware);
            test.Render();
            test.Validate();
        } else if (argc - index == 3 && std::strcmp(argv[index], "--atlas") == 0) {
            char* tail{};
            const char* value = argv[index + 2];
            long expected = std::strtol(value, &tail, 10);
            if (value == tail || *tail || expected < 0 || expected > 31)
                throw std::runtime_error("expected VToon ID in 0..31");
            test.Initialize(hardware);
            test.ProbeAtlas(argv[index + 1], static_cast<int>(expected));
        } else {
            throw std::runtime_error("usage: vtoon_smoke [--hardware] [--atlas path.dds expected_id]");
        }
        return 0;
    } catch (const std::exception& error) {
        std::fprintf(stderr, "FAIL: %s\n", error.what());
        return 1;
    }
}
