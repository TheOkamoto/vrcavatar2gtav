#pragma once
// The particle sprites of the avatar in D3D12 (M4 of the parity plan): the Enhanced's twin of the D3D11 overlay of the Legacy (scripts/vtoon_asi/u2r/u2r_particle_overlay.hpp).
// What is simulated and where the sprites are comes from the Legacy's host-agnostic code (u2r_particle_sim.hpp: U2RAppendQuad turns a sprite into two triangles in normalised device
// coordinates); this file puts them on the screen the way u2r_radial_overlay_gen9.hpp puts the wheel there: a root signature, a pipeline per format of the back buffer and per
// blend (alpha / additive), a vertex ring, one texture per picture of the effects (with its mip chain: the little stars flickered without it) and a command list of its own that is
// executed on the game's direct queue in the hook of Present, right before the game presents (the barrier of the back buffer goes PRESENT -> RENDER_TARGET -> PRESENT).
// As in the Legacy there is no depth test: a sprite behind the body or a wall still shows. The pictures are decoded (WIC) on a worker thread; the thread that presents only uploads
// what is ready. Nothing here touches a native: the frame comes from `g_frameSource`, which the plugin points at the particle runtime of the animator host.
#include <d3d12.h>
#include <dxgi1_4.h>
#include <wrl/client.h>

#include <algorithm>
#include <atomic>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

#include "../../scripts/vtoon_asi/u2r/u2r_particle_sim.hpp"
#include "u2r_radial_draw_gen9.hpp"
#include "vtoon_particle_ps.inc"
#include "vtoon_particle_vs.inc"

namespace u2r_particle12 {

using Microsoft::WRL::ComPtr;
using gtav_vtoon::U2RCameraView;
using gtav_vtoon::U2REmitterDef;
using gtav_vtoon::U2RParticleSim;
using gtav_vtoon::U2RParticleVert;
using gtav_vtoon::U2RSprite;

constexpr size_t kMaxVertices = U2RParticleSim::kMaxParticles * 6u;  // per frame (two triangles per sprite)
constexpr UINT kMaxPictures = 16;                                    // distinct textures of one avatar (the staff of the Miltina has 6 and the soft dot)

// What one frame draws: the emitters of the avatar, the sprites the simulation made and the camera that looks at them.
struct Frame {
    std::shared_ptr<const std::vector<U2REmitterDef>> defs;
    std::string bundleDir;
    std::vector<U2RSprite> sprites;
    U2RCameraView view;
};

// A picture with its mip chain, rows top to bottom, straight alpha.
struct Picture {
    int width = 0, height = 0;
    std::vector<std::vector<uint8_t>> levels;
    bool Empty() const { return width <= 0 || height <= 0 || levels.empty(); }
};

// The pictures of the emitters of one avatar: `pictureOfEmitter[i]` is the index in `pictures` of the texture of emitter i.
struct PictureSet {
    std::vector<Picture> pictures;
    std::vector<int> pictureOfEmitter;
};

inline Picture MakePicture(const u2r_radial12::Image& image) {
    Picture picture;
    if (image.Empty()) return picture;
    picture.width = image.width;
    picture.height = image.height;
    picture.levels.push_back(image.rgba);
    for (uint32_t levelWide = static_cast<uint32_t>(image.width), levelHigh = static_cast<uint32_t>(image.height); levelWide > 1u || levelHigh > 1u;
         levelWide = (std::max)(1u, levelWide / 2u), levelHigh = (std::max)(1u, levelHigh / 2u)) {
        picture.levels.push_back(gtav_vtoon::U2RHalveImage(picture.levels.back(), levelWide, levelHigh));
    }
    return picture;
}

// The built-in soft dot of an emitter without a texture (the same as the Legacy: a white disc that fades to the border).
inline Picture SoftDot() {
    constexpr int kSide = 32;
    u2r_radial12::Image image;
    image.width = image.height = kSide;
    image.rgba.resize(static_cast<size_t>(kSide) * kSide * 4u);
    for (int row = 0; row < kSide; ++row) {
        for (int col = 0; col < kSide; ++col) {
            const float across = (static_cast<float>(col) + 0.5f) / kSide * 2.0f - 1.0f;
            const float down = (static_cast<float>(row) + 0.5f) / kSide * 2.0f - 1.0f;
            const float glow = (std::max)(0.0f, 1.0f - std::sqrt(across * across + down * down));
            uint8_t* pixel = image.rgba.data() + (static_cast<size_t>(row) * kSide + static_cast<size_t>(col)) * 4u;
            pixel[0] = pixel[1] = pixel[2] = 255;
            pixel[3] = static_cast<uint8_t>(glow * 255.0f);
        }
    }
    return MakePicture(image);
}

// Decodes every picture of the emitters (one per distinct path; an emitter without a texture, or whose file is missing, gets the soft dot). Runs on the worker thread.
inline std::shared_ptr<const PictureSet> BuildPictures(const std::vector<std::string>& pathOfEmitter) {
    auto set = std::make_shared<PictureSet>();
    std::vector<std::string> paths;  // the path of each picture, empty for the soft dot
    int dotIndex = -1;
    const auto dot = [&]() {
        if (dotIndex < 0) {
            dotIndex = static_cast<int>(set->pictures.size());
            set->pictures.push_back(SoftDot());
            paths.push_back(std::string());
        }
        return dotIndex;
    };
    for (const std::string& path : pathOfEmitter) {
        int found = -1;
        for (size_t index = 0; index < paths.size() && found < 0; ++index)
            if (!path.empty() && paths[index] == path) found = static_cast<int>(index);
        if (found < 0 && !path.empty() && set->pictures.size() + (dotIndex < 0 ? 1u : 0u) < kMaxPictures) {  // one place of the heap is kept for the soft dot: it never goes past the descriptors
            Picture picture = MakePicture(u2r_radial12::LoadPng(path));
            if (!picture.Empty()) {
                found = static_cast<int>(set->pictures.size());
                set->pictures.push_back(std::move(picture));
                paths.push_back(path);
            }
        }
        set->pictureOfEmitter.push_back(found >= 0 ? found : dot());
    }
    return set;
}

// The pictures that the worker thread makes. The thread that presents asks, never waits: null until the pictures of these emitters are ready.
class Assets {
public:
    std::shared_ptr<const PictureSet> Get(const Frame& frame) {
        std::lock_guard<std::mutex> hold(state_->mutex);
        if (frame.defs.get() != key_ || frame.bundleDir != directory_) {
            key_ = frame.defs.get();
            directory_ = frame.bundleDir;
            held_ = frame.defs;  // the key is an address: the emitters live as long as it is compared
            state_->ready.reset();
            const unsigned generation = ++state_->generation;
            std::vector<std::string> paths;
            for (const U2REmitterDef& def : *frame.defs) paths.push_back(def.texture.empty() ? std::string() : frame.bundleDir + def.texture);
            std::thread([state = state_, generation, paths]() {
                const HRESULT com = CoInitializeEx(nullptr, COINIT_MULTITHREADED);  // WIC needs COM on this thread; the thread that presents never decodes
                std::shared_ptr<const PictureSet> made = BuildPictures(paths);
                if (SUCCEEDED(com)) CoUninitialize();
                std::lock_guard<std::mutex> lock(state->mutex);
                if (state->generation == generation) state->ready = made;
            }).detach();
        }
        return state_->ready;
    }

private:
    struct State {
        std::mutex mutex;
        std::shared_ptr<const PictureSet> ready;
        unsigned generation = 0;
    };
    std::shared_ptr<State> state_ = std::make_shared<State>();
    const void* key_ = nullptr;
    std::string directory_;
    std::shared_ptr<const std::vector<U2REmitterDef>> held_;
};

inline DXGI_FORMAT RenderFormat(DXGI_FORMAT format) {  // the format a view of the (possibly typeless) back buffer is drawn with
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
    static constexpr UINT kSlots = 5;  // frames that may be in flight; a slot still in use skips the frame

    ~Renderer() { Release(); }

    // Draws the sprites of `frame` over `target` (a back buffer in `state`) and executes the list on `queue`. False when nothing was drawn (nothing to draw, the GPU is behind: the next frame
    // tries again; or something failed: Error() says what and the renderer stays off).
    bool Draw(ID3D12CommandQueue* queue, ID3D12Resource* target, D3D12_RESOURCE_STATES state, const Frame& frame, const std::shared_ptr<const PictureSet>& pictures) {
        if (broken_ || !queue || !target || !frame.defs || frame.sprites.empty() || !pictures || pictures->pictures.empty()) return false;
        if (busy_.exchange(true, std::memory_order_acquire)) return false;
        struct Idle {
            std::atomic<bool>& flag;
            ~Idle() { flag.store(false, std::memory_order_release); }
        } idle{busy_};
        if (broken_.load(std::memory_order_acquire)) return false;
        const D3D12_RESOURCE_DESC targetDesc = target->GetDesc();
        if (!(targetDesc.Flags & D3D12_RESOURCE_FLAG_ALLOW_RENDER_TARGET) || targetDesc.SampleDesc.Count != 1u || targetDesc.Height == 0) return false;
        const DXGI_FORMAT format = RenderFormat(targetDesc.Format);
        if (!EnsureDevice(queue) || !EnsurePipelines(format)) return false;
        ComPtr<ID3D12Device> targetDevice;
        if (FAILED(target->GetDevice(IID_PPV_ARGS(&targetDevice))) || targetDevice.Get() != device_.Get()) {
            Check(E_FAIL, "the back buffer belongs to another device (or its device could not be asked)");
            return false;
        }

        // the triangles first: a frame whose sprites are all out of the picture draws nothing and takes no slot
        const float aspect = static_cast<float>(targetDesc.Width) / static_cast<float>(targetDesc.Height);
        verts_.clear();
        runs_.clear();
        for (const U2RSprite& sprite : frame.sprites) {
            const size_t emitter = static_cast<size_t>(sprite.emitter);
            if (verts_.size() + 6u > kMaxVertices) break;
            if (sprite.emitter < 0 || emitter >= frame.defs->size() || emitter >= pictures->pictureOfEmitter.size()) continue;  // a sprite of an emitter that does not exist: only that one is skipped
            const size_t first = verts_.size();
            if (!gtav_vtoon::U2RAppendQuad((*frame.defs)[emitter], sprite, frame.view, aspect, verts_)) continue;
            if (runs_.empty() || runs_.back().emitter != emitter) runs_.push_back({emitter, first, 0u});
            runs_.back().count += 6u;
        }
        if (runs_.empty()) return false;

        Slot& slot = slots_[frame_ % kSlots];
        const UINT64 completed = fence_->GetCompletedValue();
        if (completed == UINT64_MAX) {
            broken_ = true;
            std::snprintf(error_, sizeof(error_), "the device was removed");
            failed_.store(true, std::memory_order_release);
            return false;
        }
        if (completed < slot.fenceValue) { ++skipped_; return false; }
        slot.hold.clear();
        if (!Check(slot.allocator->Reset(), "allocator reset") || !Check(list_->Reset(slot.allocator.Get(), nullptr), "list reset")) return false;
        if (pictures.get() != held_.get()) {  // a new avatar (or the first frame): its pictures go to the GPU in this list
            for (ComPtr<ID3D12Resource>& old : textures_) slot.hold.push_back(old);  // the frames in flight still read them: they wait in this slot
            textures_.clear();
            held_.reset();
            for (const Picture& picture : pictures->pictures) {
                ComPtr<ID3D12Resource> texture;
                if (!UploadPicture(slot, picture, texture)) return false;
                textures_.push_back(texture);
            }
            held_ = pictures;
        }

        const UINT increment = device_->GetDescriptorHandleIncrementSize(D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV);
        D3D12_CPU_DESCRIPTOR_HANDLE cpu = slot.srvHeap->GetCPUDescriptorHandleForHeapStart();
        for (UINT index = 0; index < kMaxPictures; ++index) {
            D3D12_SHADER_RESOURCE_VIEW_DESC view{};
            view.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
            view.ViewDimension = D3D12_SRV_DIMENSION_TEXTURE2D;
            view.Shader4ComponentMapping = D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;
            view.Texture2D.MipLevels = UINT_MAX;
            device_->CreateShaderResourceView(textures_[index < textures_.size() ? index : 0].Get(), &view, cpu);
            cpu.ptr += increment;
        }
        D3D12_RENDER_TARGET_VIEW_DESC rtv{};
        rtv.Format = format;
        rtv.ViewDimension = D3D12_RTV_DIMENSION_TEXTURE2D;
        const D3D12_CPU_DESCRIPTOR_HANDLE rtvHandle = slot.rtvHeap->GetCPUDescriptorHandleForHeapStart();
        device_->CreateRenderTargetView(target, &rtv, rtvHandle);

        const size_t ringFirst = static_cast<size_t>(frame_ % kSlots) * kMaxVertices;
        std::memcpy(ringMapped_ + ringFirst * sizeof(U2RParticleVert), verts_.data(), verts_.size() * sizeof(U2RParticleVert));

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
        list_->IASetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
        ID3D12DescriptorHeap* heaps[] = {slot.srvHeap.Get()};
        list_->SetDescriptorHeaps(1, heaps);
        const D3D12_GPU_VIRTUAL_ADDRESS ringBase = ringBuffer_->GetGPUVirtualAddress() + static_cast<UINT64>(ringFirst) * sizeof(U2RParticleVert);
        const D3D12_GPU_DESCRIPTOR_HANDLE gpu = slot.srvHeap->GetGPUDescriptorHandleForHeapStart();
        int lastBlend = -1;
        for (const Run& run : runs_) {
            const bool additive = (*frame.defs)[run.emitter].additive;
            if (static_cast<int>(additive) != lastBlend) {
                list_->SetPipelineState(PipelineFor(format, additive));
                lastBlend = static_cast<int>(additive);
            }
            const D3D12_VERTEX_BUFFER_VIEW view{ringBase + run.first * sizeof(U2RParticleVert), static_cast<UINT>(run.count * sizeof(U2RParticleVert)), sizeof(U2RParticleVert)};
            list_->IASetVertexBuffers(0, 1, &view);
            const UINT picture = static_cast<UINT>(pictures->pictureOfEmitter[run.emitter]);
            if (picture >= kMaxPictures || picture >= textures_.size()) continue;  // never an address past the descriptors of the slot
            list_->SetGraphicsRootDescriptorTable(0, D3D12_GPU_DESCRIPTOR_HANDLE{gpu.ptr + static_cast<UINT64>(picture) * increment});
            list_->DrawInstanced(static_cast<UINT>(run.count), 1, 0, 0);
        }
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

    bool WaitIdle() {
        if (!fence_ || !event_) return true;
        const UINT64 completed = fence_->GetCompletedValue();
        if (completed >= fenceCounter_ || completed == UINT64_MAX) return true;
        return SUCCEEDED(fence_->SetEventOnCompletion(fenceCounter_, event_)) && WaitForSingleObject(event_, 5000) == WAIT_OBJECT_0;
    }

    const char* Error() const { return failed_.load(std::memory_order_acquire) ? error_ : ""; }
    unsigned Drawn() const { return drawn_; }
    unsigned Skipped() const { return skipped_; }
    size_t LastSpriteVertices() const { return verts_.size(); }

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
        textures_.clear();
        held_.reset();
        fence_.Reset();
        if (event_) { CloseHandle(event_); event_ = nullptr; }
        device_.Reset();
        queue_ = nullptr;
    }

private:
    struct Slot {
        ComPtr<ID3D12CommandAllocator> allocator;
        ComPtr<ID3D12DescriptorHeap> srvHeap, rtvHeap;
        std::vector<ComPtr<ID3D12Resource>> hold;  // the upload buffers (and the textures of the avatar before) of this frame, kept until its fence passed
        uint64_t fenceValue = 0;
    };
    struct PipelineEntry {
        DXGI_FORMAT format = DXGI_FORMAT_UNKNOWN;
        bool additive = false;
        ComPtr<ID3D12PipelineState> state;
    };
    struct Run {
        size_t emitter = 0, first = 0, count = 0;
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
        if (device_) {  // another queue: releasing the old objects waits for the GPU, which the thread that presents must not do: the sprites stop until the game is restarted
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
            srvDesc.NumDescriptors = kMaxPictures;
            srvDesc.Flags = D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE;
            if (!Check(device_->CreateDescriptorHeap(&srvDesc, IID_PPV_ARGS(&slot.srvHeap)), "srv heap")) return false;
            D3D12_DESCRIPTOR_HEAP_DESC rtvDesc{};
            rtvDesc.Type = D3D12_DESCRIPTOR_HEAP_TYPE_RTV;
            rtvDesc.NumDescriptors = 1;
            if (!Check(device_->CreateDescriptorHeap(&rtvDesc, IID_PPV_ARGS(&slot.rtvHeap)), "rtv heap")) return false;
        }
        if (!Check(device_->CreateCommandList(0, D3D12_COMMAND_LIST_TYPE_DIRECT, slots_[0].allocator.Get(), nullptr, IID_PPV_ARGS(&list_)), "list")) return false;
        list_->Close();
        D3D12_HEAP_PROPERTIES upload{};
        upload.Type = D3D12_HEAP_TYPE_UPLOAD;
        D3D12_RESOURCE_DESC buffer{};
        buffer.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
        buffer.Width = static_cast<UINT64>(kSlots) * kMaxVertices * sizeof(U2RParticleVert);
        buffer.Height = buffer.DepthOrArraySize = buffer.MipLevels = 1;
        buffer.SampleDesc.Count = 1;
        buffer.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
        if (!Check(device_->CreateCommittedResource(&upload, D3D12_HEAP_FLAG_NONE, &buffer, D3D12_RESOURCE_STATE_GENERIC_READ, nullptr, IID_PPV_ARGS(&ringBuffer_)), "vertex ring")) return false;
        void* mapped = nullptr;
        if (!Check(ringBuffer_->Map(0, nullptr, &mapped), "map ring")) return false;
        ringMapped_ = static_cast<uint8_t*>(mapped);
        // the root signature: one table with one texture, one linear sampler with the mip chain
        D3D12_DESCRIPTOR_RANGE range{D3D12_DESCRIPTOR_RANGE_TYPE_SRV, 1, 0, 0, D3D12_DESCRIPTOR_RANGE_OFFSET_APPEND};
        D3D12_ROOT_PARAMETER parameter{};
        parameter.ParameterType = D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE;
        parameter.DescriptorTable = {1, &range};
        parameter.ShaderVisibility = D3D12_SHADER_VISIBILITY_PIXEL;
        D3D12_STATIC_SAMPLER_DESC sampler{};
        sampler.Filter = D3D12_FILTER_MIN_MAG_MIP_LINEAR;
        sampler.AddressU = sampler.AddressV = sampler.AddressW = D3D12_TEXTURE_ADDRESS_MODE_CLAMP;
        sampler.MaxLOD = D3D12_FLOAT32_MAX;
        sampler.ShaderVisibility = D3D12_SHADER_VISIBILITY_PIXEL;
        D3D12_ROOT_SIGNATURE_DESC rootDesc{1, &parameter, 1, &sampler, D3D12_ROOT_SIGNATURE_FLAG_ALLOW_INPUT_ASSEMBLER_INPUT_LAYOUT};
        ComPtr<ID3DBlob> blob, errors;
        if (!Check(D3D12SerializeRootSignature(&rootDesc, D3D_ROOT_SIGNATURE_VERSION_1_0, &blob, &errors), "serialize root signature")) return false;
        return Check(device_->CreateRootSignature(0, blob->GetBufferPointer(), blob->GetBufferSize(), IID_PPV_ARGS(&root_)), "root signature");
    }

    // The two pipelines (alpha and additive) of one format of the back buffer. The alpha channel of the back buffer is left as the game wrote it, as in the Legacy.
    bool EnsurePipelines(DXGI_FORMAT format) {
        for (unsigned index = 0; index < pipelineCount_; ++index)
            if (pipelines_[index].format == format) return true;
        if (pipelineCount_ + 2u > kMaxPipelines) return Check(E_FAIL, "too many formats");
        static const D3D12_INPUT_ELEMENT_DESC layout[4] = {
            {"POSITION", 0, DXGI_FORMAT_R32G32_FLOAT, 0, 0, D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA, 0},
            {"TEXCOORD", 0, DXGI_FORMAT_R32G32_FLOAT, 0, 8, D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA, 0},
            {"COLOR", 0, DXGI_FORMAT_R32G32B32A32_FLOAT, 0, 16, D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA, 0},
            {"COLOR", 1, DXGI_FORMAT_R32G32B32A32_FLOAT, 0, 32, D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA, 0},
        };
        for (int additive = 0; additive < 2; ++additive) {
            D3D12_GRAPHICS_PIPELINE_STATE_DESC desc{};
            desc.pRootSignature = root_.Get();
            desc.VS = {g_particleVs, sizeof(g_particleVs)};
            desc.PS = {g_particlePs, sizeof(g_particlePs)};
            desc.BlendState.RenderTarget[0].BlendEnable = TRUE;
            desc.BlendState.RenderTarget[0].SrcBlend = D3D12_BLEND_SRC_ALPHA;
            desc.BlendState.RenderTarget[0].DestBlend = additive ? D3D12_BLEND_ONE : D3D12_BLEND_INV_SRC_ALPHA;
            desc.BlendState.RenderTarget[0].BlendOp = D3D12_BLEND_OP_ADD;
            desc.BlendState.RenderTarget[0].SrcBlendAlpha = D3D12_BLEND_ZERO;
            desc.BlendState.RenderTarget[0].DestBlendAlpha = D3D12_BLEND_ONE;
            desc.BlendState.RenderTarget[0].BlendOpAlpha = D3D12_BLEND_OP_ADD;
            desc.BlendState.RenderTarget[0].RenderTargetWriteMask = D3D12_COLOR_WRITE_ENABLE_ALL;
            desc.SampleMask = UINT_MAX;
            desc.RasterizerState.FillMode = D3D12_FILL_MODE_SOLID;
            desc.RasterizerState.CullMode = D3D12_CULL_MODE_NONE;
            desc.RasterizerState.DepthClipEnable = FALSE;
            desc.InputLayout = {layout, 4};
            desc.PrimitiveTopologyType = D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE;
            desc.NumRenderTargets = 1;
            desc.RTVFormats[0] = format;
            desc.SampleDesc.Count = 1;
            PipelineEntry& entry = pipelines_[pipelineCount_];
            if (!Check(device_->CreateGraphicsPipelineState(&desc, IID_PPV_ARGS(&entry.state)), "pipeline")) return false;
            entry.format = format;
            entry.additive = additive != 0;
            ++pipelineCount_;
        }
        return true;
    }

    ID3D12PipelineState* PipelineFor(DXGI_FORMAT format, bool additive) const {
        for (unsigned index = 0; index < pipelineCount_; ++index)
            if (pipelines_[index].format == format && pipelines_[index].additive == additive) return pipelines_[index].state.Get();
        return nullptr;
    }

    // A texture with the mip chain of `picture` in the default heap, copied through one upload buffer that the slot keeps until its fence passed, and left as pixel shader resource.
    bool UploadPicture(Slot& slot, const Picture& picture, ComPtr<ID3D12Resource>& texture) {
        const UINT levels = static_cast<UINT>(picture.levels.size());
        D3D12_HEAP_PROPERTIES heap{};
        heap.Type = D3D12_HEAP_TYPE_DEFAULT;
        D3D12_RESOURCE_DESC desc{};
        desc.Dimension = D3D12_RESOURCE_DIMENSION_TEXTURE2D;
        desc.Width = static_cast<UINT64>(picture.width);
        desc.Height = static_cast<UINT>(picture.height);
        desc.DepthOrArraySize = 1;
        desc.MipLevels = static_cast<UINT16>(levels);
        desc.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
        desc.SampleDesc.Count = 1;
        desc.Layout = D3D12_TEXTURE_LAYOUT_UNKNOWN;
        if (!Check(device_->CreateCommittedResource(&heap, D3D12_HEAP_FLAG_NONE, &desc, D3D12_RESOURCE_STATE_COPY_DEST, nullptr, IID_PPV_ARGS(&texture)), "texture")) return false;
        std::vector<D3D12_PLACED_SUBRESOURCE_FOOTPRINT> footprints(levels);
        std::vector<UINT> rows(levels);
        std::vector<UINT64> rowBytes(levels);
        UINT64 total = 0;
        device_->GetCopyableFootprints(&desc, 0, levels, 0, footprints.data(), rows.data(), rowBytes.data(), &total);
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
        for (UINT level = 0; level < levels; ++level) {
            const size_t levelWide = (std::max)(1, picture.width >> level);
            const std::vector<uint8_t>& bytes = picture.levels[level];
            for (UINT row = 0; row < rows[level]; ++row) {
                const size_t from = static_cast<size_t>(row) * levelWide * 4u;
                if (from + levelWide * 4u <= bytes.size())
                    std::memcpy(mapped + footprints[level].Offset + static_cast<size_t>(row) * footprints[level].Footprint.RowPitch, bytes.data() + from, levelWide * 4u);
            }
        }
        staging->Unmap(0, nullptr);
        for (UINT level = 0; level < levels; ++level) {
            D3D12_TEXTURE_COPY_LOCATION destination{};
            destination.pResource = texture.Get();
            destination.Type = D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;
            destination.SubresourceIndex = level;
            D3D12_TEXTURE_COPY_LOCATION source{};
            source.pResource = staging.Get();
            source.Type = D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;
            source.PlacedFootprint = footprints[level];
            list_->CopyTextureRegion(&destination, 0, 0, 0, &source, nullptr);
        }
        D3D12_RESOURCE_BARRIER toRead{};
        toRead.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
        toRead.Transition = {texture.Get(), D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES, D3D12_RESOURCE_STATE_COPY_DEST, D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE};
        list_->ResourceBarrier(1, &toRead);
        slot.hold.push_back(staging);
        return true;
    }

    static constexpr unsigned kMaxPipelines = 8;
    ComPtr<ID3D12Device> device_;
    ID3D12CommandQueue* queue_ = nullptr;  // an address, only compared
    ComPtr<ID3D12RootSignature> root_;
    PipelineEntry pipelines_[kMaxPipelines]{};
    unsigned pipelineCount_ = 0;
    ComPtr<ID3D12Resource> ringBuffer_;
    uint8_t* ringMapped_ = nullptr;
    Slot slots_[kSlots]{};
    ComPtr<ID3D12GraphicsCommandList> list_;
    ComPtr<ID3D12Fence> fence_;
    HANDLE event_ = nullptr;
    uint64_t fenceCounter_ = 0;
    std::vector<ComPtr<ID3D12Resource>> textures_;
    std::shared_ptr<const PictureSet> held_;
    std::vector<U2RParticleVert> verts_;
    std::vector<Run> runs_;
    std::atomic<bool> broken_{false};
    std::atomic<bool> failed_{false};
    std::atomic<bool> busy_{false};
    unsigned skipped_ = 0;
    unsigned frame_ = 0, drawn_ = 0;
    char error_[160] = {};
};

// ---- the entry of the plugin: the hook of Present calls OnPresent once per presented frame of the game window ----
using FrameSource = bool (*)(Frame& out);  // the plugin: the frame of the particle runtime of the host, false when there is nothing to draw
inline std::atomic<FrameSource> g_frameSource{nullptr};
inline std::atomic<void (*)(const char*)> g_failureSink{nullptr};  // the plugin: says in the log why the overlay gave up (the wheel has its own line)
// never destroyed: when the process ends the loader lock is held and the drivers and the other threads are gone
inline Renderer& g_renderer = *new Renderer;
inline Assets& g_assets = *new Assets;
inline std::atomic<int> g_state{0};  // 0 off, 1 drawing, 3 failed (Renderer::Error says why)

inline bool Usable() { return g_state.load(std::memory_order_acquire) != 3; }

inline std::string Status() {
    const int state = g_state.load(std::memory_order_acquire);
    if (state == 3) return std::string("failed: ") + g_renderer.Error();
    return state == 1 ? "drawing" : "idle";
}

// Draws `frame` on the back buffer that `chain` presents next, on `queue` (the direct queue of the game). False when nothing was drawn.
inline bool DrawOnChain(Renderer& renderer, IDXGISwapChain* chain, ID3D12CommandQueue* queue, const Frame& frame, const std::shared_ptr<const PictureSet>& pictures) {
    if (!chain || !queue || !pictures) return false;
    ComPtr<IDXGISwapChain3> chain3;
    ComPtr<ID3D12Resource> buffer;
    if (FAILED(chain->QueryInterface(IID_PPV_ARGS(&chain3))) || FAILED(chain3->GetBuffer(chain3->GetCurrentBackBufferIndex(), IID_PPV_ARGS(&buffer)))) return false;
    return renderer.Draw(queue, buffer.Get(), D3D12_RESOURCE_STATE_PRESENT, frame, pictures);
}

inline void OnPresent(IDXGISwapChain* chain, ID3D12CommandQueue* queue) {
    const FrameSource source = g_frameSource.load(std::memory_order_acquire);
    if (!source || !chain || !queue || g_state.load(std::memory_order_acquire) == 3) return;
    Frame frame;
    if (!source(frame) || !frame.defs || frame.sprites.empty()) {
        g_state.store(0, std::memory_order_release);
        return;
    }
    if (DrawOnChain(g_renderer, chain, queue, frame, g_assets.Get(frame))) g_state.store(1, std::memory_order_release);
    else if (g_renderer.Error()[0]) {
        g_state.store(3, std::memory_order_release);
        if (const auto sink = g_failureSink.load(std::memory_order_acquire)) sink(g_renderer.Error());
    }
}

}  // namespace u2r_particle12
