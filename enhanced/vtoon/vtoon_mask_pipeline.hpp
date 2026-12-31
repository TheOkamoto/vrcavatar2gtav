#pragma once
// The overlay mask pipeline of an avatar draw (included inside namespace vtoon_live by vtoon_live.hpp, before BuildPreview).
// The mask pixel shader follows the variant of the replacement: the one that carries the game's blood and wounds when the replacement does (the
// game's vertex shader of a ped with damage writes TEXCOORD7), else the tangent-frame one, else the plain one. A refusal falls back one step at a time, never
// to a mask that loses the normal maps for something it was not asked to drop.
// `maskCopy` comes in with the game's state and leaves with the pixel shader that was made; `replacement` is the pixel shader of the replay.
inline HRESULT CreateMaskOnly(Device* device, Graphics& maskCopy, const void* replacement, ComPtr<State>& out) {
    const bool wounds = replacement == g_parityTbnDamage;
    const bool tbn = wounds || replacement == g_parityTbn;
    if (wounds) maskCopy.PS = {g_maskOnlyTbnDamage, sizeof(g_maskOnlyTbnDamage)};
    else if (tbn) maskCopy.PS = {g_maskOnlyTbn, sizeof(g_maskOnlyTbn)};
    else maskCopy.PS = {g_maskOnly, sizeof(g_maskOnly)};
    for (auto& target : maskCopy.BlendState.RenderTarget) {
        target.BlendEnable = FALSE;
        target.RenderTargetWriteMask = 0;
    }
    HRESULT status = originalCreate(device, &maskCopy, IID_PPV_ARGS(&out));
    if (FAILED(status) && wounds) {  // the overlay then lights this draw from the colour without the blood, with the normal maps
        woundFallbacks.fetch_add(1, std::memory_order_relaxed);
        maskCopy.PS = {g_maskOnlyTbn, sizeof(g_maskOnlyTbn)};
        status = originalCreate(device, &maskCopy, IID_PPV_ARGS(&out));
    }
    if (FAILED(status) && tbn) {
        tbnFallbacks.fetch_add(1, std::memory_order_relaxed);
        maskCopy.PS = {g_maskOnly, sizeof(g_maskOnly)};
        status = originalCreate(device, &maskCopy, IID_PPV_ARGS(&out));
    } else if (SUCCEEDED(status) && tbn) {
        tbnPipelines.fetch_add(1, std::memory_order_relaxed);
    }
    return status;
}
