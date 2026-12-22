// Wetness in the mask pass: the game's constants of a ped draw and the screen position of the pixel. The shared formulas are in
// vtoon_wet_core_gen9.hlsli.
#include "vtoon_wet_core_gen9.hlsli"
cbuffer Gen9DrawMatrices : register(b2, space0) { float4 g9DrawMtx[16]; };
cbuffer Gen9DrawMisc     : register(b5, space0) { float4 g9DrawMisc[32]; };
cbuffer Gen9PedConstants : register(b7, space0) { float4 g9PedConst[16]; };
cbuffer Gen9PedWater     : register(b9, space0) { float4 g9PedWater[16]; };

float VToonPedWetness(float pixelY, float strength) {
    const float feet = VToonHeightFromScreen(g9DrawMtx[11], g9DrawMtx[10], pixelY, g9DrawMisc[15].y) + kVToonPedOriginAboveFeet;
    return VToonWetFrom(g9PedConst[3].z, g9PedWater[0], feet, strength);
}
