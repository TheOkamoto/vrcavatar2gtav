#pragma once
/*
 * vtoon_local_receive.hpp
 * =======================
 * GTA V draws extra light volumes on top of the VToon directional overlay, each with an occlusion term lilToon does
 * not have in that form:
 *   - shadowed lamps (spot / point with a shadow map: t14 cube / t24 spot map through the comparison sampler s14).
 *     lilToon lets a material receive cast shadows only as far as _ShadowReceive says (faces usually 0);
 *   - the ped-only ambient volumes of interiors, which multiply the half-res SSAO (t4) in to the 4th power and leave
 *     a jagged dark band under the bangs and nose. The directional overlay uses a mild SSAO, lilToon none.
 * After GTA drew such a volume as usual, the same draw is replayed into two scratch targets: once without its
 * occlusion (always-lit comparison sampler on s14, or a white texture on t4) and once as the game drew it. Then the
 * volume is drawn again into the game's light target with a composite shader of kVToonLocalReceiveHlsl, once per
 * VToon character, which on that character's pixels only:
 *   - lamps: adds back the light the shadow took away, times (1 - _ShadowReceive) of each pixel's material;
 *   - ambient: swaps the game's light for the unoccluded one under the overlay's mild SSAO.
 * The character still casts its shadows on the world (non-VToon pixels are untouched).
 * Experimental (not validated in game yet): off unless INI [Global] local_light_receive
 * (bit mask: 1 lamps, 2 ped ambient, 3 both). Generic: nothing per avatar.
 */

#include <cstring>
#include <d3d11.h>
#include <d3d11shader.h>

namespace gtav_vtoon {

class VToonLocalReceive {
public:
    enum ReplayKind : int { kReplayNone = 0, kReplayLampShadow = 1, kReplayAmbientSsao = 2 };

    // Which occlusion of a GTA light volume shader this file replaces (from its reflection)
    static int ClassifyLight(ID3D11ShaderReflection* shaderRefl, const D3D11_SHADER_DESC& shaderDesc) {
        bool hasShadowSampler = false, hasSsaoTex = false;
        for (UINT resIdx = 0; resIdx < shaderDesc.BoundResources; ++resIdx) {
            D3D11_SHADER_INPUT_BIND_DESC resDesc{};
            if (FAILED(shaderRefl->GetResourceBindingDesc(resIdx, &resDesc)) || !resDesc.Name) continue;
            if (resDesc.Type == D3D_SIT_SAMPLER && resDesc.BindPoint == kShadowSamplerSlot && std::strstr(resDesc.Name, "Shadow")) hasShadowSampler = true;
            if (resDesc.Type == D3D_SIT_TEXTURE && resDesc.BindPoint == kSsaoSlot && std::strstr(resDesc.Name, "DeferredLightSampler2")) hasSsaoTex = true;
        }
        if (hasShadowSampler) return kReplayLampShadow;
        if (!hasSsaoTex) return kReplayNone;
        ID3D11ShaderReflectionConstantBuffer* globalsCb = shaderRefl->GetConstantBufferByName("lighting_globals");
        ID3D11ShaderReflectionVariable* ambVar = globalsCb ? globalsCb->GetVariableByName("gLightNaturalAmbient0") : nullptr;
        D3D11_SHADER_VARIABLE_DESC varDesc{};
        const bool usesAmbient = ambVar && SUCCEEDED(ambVar->GetDesc(&varDesc)) && (varDesc.uFlags & D3D_SVF_USED);
        return usesAmbient ? kReplayAmbientSsao : kReplayNone;
    }

    bool Initialize(ID3D11Device* d3dDevice) {
        Release();
        d3dDevice_ = d3dDevice;
        D3D11_SAMPLER_DESC sampDesc{};
        sampDesc.Filter = D3D11_FILTER_COMPARISON_MIN_MAG_MIP_POINT;
        sampDesc.AddressU = sampDesc.AddressV = sampDesc.AddressW = D3D11_TEXTURE_ADDRESS_CLAMP;
        sampDesc.ComparisonFunc = D3D11_COMPARISON_ALWAYS; // every shadow tap passes: the light without its shadow
        sampDesc.MaxLOD = D3D11_FLOAT32_MAX;
        d3dDevice_->CreateSamplerState(&sampDesc, &alwaysLitSamp_);
        D3D11_BLEND_DESC blendDesc{};
        D3D11_RENDER_TARGET_BLEND_DESC& rtBlend = blendDesc.RenderTarget[0];
        rtBlend.BlendEnable = TRUE;
        rtBlend.SrcBlend = rtBlend.DestBlend = rtBlend.SrcBlendAlpha = rtBlend.DestBlendAlpha = D3D11_BLEND_ONE;
        rtBlend.BlendOp = rtBlend.BlendOpAlpha = D3D11_BLEND_OP_ADD;
        rtBlend.RenderTargetWriteMask = D3D11_COLOR_WRITE_ENABLE_RED | D3D11_COLOR_WRITE_ENABLE_GREEN | D3D11_COLOR_WRITE_ENABLE_BLUE;
        d3dDevice_->CreateBlendState(&blendDesc, &addBlend_);
        const unsigned char whiteTexel = 255; // SSAO fully open
        D3D11_TEXTURE2D_DESC whiteDesc{1u, 1u, 1u, 1u, DXGI_FORMAT_R8_UNORM, {1u, 0u}, D3D11_USAGE_IMMUTABLE, D3D11_BIND_SHADER_RESOURCE, 0u, 0u};
        D3D11_SUBRESOURCE_DATA whiteData{&whiteTexel, 1u, 0u};
        ID3D11Texture2D* whiteTex = nullptr;
        if (SUCCEEDED(d3dDevice_->CreateTexture2D(&whiteDesc, &whiteData, &whiteTex)) && whiteTex) {
            d3dDevice_->CreateShaderResourceView(whiteTex, nullptr, &whiteSrv_);
            whiteTex->Release();
        }
        return alwaysLitSamp_ && addBlend_ && whiteSrv_;
    }

    // Composite shaders per replay kind (index kind - 1), single-sample and MSAA
    void SetShaders(int replayKind, ID3D11PixelShader* singlePs, ID3D11PixelShader* msaaPs) {
        if (replayKind < kReplayLampShadow || replayKind > kReplayAmbientSsao) return;
        compositePs_[replayKind - 1][0] = singlePs;
        compositePs_[replayKind - 1][1] = msaaPs;
    }

    void Release() {
        ReleaseTargets();
        if (alwaysLitSamp_) { alwaysLitSamp_->Release(); alwaysLitSamp_ = nullptr; }
        if (addBlend_) { addBlend_->Release(); addBlend_ = nullptr; }
        if (whiteSrv_) { whiteSrv_->Release(); whiteSrv_ = nullptr; }
        for (auto& psPair : compositePs_) for (ID3D11PixelShader*& psItem : psPair) if (psItem) { psItem->Release(); psItem = nullptr; }
    }

    // Why the last Replay did not run: 1 no 2D target, 2 sample count differs from the mask, 3 stencil writes, 4 no shader, 5 no scratch target
    int LastSkip() const { return lastSkip_; }

    // Replays one light volume draw of kind replayKind (already drawn by the game) as described above. forEachChar(drawFn) uploads
    // each VToon character's constants to b7 and calls drawFn(lutSrv). False when the pass cannot run here.
    template <typename FnDrawCall, typename FnForEachChar>
    bool Replay(ID3D11DeviceContext* d3dCtx, int replayKind, ID3D11ShaderResourceView* maskSrv, UINT maskSamples, ID3D11Buffer* globalCb,
                ID3D11SamplerState* linearSamp,
                FnDrawCall&& invokeDraw, FnForEachChar&& forEachChar) {
        if (replayKind < kReplayLampShadow || replayKind > kReplayAmbientSsao || !alwaysLitSamp_ || !addBlend_ || !whiteSrv_ ||
            !maskSrv || !globalCb || !linearSamp) return false;
        ID3D11RenderTargetView* gameRtv = nullptr;
        ID3D11DepthStencilView* gameDsv = nullptr;
        d3dCtx->OMGetRenderTargets(1, &gameRtv, &gameDsv);
        bool didRun = false;
        D3D11_TEXTURE2D_DESC rtDesc{};
        ID3D11PixelShader* compositePs = compositePs_[replayKind - 1][(maskSamples > 1u) ? 1 : 0];
        if (!gameRtv || !ReadTargetDesc(gameRtv, rtDesc)) lastSkip_ = 1;
        else if (rtDesc.SampleDesc.Count != maskSamples) lastSkip_ = 2;
        else if (!StencilIsReadOnly(d3dCtx)) lastSkip_ = 3;
        else if (!compositePs) lastSkip_ = 4;
        else if (!EnsureTargets(rtDesc)) lastSkip_ = 5;
        else {
            lastSkip_ = 0;
            RunPasses(d3dCtx, replayKind, gameRtv, gameDsv, maskSrv, globalCb, linearSamp, compositePs, invokeDraw, forEachChar);
            didRun = true;
        }
        if (gameRtv) gameRtv->Release();
        if (gameDsv) gameDsv->Release();
        return didRun;
    }

private:
    static constexpr UINT kShadowSamplerSlot = 14; // gShadowZSamplerCache of GTA's light volume shaders
    static constexpr UINT kSsaoSlot = 4;           // gDeferredLightSampler2 (half-res SSAO) of the ped ambient volumes
    static constexpr UINT kScratchSlot = 26;       // localOpenLightTex, localGameLightTex at 27 (kVToonLocalReceiveHlsl)
    static constexpr UINT kMaskSlot = 16;          // vtoonMaskTex, vtoonLutTex at 17
    static constexpr UINT kLinearSamplerSlot = 13; // vtoonLinearSamp
    static constexpr UINT kGlobalCbSlot = 7;       // VToonGlobalCB

    template <typename FnDrawCall, typename FnForEachChar>
    void RunPasses(ID3D11DeviceContext* d3dCtx, int replayKind, ID3D11RenderTargetView* gameRtv, ID3D11DepthStencilView* gameDsv,
                   ID3D11ShaderResourceView* maskSrv, ID3D11Buffer* globalCb, ID3D11SamplerState* linearSamp, ID3D11PixelShader* compositePs,
                   FnDrawCall& invokeDraw, FnForEachChar& forEachChar) {
        ID3D11BlendState* origBlend = nullptr;
        float origFactor[4] = {};
        UINT origSampleMask = 0xFFFFFFFFu;
        d3dCtx->OMGetBlendState(&origBlend, origFactor, &origSampleMask);
        ID3D11SamplerState *origShadowSamp = nullptr, *origLinearSamp = nullptr;
        d3dCtx->PSGetSamplers(kShadowSamplerSlot, 1, &origShadowSamp);
        d3dCtx->PSGetSamplers(kLinearSamplerSlot, 1, &origLinearSamp);
        ID3D11PixelShader* origPs = nullptr;
        ID3D11ClassInstance* origInst[8] = {};
        UINT origInstCount = 8;
        d3dCtx->PSGetShader(&origPs, origInst, &origInstCount);
        ID3D11Buffer* origCb = nullptr;
        d3dCtx->PSGetConstantBuffers(kGlobalCbSlot, 1, &origCb);
        ID3D11ShaderResourceView *origMaskSrvs[2] = {}, *origScratchSrvs[2] = {}, *origSsaoSrv = nullptr;
        d3dCtx->PSGetShaderResources(kMaskSlot, 2, origMaskSrvs);
        d3dCtx->PSGetShaderResources(kScratchSlot, 2, origScratchSrvs);
        d3dCtx->PSGetShaderResources(kSsaoSlot, 1, &origSsaoSrv);

        // 1. the light without its occlusion, then as the game drew it, each into its own scratch target
        const float clearZero[4] = {0.0f, 0.0f, 0.0f, 0.0f};
        d3dCtx->ClearRenderTargetView(scratchRtvs_[0], clearZero);
        d3dCtx->ClearRenderTargetView(scratchRtvs_[1], clearZero);
        d3dCtx->OMSetBlendState(addBlend_, nullptr, origSampleMask);
        d3dCtx->OMSetRenderTargets(1, &scratchRtvs_[0], gameDsv);
        if (replayKind == kReplayLampShadow) d3dCtx->PSSetSamplers(kShadowSamplerSlot, 1, &alwaysLitSamp_);
        else d3dCtx->PSSetShaderResources(kSsaoSlot, 1, &whiteSrv_);
        invokeDraw();
        d3dCtx->PSSetSamplers(kShadowSamplerSlot, 1, &origShadowSamp);
        d3dCtx->PSSetShaderResources(kSsaoSlot, 1, &origSsaoSrv);
        d3dCtx->OMSetRenderTargets(1, &scratchRtvs_[1], gameDsv);
        invokeDraw();

        // 2. composite on each VToon character's pixels
        d3dCtx->OMSetRenderTargets(1, &gameRtv, gameDsv);
        d3dCtx->PSSetShader(compositePs, nullptr, 0);
        d3dCtx->PSSetSamplers(kLinearSamplerSlot, 1, &linearSamp);
        d3dCtx->PSSetShaderResources(kScratchSlot, 2, scratchSrvs_);
        d3dCtx->PSSetConstantBuffers(kGlobalCbSlot, 1, &globalCb);
        forEachChar([&](ID3D11ShaderResourceView* lutSrv) {
            ID3D11ShaderResourceView* charSrvs[2] = {maskSrv, lutSrv};
            d3dCtx->PSSetShaderResources(kMaskSlot, 2, charSrvs);
            invokeDraw();
        });

        d3dCtx->PSSetShaderResources(kScratchSlot, 2, origScratchSrvs);
        d3dCtx->PSSetShaderResources(kMaskSlot, 2, origMaskSrvs);
        d3dCtx->PSSetConstantBuffers(kGlobalCbSlot, 1, &origCb);
        d3dCtx->PSSetShader(origPs, origInst, origInstCount);
        d3dCtx->PSSetSamplers(kLinearSamplerSlot, 1, &origLinearSamp);
        d3dCtx->OMSetBlendState(origBlend, origFactor, origSampleMask);
        if (origSsaoSrv) origSsaoSrv->Release();
        for (ID3D11ShaderResourceView* srvItem : origScratchSrvs) if (srvItem) srvItem->Release();
        for (ID3D11ShaderResourceView* srvItem : origMaskSrvs) if (srvItem) srvItem->Release();
        if (origCb) origCb->Release();
        if (origPs) origPs->Release();
        for (UINT instIdx = 0; instIdx < origInstCount; ++instIdx) if (origInst[instIdx]) origInst[instIdx]->Release();
        if (origLinearSamp) origLinearSamp->Release();
        if (origShadowSamp) origShadowSamp->Release();
        if (origBlend) origBlend->Release();
    }

    // The replays must see the same stencil the game's draw saw, so only draws that do not write stencil are replayed
    static bool StencilIsReadOnly(ID3D11DeviceContext* d3dCtx) {
        ID3D11DepthStencilState* depthState = nullptr;
        UINT stencilRef = 0;
        d3dCtx->OMGetDepthStencilState(&depthState, &stencilRef);
        if (!depthState) return true;
        D3D11_DEPTH_STENCIL_DESC depthDesc{};
        depthState->GetDesc(&depthDesc);
        depthState->Release();
        if (!depthDesc.StencilEnable || depthDesc.StencilWriteMask == 0) return true;
        auto keepsAll = [](const D3D11_DEPTH_STENCILOP_DESC& opDesc) {
            return opDesc.StencilFailOp == D3D11_STENCIL_OP_KEEP && opDesc.StencilDepthFailOp == D3D11_STENCIL_OP_KEEP &&
                   opDesc.StencilPassOp == D3D11_STENCIL_OP_KEEP;
        };
        return keepsAll(depthDesc.FrontFace) && keepsAll(depthDesc.BackFace);
    }

    static bool ReadTargetDesc(ID3D11RenderTargetView* rtvPtr, D3D11_TEXTURE2D_DESC& outDesc) {
        ID3D11Resource* rtRes = nullptr;
        rtvPtr->GetResource(&rtRes);
        if (!rtRes) return false;
        ID3D11Texture2D* rtTex = nullptr;
        const bool isTex = SUCCEEDED(rtRes->QueryInterface(__uuidof(ID3D11Texture2D), reinterpret_cast<void**>(&rtTex))) && rtTex;
        if (isTex) { rtTex->GetDesc(&outDesc); rtTex->Release(); }
        rtRes->Release();
        return isTex;
    }

    // Two scratch HDR targets with the size and sample count of the game's light target
    bool EnsureTargets(const D3D11_TEXTURE2D_DESC& rtDesc) {
        if (scratchTex_[0] && scratchDesc_.Width == rtDesc.Width && scratchDesc_.Height == rtDesc.Height &&
            scratchDesc_.SampleDesc.Count == rtDesc.SampleDesc.Count && scratchDesc_.SampleDesc.Quality == rtDesc.SampleDesc.Quality) return true;
        ReleaseTargets();
        D3D11_TEXTURE2D_DESC texDesc{};
        texDesc.Width = rtDesc.Width;
        texDesc.Height = rtDesc.Height;
        texDesc.MipLevels = texDesc.ArraySize = 1;
        texDesc.Format = DXGI_FORMAT_R16G16B16A16_FLOAT;
        texDesc.SampleDesc = rtDesc.SampleDesc;
        texDesc.Usage = D3D11_USAGE_DEFAULT;
        texDesc.BindFlags = D3D11_BIND_RENDER_TARGET | D3D11_BIND_SHADER_RESOURCE;
        for (int texIdx = 0; texIdx < 2; ++texIdx) {
            if (!d3dDevice_ || FAILED(d3dDevice_->CreateTexture2D(&texDesc, nullptr, &scratchTex_[texIdx])) || !scratchTex_[texIdx] ||
                FAILED(d3dDevice_->CreateRenderTargetView(scratchTex_[texIdx], nullptr, &scratchRtvs_[texIdx])) ||
                FAILED(d3dDevice_->CreateShaderResourceView(scratchTex_[texIdx], nullptr, &scratchSrvs_[texIdx]))) {
                ReleaseTargets();
                return false;
            }
        }
        scratchDesc_ = texDesc;
        return true;
    }

    void ReleaseTargets() {
        for (int texIdx = 0; texIdx < 2; ++texIdx) {
            if (scratchSrvs_[texIdx]) { scratchSrvs_[texIdx]->Release(); scratchSrvs_[texIdx] = nullptr; }
            if (scratchRtvs_[texIdx]) { scratchRtvs_[texIdx]->Release(); scratchRtvs_[texIdx] = nullptr; }
            if (scratchTex_[texIdx]) { scratchTex_[texIdx]->Release(); scratchTex_[texIdx] = nullptr; }
        }
    }

    ID3D11Device* d3dDevice_ = nullptr;
    ID3D11SamplerState* alwaysLitSamp_ = nullptr;
    ID3D11BlendState* addBlend_ = nullptr;
    ID3D11ShaderResourceView* whiteSrv_ = nullptr;
    ID3D11PixelShader* compositePs_[2][2] = {};  // [kind - 1][msaa]
    ID3D11Texture2D* scratchTex_[2] = {};         // 0 = without occlusion, 1 = as the game drew it
    ID3D11RenderTargetView* scratchRtvs_[2] = {};
    ID3D11ShaderResourceView* scratchSrvs_[2] = {};
    D3D11_TEXTURE2D_DESC scratchDesc_{};
    int lastSkip_ = 0;
};

} // namespace gtav_vtoon
