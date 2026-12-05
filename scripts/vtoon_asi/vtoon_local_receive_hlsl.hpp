#pragma once
/*
 * vtoon_local_receive_hlsl.hpp
 * ============================
 * Composite pixel shaders of vtoon_local_receive.hpp, compiled after kVToonCoreEvalHlsl + kVToonDeferredOverlayHlsl
 * (they reuse their mask, LUT, SSAO and material declarations). Each one is drawn with the geometry of one GTA V
 * light volume that was also replayed into two scratch targets: the light without its occlusion term (t26) and the
 * light exactly as the game drew it (t27). Only pixels of the current VToon character are touched.
 *   MainLocalReceive: shadowed lamp. Adds back the part of the light its own shadow map took away, times
 *     (1 - lilToon _ShadowReceive) of the pixel's material (tuningA.w): a face with 0 gets no self-shadow band.
 *   MainAmbientSsao: GTA's ped ambient volume, which multiplies the half-res SSAO in to the 4th power. Replaces it with
 *     the light under the same mild SSAO the directional overlay uses (lilToon itself has no SSAO).
 * Generic: nothing per avatar.
 */

namespace gtav_vtoon {

inline const char* kVToonLocalReceiveHlsl = R"HLSL(
#ifdef VTOON_MSAA
Texture2DMS<float4> localOpenLightTex : register(t26);
Texture2DMS<float4> localGameLightTex : register(t27);
#else
Texture2D localOpenLightTex           : register(t26);
Texture2D localGameLightTex           : register(t27);
#endif

struct LocalReceiveInput {
    float4 svPosition : SV_Position;
#ifdef VTOON_MSAA
    uint sampleIndex  : SV_SampleIndex;
#endif
};

// Material slot of this pixel when it belongs to the current character, -1 otherwise
int LocalReceiveSlot(LocalReceiveInput inputData) {
    float4 maskSample = VTOON_TAP(vtoonMaskTex, int2(inputData.svPosition.xy));
    float maskCharId = floor(maskSample.x + 0.01);
    if (maskCharId < 0.5 || abs(maskCharId - charParams.x) > 0.25) {
        return -1;
    }
    if (charParams.z < 0.5) {
        return 0;
    }
    float4 featureMask;
    float4 lutMask = SampleVToonLut(maskSample.zw, featureMask);
    return clamp((int)round(lutMask.r * 15.0), 0, 15);
}

float4 MainLocalReceive(LocalReceiveInput inputData) : SV_Target0 {
    int slotIdx = LocalReceiveSlot(inputData);
    if (slotIdx < 0) {
        discard;
    }
    int2 pxCoord = int2(inputData.svPosition.xy);
    float3 shadowLoss = max(VTOON_TAP(localOpenLightTex, pxCoord).rgb - VTOON_TAP(localGameLightTex, pxCoord).rgb, float3(0.0, 0.0, 0.0));
    float receiveVal = saturate(activeMaterials[slotIdx].tuningA.w);
    return float4(shadowLoss * (1.0 - receiveVal), 0.0);
}

float4 MainAmbientSsao(LocalReceiveInput inputData) : SV_Target0 {
    int slotIdx = LocalReceiveSlot(inputData);
    if (slotIdx < 0) {
        discard;
    }
    int2 pxCoord = int2(inputData.svPosition.xy);
    uint dimW, dimH;
    VTOON_DIMS(dimW, dimH);
    float2 screenUv = inputData.svPosition.xy / float2(max(dimW, 1u), max(dimH, 1u));
    float ssaoVal = saturate(gDeferredShadowTex.SampleLevel(gShadowSamp, screenUv, 0).x);
    VToonMaterialData matSlot = activeMaterials[slotIdx];
    bool isHairSlot = (matSlot.flagsMisc.x > 3.5 && matSlot.flagsMisc.x < 5.5);
    float ssaoMod = isHairSlot ? lerp(0.95, 1.0, ssaoVal) : lerp(0.78, 1.0, ssaoVal); // same as the directional overlay
    // GTA tints this light by (interior - exterior ambient) at max(0, N.z + a) * b; lilToon's ambient does not follow the
    // normal, and VRChat faces carry custom normals with seams: rescale to a vertical surface's colour (N.z = 0)
    float normalZ = VTOON_TAP(gBufNormalTex, pxCoord).z * 2.0 - 1.0;
    float3 ambSlope = gLightArtificialInt0.xyz - gLightArtificialExt0.xyz;
    float3 ambBase = gLightArtificialInt1.xyz - gLightArtificialExt1.xyz;
    float3 normalCol = ambSlope * (max(0.0, normalZ + gLightNaturalAmbient0.w) * gLightNaturalAmbient1.w) + ambBase;
    float3 verticalCol = ambSlope * (max(0.0, gLightNaturalAmbient0.w) * gLightNaturalAmbient1.w) + ambBase;
    bool3 canRescale = (abs(normalCol) > 1e-4) && (normalCol * verticalCol > 0.0);
    float3 flatScale = canRescale ? clamp(verticalCol / (canRescale ? normalCol : 1.0), 0.0, 4.0) : float3(1.0, 1.0, 1.0);
    float3 openLight = VTOON_TAP(localOpenLightTex, pxCoord).rgb * flatScale;
    float3 gameLight = VTOON_TAP(localGameLightTex, pxCoord).rgb;
    return float4(openLight * ssaoMod - gameLight, 0.0); // float target: the negative part removes the game's version
}
)HLSL";

} // namespace gtav_vtoon
