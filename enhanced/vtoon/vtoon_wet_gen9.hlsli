// Rain and water wetness of the avatar, port of the Legacy vtoon_wet_hlsl.hpp. Where the Gen9 ped draw keeps what the Legacy reads
// (found by diffing the constant buffers of a dry and a soaked ped in the game, see research/handoff_enhanced.md):
//   b7[3]  = gDynamicBakesAndWetness (0.5, 1.0, rain wetness 0..1, 0): the game raises .z while rain falls on the ped and lowers it after
//   b9[0]  = pedPadBefore[0]         (height, height, flag, amount): -2 = none; the ped is wet below `height` metres while in water
//   b2[8..11] = world-view-projection rows: 10 is one metre of object up in clip space, 11 the ped origin in clip space
//   b5[15] = screen size in pixels
cbuffer Gen9DrawMatrices : register(b2, space0) { float4 g9DrawMtx[16]; };
cbuffer Gen9DrawMisc     : register(b5, space0) { float4 g9DrawMisc[32]; };
cbuffer Gen9PedConstants : register(b7, space0) { float4 g9PedConst[16]; };
cbuffer Gen9PedWater     : register(b9, space0) { float4 g9PedWater[16]; };

// Wet cloth and skin take a little more colour and a little less light
float3 VToonWetAlbedo(float3 srgbRgb, float wet) {
    float luma = dot(srgbRgb, float3(0.299, 0.587, 0.114));
    float3 richer = lerp(float3(luma, luma, luma), srgbRgb, 1.0 + 0.20 * wet);
    return saturate(richer * (1.0 - 0.14 * wet));
}

float VToonWetGloss(float specMask, float wet) {
    return saturate(specMask + 0.45 * wet);
}

// Height of the ped origin above the feet, metres (measured in game by the Legacy autotest)
static const float kVToonPedOriginAboveFeet = 0.9;

// Height of a pixel above the ped origin from the screen position: one metre of object-space up is projected with the same
// world-view-projection matrix the game gives the pixel shader, so no depth or inverse matrix is needed. 99 = unknown (stays dry).
float VToonHeightFromScreen(float4 clipOrigin, float4 clipUpRow, float pixelY, float viewportH) {
    float4 clipUp = clipOrigin + clipUpRow;
    if (clipOrigin.w < 0.01 || clipUp.w < 0.01 || viewportH < 100.0) return 99.0;
    float ndcOrigin = clipOrigin.y / clipOrigin.w;
    float perMetre = clipUp.y / clipUp.w - ndcOrigin;
    if (abs(perMetre) < 1e-5) return 99.0;
    return (1.0 - 2.0 * pixelY / viewportH - ndcOrigin) / perMetre;
}

float VToonWaterWet(float4 gameWater, float heightAboveFeet) {
    float flag = step(0.5, gameWater.z);
    float amount = saturate(gameWater.w);
    float below = 1.0 - smoothstep(gameWater.x - 0.04, gameWater.x + 0.04, heightAboveFeet);
    float stillDamp = 1.0 - smoothstep(gameWater.y - 0.04, gameWater.y + 0.04, heightAboveFeet);
    return (flag * below + (1.0 - flag) * stillDamp) * amount;
}

// 0..1: how wet this pixel of the ped is (rain or water), times the ini strength rain_wetness
float VToonPedWetness(float pixelY, float strength) {
    const float rain = saturate(g9PedConst[3].z);
    const float feet = VToonHeightFromScreen(g9DrawMtx[11], g9DrawMtx[10], pixelY, g9DrawMisc[15].y) + kVToonPedOriginAboveFeet;
    return saturate(max(rain, VToonWaterWet(g9PedWater[0], feet)) * clamp(strength, 0.0, 1.5));
}
