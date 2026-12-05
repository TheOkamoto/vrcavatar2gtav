#pragma once
/*
 * vtoon_fur.hpp
 * =============
 * lilToon Fur for the VToon G-buffer pass: a geometry shader (vtoon_fur_hlsl.hpp) between GTA's ped VS and the
 * VToon G-buffer PS grows lilToon's fins on the materials that use a fur shader, and a PS variant (VTOON_FUR) cuts
 * them with the fur noise.
 *
 * vtoon_fur_<slug>.png (INI [Char_<id>] fur_png, written by common_tools/vtoon_fur.py) is a strip of square slices
 * (4 parameter maps + noise textures) loaded with VToonBump2nd::LoadStrip and bound at t23 for the GS and the PS.
 * Only opaque ped G-buffer draws (Default / Standard shader kinds) of a character with a fur strip get the GS; the
 * draw then runs CULL_NONE (fins are two-sided like lilToon's _FurCull 0) and the GS culls the base triangle with
 * the original cull mode. Begin() saves what it changes in thread-local state, End() (RestoreAfterPedOverride)
 * puts it back; the rasterizer state is restored by the caller. Generic: nothing per avatar.
 */

#include "vtoon_bump2nd.hpp"
#include "vtoon_fur_hlsl.hpp"

#include <d3dcompiler.h>
#include <mutex>
#include <unordered_map>

namespace gtav_vtoon {

class VToonFur {
public:
    static constexpr UINT kSrvSlot = 23u;
    static constexpr UINT kMatricesCbSlot = 1u; // rage_matrices of the ped VS, also bound to the GS
    static constexpr UINT kCullCbSlot = 2u;

    // Called from the engine's shader compile block (internal-shader guard active): GS variants, the fur PS variants
    // through the engine's own PS compiler, and the immutable cull-info buffers.
    template <typename FnCompilePs>
    static void CompileVariants(ID3D11Device* d3dDevice, FnCompilePs&& compilePs) {
        Shared& sharedRes = Res();
        std::lock_guard<std::mutex> lockGuard(sharedRes.resMutex);
        const D3D_SHADER_MACRO furMacros[] = {{"VTOON_FUR", "1"}, {nullptr, nullptr}};
        const D3D_SHADER_MACRO furStdMacros[] = {{"VTOON_PED_STD", "1"}, {"VTOON_FUR", "1"}, {nullptr, nullptr}};
        const D3D_SHADER_MACRO stdMacros[] = {{"VTOON_PED_STD", "1"}, {nullptr, nullptr}};
        for (int variantIdx = 0; variantIdx < 2; ++variantIdx) {
            ReleaseItem(sharedRes.furPs[variantIdx]);
            ReleaseItem(sharedRes.furGs[variantIdx]);
            compilePs(variantIdx ? furStdMacros : furMacros, &sharedRes.furPs[variantIdx]);
            sharedRes.furGs[variantIdx] = CompileGs(d3dDevice, variantIdx ? stdMacros : nullptr);
        }
        for (UINT cullIdx = 0; cullIdx < 6u; ++cullIdx) {
            ReleaseItem(sharedRes.cullCbs[cullIdx]);
            const float cullInfo[4] = {static_cast<float>(cullIdx / 2u + 1u), static_cast<float>(cullIdx % 2u), 0.0f, 0.0f};
            D3D11_BUFFER_DESC cbDesc{sizeof(cullInfo), D3D11_USAGE_IMMUTABLE, D3D11_BIND_CONSTANT_BUFFER, 0, 0, 0};
            D3D11_SUBRESOURCE_DATA cbData{cullInfo, 0, 0};
            d3dDevice->CreateBuffer(&cbDesc, &cbData, &sharedRes.cullCbs[cullIdx]);
        }
        LogVToonMessage(std::string("lilToon Fur shaders ") + (sharedRes.furGs[0] && sharedRes.furGs[1] && sharedRes.furPs[0] && sharedRes.furPs[1] ? "compiled" : "failed"));
    }

    // Binds the fin GS when the character has a fur strip; returns the PS to draw with (the fur variant, or chosenPs).
    static ID3D11PixelShader* Begin(ID3D11DeviceContext* d3dCtx, VToonCharacterProfile& charProf, bool isStd, ID3D11PixelShader* chosenPs) {
        Shared& sharedRes = Res();
        ID3D11ShaderResourceView* furSrv = LoadOnce(d3dCtx, charProf);
        const int variantIdx = isStd ? 1 : 0;
        if (!furSrv || !sharedRes.furGs[variantIdx] || !sharedRes.furPs[variantIdx]) return chosenPs;
        ID3D11RasterizerState* origRast = nullptr;
        d3dCtx->RSGetState(&origRast);
        D3D11_RASTERIZER_DESC rastDesc{D3D11_FILL_SOLID, D3D11_CULL_BACK, FALSE, 0, 0.0f, 0.0f, TRUE, FALSE, FALSE, FALSE};
        if (origRast) origRast->GetDesc(&rastDesc);
        ID3D11RasterizerState* noCullRast = NoCullState(d3dCtx, origRast, rastDesc);
        if (origRast) origRast->Release();
        if (!noCullRast) return chosenPs;

        Saved& savedState = SavedState();
        if (!savedState.active) {
            d3dCtx->GSGetShader(&savedState.gsShader, nullptr, nullptr);
            d3dCtx->GSGetConstantBuffers(kMatricesCbSlot, 2, savedState.gsCbs);
            d3dCtx->GSGetShaderResources(kSrvSlot, 1, &savedState.gsSrv);
            d3dCtx->PSGetShaderResources(kSrvSlot, 1, &savedState.psSrv);
            savedState.active = true;
        }
        ID3D11Buffer* bindCbs[2] = {nullptr, sharedRes.cullCbs[(static_cast<UINT>(rastDesc.CullMode) - 1u) % 3u * 2u + (rastDesc.FrontCounterClockwise ? 1u : 0u)]};
        d3dCtx->VSGetConstantBuffers(kMatricesCbSlot, 1, &bindCbs[0]);
        d3dCtx->GSSetConstantBuffers(kMatricesCbSlot, 2, bindCbs);
        if (bindCbs[0]) bindCbs[0]->Release();
        d3dCtx->GSSetShaderResources(kSrvSlot, 1, &furSrv);
        d3dCtx->PSSetShaderResources(kSrvSlot, 1, &furSrv);
        d3dCtx->GSSetShader(sharedRes.furGs[variantIdx], nullptr, 0);
        d3dCtx->RSSetState(noCullRast);
        return sharedRes.furPs[variantIdx];
    }

    // Puts back the GS stage and t23 after the draw (no-op when Begin did not bind the GS on this thread).
    static void End(ID3D11DeviceContext* d3dCtx) {
        Saved& savedState = SavedState();
        if (!savedState.active) return;
        d3dCtx->GSSetShader(savedState.gsShader, nullptr, 0);
        d3dCtx->GSSetConstantBuffers(kMatricesCbSlot, 2, savedState.gsCbs);
        d3dCtx->GSSetShaderResources(kSrvSlot, 1, &savedState.gsSrv);
        d3dCtx->PSSetShaderResources(kSrvSlot, 1, &savedState.psSrv);
        ReleaseItem(savedState.gsShader);
        for (ID3D11Buffer*& cbItem : savedState.gsCbs) ReleaseItem(cbItem);
        ReleaseItem(savedState.gsSrv);
        ReleaseItem(savedState.psSrv);
        savedState.active = false;
    }

private:
    struct Shared {
        std::mutex resMutex;
        ID3D11GeometryShader* furGs[2] = {};
        ID3D11PixelShader* furPs[2] = {};
        ID3D11Buffer* cullCbs[6] = {}; // (cull mode - 1) * 2 + FrontCounterClockwise
        std::unordered_map<ID3D11RasterizerState*, ID3D11RasterizerState*> noCullStates; // keys AddRef'd: never reused
    };

    struct Saved {
        bool active = false;
        ID3D11GeometryShader* gsShader = nullptr;
        ID3D11Buffer* gsCbs[2] = {};
        ID3D11ShaderResourceView* gsSrv = nullptr;
        ID3D11ShaderResourceView* psSrv = nullptr;
    };

    static Shared& Res() {
        static Shared sharedRes;
        return sharedRes;
    }

    static Saved& SavedState() {
        thread_local Saved savedState;
        return savedState;
    }

    template <typename ComType>
    static void ReleaseItem(ComType*& comPtr) {
        if (comPtr) comPtr->Release();
        comPtr = nullptr;
    }

    static ID3D11GeometryShader* CompileGs(ID3D11Device* d3dDevice, const D3D_SHADER_MACRO* macros) {
        ID3DBlob *codeBlob = nullptr, *errBlob = nullptr;
        ID3D11GeometryShader* outGs = nullptr;
        HRESULT compileRes = D3DCompile(kVToonFurGsHlsl, std::strlen(kVToonFurGsHlsl), "vtoon_fur_gs", macros, nullptr, "MainFurGs", "gs_4_0",
                                        D3DCOMPILE_OPTIMIZATION_LEVEL3, 0, &codeBlob, &errBlob);
        if (SUCCEEDED(compileRes) && codeBlob) {
            d3dDevice->CreateGeometryShader(codeBlob->GetBufferPointer(), codeBlob->GetBufferSize(), nullptr, &outGs);
        } else {
            LogVToonMessage(std::string("Fur GS compile failed: ") + (errBlob ? std::string(static_cast<const char*>(errBlob->GetBufferPointer()), errBlob->GetBufferSize()) : "unknown"));
        }
        ReleaseItem(codeBlob);
        ReleaseItem(errBlob);
        return outGs;
    }

    // The character's strip, loaded on its first fur-eligible draw (profiles are rebuilt on F10, which resets it)
    static ID3D11ShaderResourceView* LoadOnce(ID3D11DeviceContext* d3dCtx, VToonCharacterProfile& charProf) {
        Shared& sharedRes = Res();
        std::lock_guard<std::mutex> lockGuard(sharedRes.resMutex);
        if (!charProf.furAttempted) {
            charProf.furAttempted = true;
            ID3D11Device* d3dDevice = nullptr;
            d3dCtx->GetDevice(&d3dDevice);
            if (d3dDevice && !charProf.furPngPath.empty()) charProf.furSrv = VToonBump2nd::LoadStrip(d3dDevice, charProf.furPngPath);
            if (d3dDevice) d3dDevice->Release();
        }
        return charProf.furSrv;
    }

    static ID3D11RasterizerState* NoCullState(ID3D11DeviceContext* d3dCtx, ID3D11RasterizerState* origRast, D3D11_RASTERIZER_DESC rastDesc) {
        if (origRast && rastDesc.CullMode == D3D11_CULL_NONE) return origRast;
        Shared& sharedRes = Res();
        std::lock_guard<std::mutex> lockGuard(sharedRes.resMutex);
        auto foundIter = sharedRes.noCullStates.find(origRast);
        if (foundIter != sharedRes.noCullStates.end()) return foundIter->second;
        ID3D11Device* d3dDevice = nullptr;
        d3dCtx->GetDevice(&d3dDevice);
        if (!d3dDevice) return nullptr;
        rastDesc.CullMode = D3D11_CULL_NONE;
        ID3D11RasterizerState* noCullRast = nullptr;
        if (FAILED(d3dDevice->CreateRasterizerState(&rastDesc, &noCullRast))) noCullRast = nullptr;
        d3dDevice->Release();
        if (origRast) origRast->AddRef();
        sharedRes.noCullStates[origRast] = noCullRast;
        return noCullRast;
    }
};

}  // namespace gtav_vtoon
