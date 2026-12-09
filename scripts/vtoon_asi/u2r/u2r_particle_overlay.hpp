#pragma once
/*
 * u2r_particle_overlay.hpp
 * ========================
 * Draws the avatar's particle sprites on the back buffer at Present (before the radial menu): alpha or additive
 * billboards with the effect's own textures, which are decoded on a worker thread. There is no depth test, so a
 * sprite behind the body or a wall still shows. Full D3D11 state save/restore and `ScopedDrawHookBypass`.
 */

#include <d3d11.h>
#include <d3dcompiler.h>
#include <dxgi.h>

#include <atomic>
#include <cstring>
#include <memory>
#include <string>
#include <thread>
#include <vector>

#include "../vtoon_config.hpp"
#include "../vtoon_probe.hpp"
#include "u2r_particle_runtime.hpp"

namespace gtav_vtoon {

inline const char* kU2RParticleHlsl = R"HLSL(
Texture2D spriteTex : register(t0);
SamplerState spriteSamp : register(s0);
struct VertIn { float2 posNdc : POSITION; float2 texUv : TEXCOORD0; float4 color : COLOR0; float4 plus : COLOR1; };
struct VertOut { float4 svPos : SV_Position; float2 texUv : TEXCOORD0; float4 color : COLOR0; float4 plus : COLOR1; };
VertOut VsMain(VertIn vertIn) {
    VertOut vertOut;
    vertOut.svPos = float4(vertIn.posNdc, 0.0, 1.0);
    vertOut.texUv = vertIn.texUv;
    vertOut.color = vertIn.color;
    vertOut.plus = vertIn.plus;
    return vertOut;
}
float4 PsMain(VertOut fragIn) : SV_Target0 {
    return saturate(spriteTex.Sample(spriteSamp, fragIn.texUv) * fragIn.color + float4(fragIn.plus.rgb, 0.0));
}
)HLSL";

class U2RParticleOverlay {
public:
    static U2RParticleOverlay& Instance() {
        static U2RParticleOverlay inst;
        return inst;
    }

    void Render(IDXGISwapChain* swapChain) {
        U2RParticleFrame frame;
        if (!swapChain || !U2RParticleRuntime::Instance().CopyFrame(frame) || !frame.defs) return;

        ID3D11Device* device = nullptr;
        if (FAILED(swapChain->GetDevice(__uuidof(ID3D11Device), reinterpret_cast<void**>(&device))) || !device) return;
        ID3D11DeviceContext* context = nullptr;
        device->GetImmediateContext(&context);
        ID3D11Texture2D* backBuffer = nullptr;
        ID3D11RenderTargetView* target = nullptr;
        if (context && SUCCEEDED(swapChain->GetBuffer(0, __uuidof(ID3D11Texture2D), reinterpret_cast<void**>(&backBuffer))) && backBuffer &&
            EnsureResources(device) && EnsureTextures(device, frame) && SUCCEEDED(device->CreateRenderTargetView(backBuffer, nullptr, &target))) {
            D3D11_TEXTURE2D_DESC desc{};
            backBuffer->GetDesc(&desc);
            if (desc.Width > 0u && desc.Height > 0u) {
                ScopedDrawHookBypass bypassGuard;
                Draw(context, target, static_cast<float>(desc.Width), static_cast<float>(desc.Height), frame);
            }
        }
        if (target) target->Release();
        if (backBuffer) backBuffer->Release();
        if (context) context->Release();
        device->Release();
    }

private:
    static constexpr size_t kMaxVerts = U2RParticleSim::kMaxParticles * 6u;

    struct Textures {
        std::string bundleDir;
        const void* defsKey = nullptr;
        std::vector<std::string> paths;  // one per emitter, empty for the built-in soft dot
        std::vector<ID3D11ShaderResourceView*> views;
        ID3D11Device* device = nullptr;
        std::atomic<bool> ready{false};

        void Load() {
            for (size_t idx = 0u; idx < paths.size(); ++idx) {
                ID3D11ShaderResourceView* view = nullptr;
                for (size_t prior = 0u; prior < idx && !view; ++prior) {
                    if (paths[prior] == paths[idx] && views[prior]) {
                        view = views[prior];
                        view->AddRef();
                    }
                }
                if (!view && !paths[idx].empty()) view = LoadMipmapped(device, paths[idx]);
                if (!view) view = SoftDot(device);
                views.push_back(view);
            }
            ready.store(true, std::memory_order_release);
        }

        ~Textures() {
            for (ID3D11ShaderResourceView* view : views) {
                if (view) view->Release();
            }
            if (device) device->Release();
        }
    };

    // Decodes on the caller's (worker) thread and uploads the whole mip chain
    static ID3D11ShaderResourceView* LoadMipmapped(ID3D11Device* device, const std::string& path) {
        std::vector<std::vector<uint8_t>> levels(1u);
        UINT wide = 0u, high = 0u;
        if (!DecodePngFileRgba8(path, levels[0], wide, high) || wide == 0u || high == 0u) return nullptr;
        std::vector<D3D11_SUBRESOURCE_DATA> data;
        for (UINT levelWide = wide, levelHigh = high; levelWide > 1u || levelHigh > 1u;
             levelWide = (std::max)(1u, levelWide / 2u), levelHigh = (std::max)(1u, levelHigh / 2u)) {
            levels.push_back(U2RHalveImage(levels.back(), levelWide, levelHigh));
        }
        for (size_t level = 0u; level < levels.size(); ++level) {
            data.push_back({levels[level].data(), (std::max)(1u, wide >> level) * 4u, 0u});
        }
        D3D11_TEXTURE2D_DESC desc{};
        desc.Width = wide;
        desc.Height = high;
        desc.MipLevels = static_cast<UINT>(levels.size());
        desc.ArraySize = 1;
        desc.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
        desc.SampleDesc.Count = 1;
        desc.Usage = D3D11_USAGE_IMMUTABLE;
        desc.BindFlags = D3D11_BIND_SHADER_RESOURCE;
        ID3D11Texture2D* texture = nullptr;
        ID3D11ShaderResourceView* view = nullptr;
        if (SUCCEEDED(device->CreateTexture2D(&desc, data.data(), &texture)) && texture) {
            device->CreateShaderResourceView(texture, nullptr, &view);
            texture->Release();
        }
        return view;
    }

    static ID3D11ShaderResourceView* SoftDot(ID3D11Device* device) {
        constexpr UINT kSide = 32u;
        std::vector<uint32_t> pixels(kSide * kSide);
        for (UINT row = 0u; row < kSide; ++row) {
            for (UINT col = 0u; col < kSide; ++col) {
                const float across = (static_cast<float>(col) + 0.5f) / kSide * 2.0f - 1.0f;
                const float down = (static_cast<float>(row) + 0.5f) / kSide * 2.0f - 1.0f;
                const float glow = (std::max)(0.0f, 1.0f - std::sqrt(across * across + down * down));
                pixels[row * kSide + col] = 0x00FFFFFFu | (static_cast<uint32_t>(glow * 255.0f) << 24);
            }
        }
        D3D11_TEXTURE2D_DESC desc{};
        desc.Width = kSide;
        desc.Height = kSide;
        desc.MipLevels = 1;
        desc.ArraySize = 1;
        desc.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
        desc.SampleDesc.Count = 1;
        desc.Usage = D3D11_USAGE_IMMUTABLE;
        desc.BindFlags = D3D11_BIND_SHADER_RESOURCE;
        const D3D11_SUBRESOURCE_DATA data{pixels.data(), kSide * 4u, 0u};
        ID3D11Texture2D* texture = nullptr;
        ID3D11ShaderResourceView* view = nullptr;
        if (SUCCEEDED(device->CreateTexture2D(&desc, &data, &texture)) && texture) {
            device->CreateShaderResourceView(texture, nullptr, &view);
            texture->Release();
        }
        return view;
    }

    // True once the frame's emitters have their textures
    bool EnsureTextures(ID3D11Device* device, const U2RParticleFrame& frame) {
        if (!textures_ || textures_->defsKey != frame.defs.get() || textures_->bundleDir != frame.bundleDir || textures_->device != device) {
            textures_ = std::make_shared<Textures>();
            textures_->bundleDir = frame.bundleDir;
            textures_->defsKey = frame.defs.get();
            for (const U2REmitterDef& def : *frame.defs) {
                textures_->paths.push_back(def.texture.empty() ? std::string() : frame.bundleDir + def.texture);
            }
            device->AddRef();
            textures_->device = device;
            if (device->GetCreationFlags() & D3D11_CREATE_DEVICE_SINGLETHREADED) {
                textures_->Load();
            } else {
                std::thread([loading = textures_]() { loading->Load(); }).detach();
            }
        }
        return textures_->ready.load(std::memory_order_acquire);
    }

    bool EnsureResources(ID3D11Device* device) {
        if (device_ == device) return ready_;
        Release();
        device_ = device;
        ID3DBlob* vertexBlob = nullptr;
        ID3DBlob* pixelBlob = nullptr;
        const size_t length = std::strlen(kU2RParticleHlsl);
        D3DCompile(kU2RParticleHlsl, length, nullptr, nullptr, nullptr, "VsMain", "vs_4_0", 0, 0, &vertexBlob, nullptr);
        D3DCompile(kU2RParticleHlsl, length, nullptr, nullptr, nullptr, "PsMain", "ps_4_0", 0, 0, &pixelBlob, nullptr);
        if (vertexBlob && pixelBlob) {
            device->CreateVertexShader(vertexBlob->GetBufferPointer(), vertexBlob->GetBufferSize(), nullptr, &vertexShader_);
            device->CreatePixelShader(pixelBlob->GetBufferPointer(), pixelBlob->GetBufferSize(), nullptr, &pixelShader_);
            const D3D11_INPUT_ELEMENT_DESC elements[4] = {
                {"POSITION", 0, DXGI_FORMAT_R32G32_FLOAT, 0, 0, D3D11_INPUT_PER_VERTEX_DATA, 0},
                {"TEXCOORD", 0, DXGI_FORMAT_R32G32_FLOAT, 0, 8, D3D11_INPUT_PER_VERTEX_DATA, 0},
                {"COLOR", 0, DXGI_FORMAT_R32G32B32A32_FLOAT, 0, 16, D3D11_INPUT_PER_VERTEX_DATA, 0},
                {"COLOR", 1, DXGI_FORMAT_R32G32B32A32_FLOAT, 0, 32, D3D11_INPUT_PER_VERTEX_DATA, 0},
            };
            device->CreateInputLayout(elements, 4, vertexBlob->GetBufferPointer(), vertexBlob->GetBufferSize(), &layout_);
        }
        if (vertexBlob) vertexBlob->Release();
        if (pixelBlob) pixelBlob->Release();

        D3D11_BUFFER_DESC bufferDesc{};
        bufferDesc.ByteWidth = static_cast<UINT>(kMaxVerts * sizeof(U2RParticleVert));
        bufferDesc.Usage = D3D11_USAGE_DYNAMIC;
        bufferDesc.BindFlags = D3D11_BIND_VERTEX_BUFFER;
        bufferDesc.CPUAccessFlags = D3D11_CPU_ACCESS_WRITE;
        device->CreateBuffer(&bufferDesc, nullptr, &vertexBuffer_);

        D3D11_BLEND_DESC blendDesc{};
        blendDesc.RenderTarget[0].BlendEnable = TRUE;
        blendDesc.RenderTarget[0].SrcBlend = D3D11_BLEND_SRC_ALPHA;
        blendDesc.RenderTarget[0].DestBlend = D3D11_BLEND_INV_SRC_ALPHA;
        blendDesc.RenderTarget[0].BlendOp = D3D11_BLEND_OP_ADD;
        blendDesc.RenderTarget[0].SrcBlendAlpha = D3D11_BLEND_ZERO;
        blendDesc.RenderTarget[0].DestBlendAlpha = D3D11_BLEND_ONE;
        blendDesc.RenderTarget[0].BlendOpAlpha = D3D11_BLEND_OP_ADD;
        blendDesc.RenderTarget[0].RenderTargetWriteMask = D3D11_COLOR_WRITE_ENABLE_ALL;
        device->CreateBlendState(&blendDesc, &alphaBlend_);
        blendDesc.RenderTarget[0].DestBlend = D3D11_BLEND_ONE;
        device->CreateBlendState(&blendDesc, &addBlend_);

        D3D11_DEPTH_STENCIL_DESC depthDesc{};
        device->CreateDepthStencilState(&depthDesc, &noDepth_);
        D3D11_RASTERIZER_DESC rasterDesc{};
        rasterDesc.FillMode = D3D11_FILL_SOLID;
        rasterDesc.CullMode = D3D11_CULL_NONE;
        device->CreateRasterizerState(&rasterDesc, &raster_);
        D3D11_SAMPLER_DESC samplerDesc{};
        samplerDesc.Filter = D3D11_FILTER_MIN_MAG_MIP_LINEAR;
        samplerDesc.AddressU = samplerDesc.AddressV = samplerDesc.AddressW = D3D11_TEXTURE_ADDRESS_CLAMP;
        samplerDesc.MaxLOD = D3D11_FLOAT32_MAX;
        device->CreateSamplerState(&samplerDesc, &sampler_);
        ready_ = vertexShader_ && pixelShader_ && layout_ && vertexBuffer_ && alphaBlend_ && addBlend_ && noDepth_ && raster_ && sampler_;
        return ready_;
    }

    template <typename Held>
    static void Drop(Held*& held) {
        if (held) held->Release();
        held = nullptr;
    }

    void Release() {
        Drop(vertexShader_);
        Drop(pixelShader_);
        Drop(layout_);
        Drop(vertexBuffer_);
        Drop(alphaBlend_);
        Drop(addBlend_);
        Drop(noDepth_);
        Drop(raster_);
        Drop(sampler_);
        ready_ = false;
    }

    // Everything the draw changes, put back when it goes out of scope
    struct SavedState {
        ID3D11DeviceContext* context;
        ID3D11RenderTargetView* targets[8] = {};
        ID3D11DepthStencilView* depthView = nullptr;
        ID3D11BlendState* blend = nullptr;
        float blendFactor[4] = {};
        UINT sampleMask = 0xFFFFFFFFu;
        ID3D11DepthStencilState* depth = nullptr;
        UINT stencilRef = 0u;
        ID3D11RasterizerState* raster = nullptr;
        UINT viewCount = D3D11_VIEWPORT_AND_SCISSORRECT_OBJECT_COUNT_PER_PIPELINE;
        D3D11_VIEWPORT viewports[D3D11_VIEWPORT_AND_SCISSORRECT_OBJECT_COUNT_PER_PIPELINE] = {};
        ID3D11InputLayout* layout = nullptr;
        D3D11_PRIMITIVE_TOPOLOGY topology = D3D11_PRIMITIVE_TOPOLOGY_UNDEFINED;
        ID3D11Buffer* buffer = nullptr;
        UINT stride = 0u;
        UINT offset = 0u;
        ID3D11VertexShader* vertex = nullptr;
        ID3D11PixelShader* pixel = nullptr;
        ID3D11GeometryShader* geometry = nullptr;
        ID3D11HullShader* hull = nullptr;
        ID3D11DomainShader* domain = nullptr;
        ID3D11ShaderResourceView* resource = nullptr;
        ID3D11SamplerState* sampler = nullptr;

        explicit SavedState(ID3D11DeviceContext* source) : context(source) {
            context->OMGetRenderTargets(8, targets, &depthView);
            context->OMGetBlendState(&blend, blendFactor, &sampleMask);
            context->OMGetDepthStencilState(&depth, &stencilRef);
            context->RSGetState(&raster);
            context->RSGetViewports(&viewCount, viewports);
            context->IAGetInputLayout(&layout);
            context->IAGetPrimitiveTopology(&topology);
            context->IAGetVertexBuffers(0, 1, &buffer, &stride, &offset);
            context->VSGetShader(&vertex, nullptr, nullptr);
            context->PSGetShader(&pixel, nullptr, nullptr);
            context->GSGetShader(&geometry, nullptr, nullptr);
            context->HSGetShader(&hull, nullptr, nullptr);
            context->DSGetShader(&domain, nullptr, nullptr);
            context->PSGetShaderResources(0, 1, &resource);
            context->PSGetSamplers(0, 1, &sampler);
        }

        ~SavedState() {
            context->OMSetRenderTargets(8, targets, depthView);
            context->OMSetBlendState(blend, blendFactor, sampleMask);
            context->OMSetDepthStencilState(depth, stencilRef);
            context->RSSetState(raster);
            context->RSSetViewports(viewCount, viewports);
            context->IASetInputLayout(layout);
            context->IASetPrimitiveTopology(topology);
            context->IASetVertexBuffers(0, 1, &buffer, &stride, &offset);
            context->VSSetShader(vertex, nullptr, 0u);
            context->PSSetShader(pixel, nullptr, 0u);
            context->GSSetShader(geometry, nullptr, 0u);
            context->HSSetShader(hull, nullptr, 0u);
            context->DSSetShader(domain, nullptr, 0u);
            context->PSSetShaderResources(0, 1, &resource);
            context->PSSetSamplers(0, 1, &sampler);
            for (ID3D11RenderTargetView* held : targets) {
                if (held) held->Release();
            }
            Drop(depthView);
            Drop(blend);
            Drop(depth);
            Drop(raster);
            Drop(layout);
            Drop(buffer);
            Drop(vertex);
            Drop(pixel);
            Drop(geometry);
            Drop(hull);
            Drop(domain);
            Drop(resource);
            Drop(sampler);
        }
    };

    void Draw(ID3D11DeviceContext* context, ID3D11RenderTargetView* target, float width, float height, const U2RParticleFrame& frame) {
        struct Run { int emitter; UINT first; UINT count; };
        verts_.clear();
        std::vector<Run> runs;
        for (const U2RSprite& sprite : frame.sprites) {
            const size_t idx = static_cast<size_t>(sprite.emitter);
            if (idx >= frame.defs->size() || idx >= textures_->views.size() || verts_.size() + 6u > kMaxVerts) break;
            const UINT first = static_cast<UINT>(verts_.size());
            if (!U2RAppendQuad((*frame.defs)[idx], sprite, frame.view, width / height, verts_)) continue;
            if (runs.empty() || runs.back().emitter != sprite.emitter) runs.push_back({sprite.emitter, first, 0u});
            runs.back().count += 6u;
        }
        if (runs.empty()) return;
        D3D11_MAPPED_SUBRESOURCE mapped{};
        if (FAILED(context->Map(vertexBuffer_, 0, D3D11_MAP_WRITE_DISCARD, 0, &mapped))) return;
        std::memcpy(mapped.pData, verts_.data(), verts_.size() * sizeof(U2RParticleVert));
        context->Unmap(vertexBuffer_, 0);

        SavedState saved(context);
        const D3D11_VIEWPORT viewport{0.0f, 0.0f, width, height, 0.0f, 1.0f};
        context->RSSetViewports(1, &viewport);
        context->OMSetRenderTargets(1, &target, nullptr);
        context->OMSetDepthStencilState(noDepth_, 0u);
        context->RSSetState(raster_);
        context->IASetInputLayout(layout_);
        context->IASetPrimitiveTopology(D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
        const UINT stride = sizeof(U2RParticleVert);
        const UINT offset = 0u;
        context->IASetVertexBuffers(0, 1, &vertexBuffer_, &stride, &offset);
        context->VSSetShader(vertexShader_, nullptr, 0u);
        context->PSSetShader(pixelShader_, nullptr, 0u);
        context->GSSetShader(nullptr, nullptr, 0u);
        context->HSSetShader(nullptr, nullptr, 0u);
        context->DSSetShader(nullptr, nullptr, 0u);
        context->PSSetSamplers(0, 1, &sampler_);
        const float noFactor[4] = {};
        for (const Run& run : runs) {
            const U2REmitterDef& def = (*frame.defs)[static_cast<size_t>(run.emitter)];
            context->OMSetBlendState(def.additive ? addBlend_ : alphaBlend_, noFactor, 0xFFFFFFFFu);
            context->PSSetShaderResources(0, 1, &textures_->views[static_cast<size_t>(run.emitter)]);
            context->Draw(run.count, run.first);
        }
    }

    ID3D11Device* device_ = nullptr;
    ID3D11VertexShader* vertexShader_ = nullptr;
    ID3D11PixelShader* pixelShader_ = nullptr;
    ID3D11InputLayout* layout_ = nullptr;
    ID3D11Buffer* vertexBuffer_ = nullptr;
    ID3D11BlendState* alphaBlend_ = nullptr;
    ID3D11BlendState* addBlend_ = nullptr;
    ID3D11DepthStencilState* noDepth_ = nullptr;
    ID3D11RasterizerState* raster_ = nullptr;
    ID3D11SamplerState* sampler_ = nullptr;
    bool ready_ = false;
    std::shared_ptr<Textures> textures_;
    std::vector<U2RParticleVert> verts_;
};

}  // namespace gtav_vtoon
