#pragma once
// The radial wheel of the expression menu in D3D12 (M3 of the parity plan): the Enhanced's twin of the D3D11 overlay of the Legacy (u2r_radial_overlay.hpp).
// What is drawn comes from u2r_radial_draw_gen9.hpp (the same wheel, the same numbers); this file puts it on the screen: a root signature, a pipeline per format of the back
// buffer, a vertex ring, one texture for the labels and one for the icons, and a command list of its own that is executed on the game's direct queue, in the hook of
// Present, right before the game presents: the barrier of the back buffer goes from PRESENT to RENDER_TARGET and back, so the game never sees another state.
// The labels (GDI) and the icon atlas (WIC) are made on a worker thread; the thread that presents only uploads what is ready. Nothing here touches a file or a native.
#include <d3d12.h>
#include <dxgi1_4.h>
#include <wrl/client.h>

#include <atomic>
#include <condition_variable>
#include <cstdint>
#include <cstdio>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

#include "u2r_radial_draw_gen9.hpp"
#include "vtoon_radial_ps.inc"
#include "vtoon_radial_vs.inc"

namespace u2r_radial12 {

using Microsoft::WRL::ComPtr;

inline DXGI_FORMAT RenderFormat(DXGI_FORMAT format) {
    switch (format) {
        case DXGI_FORMAT_B8G8R8A8_TYPELESS: return DXGI_FORMAT_B8G8R8A8_UNORM;
        case DXGI_FORMAT_R8G8B8A8_TYPELESS: return DXGI_FORMAT_R8G8B8A8_UNORM;
        case DXGI_FORMAT_R10G10B10A2_TYPELESS: return DXGI_FORMAT_R10G10B10A2_UNORM;
        case DXGI_FORMAT_R16G16B16A16_TYPELESS: return DXGI_FORMAT_R16G16B16A16_FLOAT;
        default: return format;
    }
}

class Renderer {
public:
    static constexpr UINT kSlots = 5;  // frames that may be in flight (a slow GPU or frame generation keeps several: a slot still in use skips the frame, five make that rare)

    ~Renderer() { Release(); }

    // Draws the batches over `target` (a back buffer in `state`, PRESENT for a swap chain) and executes the list on `queue`. False when nothing was drawn (the GPU is behind: the next
    // frame tries again; or something failed: Error() says what and the renderer stays off).
    bool Draw(ID3D12CommandQueue* queue, ID3D12Resource* target, D3D12_RESOURCE_STATES state, const Batches& batches, const std::shared_ptr<const Image>& icon,
              const std::shared_ptr<const Image>& text) {
        if (broken_ || !queue || !target || batches.geometry.empty()) return false;
        if (busy_.exchange(true, std::memory_order_acquire)) return false;  // another thread, or a Present nested in this one, is drawing: the wheel is drawn once per back buffer
        struct Idle {
            std::atomic<bool>& flag;
            ~Idle() { flag.store(false, std::memory_order_release); }
        } idle{busy_};
        if (broken_.load(std::memory_order_acquire)) return false;  // looked at again now that this thread is the only one drawing
        const D3D12_RESOURCE_DESC targetDesc = target->GetDesc();
        if (!(targetDesc.Flags & D3D12_RESOURCE_FLAG_ALLOW_RENDER_TARGET) || targetDesc.SampleDesc.Count != 1u) return false;
        const DXGI_FORMAT format = RenderFormat(targetDesc.Format);
        if (!EnsureDevice(queue) || !EnsurePipeline(format)) return false;
        ComPtr<ID3D12Device> targetDevice;  // the swap chain may have been made again on another device: the objects of this renderer belong to the old one
        if (FAILED(target->GetDevice(IID_PPV_ARGS(&targetDevice))) || targetDevice.Get() != device_.Get()) {  // a failed query proves nothing: the wheel stops too
            Check(E_FAIL, "the back buffer belongs to another device (or its device could not be asked)");
            return false;
        }
        Slot& slot = slots_[frame_ % kSlots];
        const UINT64 completed = fence_->GetCompletedValue();
        if (completed == UINT64_MAX) {  // what a fence answers once its device was removed: nothing will complete again
            broken_ = true;
            std::snprintf(error_, sizeof(error_), "the device was removed");
            failed_.store(true, std::memory_order_release);
            return false;
        }
        if (completed < slot.fenceValue) { ++skipped_; return false; }  // the GPU still uses this slot: this frame is skipped, the thread that presents never waits
        slot.hold.clear();
        if (!Check(slot.allocator->Reset(), "allocator reset") || !Check(list_->Reset(slot.allocator.Get(), nullptr), "list reset")) return false;
        if (!whiteReady_ && !UploadWhite(slot)) return false;
        if (icon && icon.get() != iconHeld_.get() && !UploadImage(slot, *icon, iconTexture_, iconState_)) return false;
        if (icon) iconHeld_ = icon;
        else if (iconTexture_) {  // an avatar without icons: the atlas of the last one must not stay on the wheel (the frames in flight still read it: it waits in this slot)
            slot.hold.push_back(iconTexture_);
            iconTexture_.Reset();
            iconHeld_.reset();
        }
        if (text && text.get() != textHeld_.get() && !UploadImage(slot, *text, textTexture_, textState_)) return false;
        if (text) textHeld_ = text;
        else if (textTexture_) {
            slot.hold.push_back(textTexture_);
            textTexture_.Reset();
            textHeld_.reset();
        }

        // the descriptors of this slot: white, icon, text (an absent picture shows the white pixel: the shader only samples them in the passes that have one)
        const UINT increment = device_->GetDescriptorHandleIncrementSize(D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV);
        D3D12_CPU_DESCRIPTOR_HANDLE cpu = slot.srvHeap->GetCPUDescriptorHandleForHeapStart();
        ID3D12Resource* const pictures[3] = {whiteTexture_.Get(), iconTexture_ ? iconTexture_.Get() : whiteTexture_.Get(), textTexture_ ? textTexture_.Get() : whiteTexture_.Get()};
        for (ID3D12Resource* picture : pictures) {
            D3D12_SHADER_RESOURCE_VIEW_DESC view{};
            view.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
            view.ViewDimension = D3D12_SRV_DIMENSION_TEXTURE2D;
            view.Shader4ComponentMapping = D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;
            view.Texture2D.MipLevels = 1;
            device_->CreateShaderResourceView(picture, &view, cpu);
            cpu.ptr += increment;
        }
        D3D12_RENDER_TARGET_VIEW_DESC rtv{};
        rtv.Format = format;
        rtv.ViewDimension = D3D12_RTV_DIMENSION_TEXTURE2D;
        const D3D12_CPU_DESCRIPTOR_HANDLE rtvHandle = slot.rtvHeap->GetCPUDescriptorHandleForHeapStart();
        device_->CreateRenderTargetView(target, &rtv, rtvHandle);

        // the three passes go one after the other into this slot's part of the vertex ring
        uint8_t* ring = ringMapped_ + static_cast<size_t>(frame_ % kSlots) * kMaxVertices * sizeof(Vertex);
        size_t used = 0;
        // what does not fit in the ring is cut from the end (text first, then the icons): the wheel is drawn smaller instead of not at all
        size_t geometryCount = (std::min)(batches.geometry.size(), kMaxVertices);
        size_t iconCount = (std::min)(batches.icons.size(), kMaxVertices - geometryCount);
        size_t textCount = (std::min)(batches.text.size(), kMaxVertices - geometryCount - iconCount);
        const auto place = [&](const std::vector<Vertex>& vertices, size_t count) {
            const size_t first = used;
            if (count) std::memcpy(ring + used * sizeof(Vertex), vertices.data(), count * sizeof(Vertex));
            used += count;
            return first;
        };
        const size_t geometryFirst = place(batches.geometry, geometryCount), iconFirst = place(batches.icons, iconCount), textFirst = place(batches.text, textCount);

        D3D12_RESOURCE_BARRIER toTarget{};
        toTarget.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
        toTarget.Transition = {target, D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES, state, D3D12_RESOURCE_STATE_RENDER_TARGET};
        list_->ResourceBarrier(1, &toTarget);
        list_->OMSetRenderTargets(1, &rtvHandle, FALSE, nullptr);
        const D3D12_VIEWPORT viewport{0.0f, 0.0f, static_cast<float>(targetDesc.Width), static_cast<float>(targetDesc.Height), 0.0f, 1.0f};
        const D3D12_RECT scissor{0, 0, static_cast<LONG>(targetDesc.Width), static_cast<LONG>(targetDesc.Height)};
        list_->RSSetViewports(1, &viewport);
        list_->RSSetScissorRects(1, &scissor);
        list_->SetGraphicsRootSignature(root_.Get());
        list_->SetPipelineState(PipelineFor(format));
        list_->IASetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
        ID3D12DescriptorHeap* heaps[] = {slot.srvHeap.Get()};
        list_->SetDescriptorHeaps(1, heaps);
        const D3D12_GPU_VIRTUAL_ADDRESS ringBase = ringBuffer_->GetGPUVirtualAddress() + static_cast<UINT64>(frame_ % kSlots) * kMaxVertices * sizeof(Vertex);
        const D3D12_GPU_DESCRIPTOR_HANDLE gpu = slot.srvHeap->GetGPUDescriptorHandleForHeapStart();
        const auto pass = [&](size_t first, size_t count, UINT table, float useTexture) {
            if (count == 0) return;
            const D3D12_VERTEX_BUFFER_VIEW view{ringBase + first * sizeof(Vertex), static_cast<UINT>(count * sizeof(Vertex)), sizeof(Vertex)};
            list_->IASetVertexBuffers(0, 1, &view);
            const float mode[4] = {useTexture, 0.0f, 0.0f, 0.0f};
            list_->SetGraphicsRoot32BitConstants(0, 4, mode, 0);
            list_->SetGraphicsRootDescriptorTable(1, D3D12_GPU_DESCRIPTOR_HANDLE{gpu.ptr + static_cast<UINT64>(table) * increment});
            list_->DrawInstanced(static_cast<UINT>(count), 1, 0, 0);
        };
        pass(geometryFirst, geometryCount, 0, 0.0f);
        if (iconTexture_) pass(iconFirst, iconCount, 1, 1.0f);
        if (textTexture_) pass(textFirst, textCount, 2, 1.0f);

        D3D12_RESOURCE_BARRIER back = toTarget;
        back.Transition.StateBefore = D3D12_RESOURCE_STATE_RENDER_TARGET;
        back.Transition.StateAfter = state;
        list_->ResourceBarrier(1, &back);
        if (!Check(list_->Close(), "list close")) return false;
        ID3D12CommandList* lists[] = {list_.Get()};
        queue->ExecuteCommandLists(1, lists);
        if (!Check(queue->Signal(fence_.Get(), ++fenceCounter_), "signal")) return false;
        slot.fenceValue = fenceCounter_;
        ++frame_;
        ++drawn_;
        return true;
    }

    // Waits until the GPU is done with everything this renderer submitted (the offline test reads the target afterwards).
    bool WaitIdle() {
        if (!fence_ || !event_) return true;
        const UINT64 completed = fence_->GetCompletedValue();
        if (completed >= fenceCounter_ || completed == UINT64_MAX) return true;  // UINT64_MAX: the device is gone, nothing is left to wait for
        return SUCCEEDED(fence_->SetEventOnCompletion(fenceCounter_, event_)) && WaitForSingleObject(event_, 5000) == WAIT_OBJECT_0;
    }

    const char* Error() const { return failed_.load(std::memory_order_acquire) ? error_ : ""; }  // the text is written once, before failed_ is set
    unsigned Drawn() const { return drawn_; }
    unsigned Skipped() const { return skipped_; }  // frames not drawn because the GPU still used the slot

    void Release() {
        if (fence_ && event_) WaitIdle();
        for (Slot& slot : slots_) slot = Slot{};
        if (ringBuffer_ && ringMapped_) ringBuffer_->Unmap(0, nullptr);
        ringMapped_ = nullptr;
        ringBuffer_.Reset();
        list_.Reset();
        root_.Reset();
        for (PipelineEntry& entry : pipelines_) entry = PipelineEntry{};
        pipelineCount_ = 0;
        whiteTexture_.Reset();
        iconTexture_.Reset();
        textTexture_.Reset();
        iconHeld_.reset();
        textHeld_.reset();
        whiteReady_ = false;
        fence_.Reset();
        if (event_) { CloseHandle(event_); event_ = nullptr; }
        device_.Reset();
        queue_ = nullptr;
    }

private:
    struct Slot {
        ComPtr<ID3D12CommandAllocator> allocator;
        ComPtr<ID3D12DescriptorHeap> srvHeap, rtvHeap;
        std::vector<ComPtr<ID3D12Resource>> hold;  // the upload buffers of this frame, kept until its fence passed
        uint64_t fenceValue = 0;
    };
    struct PipelineEntry {
        DXGI_FORMAT format = DXGI_FORMAT_UNKNOWN;
        ComPtr<ID3D12PipelineState> state;
    };

    bool Check(HRESULT result, const char* what) {
        if (SUCCEEDED(result)) return true;
        broken_ = true;
        std::snprintf(error_, sizeof(error_), "%s failed: 0x%08lX", what, static_cast<unsigned long>(result));
        failed_.store(true, std::memory_order_release);
        return false;
    }

    bool EnsureDevice(ID3D12CommandQueue* queue) {
        if (device_ && queue_ == queue) return true;
        if (device_) {  // another queue: releasing the old objects waits for the GPU, which the thread that presents must not do: the wheel stops until the game is restarted
            broken_ = true;
            std::snprintf(error_, sizeof(error_), "the queue changed");
            failed_.store(true, std::memory_order_release);
            return false;
        }
        ComPtr<ID3D12Device> device;
        if (!Check(queue->GetDevice(IID_PPV_ARGS(&device)), "queue device")) return false;
        device_ = device;
        queue_ = queue;
        if (!Check(device_->CreateFence(0, D3D12_FENCE_FLAG_NONE, IID_PPV_ARGS(&fence_)), "fence")) return false;
        event_ = CreateEventW(nullptr, FALSE, FALSE, nullptr);
        if (!event_) return Check(E_FAIL, "event");
        for (Slot& slot : slots_) {
            if (!Check(device_->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT, IID_PPV_ARGS(&slot.allocator)), "allocator")) return false;
            D3D12_DESCRIPTOR_HEAP_DESC srvDesc{};
            srvDesc.Type = D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV;
            srvDesc.NumDescriptors = 3;
            srvDesc.Flags = D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE;
            if (!Check(device_->CreateDescriptorHeap(&srvDesc, IID_PPV_ARGS(&slot.srvHeap)), "srv heap")) return false;
            D3D12_DESCRIPTOR_HEAP_DESC rtvDesc{};
            rtvDesc.Type = D3D12_DESCRIPTOR_HEAP_TYPE_RTV;
            rtvDesc.NumDescriptors = 1;
            if (!Check(device_->CreateDescriptorHeap(&rtvDesc, IID_PPV_ARGS(&slot.rtvHeap)), "rtv heap")) return false;
        }
        if (!Check(device_->CreateCommandList(0, D3D12_COMMAND_LIST_TYPE_DIRECT, slots_[0].allocator.Get(), nullptr, IID_PPV_ARGS(&list_)), "list")) return false;
        list_->Close();
        // the vertex ring: kSlots frames of kMaxVertices, mapped for good
        D3D12_HEAP_PROPERTIES upload{};
        upload.Type = D3D12_HEAP_TYPE_UPLOAD;
        D3D12_RESOURCE_DESC buffer{};
        buffer.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
        buffer.Width = static_cast<UINT64>(kSlots) * kMaxVertices * sizeof(Vertex);
        buffer.Height = buffer.DepthOrArraySize = buffer.MipLevels = 1;
        buffer.SampleDesc.Count = 1;
        buffer.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
        if (!Check(device_->CreateCommittedResource(&upload, D3D12_HEAP_FLAG_NONE, &buffer, D3D12_RESOURCE_STATE_GENERIC_READ, nullptr, IID_PPV_ARGS(&ringBuffer_)), "vertex ring")) return false;
        void* mapped = nullptr;
        if (!Check(ringBuffer_->Map(0, nullptr, &mapped), "map ring")) return false;
        ringMapped_ = static_cast<uint8_t*>(mapped);
        // the root signature: four 32-bit constants (the mode of the pass), one table with one texture, one linear sampler
        D3D12_DESCRIPTOR_RANGE range{D3D12_DESCRIPTOR_RANGE_TYPE_SRV, 1, 0, 0, D3D12_DESCRIPTOR_RANGE_OFFSET_APPEND};
        D3D12_ROOT_PARAMETER parameters[2]{};
        parameters[0].ParameterType = D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;
        parameters[0].Constants = {0, 0, 4};
        parameters[0].ShaderVisibility = D3D12_SHADER_VISIBILITY_PIXEL;
        parameters[1].ParameterType = D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE;
        parameters[1].DescriptorTable = {1, &range};
        parameters[1].ShaderVisibility = D3D12_SHADER_VISIBILITY_PIXEL;
        D3D12_STATIC_SAMPLER_DESC sampler{};
        sampler.Filter = D3D12_FILTER_MIN_MAG_MIP_LINEAR;
        sampler.AddressU = sampler.AddressV = sampler.AddressW = D3D12_TEXTURE_ADDRESS_MODE_CLAMP;
        sampler.MaxLOD = D3D12_FLOAT32_MAX;
        sampler.ShaderVisibility = D3D12_SHADER_VISIBILITY_PIXEL;
        D3D12_ROOT_SIGNATURE_DESC rootDesc{2, parameters, 1, &sampler, D3D12_ROOT_SIGNATURE_FLAG_ALLOW_INPUT_ASSEMBLER_INPUT_LAYOUT};
        ComPtr<ID3DBlob> blob, errors;
        if (!Check(D3D12SerializeRootSignature(&rootDesc, D3D_ROOT_SIGNATURE_VERSION_1_0, &blob, &errors), "serialize root signature")) return false;
        return Check(device_->CreateRootSignature(0, blob->GetBufferPointer(), blob->GetBufferSize(), IID_PPV_ARGS(&root_)), "root signature");
    }

    bool EnsurePipeline(DXGI_FORMAT format) {
        for (unsigned index = 0; index < pipelineCount_; ++index)
            if (pipelines_[index].format == format) return true;
        if (pipelineCount_ >= 4) return Check(E_FAIL, "too many formats");
        static const D3D12_INPUT_ELEMENT_DESC layout[3] = {
            {"POSITION", 0, DXGI_FORMAT_R32G32_FLOAT, 0, 0, D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA, 0},
            {"TEXCOORD", 0, DXGI_FORMAT_R32G32_FLOAT, 0, 8, D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA, 0},
            {"COLOR", 0, DXGI_FORMAT_R32G32B32A32_FLOAT, 0, 16, D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA, 0},
        };
        D3D12_GRAPHICS_PIPELINE_STATE_DESC desc{};
        desc.pRootSignature = root_.Get();
        desc.VS = {g_radialVs, sizeof(g_radialVs)};
        desc.PS = {g_radialPs, sizeof(g_radialPs)};
        desc.BlendState.RenderTarget[0].BlendEnable = TRUE;
        desc.BlendState.RenderTarget[0].SrcBlend = D3D12_BLEND_SRC_ALPHA;
        desc.BlendState.RenderTarget[0].DestBlend = D3D12_BLEND_INV_SRC_ALPHA;
        desc.BlendState.RenderTarget[0].BlendOp = D3D12_BLEND_OP_ADD;
        desc.BlendState.RenderTarget[0].SrcBlendAlpha = D3D12_BLEND_ONE;
        desc.BlendState.RenderTarget[0].DestBlendAlpha = D3D12_BLEND_INV_SRC_ALPHA;
        desc.BlendState.RenderTarget[0].BlendOpAlpha = D3D12_BLEND_OP_ADD;
        desc.BlendState.RenderTarget[0].RenderTargetWriteMask = D3D12_COLOR_WRITE_ENABLE_ALL;
        desc.SampleMask = UINT_MAX;
        desc.RasterizerState.FillMode = D3D12_FILL_MODE_SOLID;
        desc.RasterizerState.CullMode = D3D12_CULL_MODE_NONE;
        desc.RasterizerState.DepthClipEnable = FALSE;
        desc.InputLayout = {layout, 3};
        desc.PrimitiveTopologyType = D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE;
        desc.NumRenderTargets = 1;
        desc.RTVFormats[0] = format;
        desc.SampleDesc.Count = 1;
        PipelineEntry& entry = pipelines_[pipelineCount_];
        if (!Check(device_->CreateGraphicsPipelineState(&desc, IID_PPV_ARGS(&entry.state)), "pipeline")) return false;
        entry.format = format;
        ++pipelineCount_;
        return true;
    }

    ID3D12PipelineState* PipelineFor(DXGI_FORMAT format) const {
        for (unsigned index = 0; index < pipelineCount_; ++index)
            if (pipelines_[index].format == format) return pipelines_[index].state.Get();
        return nullptr;
    }

    // A 2D texture in the default heap, left in COPY_DEST for the first upload.
    bool CreateTexture(UINT width, UINT height, ComPtr<ID3D12Resource>& texture) {
        D3D12_HEAP_PROPERTIES heap{};
        heap.Type = D3D12_HEAP_TYPE_DEFAULT;
        D3D12_RESOURCE_DESC desc{};
        desc.Dimension = D3D12_RESOURCE_DIMENSION_TEXTURE2D;
        desc.Width = width;
        desc.Height = height;
        desc.DepthOrArraySize = desc.MipLevels = 1;
        desc.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
        desc.SampleDesc.Count = 1;
        desc.Layout = D3D12_TEXTURE_LAYOUT_UNKNOWN;
        return Check(device_->CreateCommittedResource(&heap, D3D12_HEAP_FLAG_NONE, &desc, D3D12_RESOURCE_STATE_COPY_DEST, nullptr, IID_PPV_ARGS(&texture)), "texture");
    }

    // Copies `image` into `texture` through an upload buffer that the slot keeps until its fence passed. `state` is the state the texture is in now and ends as pixel shader resource.
    bool Copy(Slot& slot, const Image& image, ID3D12Resource* texture, D3D12_RESOURCE_STATES& state) {
        const D3D12_RESOURCE_DESC desc = texture->GetDesc();
        D3D12_PLACED_SUBRESOURCE_FOOTPRINT footprint{};
        UINT rows = 0;
        UINT64 rowBytes = 0, total = 0;
        device_->GetCopyableFootprints(&desc, 0, 1, 0, &footprint, &rows, &rowBytes, &total);
        D3D12_HEAP_PROPERTIES upload{};
        upload.Type = D3D12_HEAP_TYPE_UPLOAD;
        D3D12_RESOURCE_DESC buffer{};
        buffer.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
        buffer.Width = total;
        buffer.Height = buffer.DepthOrArraySize = buffer.MipLevels = 1;
        buffer.SampleDesc.Count = 1;
        buffer.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
        ComPtr<ID3D12Resource> staging;
        if (!Check(device_->CreateCommittedResource(&upload, D3D12_HEAP_FLAG_NONE, &buffer, D3D12_RESOURCE_STATE_GENERIC_READ, nullptr, IID_PPV_ARGS(&staging)), "upload buffer")) return false;
        uint8_t* mapped = nullptr;
        if (!Check(staging->Map(0, nullptr, reinterpret_cast<void**>(&mapped)), "map upload")) return false;
        for (UINT row = 0; row < rows; ++row)
            std::memcpy(mapped + footprint.Offset + static_cast<size_t>(row) * footprint.Footprint.RowPitch, image.rgba.data() + static_cast<size_t>(row) * image.width * 4u, static_cast<size_t>(image.width) * 4u);
        staging->Unmap(0, nullptr);
        if (state != D3D12_RESOURCE_STATE_COPY_DEST) {
            D3D12_RESOURCE_BARRIER toCopy{};
            toCopy.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
            toCopy.Transition = {texture, D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES, state, D3D12_RESOURCE_STATE_COPY_DEST};
            list_->ResourceBarrier(1, &toCopy);
        }
        D3D12_TEXTURE_COPY_LOCATION destination{};
        destination.pResource = texture;
        destination.Type = D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;
        D3D12_TEXTURE_COPY_LOCATION source{};
        source.pResource = staging.Get();
        source.Type = D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;
        source.PlacedFootprint = footprint;
        list_->CopyTextureRegion(&destination, 0, 0, 0, &source, nullptr);
        D3D12_RESOURCE_BARRIER toRead{};
        toRead.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
        toRead.Transition = {texture, D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES, D3D12_RESOURCE_STATE_COPY_DEST, D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE};
        list_->ResourceBarrier(1, &toRead);
        state = D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE;
        slot.hold.push_back(staging);
        return true;
    }

    bool UploadWhite(Slot& slot) {
        if (!CreateTexture(1, 1, whiteTexture_)) return false;
        Image white;
        white.width = white.height = 1;
        white.rgba = {255, 255, 255, 255};
        D3D12_RESOURCE_STATES state = D3D12_RESOURCE_STATE_COPY_DEST;
        if (!Copy(slot, white, whiteTexture_.Get(), state)) return false;
        whiteReady_ = true;
        return true;
    }

    bool UploadImage(Slot& slot, const Image& image, ComPtr<ID3D12Resource>& texture, D3D12_RESOURCE_STATES& state) {
        if (image.Empty()) return true;
        if (texture) {
            const D3D12_RESOURCE_DESC old = texture->GetDesc();
            if (old.Width != static_cast<UINT64>(image.width) || old.Height != static_cast<UINT>(image.height)) {
                slot.hold.push_back(texture);  // a picture of another size: the old texture lives until the GPU is done with it
                texture.Reset();
            }
        }
        if (!texture) {
            if (!CreateTexture(static_cast<UINT>(image.width), static_cast<UINT>(image.height), texture)) return false;
            state = D3D12_RESOURCE_STATE_COPY_DEST;
        }
        return Copy(slot, image, texture.Get(), state);
    }

    ComPtr<ID3D12Device> device_;
    ID3D12CommandQueue* queue_ = nullptr;  // an address, only compared
    ComPtr<ID3D12RootSignature> root_;
    PipelineEntry pipelines_[4]{};
    unsigned pipelineCount_ = 0;
    ComPtr<ID3D12Resource> ringBuffer_;
    uint8_t* ringMapped_ = nullptr;
    Slot slots_[kSlots]{};
    ComPtr<ID3D12GraphicsCommandList> list_;
    ComPtr<ID3D12Fence> fence_;
    HANDLE event_ = nullptr;
    uint64_t fenceCounter_ = 0;
    ComPtr<ID3D12Resource> whiteTexture_, iconTexture_, textTexture_;
    D3D12_RESOURCE_STATES iconState_ = D3D12_RESOURCE_STATE_COPY_DEST, textState_ = D3D12_RESOURCE_STATE_COPY_DEST;
    std::shared_ptr<const Image> iconHeld_, textHeld_;
    bool whiteReady_ = false;
    std::atomic<bool> broken_{false};
    std::atomic<bool> failed_{false};
    std::atomic<bool> busy_{false};
    unsigned skipped_ = 0;
    unsigned frame_ = 0, drawn_ = 0;
    char error_[160] = {};
};

// The pictures that the worker thread makes: the labels when the text of the wheel changes, the icon atlas when its path does. The thread that presents asks, never waits.
class Assets {
public:
    void Request(const RadialRenderSnapshot& snapshot) {
        const std::string signature = TextSignature(snapshot);
        std::lock_guard<std::mutex> hold(mutex_);
        bool wake = false;
        if (signature != requestedSignature_) {
            requestedSignature_ = signature;
            pendingSnapshot_ = snapshot;
            wake = true;
        }
        if (snapshot.iconAtlasPath != requestedIcon_) {
            requestedIcon_ = snapshot.iconAtlasPath;
            iconPending_ = true;
            wake = true;
        }
        if (wake) {
            if (!started_) {
                started_ = true;
                std::thread([this] { Loop(); }).detach();
            }
            wakeUp_.notify_one();
        }
    }
    std::shared_ptr<const Image> Text() const { std::lock_guard<std::mutex> hold(mutex_); return text_; }
    std::shared_ptr<const Image> Icon() const { std::lock_guard<std::mutex> hold(mutex_); return icon_; }

private:
    void Loop() {
        CoInitializeEx(nullptr, COINIT_MULTITHREADED);
        for (;;) {
            RadialRenderSnapshot snapshot;
            std::string iconPath;
            bool makeText = false, makeIcon = false;
            {
                std::unique_lock<std::mutex> hold(mutex_);
                wakeUp_.wait(hold, [this] { return !requestedSignature_.empty() && (requestedSignature_ != madeSignature_ || iconPending_); });
                if (requestedSignature_ != madeSignature_) {
                    snapshot = pendingSnapshot_;
                    madeSignature_ = requestedSignature_;
                    makeText = true;
                }
                if (iconPending_) {
                    iconPath = requestedIcon_;
                    iconPending_ = false;
                    makeIcon = true;
                }
            }
            if (makeText) {
                auto image = std::make_shared<Image>(RasterizeLabels(snapshot));
                std::lock_guard<std::mutex> hold(mutex_);
                if (!image->Empty()) text_ = image;
            }
            if (makeIcon) {
                std::shared_ptr<Image> image;
                if (!iconPath.empty()) image = std::make_shared<Image>(LoadPng(iconPath));
                std::lock_guard<std::mutex> hold(mutex_);
                icon_ = (image && !image->Empty()) ? image : nullptr;
            }
        }
    }

    mutable std::mutex mutex_;
    std::condition_variable wakeUp_;
    bool started_ = false, iconPending_ = false;
    std::string requestedSignature_, madeSignature_, requestedIcon_;
    RadialRenderSnapshot pendingSnapshot_;
    std::shared_ptr<const Image> text_, icon_;
};

// ---- the entry of the plugin: the hook of Present calls OnGamePresent once per presented frame of the game window ----
inline std::atomic<bool> g_enabled{false};  // the menu is on (VToonTrace.ini u2r_menu): nothing is created before
// never destroyed: when the process ends the loader lock is held and the drivers and the other threads are gone
inline Renderer& g_renderer = *new Renderer;
inline Assets& g_assets = *new Assets;
inline std::atomic<int> g_state{0};  // 0 off, 1 drawing, 2 wheel closed, 3 failed (Renderer::Error says why): the host says it in its log when it changes

// False once the renderer gave up for good (the wheel would be invisible then)
inline bool Usable() { return g_state.load(std::memory_order_acquire) != 3; }

inline std::string Status() {
    const int state = g_state.load(std::memory_order_acquire);
    if (state == 3) return std::string("failed: ") + g_renderer.Error();
    return state == 1 ? "drawing" : (state == 2 ? "closed" : "off");
}

// Draws the wheel of `snapshot` on the back buffer that `chain` presents next, on `queue` (the direct queue of the game). False when nothing was drawn.
inline bool DrawOnChain(Renderer& renderer, IDXGISwapChain* chain, ID3D12CommandQueue* queue, const RadialRenderSnapshot& snapshot, const std::shared_ptr<const Image>& icon,
                        const std::shared_ptr<const Image>& text) {
    if (!chain || !queue || !snapshot.isVisible) return false;
    ComPtr<IDXGISwapChain3> chain3;
    ComPtr<ID3D12Resource> buffer;
    if (FAILED(chain->QueryInterface(IID_PPV_ARGS(&chain3))) || FAILED(chain3->GetBuffer(chain3->GetCurrentBackBufferIndex(), IID_PPV_ARGS(&buffer)))) return false;
    const D3D12_RESOURCE_DESC desc = buffer->GetDesc();
    if (desc.Height == 0) return false;
    Batches batches;
    BuildBatches(snapshot, static_cast<float>(desc.Width) / static_cast<float>(desc.Height), batches);
    return renderer.Draw(queue, buffer.Get(), D3D12_RESOURCE_STATE_PRESENT, batches, icon, text);
}

// `queue` is the direct queue of the game (the main queue of the M2 election); only the thread that presents calls this, once per presented frame of the game window.
inline void OnGamePresent(IDXGISwapChain* chain, ID3D12CommandQueue* queue) {
    if (!g_enabled.load(std::memory_order_relaxed) || !chain || !queue || g_state.load(std::memory_order_acquire) == 3) return;
    const RadialRenderSnapshot snapshot = gtav_vtoon::VToonRadialMenu::Instance().GetRenderSnapshot();
    if (!snapshot.isVisible) {
        g_state.store(2, std::memory_order_release);
        return;
    }
    g_assets.Request(snapshot);
    if (DrawOnChain(g_renderer, chain, queue, snapshot, g_assets.Icon(), g_assets.Text())) g_state.store(1, std::memory_order_release);
    else if (g_renderer.Error()[0]) g_state.store(3, std::memory_order_release);
}

}  // namespace u2r_radial12
