// WARP checks of the shared shader helpers (see vtoon_trace_test.cpp).
#include "vtoon_mask_layout.hlsli"
#include "vtoon_camera_gen9.hlsli"
// Sun shadow fixture: left half of the screen is shadowed; bank 1 means only that half is this character.
#define VTOON_CSM_SHADOW(at) ((at).x < 32 ? 0.0 : 1.0)
#define VTOON_CSM_SAME(at, width, tag, bank) ((bank) == 0u || (at).x < 32)
#include "vtoon_csm_gen9.hlsli"
#include "vtoon_xfer_gen9.hlsli"
RWByteAddressBuffer opaqueMask : register(u0);
RWByteAddressBuffer seen : register(u1);
cbuffer Params : register(b0) { uint readSlot; };

[numthreads(1, 1, 1)]
void MainMaskLayoutTest() {
    const uint entry = MaskEntryOffset(int2(1, 2), 64u) + 8u;
    const uint tag = MaskTagOf(opaqueMask.Load(kMaskCurrentFrame));
    if (readSlot == 0u) {
        opaqueMask.Store(entry, tag); // writer, like MainMaskOnly
    } else if (readSlot == 3u) {
        // Camera cut: the script camera still looks the old way, the frame camera turned 180 degrees.
        float3 backDir = float3(0.0, -1.0, 0.0), rightDir = float3(1.0, 0.0, 0.0);
        VToonCameraFromGpu(float3(0.0, -1.0, 0.0), true, backDir, rightDir);
        bool fresh = dot(backDir, float3(0.0, 1.0, 0.0)) > 0.999 && dot(rightDir, float3(-1.0, 0.0, 0.0)) > 0.999;
        float3 keptBack = float3(0.0, -1.0, 0.0), keptRight = float3(1.0, 0.0, 0.0);
        VToonCameraFromGpu(float3(0.0, 0.0, 0.0), true, keptBack, keptRight);
        VToonCameraFromGpu(float3(0.0, -1.0, 0.0), false, keptBack, keptRight);
        bool kept = keptBack.y < -0.999 && keptRight.x > 0.999;
        seen.Store(8u, (fresh && kept) ? 1u : 2u);
    } else if (readSlot == 4u) {
        // Sun shadow: softened at the edge, never borrowing light from other geometry, untouched in full sun.
        float soft = SoftVToonCsm(int2(31, 500), int2(64, 1000), 0u, 0u);
        float own = SoftVToonCsm(int2(31, 500), int2(64, 1000), 0u, 1u);
        float lit = SoftVToonCsm(int2(50, 500), int2(64, 1000), 0u, 0u);
        seen.Store(12u, (soft > 0.1 && soft < 0.6 && own == 0.0 && lit == 1.0) ? 1u : 2u);
    } else if (readSlot == 5u) {
        // Occlusion (reversed depth): only the mask's own depth is kept, not a closer prop nor the background.
        bool ok = !MaskHidden(0.075, 0.075) && MaskHidden(0.07, 0.075) && MaskHidden(0.0, 0.075) && MaskHidden(0.0757, 0.075);
        seen.Store(16u, ok ? 1u : 2u);
    } else if (readSlot == 6u) {
        // Light transfer: a bright strand and a dark line under the same light give the same irradiance.
        const float3 bright = float3(0.02, 0.10, 0.60), dark = float3(0.01, 0.05, 0.20);
        float gainBright = 0.0, gainDark = 0.0;
        const float3 one = XferIrradiance(bright * 2.0, bright, dot(bright, float3(0.2126, 0.7152, 0.0722)), 0.02, gainBright);
        const float3 two = XferIrradiance(dark * 2.0, dark, dot(dark, float3(0.2126, 0.7152, 0.0722)), 0.02, gainDark);
        const bool same = all(abs(one - 2.0) < 0.001) && all(abs(two - 2.0) < 0.001);
        seen.Store(20u, same ? 1u : 2u);
    } else {
        // reader, like MainDeferredOverlay: 1 = entry belongs to this frame, 2 = rejected
        seen.Store((readSlot - 1u) * 4u, (opaqueMask.Load(entry) & 0xFFFFu) == tag ? 1u : 2u);
    }
}
