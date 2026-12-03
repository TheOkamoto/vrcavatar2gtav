#pragma once
/*
 * vtoon_zwrite_pass.hpp
 * =====================
 * Depth writes of the VToon ped_alpha draw, per material slot.
 *
 * Unity keeps ZWrite on for lilToon hair: translucent hair writes depth in draw order, so an inner strand
 * drawn after the outer one is hidden behind it. Translucent garments of this pipeline must not write depth
 * (layered see-through cloth would hide itself), and ped_alpha holds both in one draw. The draw is therefore
 * issued twice: first only the hair slots with the game's own depth state (depth writes on), then every other
 * slot with depth writes off. The shader picks its fragments from VToonZWritePassCB (b12):
 *   x = 0 every fragment (single pass), 1 = hair slots only, 2 = every slot except hair
 *   y = 1 hair blends with its plain lilToon alpha like Unity, 0 = the older opacity compensation
 * Generic: the split uses the slot type of the profile, nothing per avatar.
 * INI: [Global] hair_zwrite=0 restores the single pass without depth writes;
 *      [Global] hair_unity_alpha=0 restores the hair opacity compensation.
 */

#include "vtoon_config.hpp"

#include <d3d11.h>

namespace gtav_vtoon {

class VToonZWritePass {
public:
    static constexpr UINT kPassCbSlot = 12u;

    bool Initialize(ID3D11Device* d3dDevice) {
        if (!d3dDevice) return false;
        bool allOk = true;
        for (UINT modeIdx = 0; modeIdx < kModeCount; ++modeIdx) {
            for (UINT passIdx = 0; passIdx < kPassCount; ++passIdx) {
                const float passData[4] = {static_cast<float>(passIdx), static_cast<float>(modeIdx), 0.0f, 0.0f};
                D3D11_BUFFER_DESC cbDesc{sizeof(passData), D3D11_USAGE_IMMUTABLE, D3D11_BIND_CONSTANT_BUFFER, 0, 0, 0};
                D3D11_SUBRESOURCE_DATA initData{passData, 0, 0};
                ID3D11Buffer** cbSlot = &passCbs_[modeIdx][passIdx];
                if (!*cbSlot && FAILED(d3dDevice->CreateBuffer(&cbDesc, &initData, cbSlot))) {
                    *cbSlot = nullptr;
                    allOk = false;
                }
            }
        }
        return allOk;
    }

    // Issues the prepared VToon ped_alpha draw. The bound depth state is the hook's no-write copy;
    // gameDepthState is the state the game set for this draw (used as is for the hair pass).
    template <typename FnDraw>
    void Execute(ID3D11DeviceContext* d3dCtx, ID3D11DepthStencilState* gameDepthState, bool hairZWrite, bool hairUnityAlpha,
                 FnDraw&& drawOrig) {
        ID3D11Buffer** modeCbs = passCbs_[hairUnityAlpha ? 1 : 0];
        ID3D11Buffer* prevCb = nullptr;
        d3dCtx->PSGetConstantBuffers(kPassCbSlot, 1, &prevCb);
        ID3D11DepthStencilState* boundState = nullptr;
        UINT stencilRef = 0u;
        d3dCtx->OMGetDepthStencilState(&boundState, &stencilRef);

        const bool twoPass = hairZWrite && modeCbs[1] && modeCbs[2] && boundState && WritesDepth(gameDepthState);
        if (twoPass) {
            d3dCtx->PSSetConstantBuffers(kPassCbSlot, 1, &modeCbs[1]);
            d3dCtx->OMSetDepthStencilState(gameDepthState, stencilRef);
            drawOrig();
            d3dCtx->PSSetConstantBuffers(kPassCbSlot, 1, &modeCbs[2]);
            d3dCtx->OMSetDepthStencilState(boundState, stencilRef);
            drawOrig();
        } else {
            d3dCtx->PSSetConstantBuffers(kPassCbSlot, 1, &modeCbs[0]);
            drawOrig();
        }
        d3dCtx->PSSetConstantBuffers(kPassCbSlot, 1, &prevCb);
        if (prevCb) prevCb->Release();
        if (boundState) boundState->Release();
    }

private:
    static constexpr UINT kPassCount = 3u;
    static constexpr UINT kModeCount = 2u;

    static bool WritesDepth(ID3D11DepthStencilState* depthState) {
        if (!depthState) return false;
        D3D11_DEPTH_STENCIL_DESC depthDesc{};
        depthState->GetDesc(&depthDesc);
        return depthDesc.DepthEnable != FALSE && depthDesc.DepthWriteMask != D3D11_DEPTH_WRITE_MASK_ZERO;
    }

    ID3D11Buffer* passCbs_[kModeCount][kPassCount] = {};
};

}  // namespace gtav_vtoon
