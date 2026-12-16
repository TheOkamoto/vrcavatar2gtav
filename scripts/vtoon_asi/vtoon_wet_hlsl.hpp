/*
 * vtoon_wet_hlsl.hpp
 * ==================
 * Rain wetness for avatars. One string literal piece #included in kVToonPedGBufferHlsl and kVToonForwardAlphaHlsl
 * (no include guard on purpose). The game raises gDynamicBakesAndWetness.z from 0 to 1 while rain falls on a ped
 * (about 18 s to full) and lowers it slowly once it stops; the stock ped shader darkens the surface and makes it
 * shine with it, the VToon passes ignored it. Measured in game with the autotest (`log_cb`, `wet_height`).
 * Water (sea, wading, SET_PED_WETNESS_HEIGHT): the game writes pedPadBefore[0] = (height, height, flag, amount) in
 * ped_common_shared_locals (b13) while a ped is in water; the pixels below `height` metres count as wet.
 * Once the ped leaves the water the game drops the flag and the first height (-2 = none), keeps the second height (the
 * deepest it was wet, -0.1 after wading, 0.9 after swimming) and lets `amount` fall about 1.2 % per second; that is the
 * drying curve, so the pixels below the second height stay wet by `amount` (measured in game on the beach).
 * Input: ini key rain_wetness (0 = nothing gets wet, 1 = as wet as the game says). No per-avatar values.
 */
R"HLSL(
float VToonRainWet(float gameWet, float strength) {
    return saturate(gameWet) * clamp(strength, 0.0, 1.5);
}

// Wet cloth and skin take a little more colour and a little less light
float3 VToonWetAlbedo(float3 srgbRgb, float wet) {
    float luma = dot(srgbRgb, float3(0.299, 0.587, 0.114));
    float3 richer = lerp(float3(luma, luma, luma), srgbRgb, 1.0 + 0.20 * wet);
    return saturate(richer * (1.0 - 0.14 * wet));
}

float VToonWetGloss(float specMask, float wet) {
    return saturate(specMask + 0.45 * wet);
}

// Height of the ped origin above the feet, metres. Measured in game with wet_height 0.4 / 0.9 / 1.3 photos: the cut fell
// about 0.1 m below the requested height with 1.0, so 0.9.
static const float kVToonPedOriginAboveFeet = 0.9;

// Height of a pixel above the ped origin from the screen position: one metre of object-space up is projected with the
// same wvp matrix the game gives the pixel shader, so no depth or inverse matrix is needed. 99 = unknown (stays dry).
float VToonHeightFromScreen(float4 clipOrigin, float4 clipUpRow, float pixelY, float viewportH) {
    float4 clipUp = clipOrigin + clipUpRow;
    if (clipOrigin.w < 0.01 || clipUp.w < 0.01 || viewportH < 100.0) return 99.0;
    float ndcOrigin = clipOrigin.y / clipOrigin.w;
    float perMetre = clipUp.y / clipUp.w - ndcOrigin;
    if (abs(perMetre) < 1e-5) return 99.0;
    return (1.0 - 2.0 * pixelY / viewportH - ndcOrigin) / perMetre;
}

float VToonWaterWet(float4 gameWater, float heightAboveFeet, float strength) {
    float flag = step(0.5, gameWater.z);
    float amount = saturate(gameWater.w);
    float below = 1.0 - smoothstep(gameWater.x - 0.04, gameWater.x + 0.04, heightAboveFeet);
    float stillDamp = 1.0 - smoothstep(gameWater.y - 0.04, gameWater.y + 0.04, heightAboveFeet);
    return (flag * below + (1.0 - flag) * stillDamp) * amount * clamp(strength, 0.0, 1.5);
}
)HLSL"
