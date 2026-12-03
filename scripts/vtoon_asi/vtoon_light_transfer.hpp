#pragma once
/*
 * vtoon_light_transfer.hpp
 * ========================
 * D3D11 side of the ped_alpha light transfer. The forward light list of ped_alpha (max 8, no shadows)
 * does not match the deferred lighting of the opaque part of the same mesh, so before a translucent
 * draw the lit scene is copied (t19) and bound next to the VToon ped mask (t20) for the shader variant.
 * INI: [Global] alpha_light_transfer=0 turns it off.
 */

#include "vtoon_config.hpp"

#include <d3d11shader.h>
#include <d3dcompiler.h>

#include <atomic>

namespace gtav_vtoon {

struct VToonMaskInfo {
    ID3D11ShaderResourceView* srv;
    UINT width;
    UINT height;
    UINT sampleCount;
};

class VToonLightTransfer {
public:
    // The shader variants declare SV_Position after TEXCOORD0..6, so the game's signature must match
    static bool HasSvPositionAtV7(ID3D11ShaderReflection* shaderRefl, UINT inputCount) {
        for (UINT inIdx = 0; inIdx < inputCount; ++inIdx) {
            D3D11_SIGNATURE_PARAMETER_DESC inDesc{};
            if (SUCCEEDED(shaderRefl->GetInputParameterDesc(inIdx, &inDesc)) &&
                inDesc.SystemValueType == D3D_NAME_POSITION && inDesc.Register == 7u) {
                return true;
            }
        }
        return false;
    }

    // Optional variants: if they fail to compile, the plain forward shader keeps working.
    // The mask follows the G-Buffer sample count; the forward target may be multisampled or resolved.
    template <typename FnCompile>
    void CompileVariants(FnCompile&& compileForward) {
        const D3D_SHADER_MACRO singleMacros[] = {{"VTOON_LIGHT_TRANSFER", "1"}, {nullptr, nullptr}};
        const D3D_SHADER_MACRO msaaMacros[] = {{"VTOON_LIGHT_TRANSFER", "1"}, {"VTOON_MSAA", "1"}, {"VTOON_LIT_MSAA", "1"}, {nullptr, nullptr}};
        const D3D_SHADER_MACRO resolvedMacros[] = {{"VTOON_LIGHT_TRANSFER", "1"}, {"VTOON_MSAA", "1"}, {nullptr, nullptr}};
        compileForward(singleMacros, &psSingle_);
        compileForward(msaaMacros, &psMsaa_);
        compileForward(resolvedMacros, &psResolved_);
    }

    // Only valid in the main view: alpha blended draw, into a target matching the ped mask, in a lit frame.
    // Returns the shader variant to use (outSrvs then holds AddRef'd views {lit copy, mask}) or nullptr.
    ID3D11PixelShader* Prepare(ID3D11Device* d3dDevice, ID3D11DeviceContext* d3dCtx, ID3D11RenderTargetView* targetRtv,
                               const VToonMaskInfo& maskInfo, bool svPosOk, bool litFrame, ID3D11ShaderResourceView** outSrvs) {
        ID3D11PixelShader* chosenPs = nullptr;
        if (svPosOk && litFrame && d3dDevice && targetRtv && maskInfo.srv && IsAlphaBlending(d3dCtx)) {
            chosenPs = CopyLitTarget(d3dDevice, d3dCtx, targetRtv, maskInfo, outSrvs);
        }
        if (chosenPs) {
            if (!loggedApplied_.exchange(true)) {
                LogVToonMessage("Applied ForwardAlpha deferred light transfer maskMs=" + std::to_string(maskInfo.sampleCount));
            }
        } else if (!loggedSkipped_.exchange(true)) {
            LogVToonMessage("ForwardAlpha light transfer skipped once: svpos=" + std::to_string(svPosOk ? 1 : 0) +
                " lit=" + std::to_string(litFrame ? 1 : 0) + " mask=" + std::to_string(maskInfo.width) + "x" +
                std::to_string(maskInfo.height) + "x" + std::to_string(maskInfo.sampleCount));
        }
        return chosenPs;
    }

private:
    static bool IsAlphaBlending(ID3D11DeviceContext* d3dCtx) {
        ID3D11BlendState* curBlend = nullptr;
        float curBlendFactor[4] = {};
        UINT curSampleMask = 0xFFFFFFFFu;
        d3dCtx->OMGetBlendState(&curBlend, curBlendFactor, &curSampleMask);
        if (!curBlend) return false;
        D3D11_BLEND_DESC blendDesc{};
        curBlend->GetDesc(&blendDesc);
        curBlend->Release();
        return blendDesc.RenderTarget[0].BlendEnable != FALSE;
    }

    ID3D11PixelShader* CopyLitTarget(ID3D11Device* d3dDevice, ID3D11DeviceContext* d3dCtx, ID3D11RenderTargetView* targetRtv,
                                     const VToonMaskInfo& maskInfo, ID3D11ShaderResourceView** outSrvs) {
        D3D11_RENDER_TARGET_VIEW_DESC rtvDesc{};
        targetRtv->GetDesc(&rtvDesc);
        const bool plainView = rtvDesc.ViewDimension == D3D11_RTV_DIMENSION_TEXTURE2DMS ||
            (rtvDesc.ViewDimension == D3D11_RTV_DIMENSION_TEXTURE2D && rtvDesc.Texture2D.MipSlice == 0u);
        if (!plainView) return nullptr;
        ID3D11Resource* rtRes = nullptr;
        targetRtv->GetResource(&rtRes);
        if (!rtRes) return nullptr;
        ID3D11Texture2D* rtTex = nullptr;
        rtRes->QueryInterface(__uuidof(ID3D11Texture2D), reinterpret_cast<void**>(&rtTex));
        rtRes->Release();
        if (!rtTex) return nullptr;
        D3D11_TEXTURE2D_DESC rtDesc{};
        rtTex->GetDesc(&rtDesc);

        ID3D11PixelShader* chosenPs = nullptr;
        {
            std::lock_guard<std::mutex> lockGuard(copyMutex_);
            ID3D11PixelShader* fitPs = nullptr;
            if (maskInfo.sampleCount > 1u) {
                if (rtDesc.SampleDesc.Count == maskInfo.sampleCount) fitPs = psMsaa_;
                else if (rtDesc.SampleDesc.Count == 1u) fitPs = psResolved_;
            } else if (rtDesc.SampleDesc.Count == 1u) {
                fitPs = psSingle_;
            }
            if (fitPs && rtDesc.Width == maskInfo.width && rtDesc.Height == maskInfo.height && rtDesc.ArraySize == 1u &&
                EnsureLitCopyMatches(d3dDevice, rtDesc, rtvDesc.Format)) {
                d3dCtx->CopySubresourceRegion(litCopyTex_, 0, 0, 0, 0, rtTex, 0, nullptr);
                outSrvs[0] = litCopySrv_;
                outSrvs[1] = maskInfo.srv;
                outSrvs[0]->AddRef();
                outSrvs[1]->AddRef();
                chosenPs = fitPs;
            }
        }
        rtTex->Release();
        return chosenPs;
    }

    // Caller holds copyMutex_
    bool EnsureLitCopyMatches(ID3D11Device* d3dDevice, const D3D11_TEXTURE2D_DESC& srcDesc, DXGI_FORMAT viewFormat) {
        if (litCopyTex_ && litCopySrv_ && litCopyViewFormat_ == viewFormat) {
            D3D11_TEXTURE2D_DESC curDesc{};
            litCopyTex_->GetDesc(&curDesc);
            if (curDesc.Width == srcDesc.Width && curDesc.Height == srcDesc.Height && curDesc.Format == srcDesc.Format &&
                curDesc.SampleDesc.Count == srcDesc.SampleDesc.Count && curDesc.SampleDesc.Quality == srcDesc.SampleDesc.Quality) {
                return true;
            }
        }
        if (litCopySrv_) { litCopySrv_->Release(); litCopySrv_ = nullptr; }
        if (litCopyTex_) { litCopyTex_->Release(); litCopyTex_ = nullptr; }
        D3D11_TEXTURE2D_DESC copyDesc{srcDesc.Width, srcDesc.Height, 1, 1, srcDesc.Format, srcDesc.SampleDesc,
                                      D3D11_USAGE_DEFAULT, D3D11_BIND_SHADER_RESOURCE, 0, 0};
        if (FAILED(d3dDevice->CreateTexture2D(&copyDesc, nullptr, &litCopyTex_)) || !litCopyTex_) return false;
        D3D11_SHADER_RESOURCE_VIEW_DESC srvDesc{};
        srvDesc.Format = viewFormat; // the render target view format resolves typeless resources
        srvDesc.ViewDimension = (srcDesc.SampleDesc.Count > 1u) ? D3D11_SRV_DIMENSION_TEXTURE2DMS : D3D11_SRV_DIMENSION_TEXTURE2D;
        if (srvDesc.ViewDimension == D3D11_SRV_DIMENSION_TEXTURE2D) srvDesc.Texture2D.MipLevels = 1;
        if (FAILED(d3dDevice->CreateShaderResourceView(litCopyTex_, &srvDesc, &litCopySrv_)) || !litCopySrv_) {
            litCopyTex_->Release();
            litCopyTex_ = nullptr;
            return false;
        }
        litCopyViewFormat_ = viewFormat;
        return true;
    }

    std::mutex copyMutex_;
    std::atomic<bool> loggedApplied_{false};
    std::atomic<bool> loggedSkipped_{false};
    ID3D11PixelShader* psSingle_ = nullptr;
    ID3D11PixelShader* psMsaa_ = nullptr;
    ID3D11PixelShader* psResolved_ = nullptr;
    ID3D11Texture2D* litCopyTex_ = nullptr;
    ID3D11ShaderResourceView* litCopySrv_ = nullptr;
    DXGI_FORMAT litCopyViewFormat_ = DXGI_FORMAT_UNKNOWN;
};

}  // namespace gtav_vtoon
