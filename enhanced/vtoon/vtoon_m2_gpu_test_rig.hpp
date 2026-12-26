#pragma once
// Shared by the M2 offline tests (WARP + debug layer): the device, the queue, the root signature and the three kernels of the deformation pass.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <d3d12.h>
#include <d3dcompiler.h>
#include <dxgi1_6.h>
#include <wrl/client.h>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <stdexcept>
#include <string>
#include <vector>

using Microsoft::WRL::ComPtr;

namespace m2rig {

constexpr UINT kStrideBytes = 72, kStrideDwords = 18, kVertices = 1000, kSliceOffset = 4096;

const char* kShader = R"(
cbuffer Constants : register(b0) {
    uint vertexCount; uint strideDwords; uint moveCount; uint hideCount;
    float3 hiddenPosition; uint unused;
};
ByteAddressBuffer source : register(t0);
ByteAddressBuffer moves : register(t1);  // 16 bytes each: uint vertex, float3 delta
ByteAddressBuffer hides : register(t2);  // 4 bytes each: uint vertex
RWByteAddressBuffer target : register(u0);
[numthreads(64, 1, 1)] void Copy(uint3 id : SV_DispatchThreadID) {
    if (id.x >= vertexCount * strideDwords) return;
    target.Store(id.x * 4, source.Load(id.x * 4));
}
[numthreads(64, 1, 1)] void Move(uint3 id : SV_DispatchThreadID) {
    if (id.x >= moveCount) return;
    uint4 entry = moves.Load4(id.x * 16);
    uint at = entry.x * strideDwords * 4;
    target.Store3(at, asuint(asfloat(target.Load3(at)) + asfloat(entry.yzw)));
}
[numthreads(64, 1, 1)] void Hide(uint3 id : SV_DispatchThreadID) {
    if (id.x >= hideCount) return;
    target.Store3(hides.Load(id.x * 4) * strideDwords * 4, asuint(hiddenPosition));
}
)";

void Check(HRESULT result, const char* what) {
    if (FAILED(result)) {
        std::fprintf(stderr, "%s failed: 0x%08lX\n", what, static_cast<unsigned long>(result));
        throw std::runtime_error(what);
    }
}
#define DX(call) Check((call), #call)

D3D12_RESOURCE_BARRIER Transition(ID3D12Resource* resource, D3D12_RESOURCE_STATES from, D3D12_RESOURCE_STATES to) {
    D3D12_RESOURCE_BARRIER barrier{};
    barrier.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    barrier.Transition = {resource, D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES, from, to};
    return barrier;
}
D3D12_RESOURCE_BARRIER UavBarrier(ID3D12Resource* resource) {
    D3D12_RESOURCE_BARRIER barrier{};
    barrier.Type = D3D12_RESOURCE_BARRIER_TYPE_UAV;
    barrier.UAV.pResource = resource;
    return barrier;
}

struct Rig {
    ComPtr<ID3D12Device> device;
    ComPtr<ID3D12CommandQueue> queue;
    ComPtr<ID3D12CommandAllocator> allocator;
    ComPtr<ID3D12GraphicsCommandList> list;
    ComPtr<ID3D12Fence> fence;
    ComPtr<ID3D12InfoQueue> info;
    ComPtr<ID3D12RootSignature> root;
    ComPtr<ID3D12PipelineState> copy, move, hide;
    UINT64 fenceValue{};

    ComPtr<ID3D12Resource> Buffer(UINT64 size, D3D12_HEAP_TYPE heap, D3D12_RESOURCE_STATES state, D3D12_RESOURCE_FLAGS flags = D3D12_RESOURCE_FLAG_NONE) {
        D3D12_HEAP_PROPERTIES props{};
        props.Type = heap;
        D3D12_RESOURCE_DESC desc{};
        desc.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
        desc.Width = size;
        desc.Height = desc.DepthOrArraySize = desc.MipLevels = 1;
        desc.SampleDesc.Count = 1;
        desc.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
        desc.Flags = flags;
        ComPtr<ID3D12Resource> resource;
        DX(device->CreateCommittedResource(&props, D3D12_HEAP_FLAG_NONE, &desc, state, nullptr, IID_PPV_ARGS(&resource)));
        return resource;
    }
    void Begin() {
        DX(allocator->Reset());
        DX(list->Reset(allocator.Get(), nullptr));
    }
    void Run() {
        DX(list->Close());
        ID3D12CommandList* lists[] = {list.Get()};
        queue->ExecuteCommandLists(1, lists);
        DX(queue->Signal(fence.Get(), ++fenceValue));
        HANDLE done = CreateEventW(nullptr, FALSE, FALSE, nullptr);
        DX(fence->SetEventOnCompletion(fenceValue, done));
        WaitForSingleObject(done, 30000);
        CloseHandle(done);
    }
    // Number of error messages stored since the last call; prints the first few.
    UINT Errors(const char* label) {
        UINT errors = 0;
        const UINT64 count = info->GetNumStoredMessages();
        std::printf("    [%s] %llu messages stored by the info queue\n", label, static_cast<unsigned long long>(count));
        for (UINT64 index = 0; index < count; ++index) {
            SIZE_T length = 0;
            info->GetMessage(index, nullptr, &length);
            std::vector<char> raw(length);
            auto* message = reinterpret_cast<D3D12_MESSAGE*>(raw.data());
            info->GetMessage(index, message, &length);
            std::printf("    [%s] severity %d id %d: %.200s\n", label, int(message->Severity), int(message->ID), message->pDescription);
            if (message->Severity <= D3D12_MESSAGE_SEVERITY_ERROR) ++errors;
        }
        info->ClearStoredMessages();
        return errors;
    }
};

ComPtr<ID3DBlob> Compile(const char* entry) {
    ComPtr<ID3DBlob> blob, errors;
    const HRESULT hr = D3DCompile(kShader, std::strlen(kShader), "m2_deform", nullptr, nullptr, entry, "cs_5_1", D3DCOMPILE_ENABLE_STRICTNESS, 0, &blob, &errors);
    if (FAILED(hr)) {
        std::fprintf(stderr, "shader %s: %s\n", entry, errors ? static_cast<const char*>(errors->GetBufferPointer()) : "?");
        throw std::runtime_error("shader");
    }
    return blob;
}

void Setup(Rig& rig) {
    ComPtr<ID3D12Debug> debug;
    const HRESULT debugResult = D3D12GetDebugInterface(IID_PPV_ARGS(&debug));
    std::printf("debug layer interface: 0x%08lX%s\n", static_cast<unsigned long>(debugResult), SUCCEEDED(debugResult) ? "" : "  (NOT available: no validation at all)");
    if (SUCCEEDED(debugResult)) {
        debug->EnableDebugLayer();
        ComPtr<ID3D12Debug1> debug1;
        const bool gpuValidation = SUCCEEDED(debug.As(&debug1));
        if (gpuValidation) debug1->SetEnableGPUBasedValidation(TRUE);
        std::printf("GPU based validation requested: %s\n", gpuValidation ? "yes" : "no (ID3D12Debug1 missing)");
    }
    ComPtr<IDXGIFactory4> factory;
    DX(CreateDXGIFactory1(IID_PPV_ARGS(&factory)));
    ComPtr<IDXGIAdapter> warp;
    DX(factory->EnumWarpAdapter(IID_PPV_ARGS(&warp)));
    DX(D3D12CreateDevice(warp.Get(), D3D_FEATURE_LEVEL_11_0, IID_PPV_ARGS(&rig.device)));
    DX(rig.device.As(&rig.info));
    D3D12_COMMAND_QUEUE_DESC queueDesc{};
    queueDesc.Type = D3D12_COMMAND_LIST_TYPE_DIRECT;
    DX(rig.device->CreateCommandQueue(&queueDesc, IID_PPV_ARGS(&rig.queue)));
    DX(rig.device->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT, IID_PPV_ARGS(&rig.allocator)));
    DX(rig.device->CreateCommandList(0, D3D12_COMMAND_LIST_TYPE_DIRECT, rig.allocator.Get(), nullptr, IID_PPV_ARGS(&rig.list)));
    DX(rig.list->Close());
    DX(rig.device->CreateFence(0, D3D12_FENCE_FLAG_NONE, IID_PPV_ARGS(&rig.fence)));
    D3D12_ROOT_PARAMETER params[5]{};
    params[0].ParameterType = D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;
    params[0].Constants = {0, 0, 8};
    for (UINT index = 1; index <= 3; ++index) {
        params[index].ParameterType = D3D12_ROOT_PARAMETER_TYPE_SRV;
        params[index].Descriptor = {index - 1, 0};
    }
    params[4].ParameterType = D3D12_ROOT_PARAMETER_TYPE_UAV;
    params[4].Descriptor = {0, 0};
    D3D12_ROOT_SIGNATURE_DESC rootDesc{};
    rootDesc.NumParameters = 5;
    rootDesc.pParameters = params;
    ComPtr<ID3DBlob> serialized, errors;
    DX(D3D12SerializeRootSignature(&rootDesc, D3D_ROOT_SIGNATURE_VERSION_1, &serialized, &errors));
    DX(rig.device->CreateRootSignature(0, serialized->GetBufferPointer(), serialized->GetBufferSize(), IID_PPV_ARGS(&rig.root)));
    auto pipeline = [&](const char* entry, ComPtr<ID3D12PipelineState>& state) {
        auto blob = Compile(entry);
        D3D12_COMPUTE_PIPELINE_STATE_DESC desc{};
        desc.pRootSignature = rig.root.Get();
        desc.CS = {blob->GetBufferPointer(), blob->GetBufferSize()};
        DX(rig.device->CreateComputePipelineState(&desc, IID_PPV_ARGS(&state)));
    };
    pipeline("Copy", rig.copy);
    pipeline("Move", rig.move);
    pipeline("Hide", rig.hide);
}

struct Move { UINT vertex; float delta[3]; };
}  // namespace m2rig
