#pragma once
// lilToon Fur, the passes (included inside namespace vtoon_live by vtoon_live.hpp, after Preview and before BuildPreview is called).
// For an avatar draw of the standard ped pipeline two more pipelines are built, derived from the game's own state with the game's vertex
// shader: the fins (our geometry shader, the G-buffer pixel shader with the fur noise cut, cull off) and the fins' share of the overlay mask
// (the mask pixel shader behind the same geometry shader, depth equal). A draw that has them is drawn twice more after the avatar itself:
// the fins into the G-buffer (they write depth like the native draw), then, after the base mask, the fins into the mask. The geometry
// shader decides per triangle: no fur in the material, or an avatar that has none, emits nothing.
#include "vtoon_fur_gs.inc"
#include "vtoon_ped_gbuffer_fur.inc"
#include "vtoon_mask_fur.inc"
#include "vtoon_mask_tbn_fur.inc"

inline void BuildPedFur(Device* device, const Graphics& original, const Pipeline& p, Preview& entry, const Graphics& maskCopy) {
    // the ped pipeline the avatar passes use (same gate as BuildPedMain) and only when some avatar brought fur data
    // The pipelines are made when the game creates them, which is now BEFORE the files are read (RunBody): until g_assetsReady the fur data is not known yet, so both fin pipelines are built; when the
    // files say there is no fur, furBuffer stays null and DrawFurFins draws nothing (without this the fur of every avatar was lost for the whole session, 29/12/2026, audit 68: Opus 1)
    if (!entry.extended || p.lossy || (vtoon_gen9::g_assetsReady.load(std::memory_order_acquire) && !vtoon_gen9::furBankMask.load()) ||
        !(p.vertexKey == 0x65358D10FECB8982ull && p.pixelKey == 0x8569A4BA5A0C9DEEull)) return;
    Graphics fins = original;
    fins.CachedPSO = {};
    fins.pRootSignature = entry.extended.Get();
    fins.GS = {g_furGs, sizeof(g_furGs)};
    fins.PS = {g_pedGBufferFur, sizeof(g_pedGBufferFur)};
    fins.RasterizerState.CullMode = D3D12_CULL_MODE_NONE; // a fin is seen from both sides
    entry.furFinsStatus = originalCreate(device, &fins, IID_PPV_ARGS(&entry.furFins));
    if (FAILED(entry.furFinsStatus)) { entry.furFins.Reset(); return; }
    Graphics mask = maskCopy;
    mask.GS = {g_furGs, sizeof(g_furGs)};
    // the mask pixel shader of the avatar's pass with the fur AO and rim of the fin added (its TBN variant when the base mask has the normal maps)
    // (the base mask with the wounds is a tangent-frame one too: the fins carry no damage of their own, they are fur on top of the garment)
    const bool tbnMask = maskCopy.PS.pShaderBytecode == static_cast<const void*>(g_maskOnlyTbn) ||
                         maskCopy.PS.pShaderBytecode == static_cast<const void*>(g_maskOnlyTbnDamage);
    mask.PS = tbnMask ? D3D12_SHADER_BYTECODE{g_maskOnlyTbnFur, sizeof(g_maskOnlyTbnFur)}
                                                                                    : D3D12_SHADER_BYTECODE{g_maskOnlyFur, sizeof(g_maskOnlyFur)};
    mask.RasterizerState.CullMode = D3D12_CULL_MODE_NONE;
    entry.furMaskStatus = originalCreate(device, &mask, IID_PPV_ARGS(&entry.furMask));
    if (FAILED(entry.furMaskStatus)) entry.furMask.Reset();
}
// root 11 is the fur data, root 12 the camera projection; both are visible to the geometry shader
inline bool DrawFurFins(List* list, const Preview& preview, UINT indices, UINT instances, UINT start, INT base, UINT first) {
    const float projection = vtoon_gen9::cameraProjection.load(std::memory_order_relaxed);
    if (!preview.furFins || !preview.furMask || !vtoon_gen9::furBuffer || !(projection > 0.f)) return false;
    const UINT mode = CurrentOpacity().furMode;  // 0 off, 1 on, 2..5 cost probes
    if (mode == 0u) return false;
    const float camera[4] = {projection, float(mode), 0.f, 0.f};
    list->SetGraphicsRootShaderResourceView(11, vtoon_gen9::furBuffer->GetGPUVirtualAddress());
    list->SetGraphicsRoot32BitConstants(12, 4, camera, 0);
    originalState(list, preview.furFins.Get());
    originalDraw(list, indices, instances, start, base, first);
    return true;
}
inline void DrawFurMask(List* list, const Preview& preview, UINT indices, UINT instances, UINT start, INT base, UINT first) {
    if (CurrentOpacity().furMode == 8u)  // probe 8: bit 24 of the layer word tells the fur mask shader to skip the fur function
        list->SetGraphicsRoot32BitConstant(4, (1u << 24), UINT(offsetof(vtoon_gen9::Lighting, layer) / 4));
    originalState(list, preview.furMask.Get());
    originalDraw(list, indices, instances, start, base, first);
}
