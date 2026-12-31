#pragma once
// Scoped to a Story Mode renderer session. Keep all diagnostics on the worker.
#include <atomic>
#include <cstdio>
#include <cstdint>
#include <memory>
#include <new>
#include <wrl/client.h>
#include <d3d12.h>
#include <d3dcompiler.h>
#include <dxgi1_4.h>
#include "u2r_morph_gen9_runtime.hpp"
#include "vtoon_sl_gate.hpp"
#include "vtoon_stream.hpp"
#include "vtoon_preview.inc"
#include "vtoon_atlas.inc"
#include "vtoon_inputs.inc"
#include "vtoon_lit.inc"
#include "vtoon_material.inc"
#include "vtoon_parity.inc"
#include "vtoon_parity_tbn.inc"
#include "vtoon_parity_tbn_damage.inc"
#include "vtoon_forward.inc"
#include "vtoon_forward_tbn.inc"
#include "vtoon_cb_probe.inc"
#include "vtoon_cb_probe_alpha.inc"
#include "vtoon_deferred.inc"
#include "vtoon_deferred_probe.inc"
#include "vtoon_deferred_ray.inc"
#include "vtoon_mask.inc"
#include "vtoon_mask_tbn.inc"
#include "vtoon_mask_tbn_damage.inc"
#include "vtoon_gen9.hpp"
#include "vtoon_bump_gen9.hpp"
#include "vtoon_fur_gen9.hpp"
#include "vtoon_cb_probe.hpp"
#include "vtoon_opacity.hpp"
#include "vtoon_ped_rt.hpp"
#include "vtoon_transfer.hpp"
#include "vtoon_def_probe.hpp"
#include "vtoon_def_cb_probe.hpp"

namespace vtoon_live {
using Microsoft::WRL::ComPtr;
using List = ID3D12GraphicsCommandList;
using State = ID3D12PipelineState;
using Device = ID3D12Device;
using DrawFn = void (STDMETHODCALLTYPE*)(List*, UINT, UINT, UINT, INT, UINT);
using StateFn = void (STDMETHODCALLTYPE*)(List*, State*);
using TargetsFn = void (STDMETHODCALLTYPE*)(List*, UINT, const D3D12_CPU_DESCRIPTOR_HANDLE*, BOOL, const D3D12_CPU_DESCRIPTOR_HANDLE*);
using VertexFn = void (STDMETHODCALLTYPE*)(List*, UINT, UINT, const D3D12_VERTEX_BUFFER_VIEW*);
using CreateFn = HRESULT (STDMETHODCALLTYPE*)(Device*, const D3D12_GRAPHICS_PIPELINE_STATE_DESC*, REFIID, void**);
inline DrawFn originalDraw{};
inline StateFn originalState{};
inline TargetsFn originalTargets{};
inline VertexFn originalVertex{};
inline CreateFn originalCreate{};
inline std::atomic<bool> enabled{};
struct Stats {
    List* list{};
    State* state{};
    UINT targets{}, stride{}, bytes{};
    bool depth{};
    vtoon_gen9::Tables tables{};
    UINT viewport{};
    SIZE_T rt0Handle{};
    vtoon_gen9::PedRt pedRt{};
    UINT64 vertexAddress{};  // last on purpose: the tests build a Stats positionally. GPU address of the first vertex buffer of the draw (the M2 substitutes it)
};
#include "vtoon_recorder.hpp"
struct Sample {
    std::atomic<unsigned> ready{};
    Stats data{};
    UINT indices{}, instances{};
};
inline Sample samples[512]{};
inline std::atomic<bool> anyDraw{};
// M2: set by the plugin AFTER Start (the hooks go in first and the files of the M2 are read later) when VToonTrace.ini says `m2_morph = 1` and an avatar was loaded; null until then and otherwise
// (every hook below is then inert). The hooks of the game's threads read it while the init thread writes it: release on the store, acquire on every read (audit 68: Opus 6).
struct M2Pointer {
    std::atomic<u2r_morph_rt::Runtime*> value{nullptr};
    M2Pointer& operator=(u2r_morph_rt::Runtime* runtime) {
        value.store(runtime, std::memory_order_release);
        return *this;
    }
    operator u2r_morph_rt::Runtime*() const { return value.load(std::memory_order_acquire); }
    u2r_morph_rt::Runtime* operator->() const { return value.load(std::memory_order_acquire); }
};
inline M2Pointer g_m2;
inline std::atomic<bool> g_m2Ready{false};  // set once the M2 is loaded and wired: the script thread reads this, never the plain pointer above
// These callbacks run on the game's loader threads. No CRT formatting,
// allocations, semantic strings or input layout pointer walks here.
inline std::atomic<UINT> invalidHeaders{}, invalidStreams{};
inline std::atomic<UINT> streamCalls{}, streamReturns{}, streamFailed{}, streamParseFailed{};
// Compact copy for the worker. Do not retain pointers to the pipeline stream.
struct AlphaState {
    struct Target {
        BYTE mask{}, blend{}, src{}, dst{}, op{}, srcA{}, dstA{}, opA{};
    } targets[5]{};
    BYTE independent{}, depthTest{}, depthWrite{}, depthFunc{}, cull{}, coverage{};
    void Read(const D3D12_GRAPHICS_PIPELINE_STATE_DESC& d) {
        independent = BYTE(d.BlendState.IndependentBlendEnable != 0);
        coverage = BYTE(d.BlendState.AlphaToCoverageEnable != 0);
        depthTest = BYTE(d.DepthStencilState.DepthEnable != 0);
        depthWrite = BYTE(d.DepthStencilState.DepthWriteMask);
        depthFunc = BYTE(d.DepthStencilState.DepthFunc);
        cull = BYTE(d.RasterizerState.CullMode);
        for (UINT i=0; i<5; ++i) {
            const auto& t = d.BlendState.RenderTarget[independent ? i : 0];
            targets[i] = {t.RenderTargetWriteMask, BYTE(t.BlendEnable != 0),
                BYTE(t.SrcBlend), BYTE(t.DestBlend), BYTE(t.BlendOp),
                BYTE(t.SrcBlendAlpha), BYTE(t.DestBlendAlpha), BYTE(t.BlendOpAlpha)};
        }
    }
};
struct Pipeline {
    AlphaState alpha{};
    std::atomic<State*> state{};
    DXGI_FORMAT targets[8]{}, depth{};
    UINT count{}, samples{};
    bool blend{}, lossy{};  // lossy: the stream had state the descriptor cannot carry (see ReadGraphics)
    SIZE_T vertexBytes{}, pixelBytes{};
    UINT64 vertexKey{}, pixelKey{};
    const char* origin{};
    uintptr_t root{};
};
#include "vtoon_filter_table.hpp"
enum class Gen9Pass { Other, Opaque, Alpha };
inline Gen9Pass PassFor(const Pipeline& p, const Stats& draw, UINT instances) {
    if (instances != 1 || !draw.depth || draw.targets != 5 || p.count != 5 ||
        p.depth != DXGI_FORMAT_D32_FLOAT_S8X24_UINT || p.samples != 1 ||
        p.targets[3] != DXGI_FORMAT_B8G8R8A8_UNORM || p.targets[4] != DXGI_FORMAT_R16G16_FLOAT)
        return Gen9Pass::Other;
    if (p.blend) {
        if (p.targets[0] == DXGI_FORMAT_R16G16B16A16_FLOAT && p.targets[1] == DXGI_FORMAT_R16_FLOAT &&
            p.targets[2] == DXGI_FORMAT_R8_UNORM && draw.stride == 72 &&
            ((p.vertexKey == 0x9B0AF7FD89BA62D7ull && p.pixelKey == 0x56445B75354D20ECull) ||
             (p.vertexKey == 0x8A5A3862D272986Aull && p.pixelKey == 0x322AC1288BDB5DF8ull) ||
             (p.vertexKey == 0x033E35DFFC7BC78Dull && p.pixelKey == 0x808E8A2D050CFF87ull)))
            return Gen9Pass::Alpha;
        return Gen9Pass::Other;
    }
    for (UINT i = 0; i < 3; ++i)
        if (p.targets[i] != DXGI_FORMAT_B8G8R8A8_UNORM) return Gen9Pass::Other;
    if (draw.stride == 72 &&
        ((p.vertexKey == 0x65358D10FECB8982ull && p.pixelKey == 0x8569A4BA5A0C9DEEull) ||
         (p.vertexKey == 0x22EA234663622D43ull && p.pixelKey == 0xD0BD1ED22D8C0CACull)))
        return Gen9Pass::Opaque;
    if (draw.stride == 64 && p.vertexKey == 0x99DE5F26AEA95A46ull && p.pixelKey == 0x095424E1903F4712ull)
        return Gen9Pass::Opaque;
    return Gen9Pass::Other;
}
inline Gen9Pass Classify(const Pipeline& p, const Stats& draw, UINT indices, UINT instances) {
    return MatchesMesh(draw, indices) ? PassFor(p,draw,instances) : Gen9Pass::Other;
}
// Optional Story Mode UV diagnostic. Use the game's VS and root layout in
// place, rerun only depth-equal opaque fragments, preserve all non-RGB data.
// Record only the register layout for linking our replacement PS. A cached
// stream can have an unavailable shader blob. Never chase pointers outside it.
inline void ReadInputLayout(D3D12_SHADER_BYTECODE code, char* output, size_t size) {
    if (!code.pShaderBytecode || code.BytecodeLength < 32 || !size) return;
    __try {
        auto bytes = static_cast<const BYTE*>(code.pShaderBytecode);
        if (std::memcmp(bytes,"DXBC",4)) return;
        UINT chunks{};
        std::memcpy(&chunks,bytes+28,4);
        if (chunks > 64 || chunks*4+32 > code.BytecodeLength) return;
        for (UINT i=0;i<chunks;++i) {
            UINT offset{};
            std::memcpy(&offset,bytes+32+4*i,4);
            if (offset > code.BytecodeLength-16) continue;
            auto chunk = bytes+offset;
            const bool modern = std::memcmp(chunk,"ISG1",4)==0;
            if (!modern && std::memcmp(chunk,"ISGN",4)) continue;
            UINT length{},count{},start{};
            std::memcpy(&length,chunk+4,4);
            std::memcpy(&count,chunk+8,4);
            std::memcpy(&start,chunk+12,4);
            const UINT stride = modern ? 32 : 24;
            if (length > code.BytecodeLength-offset-8 || start > length ||
                count > 32 || count*stride > length-start) return;
            auto base = chunk+8;
            size_t used=0;
            for(UINT j=0;j<count;++j) {
                const BYTE* field = base+start+j*stride+(modern ? 4 : 0);
                UINT name{}, semantic{},reg{};
                std::memcpy(&name,field,4);
                std::memcpy(&semantic,field+4,4);
                std::memcpy(&reg,field+16,4);
                if (name>=length) return;
                const int n=std::snprintf(output+used,size-used,"%.*s%u@%u/%x ",
                    int((std::min)(16u,length-name)),reinterpret_cast<const char*>(base+name),semantic,reg,UINT(field[20]));
                if (n<0 || size_t(n)>=size-used) return;
                used+=size_t(n);
            }
            return;
        }
    } __except (EXCEPTION_EXECUTE_HANDLER) { output[0]=0; }
}

struct Preview {
    std::atomic<State*> source{};
    Pipeline* pipeline{};
    ComPtr<ID3D12RootSignature> extended;
    ComPtr<State> keepSource, replacement, ancillary, hair, maskOnly, pedCompare, pedMain, furFins, furMask;
    HRESULT furFinsStatus{S_OK}, furMaskStatus{S_OK}; // what creating the fur pipelines answered (S_OK too when they were never tried)
    bool forward{};
    char inputs[384]{};
    const char* stage{"extend"};
    HRESULT status{E_PENDING};
};
inline Preview previews[64]{};
inline std::atomic<UINT> previewCount{}, replayCount{};
struct DeferredPreview {
    std::atomic<State*> source{};
    uintptr_t root{};
    ComPtr<ID3D12RootSignature> extended;
    ComPtr<State> keepSource, replacement;
    UINT64 vertexKey{}, pixelKey{};
    bool probe{}; // built with the constant probe's extra root parameter
    bool nativeRay{}; // the overlay variant that takes the game's own camera-to-pixel ray (TEXCOORD1)
    HRESULT status{E_PENDING};
};
inline DeferredPreview deferredPreviews[16]{};
inline std::atomic<UINT> deferredPreviewCount{};
inline bool deferredEnabled{};
inline bool previewEnabled{}, atlasEnabled{}, inputsEnabled{}, litEnabled{}, materialEnabled{}, parityEnabled{}, allowUntagged{}, cbProbeEnabled{}, cbProbeAlphaMode{};
inline HRESULT ExtendFor(Device*, uintptr_t, ID3D12RootSignature**);
inline HRESULT ExtendDeferredFor(Device*, uintptr_t, ID3D12RootSignature**, bool withProbeUav = false);
inline HRESULT ExtendProbeFor(Device*, uintptr_t, ID3D12RootSignature**);
inline std::atomic<UINT> missedTables{}, alphaDraws{}, splitDraws{};
inline std::atomic<UINT> tbnPipelines{}, tbnFallbacks{}; // normal-map pipelines created / refused
inline std::atomic<UINT> woundPipelines{}, woundFallbacks{}; // pipelines that carry the game's blood and wounds created / refused (the draw then keeps the colour without them)
inline bool forwardEnabled{};
// F10 reloads the INI while the command lists are being recorded on other threads. A reader takes ONE snapshot per draw and
// the reload thread fills the next slot of a small ring and publishes it with a release store, so a draw never sees a half
// written struct or a mix of the old and the new values.
inline vtoon_gen9::Opacity opacityRing[4]{};
inline std::atomic<unsigned> opacityHead{};
// Seconds since the first overlay or translucent draw: the clock of the blinking and scrolling emission (the same in both passes)
inline float EmissionSeconds() {
    static const ULONGLONG emissionStart = GetTickCount64();
    return static_cast<float>(static_cast<double>(GetTickCount64() - emissionStart) * 0.001);
}
// A copy that is checked afterwards: the slot can only be rewritten after the head moved four steps (the writer fills slot head + k
// before publishing it), so a copy taken while the head moved less than three steps is whole.
inline vtoon_gen9::Opacity CurrentOpacity() {
    for (;;) {
        const unsigned head = opacityHead.load(std::memory_order_acquire);
        const vtoon_gen9::Opacity copy = opacityRing[head & 3u];
        std::atomic_thread_fence(std::memory_order_acquire);
        if (opacityHead.load(std::memory_order_relaxed) - head < 3u) return copy;
    }
}
inline void PublishOpacity(const vtoon_gen9::Opacity& value) {
    const unsigned next = opacityHead.load(std::memory_order_relaxed) + 1u;
    opacityRing[next & 3u] = value;
    opacityHead.store(next, std::memory_order_release);
}
inline bool CompatibleAlpha(const Graphics& d) {
    const auto& rt = d.BlendState.RenderTarget[0];
    const auto& z = d.DepthStencilState;
    return d.NumRenderTargets == 5 && d.BlendState.IndependentBlendEnable &&
        !d.BlendState.AlphaToCoverageEnable && rt.BlendEnable &&
        rt.SrcBlend == D3D12_BLEND_SRC_ALPHA && rt.DestBlend == D3D12_BLEND_INV_SRC_ALPHA &&
        rt.BlendOp == D3D12_BLEND_OP_ADD && rt.RenderTargetWriteMask == D3D12_COLOR_WRITE_ENABLE_ALL &&
        z.DepthEnable && z.DepthFunc != 0 && d.RasterizerState.FillMode != 0;
}
// The native shader produces alpha, motion vectors and other ancillary data
// exactly once. Our straight-alpha passes alone contribute RGB to target 0.
inline HRESULT BuildForward(Device* device, Graphics copy, Preview& entry) {
    ReadInputLayout(copy.PS,entry.inputs,sizeof(entry.inputs));
    entry.stage = "layout";
    if (!CompatibleAlpha(copy)) return E_NOTIMPL;
    auto& z = copy.DepthStencilState;
    const bool split = CurrentOpacity().writeHair && z.DepthWriteMask == D3D12_DEPTH_WRITE_MASK_ALL;
    auto& rt = copy.BlendState.RenderTarget[0];
    rt.RenderTargetWriteMask = D3D12_COLOR_WRITE_ENABLE_ALPHA;
    z.DepthWriteMask = D3D12_DEPTH_WRITE_MASK_ZERO;
    entry.stage = "native";
    HRESULT hr = originalCreate(device,&copy,IID_PPV_ARGS(&entry.ancillary));
    if (FAILED(hr)) return hr;
    copy.pRootSignature = entry.extended.Get();
    const bool useTbn = vtoon_gen9::HasTangentInputs(entry.inputs);
    copy.PS = useTbn ? D3D12_SHADER_BYTECODE{g_forwardTbn, sizeof(g_forwardTbn)}
                     : D3D12_SHADER_BYTECODE{g_forward, sizeof(g_forward)};
    rt.RenderTargetWriteMask = D3D12_COLOR_WRITE_ENABLE_RED | D3D12_COLOR_WRITE_ENABLE_GREEN |
                               D3D12_COLOR_WRITE_ENABLE_BLUE;
    for (UINT i=1; i<5; ++i) {
        copy.BlendState.RenderTarget[i].RenderTargetWriteMask = 0;
        copy.BlendState.RenderTarget[i].BlendEnable = FALSE;
    }
    z.StencilWriteMask = 0;
    if (split) {
        z.DepthWriteMask = D3D12_DEPTH_WRITE_MASK_ALL;
        entry.stage = "hair";
        hr = originalCreate(device,&copy,IID_PPV_ARGS(&entry.hair));
        if (FAILED(hr) && useTbn) {
            copy.PS = {g_forward, sizeof(g_forward)};
            hr = originalCreate(device,&copy,IID_PPV_ARGS(&entry.hair));
        }
        if (FAILED(hr)) return hr;
        z.DepthWriteMask = D3D12_DEPTH_WRITE_MASK_ZERO;
    }
    entry.stage = "remaining";
    hr = originalCreate(device,&copy,IID_PPV_ARGS(&entry.replacement));
    if (FAILED(hr) && useTbn && !entry.hair) {
        copy.PS = {g_forward, sizeof(g_forward)};
        hr = originalCreate(device,&copy,IID_PPV_ARGS(&entry.replacement));
    }
    if (SUCCEEDED(hr)) entry.stage = "ready";
    return hr;
}
#include "vtoon_overlay_pipelines.hpp"
#include "vtoon_ped_compare.hpp"
#include "vtoon_fur_draw.hpp"
#include "vtoon_mask_pipeline.hpp"
inline void BuildPreview(Device* device, Pipeline& p, const Graphics& desc, State* state) {
    if (!previewEnabled || !desc.pRootSignature || !desc.VS.pShaderBytecode ||
        desc.PrimitiveTopologyType != D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE ||
        desc.GS.BytecodeLength || desc.HS.BytecodeLength || desc.DS.BytecodeLength ||
        desc.StreamOutput.NumEntries) return;
    const auto pass = PassFor(p, Stats{nullptr,nullptr,5,72,0,true}, 1);
    const bool forward = (forwardEnabled && pass == Gen9Pass::Alpha);
    if (!forward && pass != Gen9Pass::Opaque &&
        PassFor(p, Stats{nullptr,nullptr,5,64,0,true}, 1) != Gen9Pass::Opaque) return;
    const UINT slot = previewCount.fetch_add(1);
    if (slot >= _countof(previews)) return;
    auto& entry = previews[slot];
    Graphics copy = desc;
    copy.CachedPSO = {};
    if (cbProbeEnabled) {
        if (cbProbeAlphaMode && !forward) return;
        if (!cbProbeAlphaMode && forward) return;
        entry.status = ExtendProbeFor(device, p.root, &entry.extended);
        if (FAILED(entry.status)) {
            entry.keepSource = state;
            entry.source.store(state, std::memory_order_release);
            return;
        }
        entry.forward = forward;
        copy.pRootSignature = entry.extended.Get();
        copy.PS = forward ? D3D12_SHADER_BYTECODE{g_cbProbeAlpha, sizeof(g_cbProbeAlpha)}
                          : D3D12_SHADER_BYTECODE{g_cbProbeOpaque, sizeof(g_cbProbeOpaque)};
        copy.RasterizerState = {};
        copy.RasterizerState.FillMode = D3D12_FILL_MODE_SOLID;
        copy.RasterizerState.CullMode = D3D12_CULL_MODE_NONE;
        copy.RasterizerState.DepthClipEnable = TRUE;
        copy.SampleMask = UINT_MAX;
        copy.DepthStencilState = {};
        copy.DepthStencilState.DepthEnable = TRUE;
        copy.DepthStencilState.DepthWriteMask = D3D12_DEPTH_WRITE_MASK_ZERO;
        copy.DepthStencilState.DepthFunc = D3D12_COMPARISON_FUNC_EQUAL;
        copy.DepthStencilState.FrontFace = copy.DepthStencilState.BackFace = {
            D3D12_STENCIL_OP_KEEP, D3D12_STENCIL_OP_KEEP,
            D3D12_STENCIL_OP_KEEP, D3D12_COMPARISON_FUNC_ALWAYS};
        copy.BlendState = {};
        copy.BlendState.IndependentBlendEnable = TRUE;
        for (auto& rt : copy.BlendState.RenderTarget) {
            rt.SrcBlend = rt.SrcBlendAlpha = D3D12_BLEND_ONE;
            rt.DestBlend = rt.DestBlendAlpha = D3D12_BLEND_ZERO;
            rt.BlendOp = rt.BlendOpAlpha = D3D12_BLEND_OP_ADD;
            rt.LogicOp = D3D12_LOGIC_OP_NOOP;
            rt.RenderTargetWriteMask = 0;
        }
        entry.status = originalCreate(device, &copy, IID_PPV_ARGS(&entry.replacement));
        entry.pipeline = &p;
        entry.keepSource = state;
        entry.source.store(state, std::memory_order_release);
        return;
    }
    if (materialEnabled) {
        entry.status = ExtendFor(device, p.root, &entry.extended);
        if (FAILED(entry.status)) {
            entry.keepSource = state;
            entry.source.store(state, std::memory_order_release);
            return;
        }
        if (forward) {
            entry.forward = true;
            entry.pipeline = &p;
            entry.keepSource = state;
            entry.status = BuildForward(device, copy, entry);
            entry.source.store(state, std::memory_order_release);
            return;
        }
        copy.pRootSignature = entry.extended.Get();
        ReadInputLayout(copy.PS, entry.inputs, sizeof(entry.inputs));
        const bool useTbn = parityEnabled && vtoon_gen9::HasTangentInputs(entry.inputs);
        // the game's vertex shader of a ped with damage also writes the damage coordinates (TEXCOORD7, after the tangent frame)
        // (the cutscene pair, 22EA2346 / D0BD1ED2, declares TEXCOORD7 too, but its root signature has no t8 and its own pixel shader draws no damage: only the standard pair A takes the variant)
        const bool useWounds = useTbn && vtoon_gen9::HasDamageInput(entry.inputs) &&
                               p.vertexKey == 0x65358D10FECB8982ull && p.pixelKey == 0x8569A4BA5A0C9DEEull;
        if (useWounds) copy.PS = {g_parityTbnDamage, sizeof(g_parityTbnDamage)};
        else if (useTbn) copy.PS = {g_parityTbn, sizeof(g_parityTbn)};
        else if (parityEnabled) copy.PS = {g_parity, sizeof(g_parity)};
        else copy.PS = {g_material, sizeof(g_material)};
    } else if (litEnabled) copy.PS = {g_lit, sizeof(g_lit)};
    else if (inputsEnabled) copy.PS = {g_inputPreview, sizeof(g_inputPreview)};
    else if (atlasEnabled) copy.PS = {g_atlasPreview, sizeof(g_atlasPreview)};
    else copy.PS = {g_uvPreview, sizeof(g_uvPreview)};
    copy.RasterizerState = {};
    copy.RasterizerState.FillMode = D3D12_FILL_MODE_SOLID;
    copy.RasterizerState.CullMode = (materialEnabled && desc.RasterizerState.CullMode != 0)
        ? desc.RasterizerState.CullMode : D3D12_CULL_MODE_NONE;
    copy.RasterizerState.FrontCounterClockwise = desc.RasterizerState.FrontCounterClockwise;
    copy.RasterizerState.DepthClipEnable = TRUE;
    copy.SampleMask = UINT_MAX;
    auto& depth = copy.DepthStencilState;
    depth = {};
    depth.DepthEnable = TRUE;
    depth.DepthWriteMask = D3D12_DEPTH_WRITE_MASK_ZERO;
    depth.DepthFunc = D3D12_COMPARISON_FUNC_EQUAL;
    depth.FrontFace = depth.BackFace = {D3D12_STENCIL_OP_KEEP, D3D12_STENCIL_OP_KEEP,
                                       D3D12_STENCIL_OP_KEEP, D3D12_COMPARISON_FUNC_ALWAYS};
    copy.BlendState = {};
    copy.BlendState.IndependentBlendEnable = TRUE;
    for (auto& rt : copy.BlendState.RenderTarget) {
        rt.SrcBlend = rt.SrcBlendAlpha = D3D12_BLEND_ONE;
        rt.DestBlend = rt.DestBlendAlpha = D3D12_BLEND_ZERO;
        rt.BlendOp = rt.BlendOpAlpha = D3D12_BLEND_OP_ADD;
        rt.LogicOp = D3D12_LOGIC_OP_NOOP;
    }
    copy.BlendState.RenderTarget[0].RenderTargetWriteMask =
        D3D12_COLOR_WRITE_ENABLE_RED | D3D12_COLOR_WRITE_ENABLE_GREEN | D3D12_COLOR_WRITE_ENABLE_BLUE;
    // The parity shader also writes specular and ambient terms. Leave native coverage, normals,
    // motion vectors and all alpha channels untouched.
    if (materialEnabled && parityEnabled) {
        copy.BlendState.RenderTarget[2].RenderTargetWriteMask = copy.BlendState.RenderTarget[0].RenderTargetWriteMask;
        // Bound ambient occlusion only on classified opaque character draws.
        // Keep the blue and alpha channels of the native fourth target.
        auto& ambient = copy.BlendState.RenderTarget[3];
        ambient.RenderTargetWriteMask = D3D12_COLOR_WRITE_ENABLE_RED | D3D12_COLOR_WRITE_ENABLE_GREEN;
        ambient.BlendEnable = TRUE;
        ambient.BlendOp = D3D12_BLEND_OP_ADD;
        ambient.SrcBlend = D3D12_BLEND_SRC_ALPHA;
        ambient.DestBlend = D3D12_BLEND_INV_SRC_ALPHA;
    }
    entry.stage = "opaque-tbn";
    entry.status = originalCreate(device, &copy, IID_PPV_ARGS(&entry.replacement));
    if (FAILED(entry.status) && materialEnabled && parityEnabled &&
        copy.PS.pShaderBytecode == g_parityTbnDamage) {
        entry.stage = "opaque-nowounds";  // the draw keeps the normal maps and loses only the blood
        woundFallbacks.fetch_add(1, std::memory_order_relaxed);
        copy.PS = {g_parityTbn, sizeof(g_parityTbn)};
        entry.status = originalCreate(device, &copy, IID_PPV_ARGS(&entry.replacement));
    }
    if (FAILED(entry.status) && materialEnabled && parityEnabled &&
        copy.PS.pShaderBytecode == g_parityTbn) {
        entry.stage = "opaque-notbn";
        tbnFallbacks.fetch_add(1, std::memory_order_relaxed);
        copy.PS = {g_parity, sizeof(g_parity)};
        entry.status = originalCreate(device, &copy, IID_PPV_ARGS(&entry.replacement));
    }
    if (SUCCEEDED(entry.status)) {
        entry.stage = "ready";
        if (copy.PS.pShaderBytecode == g_parityTbnDamage) woundPipelines.fetch_add(1, std::memory_order_relaxed);  // the replay carries the blood (the mask counts its own refusals)
        BuildPedCompare(device, desc, p, entry);
        BuildPedMain(device, desc, p, entry);
        if (materialEnabled && parityEnabled && deferredEnabled) {
            Graphics maskCopy = copy;
            // the overlay shades from the mask, so the mask needs the normal maps (and the wounds) the replacement got
            const HRESULT maskStatus = CreateMaskOnly(device, maskCopy, copy.PS.pShaderBytecode, entry.maskOnly);
            if (FAILED(maskStatus)) entry.maskOnly.Reset();
            else BuildPedFur(device, desc, p, entry, maskCopy);
        }
    }

    entry.pipeline = &p;
    entry.keepSource = state;
    entry.source.store(state, std::memory_order_release);
}
inline const Preview* PreviewFor(const Stats& info, UINT indices, UINT instances) {
    if (!previewEnabled || !info.state || info.targets != 5 || !info.depth) return nullptr;
    const UINT limit = previewCount.load();
    for (UINT i = 0; i < limit && i < _countof(previews); ++i) {
        const auto& item = previews[i];
        if (item.source.load(std::memory_order_acquire) == info.state && item.replacement &&
            Classify(*item.pipeline, info, indices, instances) ==
                (item.forward ? Gen9Pass::Alpha : Gen9Pass::Opaque)) return &item;
    }
    return nullptr;
}
inline Pipeline records[32768]{};
inline std::atomic<UINT> created{};
inline UINT64 ShaderKey(D3D12_SHADER_BYTECODE code) {
    UINT64 key{};
    if (!code.pShaderBytecode || code.BytecodeLength < 20) return 0;
    // A cached descriptor may not provide readable shader bytes. Only
    // protect our optional header read, never the real D3D12 call.
    __try {
        const auto* p = static_cast<const unsigned char*>(code.pShaderBytecode);
        if (!std::memcmp(p, "DXBC", 4)) std::memcpy(&key, p + 4, sizeof(key));
    } __except (GetExceptionCode() == EXCEPTION_ACCESS_VIOLATION ?
                EXCEPTION_EXECUTE_HANDLER : EXCEPTION_CONTINUE_SEARCH) {
        invalidHeaders.fetch_add(1, std::memory_order_relaxed);
        return 0;
    }
    return key;
}
inline Device* traceDevice{};
inline HRESULT Observe(HRESULT result, const Graphics* desc, void** output, const char* origin) {
    if (SUCCEEDED(result) && enabled.load(std::memory_order_relaxed) && output && *output && desc && desc->NumRenderTargets <= 8) {
        const UINT pos = created.fetch_add(1);
        if (pos < _countof(records)) {
            auto& record = records[pos];
            record.origin = origin;
            record.count = desc->NumRenderTargets;
            std::memcpy(record.targets, desc->RTVFormats, sizeof(record.targets));
            record.depth = desc->DSVFormat;
            record.samples = desc->SampleDesc.Count;
            record.blend = desc->BlendState.RenderTarget[0].BlendEnable != 0;
            if (record.blend && record.count == 5) record.alpha.Read(*desc);
            record.vertexBytes = desc->VS.BytecodeLength;
            record.pixelBytes = desc->PS.BytecodeLength;
            record.lossy = g_streamLossy;
            record.vertexKey = ShaderKey(desc->VS);
            record.pixelKey = ShaderKey(desc->PS);
            record.root = reinterpret_cast<uintptr_t>(desc->pRootSignature);
            record.state.store(static_cast<State*>(*output), std::memory_order_release);
            if (previewEnabled && !std::strcmp(origin, "cached-stream"))
                BuildPreview(traceDevice, record, *desc, static_cast<State*>(*output));
            if (deferredEnabled && IsDeferredLightingMatch(record))
                BuildDeferredPreview(traceDevice, record, *desc, static_cast<State*>(*output));
            KeepPedShaders(*desc, record.vertexKey, record.pixelKey);
        }
    }
    return result;
}

inline HRESULT STDMETHODCALLTYPE Create(Device* device, const Graphics* desc, REFIID iid, void** output) {
    return Observe(originalCreate(device, desc, iid, output), desc, output, "graphics");
}
using Library = ID3D12PipelineLibrary;
using LibraryNext = ID3D12PipelineLibrary1;
inline HRESULT (STDMETHODCALLTYPE* originalLoad)(Library*, LPCWSTR, const Graphics*, REFIID, void**);
// Retain only serialized root signatures, never shader code or COM references.
// Deserialization is deferred to the trace worker.
struct RootSnapshot {
    std::atomic<uintptr_t> id{};
    SIZE_T length{};
    const unsigned char* bytes{};
};
inline RootSnapshot roots[16384]{};
inline unsigned char rootArena[128u << 20]{};
inline std::atomic<SIZE_T> rootUsed{};
inline std::atomic<UINT> rootCount{};
inline HRESULT (STDMETHODCALLTYPE* originalRoot)(Device*, UINT, const void*, SIZE_T, REFIID, void**);
inline HRESULT STDMETHODCALLTYPE Root(Device* device, UINT mask, const void* bytes, SIZE_T size, REFIID iid, void** output) {
    const HRESULT hr = originalRoot(device, mask, bytes, size, iid, output);
    if (SUCCEEDED(hr) && output && *output && bytes && size && size <= 65536 &&
        enabled.load(std::memory_order_relaxed)) {
        const UINT index = rootCount.fetch_add(1);
        if (index < _countof(roots)) {
            auto& root = roots[index];
            const auto offset = rootUsed.fetch_add((size + 7) & ~SIZE_T(7));
            if (offset > sizeof(rootArena) - size) return hr;
            std::memcpy(rootArena + offset, bytes, size);
            root.bytes = rootArena + offset;
            root.length = size;
            root.id.store(reinterpret_cast<uintptr_t>(*output), std::memory_order_release);
        }
    }
    return hr;
}
inline HRESULT ExtendFor(Device* device, uintptr_t id, ID3D12RootSignature** out) {
    for (UINT i = (std::min)(rootCount.load(), UINT(_countof(roots))); i > 0; --i) {
        const auto& root = roots[i-1];
        if (root.id.load(std::memory_order_acquire) == id)
            return vtoon_gen9::Extend(device,root.bytes,root.length,out);
    }
    return E_FAIL;
}
inline HRESULT ExtendDeferredFor(Device* device, uintptr_t id, ID3D12RootSignature** out, bool withProbeUav) {
    for (UINT i = (std::min)(rootCount.load(), UINT(_countof(roots))); i > 0; --i) {
        const auto& root = roots[i - 1];
        if (root.id.load(std::memory_order_acquire) == id)
            return vtoon_gen9::ExtendDeferred(device, root.bytes, root.length, out, withProbeUav);
    }
    return E_FAIL;
}
inline HRESULT ExtendProbeFor(Device* device, uintptr_t id, ID3D12RootSignature** out) {
    for (UINT i = (std::min)(rootCount.load(), UINT(_countof(roots))); i > 0; --i) {
        const auto& root = roots[i-1];
        if (root.id.load(std::memory_order_acquire) == id)
            return vtoon_gen9::ExtendWithProbeUav(device,root.bytes,root.length,out);
    }
    return E_FAIL;
}
inline HRESULT (STDMETHODCALLTYPE* originalCached)(LibraryNext*, LPCWSTR, const Stream*, REFIID, void**);
inline HRESULT (STDMETHODCALLTYPE* originalReset)(List*, ID3D12CommandAllocator*, State*);

inline HRESULT STDMETHODCALLTYPE Load(Library* library, LPCWSTR name, const Graphics* desc, REFIID iid, void** output) {
    return Observe(originalLoad(library, name, desc, iid, output), desc, output, "library");
}
inline HRESULT ObserveStream(HRESULT status, const Stream* stream, void** output, const char* origin) {
    if (FAILED(status)) { streamFailed.fetch_add(1, std::memory_order_relaxed); return status; }
    Graphics desc{};
    if (stream && ReadGraphics(*stream, desc)) Observe(status, &desc, output, origin);
    else streamParseFailed.fetch_add(1, std::memory_order_relaxed);
    return status;
}

inline HRESULT STDMETHODCALLTYPE LoadStream(LibraryNext* library, LPCWSTR name, const Stream* stream, REFIID iid, void** output) {
    streamCalls.fetch_add(1, std::memory_order_relaxed);
    HRESULT result = originalCached(library, name, stream, iid, output);
    ObserveStream(result, stream, output, "cached-stream");
    streamReturns.fetch_add(1, std::memory_order_relaxed);
    return result;
}
inline HRESULT STDMETHODCALLTYPE Reset(List* list, ID3D12CommandAllocator* allocator, State* state) {
    HRESULT status = originalReset(list, allocator, state);
    if (SUCCEEDED(status)) {
        if (auto* info = Current(list, true)) *info = Stats{list, state};
    }
    return status;
}
inline void STDMETHODCALLTYPE SetState(List* list, State* pipeline) {
    if (auto* info = Current(list)) info->state = pipeline;
    originalState(list, pipeline);
}
inline std::atomic<UINT> materialViewport{};
inline void (STDMETHODCALLTYPE* originalViewports)(List*,UINT,const D3D12_VIEWPORT*);
inline void STDMETHODCALLTYPE Viewports(List* list, UINT count, const D3D12_VIEWPORT* views) {
    if (auto* info = Current(list)) {
        info->viewport = 0;
        if (count == 1 && views && views->Width > 0 && views->Height > 0 &&
            views->Width < 65535 && views->Height < 65535)
            info->viewport = (UINT(views->Width + 0.5f) << 16) | UINT(views->Height + 0.5f);
    }
    originalViewports(list,count,views);
}
inline void STDMETHODCALLTYPE Targets(List* list, UINT count, const D3D12_CPU_DESCRIPTOR_HANDLE* colors,
                                      BOOL contiguous, const D3D12_CPU_DESCRIPTOR_HANDLE* depth) {
    if (auto* info = Current(list)) {
        info->targets = count;
        info->depth = depth != nullptr;
        info->rt0Handle = (count > 0 && colors) ? colors[0].ptr : 0;
        if (vtoon_gen9::g_gbufTrack.load(std::memory_order_relaxed)) vtoon_gen9::NoteTargets(info->pedRt, count, colors, contiguous, depth);
    }
    originalTargets(list, count, colors, contiguous, depth);
}
inline void STDMETHODCALLTYPE Vertex(List* list, UINT first, UINT count, const D3D12_VERTEX_BUFFER_VIEW* views) {
    if (!first && count && views) {
        if (auto* info = Current(list)) {
            info->stride = views->StrideInBytes;
            info->bytes = views->SizeInBytes;
            info->vertexAddress = views->BufferLocation;
        }
    }
    originalVertex(list, first, count, views);
}
inline void STDMETHODCALLTYPE BindRoot(List* list, ID3D12RootSignature* root) {
    if (auto* info = Current(list)) info->tables.Bind(root);
    vtoon_gen9::setRoot(list,root);
}
inline void STDMETHODCALLTYPE BindTable(List* list, UINT index, D3D12_GPU_DESCRIPTOR_HANDLE gpu) {
    if (index < 3) {
        if (auto* info = Current(list)) info->tables.gpu[index] = gpu;
    }
    vtoon_gen9::setTable(list,index,gpu);
}
inline void STDMETHODCALLTYPE BindHeaps(List* list, UINT count, ID3D12DescriptorHeap* const* heaps) {
    if (auto* info = Current(list)) {
        for (auto& gpu : info->tables.gpu) gpu = {};
    }
    vtoon_gen9::setHeaps(list,count,heaps);
}
inline void STDMETHODCALLTYPE Draw(List* list, UINT indices, UINT instances, UINT start, INT base, UINT first) {
    const Preview* preview{};
    vtoon_gen9::Tables tables{};
    State* source{};
    if (enabled.load(std::memory_order_relaxed)) {
        if (!anyDraw.load(std::memory_order_relaxed)) anyDraw.store(true);
        if (g_m2 && g_m2->WantsIndices(indices)) {  // every LOD of the avatars the M2 poses, not only the meshes of the geometry table
            if (const auto* meshDraw = Current(list)) g_m2->OnDraw(indices, meshDraw->stride, meshDraw->bytes, meshDraw->vertexAddress);
        }
        if (vtoon_gen9::g_defProbeEnabled && indices <= 6u) {
            if (const auto* curD = Current(list))
                vtoon_gen9::ObserveDeferredCandidate(curD->state, indices, instances, curD->targets, curD->depth, curD->viewport, true);
        }
        if (HasCount(indices)) {
            if (const auto* current = Current(list)) {
                const auto& info = *current;
                preview = PreviewFor(info, indices, instances);
                source = info.state;
                if (preview && preview->extended) {
                    if (info.viewport) materialViewport.store(info.viewport,std::memory_order_relaxed);
                    tables = info.tables;
                    if (!tables.Complete(reinterpret_cast<ID3D12RootSignature*>(preview->pipeline->root)) ||
                        !vtoon_gen9::frame.load() ||
                        (!cbProbeEnabled && (!vtoon_gen9::g_assetsReady.load(std::memory_order_acquire) || !vtoon_gen9::masks ||
                            !vtoon_gen9::g_transfer.ready.load(std::memory_order_acquire) ||
                            !vtoon_gen9::bumpMaps.mainNormal || !vtoon_gen9::bumpMaps.bumpSecond || !vtoon_gen9::profileBuffer)) ||
                        (cbProbeEnabled && !vtoon_gen9::cbProbe.gpuBuffer)) {
                        missedTables.fetch_add(1,std::memory_order_relaxed);
                        preview = nullptr;
                    }
                }
                const auto key = (reinterpret_cast<uintptr_t>(info.state) >> 5) ^ (indices * 131u) ^ info.targets ^ (info.bytes >> 3);
                for (UINT probe = 0; probe < 16; ++probe) {
                    auto& slot = samples[(key + probe) % _countof(samples)];
                    unsigned available = slot.ready.load();
                    if (available == 0 && slot.ready.compare_exchange_strong(available, 1)) {
                        slot.data = info;
                        slot.indices = indices;
                        slot.instances = instances;
                        slot.ready.store(2);
                        break;
                    }
                    if (available >= 2 && slot.indices == indices && slot.data.state == info.state &&
                        slot.data.targets == info.targets && slot.data.bytes == info.bytes &&
                        slot.data.stride == info.stride) break;
                }
            }
        }
    }
    if (preview && preview->forward && !cbProbeEnabled)
        originalState(list,preview->ancillary.Get());
    const bool pedReplaced = pedReplaceOn && preview && preview->pedMain && preview->extended && !preview->forward && !cbProbeEnabled;
    if (!pedReplaced) originalDraw(list, indices, instances, start, base, first);
    if (preview) {
        if (cbProbeEnabled && preview->extended) {
            if (!vtoon_gen9::cbProbe.dumpedOpaque || !vtoon_gen9::cbProbe.dumpedAlpha) {
                vtoon_gen9::Rebind(list,preview->extended.Get(),tables);
                auto lighting = vtoon_gen9::Decode(vtoon_gen9::frame.load());
                list->SetGraphicsRoot32BitConstants(3,UINT(sizeof(lighting)/4),&lighting,0);
                list->SetGraphicsRootUnorderedAccessView(4,vtoon_gen9::cbProbe.gpuBuffer->GetGPUVirtualAddress());
                originalState(list, preview->replacement.Get());
                originalDraw(list, indices, instances, start, base, first);
                vtoon_gen9::RecordCbProbeCopy(list, preview->forward);
                vtoon_gen9::Rebind(list,tables.signature,tables);
                originalState(list, source);
                replayCount.fetch_add(1, std::memory_order_relaxed);
            }
            return;
        }
        if (preview->extended) {
            vtoon_gen9::Rebind(list,preview->extended.Get(),tables);
            auto lighting = vtoon_gen9::Decode(vtoon_gen9::frame.load());
            lighting.allowUntagged = allowUntagged ? 1u : 0u;
            const auto cfg = CurrentOpacity(); // a checked copy: the reload thread may reuse the slot
            // alphaBoost is only read by the translucent pass; the mask-only pass takes rain_wetness through it
            lighting.alphaBoost = preview->forward ? cfg.boost : cfg.rainWetness;
            lighting.unityHair = (cfg.unityHair ? 1u : 0u) | (cfg.translucentSunShadow ? 2u : 0u) |
                                 (UINT(std::round(cfg.flatLight * 255.f)) << 8);  // bit 0 hair alpha, bit 1 translucent sun shadow, bits 8..15 flat_light
            lighting.layer = preview->hair ? 1u : 0u;
            lighting.bumpiness = preview->forward ? cfg.deferredGain : 1.f;
            lighting.bumpMode = cfg.bumpMode;
            if (preview->forward) {
                // the translucent pass reads no normal map, so bumpMode carries the clock of the emission as float bits
                const float seconds = EmissionSeconds();
                std::memcpy(&lighting.bumpMode, &seconds, sizeof(lighting.bumpMode));
            }
            const bool xferReady = vtoon_gen9::g_transfer.ready.load(std::memory_order_acquire);
            ID3D12Resource* hdrRt0 = nullptr;
            ID3D12Resource* maskRes = nullptr;
            ID3D12Resource* litRes = nullptr;
            UINT xferW = 0, xferH = 0;
            bool doForwardXfer = false;
            if (xferReady) {
                maskRes = vtoon_gen9::g_transfer.maskBuf.Get();
                litRes = vtoon_gen9::g_transfer.litCopyBuf.Get();
                list->SetGraphicsRootShaderResourceView(7, litRes->GetGPUVirtualAddress());
                list->SetGraphicsRootUnorderedAccessView(8, maskRes->GetGPUVirtualAddress());
                // Without the overlay (switched off, or not running: under water the game lights the scene with another pipeline) there is
                // nothing to take: its last lit frame is old, and the lit scene is the game's own dim light, not the toon light. Like the Legacy
                // (gbufActiveThisPass_), the translucent part then keeps its own light.
                const bool overlayAbsent = vtoon_gen9::OverlayAbsent(GetTickCount64(), vtoon_gen9::g_transfer.lastOverlayMs.load(std::memory_order_relaxed));
                if (preview->forward && cfg.alphaLightTransfer && deferredEnabled && overlayAbsent)
                    vtoon_gen9::g_transfer.skippedAbsentDraws.fetch_add(1u, std::memory_order_relaxed);
                if (preview->forward && cfg.alphaLightTransfer && deferredEnabled && !overlayAbsent) {
                    const auto* curInfo = Current(list);
                    const SIZE_T rt0Ptr = curInfo ? curInfo->rt0Handle : 0;
                    if (vtoon_gen9::LookupHdrRt0(rt0Ptr, hdrRt0, xferW, xferH)) {
                        lighting.reservedOne = (xferW & 0xFFFFu) | ((xferH & 0xFFFFu) << 16);
                        // bits 16..31: mask row width (the buffer), which can be wider than the render target
                        lighting.reservedTwo = ((vtoon_gen9::g_transfer.litPitch >> 8) & 0xFFu) |
                                               (1u << 8) | (cfg.xferDebug ? (1u << 9) : 0u) |
                                               ((vtoon_gen9::g_transfer.capacityW & 0xFFFFu) << 16);
                        vtoon_gen9::RecordBeginForwardXfer(list, maskRes, litRes, hdrRt0, xferW, xferH);
                        doForwardXfer = true;
                    }
                } else if (!preview->forward) {
                    lighting.reservedOne = (vtoon_gen9::g_transfer.capacityW & 0xFFFFu) |
                                           ((vtoon_gen9::g_transfer.capacityH & 0xFFFFu) << 16);
                    lighting.reservedTwo = ((vtoon_gen9::g_transfer.litPitch >> 8) & 0xFFu) |
                                           (deferredEnabled ? (1u << 10) : 0u);
                }
            }
            if (preview->forward) {
                // rain_wetness for the translucent pass: 5 bits (steps of 0.05 up to 1.5) in the free bits 11..15 of reservedTwo
                const float rain = (std::min)(1.5f, (std::max)(0.f, cfg.rainWetness));
                lighting.reservedTwo |= UINT(std::lround(rain * (31.f / 1.5f))) << 11;
                // camera depth under the water as the value bits of a half (0.1% steps, it fades fast near the surface) in bits 8..22
                // of layer (bits 0..7: the hair layer); the half packer drops negatives, NaN and what does not fit
                const float underwater = vtoon_gen9::cameraDepth.load(std::memory_order_relaxed);
                lighting.layer |= (vtoon_gen9::HalfBitsFromFloat(underwater) & 0x7FFFu) << 8;
                lighting.layer |= (cfg.alphaProbe & 15u) << 24;  // bits 24..27: the translucent pass probe (alpha_probe in the ini)  // bits 24..27: the translucent pass probe (alpha_probe in the ini)
            }
            list->SetGraphicsRootShaderResourceView(3, vtoon_gen9::masks->GetGPUVirtualAddress());
            list->SetGraphicsRoot32BitConstants(4,UINT(sizeof(lighting)/4),&lighting,0);
            list->SetGraphicsRootShaderResourceView(5, vtoon_gen9::bumpMaps.mainNormal->GetGPUVirtualAddress());
            list->SetGraphicsRootShaderResourceView(6, vtoon_gen9::bumpMaps.bumpSecond->GetGPUVirtualAddress());
            if (vtoon_gen9::emissionBuffer) list->SetGraphicsRootShaderResourceView(9, vtoon_gen9::emissionBuffer->GetGPUVirtualAddress());
            if (vtoon_gen9::profileBuffer) list->SetGraphicsRootShaderResourceView(10, vtoon_gen9::profileBuffer->GetGPUVirtualAddress());
            if (preview->pedCompare) RecordPedCompare(list, Current(list), *preview, traceDevice, indices, instances, start, base, first);
            if (preview->forward) {
                alphaDraws.fetch_add(1,std::memory_order_relaxed);
                if (preview->hair) {
                    originalState(list,preview->hair.Get());
                    originalDraw(list,indices,instances,start,base,first);
                    list->SetGraphicsRoot32BitConstant(4,(lighting.layer & ~0xFFu) | 2u,UINT(offsetof(vtoon_gen9::Lighting,layer)/4)); // layer 2, the depth bits stay
                    splitDraws.fetch_add(1,std::memory_order_relaxed);
                }
            }
            originalState(list, pedReplaced ? preview->pedMain.Get() : preview->replacement.Get());
            originalDraw(list, indices, instances, start, base, first);
            const bool furDrawn = !preview->forward && DrawFurFins(list, *preview, indices, instances, start, base, first);
            if (!preview->forward && preview->maskOnly && maskRes) {
                originalState(list, preview->maskOnly.Get());
                originalDraw(list, indices, instances, start, base, first);
                if (furDrawn && CurrentOpacity().furMode != 6u) DrawFurMask(list, *preview, indices, instances, start, base, first);
                D3D12_RESOURCE_BARRIER uavBarrier{};
                uavBarrier.Type = D3D12_RESOURCE_BARRIER_TYPE_UAV;
                uavBarrier.UAV.pResource = maskRes;
                list->ResourceBarrier(1, &uavBarrier);
            }
            if (doForwardXfer) vtoon_gen9::RecordEndForwardXfer(list, litRes);
            if (preview->pedCompare) FinishPedCompare(list);
            vtoon_gen9::Rebind(list,tables.signature,tables);
            originalState(list, source);
            replayCount.fetch_add(1, std::memory_order_relaxed);
            return;
        }
        originalState(list, preview->replacement.Get());
        originalDraw(list, indices, instances, start, base, first);
        originalState(list, source);
        replayCount.fetch_add(1, std::memory_order_relaxed);
    }
}

// Same in-process Direct3D COM dispatch approach as the DX11 renderer.
// Preserve other overlays if the method changed while installing.
struct Method {
    void** address{};
    void* previous{};
    void* installed{};
    template<class Func>
    bool Attach(void* object, UINT index, Func callback, Func& original) {
        auto entry = *static_cast<void***>(object) + index;
        DWORD protection{};
        if (!VirtualProtect(entry, sizeof(void*), PAGE_READWRITE, &protection)) return false;
        previous = *entry;
        original = reinterpret_cast<Func>(previous);
        installed = reinterpret_cast<void*>(callback);
        if (InterlockedCompareExchangePointer(entry, installed, previous) == previous) address = entry;
        DWORD ignored{};
        VirtualProtect(entry, sizeof(void*), protection, &ignored);
        return address != nullptr;
    }
    void Detach() {
        DWORD protection{};
        if (!address || !VirtualProtect(address, sizeof(void*), PAGE_READWRITE, &protection)) return;
        InterlockedCompareExchangePointer(address, previous, installed);
        DWORD ignored{};
        VirtualProtect(address, sizeof(void*), protection, &ignored);
        address = nullptr;
    }
};
#include "vtoon_deferred_draw.hpp"
#include "vtoon_live_m2.hpp"
inline Method methods[22];
inline HANDLE m2GateThread{};  // the thread of the deferred attach of the present; Stop() waits for it
inline void Stop() {
    enabled.store(false);
    m2SlGateCancel.store(true, std::memory_order_release);  // the deferred attach of the present, if it still waits, leaves
    bool workerGone = true;
    if (m2GateThread) {  // the thread is over before the hooks are detached: it never installs a hook after Stop() (Stop() never runs on that thread)
        workerGone = WaitForSingleObject(m2GateThread, 5000) == WAIT_OBJECT_0;
        if (workerGone) {
            CloseHandle(m2GateThread);
            m2GateThread = nullptr;
        }  // else the handle stays open: the worker may still be making the swap chain and it alone takes the two hooks of the present down when it ends (Codex #5)
    }
    m2PresentHooked.store(false, std::memory_order_release);  // the present is not there to count on from now on, whatever the hooks do next (Codex N3)
    for (size_t index = 0; index < sizeof(methods) / sizeof(methods[0]); ++index) {
        if (!workerGone && (index == 20 || index == 21)) continue;
        methods[index].Detach();
    }
}
#include "vtoon_live_attach.hpp"  // DeferredPresentAttach: the thread that waits for Streamline before the hidden swap chain is made
// The queue and the present of the M2: hooks that need the runtime, so they go in once it is loaded (the pool of the game is not lost meanwhile: see RecordEarlyPool). Start calls it at once when g_m2
// is already set (the tests); the plugin calls it after the loads of RunBody.
inline void StartM2(Device* device) {
        g_m2->SetDevice(device);
        if (!methods[18].address) methods[18].Attach(device, 27, M2Committed, originalM2Committed);  // already in when the plugin started before the M2 was loaded
        ComPtr<ID3D12CommandQueue> dummyQueue;
        D3D12_COMMAND_QUEUE_DESC queueDesc{};
        queueDesc.Type = D3D12_COMMAND_LIST_TYPE_DIRECT;
        if (SUCCEEDED(device->CreateCommandQueue(&queueDesc, IID_PPV_ARGS(&dummyQueue)))) {
            const bool streamlineOnDisk = StreamlineOnDisk();
            m2SlOnDiskAtStart.store(streamlineOnDisk, std::memory_order_release);
            if (!StreamlineLoaded() && !streamlineOnDisk) {
                // no Streamline in this installation: the present first, the execute hook after it: the queue is only ever chosen once the present of the game window can tell (audit 66, Opus 11)
                m2PresentHooked.store(AttachM2Present(dummyQueue.Get(), methods[20], methods[21]), std::memory_order_release);
                m2PresentAttachDone.store(true, std::memory_order_release);
                if (!methods[19].Attach(dummyQueue.Get(), 10, M2Execute, originalM2Execute)) g_m2->NoteQueueNote("the execute hook could not be attached: no queue is chosen and nothing is injected");
            } else {
                // Streamline is loaded: its interposer hooks the DXGI factory of every caller, and starting its plugins is not safe to enter twice (vtoon_sl_gate.hpp). The execute
                // hook has no DXGI call, so it goes first; the present waits on a thread, and ChooseMainQueue waits for m2PresentAttachDone meanwhile.
                dummyQueue->AddRef();  // the reference of the thread: it releases it
                m2GateQueue.store(dummyQueue.Get(), std::memory_order_release);
                m2SlGateCancel.store(false, std::memory_order_release);
                m2SlGateActive.store(true, std::memory_order_release);
                const bool executeHooked = methods[19].Attach(dummyQueue.Get(), 10, M2Execute, originalM2Execute);
                // without the execute hook nothing counts the lists the unknown builds wait for and no queue is ever chosen: no thread to wait for nothing (Codex N4)
                if (!executeHooked) g_m2->NoteQueueNote("the execute hook could not be attached: no queue is chosen and nothing is injected");
                if (executeHooked) m2GateThread = CreateThread(nullptr, 0, DeferredPresentAttach, nullptr, 0, nullptr);
                if (!m2GateThread) {  // no hook or no thread: no present hook, so no queue is chosen and nothing is injected (the count of lists only names a leader in the log)
                    m2SlGateActive.store(false, std::memory_order_release);
                    m2PresentAttachDone.store(true, std::memory_order_release);
                    if (ID3D12CommandQueue* const queue = m2GateQueue.exchange(nullptr, std::memory_order_acq_rel)) queue->Release();
                }
            }
        } else {
            m2PresentAttachDone.store(true, std::memory_order_release);
        }
}
inline bool Start(Device* device, bool commands = true, bool libraryTrace = false) {
    if (commands) {
        ComPtr<ID3D12CommandAllocator> allocator;
        ComPtr<List> list;
        if (FAILED(device->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT, IID_PPV_ARGS(&allocator))) ||
            FAILED(device->CreateCommandList(0, D3D12_COMMAND_LIST_TYPE_DIRECT, allocator.Get(), nullptr, IID_PPV_ARGS(&list))) ||
            FAILED(list->Close())) return false;
        g_dummyCmdVtbl = *reinterpret_cast<void***>(list.Get());
        if (materialEnabled &&
            (!methods[12].Attach(list.Get(),21,Viewports,originalViewports) ||
             !methods[9].Attach(list.Get(),30,BindRoot,vtoon_gen9::setRoot) ||
             !methods[10].Attach(list.Get(),32,BindTable,vtoon_gen9::setTable) ||
             !methods[11].Attach(list.Get(),28,BindHeaps,vtoon_gen9::setHeaps))) {
            Stop();
            return false;
        }
        // ID3D12GraphicsCommandList and ID3D12Device base interface methods.
        if (!methods[0].Attach(list.Get(), 13, Draw, originalDraw) ||
            !methods[1].Attach(list.Get(), 25, SetState, originalState) ||
            !methods[2].Attach(list.Get(), 46, Targets, originalTargets) ||
            !methods[3].Attach(list.Get(), 44, Vertex, originalVertex) ||
            !methods[5].Attach(list.Get(), 10, Reset, originalReset)) {
            Stop();
            return false;
        }
        if (vtoon_gen9::g_defProbeEnabled || deferredEnabled) {
            methods[14].Attach(list.Get(), 12, DrawNonIndexed, originalDrawInstanced);
        }
    }
    if (!methods[4].Attach(device, 10, Create, originalCreate)) {
        Stop();
        return false;
    }
    methods[15].Attach(device, 12, HookCreateCmdList, originalCreateCmdList);
    if (g_m2) {
        StartM2(device);
    } else if (m2EarlyWanted.load(std::memory_order_acquire)) {
        {
            std::lock_guard<std::mutex> lock(m2EarlyMutex);
            m2EarlyOpen = true;
        }
        m2EarlyDevice.store(device, std::memory_order_release);
        methods[18].Attach(device, 27, M2Committed, originalM2Committed);  // keeps the pools the game creates until the M2 is there
    }
    if (materialEnabled && vtoon_gen9::g_transfer.ready.load(std::memory_order_acquire)) {
        methods[13].Attach(device, 20, vtoon_gen9::HookCreateRtv, vtoon_gen9::originalCreateRtv);
    }
    ComPtr<ID3D12Device2> newer;
    if (SUCCEEDED(device->QueryInterface(IID_PPV_ARGS(&newer)))) {
        // Do not intercept Device2::CreatePipelineState. It stalled startup and in-game rendering.
        methods[6].Attach(device, 16, Root, originalRoot);
        ComPtr<LibraryNext> library;
        if (libraryTrace && SUCCEEDED(newer->CreatePipelineLibrary(nullptr, 0, IID_PPV_ARGS(&library)))) {
            methods[7].Attach(library.Get(), 9, Load, originalLoad);
            methods[8].Attach(library.Get(), 13, LoadStream, originalCached);
        }
    }
    traceDevice = device;
    enabled.store(true);
    return true;
}
} // namespace vtoon_live
