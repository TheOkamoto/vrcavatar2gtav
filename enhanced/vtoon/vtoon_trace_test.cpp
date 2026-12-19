// Verify Direct3D dispatch, filtering and detach on a private, unsubmitted list.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <cstring>
#include <dxgi1_4.h>
#include "vtoon_live.hpp"

int main() {
    using namespace vtoon_live;
    using vtoon_gen9::Opacity;
    if (Opacity::ParseBoost(L"0.75 ; opacity") != 0.75f || Opacity::ParseBoost(L"0") != 0.f ||
        Opacity::ParseBoost(L"1.25") != 1.25f || Opacity::ParseBoost(L"-1") != 1.f ||
        Opacity::ParseBoost(L"nan") != 1.f || Opacity::ParseBoost(L"0.5bad") != 1.f) return 43;
    std::puts("PASS alpha_boost: zero, fractional, boosted and invalid values");
    ComPtr<IDXGIFactory4> factory;
    ComPtr<IDXGIAdapter> adapter;
    ComPtr<Device> device;
    ComPtr<ID3D12CommandAllocator> allocator;
    ComPtr<List> list;
    if (FAILED(CreateDXGIFactory1(IID_PPV_ARGS(&factory))) ||
        FAILED(factory->EnumWarpAdapter(IID_PPV_ARGS(&adapter))) ||
        FAILED(D3D12CreateDevice(adapter.Get(), D3D_FEATURE_LEVEL_11_0, IID_PPV_ARGS(&device))) ||
        FAILED(device->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT, IID_PPV_ARGS(&allocator))) ||
        FAILED(device->CreateCommandList(0, D3D12_COMMAND_LIST_TYPE_DIRECT, allocator.Get(), nullptr, IID_PPV_ARGS(&list))))
        return 1;
    {
        struct DepthStream {
            Field<D3D12_SHADER_BYTECODE> vs;
            Field<D3D12_DEPTH_STENCIL_DESC1> depth;
        } test{{D3D12_PIPELINE_STATE_SUBOBJECT_TYPE_VS,{"test",4}},
               {D3D12_PIPELINE_STATE_SUBOBJECT_TYPE_DEPTH_STENCIL1,{}}};
        test.depth.value.DepthEnable = TRUE;
        test.depth.value.DepthWriteMask = D3D12_DEPTH_WRITE_MASK_ALL;
        test.depth.value.DepthFunc = D3D12_COMPARISON_FUNC_GREATER_EQUAL;
        Graphics g{};
        if (!ReadGraphics({sizeof(test),&test},g) || !g.DepthStencilState.DepthEnable ||
            g.DepthStencilState.DepthFunc != D3D12_COMPARISON_FUNC_GREATER_EQUAL ||
            g.DepthStencilState.DepthWriteMask != D3D12_DEPTH_WRITE_MASK_ALL) return 44;
        test.depth.value.DepthBoundsTestEnable = TRUE;
        if (!ReadGraphics({sizeof(test),&test},g) || g.DepthStencilState.DepthFunc != 0) return 45;
        std::puts("PASS depth stream v1 and unsupported depth bounds");
    }
    struct Example {
        Field<D3D12_SHADER_BYTECODE> vertex;
        Field<D3D12_RT_FORMAT_ARRAY> colors;
        Field<DXGI_FORMAT> depth;
    } example{{D3D12_PIPELINE_STATE_SUBOBJECT_TYPE_VS, {"test", 4}},
              {D3D12_PIPELINE_STATE_SUBOBJECT_TYPE_RENDER_TARGET_FORMATS, {{DXGI_FORMAT_R8G8B8A8_UNORM}, 1}},
              {D3D12_PIPELINE_STATE_SUBOBJECT_TYPE_DEPTH_STENCIL_FORMAT, DXGI_FORMAT_D32_FLOAT}};
    Graphics parsed{};
    if (!ReadGraphics({sizeof(example), &example}, parsed) || parsed.NumRenderTargets != 1 ||
        parsed.RTVFormats[0] != DXGI_FORMAT_R8G8B8A8_UNORM || parsed.DSVFormat != DXGI_FORMAT_D32_FLOAT ||
        ReadGraphics({sizeof(example) - 1, &example}, parsed)) return 5;
    std::puts("PASS aligned stream and truncated input");
    geometry[geometryCount++] = {42651,72,995832};
    geometry[geometryCount++] = {57999,72,22920*72};
    geometry[geometryCount++] = {24768,72,350928};
    Pipeline p{};
    {
        D3D12_GRAPHICS_PIPELINE_STATE_DESC d{};
        auto& color = d.BlendState.RenderTarget[0];
        color.BlendEnable = TRUE;
        color.RenderTargetWriteMask = D3D12_COLOR_WRITE_ENABLE_ALL;
        color.SrcBlend = D3D12_BLEND_SRC_ALPHA;
        color.DestBlend = D3D12_BLEND_INV_SRC_ALPHA;
        d.DepthStencilState.DepthEnable = TRUE;
        d.DepthStencilState.DepthFunc = D3D12_COMPARISON_FUNC_GREATER_EQUAL;
        AlphaState snap{};
        snap.Read(d);
        if (!snap.depthTest || snap.depthWrite || snap.depthFunc != D3D12_COMPARISON_FUNC_GREATER_EQUAL ||
            snap.targets[4].dst != D3D12_BLEND_INV_SRC_ALPHA || !snap.targets[4].blend) return 41;
        d.BlendState.IndependentBlendEnable = TRUE;
        d.BlendState.RenderTarget[1].RenderTargetWriteMask = D3D12_COLOR_WRITE_ENABLE_RED;
        snap.Read(d);
        if (snap.targets[1].mask != D3D12_COLOR_WRITE_ENABLE_RED || snap.targets[4].blend ||
            snap.targets[0].src != D3D12_BLEND_SRC_ALPHA) return 42;
        std::puts("PASS alpha trace: shared and independent blend, depth and write masks");
    }
    p.count = 5;
    p.samples = 1;
    p.depth = DXGI_FORMAT_D32_FLOAT_S8X24_UINT;
    p.targets[4] = DXGI_FORMAT_R16G16_FLOAT;
    for (UINT i = 0; i < 4; ++i) p.targets[i] = DXGI_FORMAT_B8G8R8A8_UNORM;
    p.vertexKey = 0x65358D10FECB8982ull;
    p.pixelKey = 0x8569A4BA5A0C9DEEull;
    Stats draw{nullptr, nullptr, 5, 72, 995832, true};
    if (Classify(p, draw, 42651, 1) != Gen9Pass::Opaque ||
        Classify(p, draw, 42651, 2) != Gen9Pass::Other ||
        Classify(p, draw, 57999, 1) != Gen9Pass::Other) return 7;
    draw.bytes = 22920 * 72;
    if (Classify(p, draw, 57999, 1) != Gen9Pass::Opaque) return 11;
    draw.bytes = 995832;
    p.targets[4] = DXGI_FORMAT_R32G32_FLOAT;
    if (Classify(p, draw, 42651, 1) != Gen9Pass::Other) return 8;
    p.targets[4] = DXGI_FORMAT_R16G16_FLOAT;
    p.blend = true;
    p.targets[0] = DXGI_FORMAT_R16G16B16A16_FLOAT;
    p.targets[1] = DXGI_FORMAT_R16_FLOAT;
    p.targets[2] = DXGI_FORMAT_R8_UNORM;
    p.vertexKey = 0x9B0AF7FD89BA62D7ull;
    p.pixelKey = 0x56445B75354D20ECull;
    draw.bytes = 350928;
    if (Classify(p, draw, 24768, 1) != Gen9Pass::Alpha) return 9;
    p.vertexKey = 0x033E35DFFC7BC78Dull;
    p.pixelKey = 0x808E8A2D050CFF87ull;
    if (Classify(p, draw, 24768, 1) != Gen9Pass::Alpha) return 46;
    draw.depth = false;
    if (Classify(p, draw, 24768, 1) != Gen9Pass::Other) return 10;
    std::puts("PASS Gen9 opaque, alpha and mismatched draws");
    const auto light = vtoon_gen9::Decode(vtoon_gen9::Pack(0,90,780,true));
    if (std::abs(light.back[0]-1.f)>0.001f || light.time != 13.f || !light.outdoor) return 12;
    D3D12_ROOT_PARAMETER params[3]{};
    D3D12_DESCRIPTOR_RANGE ranges[3]{};
    for (UINT i=0;i<3;++i) {
        ranges[i] = {D3D12_DESCRIPTOR_RANGE_TYPE_SRV,1,i,0,0};
        params[i].DescriptorTable = {1,&ranges[i]};
    }
    D3D12_ROOT_SIGNATURE_DESC desc{3,params,0,nullptr,D3D12_ROOT_SIGNATURE_FLAG_ALLOW_INPUT_ASSEMBLER_INPUT_LAYOUT};
    ComPtr<ID3DBlob> blob;
    ComPtr<ID3D12RootSignature> root;
    if (FAILED(D3D12SerializeRootSignature(&desc,D3D_ROOT_SIGNATURE_VERSION_1,&blob,nullptr)) ||
        FAILED(vtoon_gen9::Extend(device.Get(),blob->GetBufferPointer(),blob->GetBufferSize(),&root))) return 13;
    vtoon_gen9::Tables bindings;
    bindings.Bind(root.Get());
    for (auto& h : bindings.gpu) h.ptr = 1;
    bindings.Bind(root.Get());
    if (!bindings.Complete(root.Get())) return 14;
    bindings.Bind(nullptr);
    if (bindings.gpu[0].ptr || bindings.Complete(root.Get())) return 15;
    std::puts("PASS WARP extended root, table invalidation and camera frame");
    counts[countSize++] = 12345;
    if (!Start(device.Get())) return 2;
    if (FAILED(list->Close()) || FAILED(list->Reset(allocator.Get(), nullptr))) return 6;
    list->OMSetRenderTargets(0, nullptr, FALSE, nullptr);
    list->DrawIndexedInstanced(30, 1, 0, 0, 0);
    list->DrawIndexedInstanced(12345, 1, 0, 0, 0);
    list->DrawIndexedInstanced(12345, 1, 0, 0, 0);
    Stop();
    anyDraw.store(false);
    list->DrawIndexedInstanced(12345, 1, 0, 0, 0);
    unsigned hits{};
    for (const auto& slot : samples) if (slot.ready.load()) {
        if (slot.indices != 12345) return 3;
        ++hits;
    }
    list->Close();
    if (hits != 1 || anyDraw.load()) return 4;
    std::puts("PASS WARP draw filter and duplicate suppression");
    return 0;
}
