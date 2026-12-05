#pragma once
/*
 * vtoon_local_light.hpp
 * =====================
 * GTA V deferred local lights (point / spot / capsule volumes) add their light, including their own shadow map, on top
 * of the VToon directional overlay. The lilToon _ShadowReceive fix for them is vtoon_local_receive.hpp.
 *
 * This file holds the dev probe used to map those passes (INI [Global] probe_local_lights = 1): every non-ped pixel
 * shader that reads the G-Buffer (besides the directional one) logs its signature once (cbuffers, *locals variables,
 * textures); in the frame an autotest screenshot is taken the local light draws log their targets, bound textures,
 * blend and stencil, and each shader drawn there is disassembled once to <asi dir>\VToonProbe\ps<N>.asm.
 * debug_mode 6 / 7 / 8 / 9 skip some of these draws (see SkipDrawForDebug).
 * Generic: nothing per avatar.
 */

#include "vtoon_config.hpp"
#include "vtoon_frame_capture.hpp"

#include <atomic>
#include <cstdio>
#include <cstring>
#include <d3d11.h>
#include <d3d11shader.h>
#include <d3dcompiler.h>
#include <mutex>
#include <string>
#include <unordered_map>
#include <vector>

namespace gtav_vtoon {

class VToonLocalLightProbe {
public:
    static VToonLocalLightProbe& Instance() {
        static VToonLocalLightProbe probeInst;
        return probeInst;
    }

    void SetEnabled(bool isOn) { probeOn_.store(isOn, std::memory_order_release); }
    bool Enabled() const { return probeOn_.load(std::memory_order_acquire); }

    // Index of this local light shader in the log (shaders are numbered in registration order)
    int LogShader(ID3D11ShaderReflection* shaderRefl, const D3D11_SHADER_DESC& shaderDesc, const void* byteCode, SIZE_T codeLen) {
        const int shaderIdx = shaderCount_.fetch_add(1, std::memory_order_relaxed);
        if (Enabled() && byteCode && codeLen) { // kept so the light volume shaders drawn in the screenshot frame can be disassembled
            std::lock_guard<std::mutex> codeLock(codeMutex_);
            const unsigned char* codeBytes = static_cast<const unsigned char*>(byteCode);
            shaderCode_[shaderIdx].assign(codeBytes, codeBytes + codeLen);
        }
        if (!Enabled() || shaderIdx >= kMaxShaderLogs) return shaderIdx;
        std::string lineText = "[LocalLight] ps#" + std::to_string(shaderIdx) + " in=" + std::to_string(shaderDesc.InputParameters) +
            " out=" + std::to_string(shaderDesc.OutputParameters) + " cb:";
        for (UINT cbIdx = 0; cbIdx < shaderDesc.ConstantBuffers; ++cbIdx) {
            ID3D11ShaderReflectionConstantBuffer* cbRef = shaderRefl->GetConstantBufferByIndex(cbIdx);
            D3D11_SHADER_BUFFER_DESC cbDesc{};
            if (FAILED(cbRef->GetDesc(&cbDesc)) || !cbDesc.Name) continue;
            lineText += std::string(" ") + cbDesc.Name;
            if (!std::strstr(cbDesc.Name, "locals")) continue;
            lineText += "{";
            for (UINT varIdx = 0; varIdx < cbDesc.Variables; ++varIdx) {
                D3D11_SHADER_VARIABLE_DESC varDesc{};
                if (SUCCEEDED(cbRef->GetVariableByIndex(varIdx)->GetDesc(&varDesc)) && varDesc.Name) {
                    lineText += std::string(varDesc.Name) + "@" + std::to_string(varDesc.StartOffset) + ((varDesc.uFlags & D3D_SVF_USED) ? "* " : " ");
                }
            }
            lineText += "}";
        }
        lineText += " tex:";
        for (UINT resIdx = 0; resIdx < shaderDesc.BoundResources; ++resIdx) {
            D3D11_SHADER_INPUT_BIND_DESC resDesc{};
            if (FAILED(shaderRefl->GetResourceBindingDesc(resIdx, &resDesc)) || !resDesc.Name) continue;
            lineText += std::string(" ") + std::to_string(resDesc.BindPoint) + "=" + resDesc.Name + "/t" + std::to_string(resDesc.Type) +
                "d" + std::to_string(resDesc.Dimension);
        }
        LogVToonMessage(lineText);
        return shaderIdx;
    }

    // One line per local light draw of the screenshot frame (bounded)
    void LogDraw(ID3D11DeviceContext* d3dCtx, int shaderIdx) {
        if (!Enabled() || VToonFrameCapture::Instance().State() != VToonFrameCapture::kCapturePending) return;
        if (drawLogs_.fetch_add(1, std::memory_order_relaxed) >= kMaxDrawLogs) return;
        char headText[96];
        std::snprintf(headText, sizeof(headText), "[LocalLight] draw ps#%d", shaderIdx);
        std::string lineText = headText;
        ID3D11RenderTargetView* rtvs[2] = {};
        ID3D11DepthStencilView* dsvPtr = nullptr;
        d3dCtx->OMGetRenderTargets(2, rtvs, &dsvPtr);
        for (int rtIdx = 0; rtIdx < 2; ++rtIdx) {
            if (!rtvs[rtIdx]) continue;
            lineText += " rt" + std::to_string(rtIdx) + "=" + ViewTexText(rtvs[rtIdx]);
            rtvs[rtIdx]->Release();
        }
        if (dsvPtr) { lineText += " ds=" + ViewTexText(dsvPtr); dsvPtr->Release(); }
        ID3D11ShaderResourceView* srvs[32] = {};
        d3dCtx->PSGetShaderResources(0, 32, srvs);
        for (int slotIdx = 0; slotIdx < 32; ++slotIdx) {
            if (!srvs[slotIdx]) continue;
            lineText += " s" + std::to_string(slotIdx) + "=" + ViewTexText(srvs[slotIdx]);
            srvs[slotIdx]->Release();
        }
        ID3D11BlendState* blendState = nullptr;
        float blendFactor[4] = {};
        UINT sampleMask = 0;
        d3dCtx->OMGetBlendState(&blendState, blendFactor, &sampleMask);
        if (blendState) {
            D3D11_BLEND_DESC blendDesc{};
            blendState->GetDesc(&blendDesc);
            const D3D11_RENDER_TARGET_BLEND_DESC& rtBlend = blendDesc.RenderTarget[0];
            lineText += " blend=" + std::to_string(rtBlend.BlendEnable) + ":" + std::to_string(rtBlend.SrcBlend) + "/" +
                std::to_string(rtBlend.DestBlend) + "/" + std::to_string(rtBlend.BlendOp) + " mask=" + std::to_string(rtBlend.RenderTargetWriteMask);
            blendState->Release();
        }
        ID3D11DepthStencilState* depthState = nullptr;
        UINT stencilRef = 0;
        d3dCtx->OMGetDepthStencilState(&depthState, &stencilRef);
        if (depthState) {
            D3D11_DEPTH_STENCIL_DESC depthDesc{};
            depthState->GetDesc(&depthDesc);
            lineText += " depth=" + std::to_string(depthDesc.DepthEnable) + ":" + std::to_string(depthDesc.DepthFunc) +
                " stencil=" + std::to_string(depthDesc.StencilEnable) + ":r" + std::to_string(depthDesc.StencilReadMask) +
                ":f" + std::to_string(depthDesc.FrontFace.StencilFunc) + ":b" + std::to_string(depthDesc.BackFace.StencilFunc) +
                ":ref" + std::to_string(stencilRef);
            depthState->Release();
        }
        ID3D11RasterizerState* rastState = nullptr;
        d3dCtx->RSGetState(&rastState);
        if (rastState) {
            D3D11_RASTERIZER_DESC rastDesc{};
            rastState->GetDesc(&rastDesc);
            lineText += " cull=" + std::to_string(rastDesc.CullMode);
            rastState->Release();
        }
        LogVToonMessage(lineText);
        DumpDisassembly(shaderIdx);
    }

    void SetDebugMode(int modeVal) { debugMode_.store(modeVal, std::memory_order_release); }

    // debug_mode 6 / 7 / 8: skip the additive light volumes (ONE/ONE) with / without a shadow cube / all of them;
    // 9: skip GTA's ped skin pass (alpha blend, stencil test); 12: skip the stencil-tested additive (ped fill) lights
    bool SkipDrawForDebug(ID3D11DeviceContext* d3dCtx) {
        const int modeVal = debugMode_.load(std::memory_order_acquire);
        if ((modeVal < 6 || modeVal > 9) && modeVal != 12 && modeVal != 13 && modeVal != 14 && modeVal != 5 && modeVal != 15) return false;
        ID3D11BlendState* blendState = nullptr;
        float blendFactor[4] = {};
        UINT sampleMask = 0;
        d3dCtx->OMGetBlendState(&blendState, blendFactor, &sampleMask);
        if (!blendState) return false;
        D3D11_BLEND_DESC blendDesc{};
        blendState->GetDesc(&blendDesc);
        blendState->Release();
        const D3D11_RENDER_TARGET_BLEND_DESC& rtBlend = blendDesc.RenderTarget[0];
        if (!rtBlend.BlendEnable) return false;
        const bool isAdditive = rtBlend.SrcBlend == D3D11_BLEND_ONE && rtBlend.DestBlend == D3D11_BLEND_ONE;
        const bool isAlphaBlend = rtBlend.SrcBlend == D3D11_BLEND_SRC_ALPHA && rtBlend.DestBlend == D3D11_BLEND_INV_SRC_ALPHA;
        if (modeVal == 9) return isAlphaBlend;
        if (!isAdditive) return false;
        if (modeVal == 8 || modeVal == 13 || modeVal == 5 || modeVal == 15) return true; // 5 / 13 / 15: occlusion / stencil / normal view of the overlay without lamps on top
        if (modeVal == 12 || modeVal == 14) { // 12: skip only the stencil-tested additive lights (GTA's ped-only fill lights), 14: keep only them
            ID3D11DepthStencilState* depthState = nullptr;
            UINT stencilRef = 0;
            d3dCtx->OMGetDepthStencilState(&depthState, &stencilRef);
            if (!depthState) return false;
            D3D11_DEPTH_STENCIL_DESC depthDesc{};
            depthState->GetDesc(&depthDesc);
            depthState->Release();
            return (depthDesc.StencilEnable != FALSE) == (modeVal == 12);
        }
        // 6: only the volumes with a real point light shadow cube in slot 14, 7: only the ones without
        ID3D11ShaderResourceView* cubeSrv = nullptr;
        d3dCtx->PSGetShaderResources(kShadowCubeSlot, 1, &cubeSrv);
        bool hasShadowCube = false;
        if (cubeSrv) {
            D3D11_SHADER_RESOURCE_VIEW_DESC cubeDesc{};
            cubeSrv->GetDesc(&cubeDesc);
            hasShadowCube = cubeDesc.ViewDimension == D3D11_SRV_DIMENSION_TEXTURECUBE ||
                (cubeDesc.ViewDimension == D3D11_SRV_DIMENSION_TEXTURE2DARRAY && cubeDesc.Texture2DArray.ArraySize == 6);
            cubeSrv->Release();
        }
        return (modeVal == 6) == hasShadowCube;
    }

private:
    // Writes <asi dir>\VToonProbe\ps<N>.asm once per shader (dev probe only)
    void DumpDisassembly(int shaderIdx) {
        std::vector<unsigned char> codeCopy;
        {
            std::lock_guard<std::mutex> codeLock(codeMutex_);
            auto codeIt = shaderCode_.find(shaderIdx);
            if (codeIt == shaderCode_.end() || codeIt->second.empty()) return;
            codeCopy.swap(codeIt->second); // empty afterwards: dumped once
        }
        ID3DBlob* asmBlob = nullptr;
        if (FAILED(D3DDisassemble(codeCopy.data(), codeCopy.size(), 0, nullptr, &asmBlob)) || !asmBlob) return;
        const std::string dumpDir = GetModuleDirectoryA() + "\\VToonProbe";
        CreateDirectoryA(dumpDir.c_str(), nullptr);
        const std::string dumpPath = dumpDir + "\\ps" + std::to_string(shaderIdx) + ".asm";
        FILE* dumpFile = nullptr;
        if (fopen_s(&dumpFile, dumpPath.c_str(), "wb") == 0 && dumpFile) {
            std::fwrite(asmBlob->GetBufferPointer(), 1, asmBlob->GetBufferSize(), dumpFile);
            std::fclose(dumpFile);
        }
        asmBlob->Release();
    }

    static constexpr UINT kShadowCubeSlot = 14; // point light shadow cube (512x512x6 R16) of GTA's light volume shaders
    static constexpr int kMaxShaderLogs = 160;
    static constexpr int kMaxDrawLogs = 220;

    // "WxH fmt N" of the texture behind a view (array size / sample count when above 1)
    static std::string ViewTexText(ID3D11View* viewPtr) {
        ID3D11Resource* resPtr = nullptr;
        viewPtr->GetResource(&resPtr);
        if (!resPtr) return "?";
        std::string descText = "?";
        ID3D11Texture2D* texPtr = nullptr;
        if (SUCCEEDED(resPtr->QueryInterface(__uuidof(ID3D11Texture2D), reinterpret_cast<void**>(&texPtr))) && texPtr) {
            D3D11_TEXTURE2D_DESC texDesc{};
            texPtr->GetDesc(&texDesc);
            char texText[96];
            std::snprintf(texText, sizeof(texText), "%ux%u/f%u/a%u/m%u/%p", texDesc.Width, texDesc.Height, static_cast<unsigned>(texDesc.Format),
                texDesc.ArraySize, texDesc.SampleDesc.Count, static_cast<void*>(texPtr));
            descText = texText;
            texPtr->Release();
        }
        resPtr->Release();
        return descText;
    }

    std::atomic<int> debugMode_{0};
    std::atomic<bool> probeOn_{false};
    std::atomic<int> shaderCount_{0};
    std::atomic<int> drawLogs_{0};
    std::mutex codeMutex_;
    std::unordered_map<int, std::vector<unsigned char>> shaderCode_;
};

} // namespace gtav_vtoon
