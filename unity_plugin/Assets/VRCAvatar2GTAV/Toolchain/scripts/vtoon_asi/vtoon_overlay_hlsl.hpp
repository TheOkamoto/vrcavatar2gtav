#pragma once
/*
 * vtoon_overlay_hlsl.hpp
 * ======================
 * Layer 2 (VToon HLSL Shaders): `kVToonDeferredOverlayHlsl`, the deferred directional overlay
 * (non-MSAA and MSAA per-sample variants) compiled together with `kVToonCoreEvalHlsl`.
 * Replaces GTA V hard-Lambert PBR lighting on VToon pixels with lilToon cel shading and draws
 * the screen-space lilToon outline on the nearer side of every depth step of the character.
 */

namespace gtav_vtoon {

inline const char* kVToonDeferredOverlayHlsl = R"HLSL(
cbuffer rage_matrices : register(b1) {
    row_major float4x4 worldMtx;
    row_major float4x4 worldViewMtx;
    row_major float4x4 worldViewProjMtx;
    row_major float4x4 viewInverseMtx;
};

cbuffer misc_globals : register(b2) {
    float4 miscRaw[16];
};

cbuffer lighting_globals : register(b3) {
    float4 gDirectionalLight;
    float4 gDirectionalColour;
    float4 lightPadMid[41];
    float4 gLightNaturalAmbient0;
    float4 gLightNaturalAmbient1;
    float4 gLightArtificialInt0;
    float4 gLightArtificialInt1;
    float4 gLightArtificialExt0;
    float4 gLightArtificialExt1;
    float4 gDirectionalAmbientColour;
};

cbuffer lighting_locals : register(b11) {
    float4 deferredLightParams[14];
};

cbuffer VToonGlobalCB : register(b7) {
    float4 globalParams0;
    float4 globalParams1;
    float4 charParams;
    float4 extraParams;
    VToonMaterialData activeMaterials[16];
    float4 outlineParams; // after the 16 materials (VToonMaterialData each); x = outline on, y = fixed/cap line px at 1080p, z = depth step ratio, w = lens px factor
    float4 emisAnim[33];  // vtoon_emission_anim.hpp
    float4 lightParams;  // x = flat_light (1 = one light direction per view, as lilToon lights an avatar)
};

Texture2D gDeferredShadowTex  : register(t4);
SamplerState gShadowSamp      : register(s4);

#ifdef VTOON_MSAA
Texture2DMS<float4> gBufAlbedoTex    : register(t7);
Texture2DMS<float4> gBufNormalTex    : register(t8);
Texture2DMS<float4> gBufSpecTex      : register(t9);
Texture2DMS<float4> gBufAoEmTex      : register(t10);
Texture2DMS<uint2>  gBufStencilTex   : register(t11);
Texture2DMS<float>  gBufDepthTex     : register(t12);
Texture2DMS<float4> vtoonMaskTex     : register(t16);
#define VTOON_TAP(tex, at) tex.Load((at), inputData.sampleIndex)
#define VTOON_DIMS(dimW, dimH) uint dimSamples = 1u; vtoonMaskTex.GetDimensions(dimW, dimH, dimSamples)
#else
Texture2D gBufAlbedoTex       : register(t7);
Texture2D gBufNormalTex       : register(t8);
Texture2D gBufSpecTex         : register(t9);
Texture2D gBufAoEmTex         : register(t10);
Texture2D<uint2> gBufStencilTex : register(t11);
Texture2D gBufDepthTex        : register(t12);
Texture2D vtoonMaskTex        : register(t16);
#define VTOON_TAP(tex, at) tex.Load(int3((at), 0))
#define VTOON_DIMS(dimW, dimH) vtoonMaskTex.GetDimensions(dimW, dimH)
#endif

Texture2D vtoonLutTex         : register(t17);
Texture2D vtoonMatcapTex      : register(t18);
Texture2D vtoonShadowTex      : register(t21); // lilToon AO map rgb + shadow strength mask a, atlas UV
SamplerState vtoonLinearSamp  : register(s13);
)HLSL"
#include "vtoon_feature_mask_hlsl.hpp" // SampleVToonLut + ApplyVToonFeatureMask: classic LUT + per-pixel feature masks
#include "vtoon_csm_soft_hlsl.hpp" // SoftVToonCsm: sun shadow averaged over a small same-character disk
#include "vtoon_emission_anim_hlsl.hpp" // VToonAnimEmission: blinking / scrolling emission (t24)
R"HLSL(

struct DirOverlayInput {
    float4 svPosition : SV_Position;
    float4 texCoord0  : TEXCOORD0;
    float4 texCoord1  : TEXCOORD1;
#ifdef VTOON_MSAA
    uint sampleIndex  : SV_SampleIndex;
#endif
};

float4 MainDeferredOverlay(DirOverlayInput inputData) : SV_Target0 {
    if (globalParams0.x < 0.5) {
        discard;
    }

    int miscIdx = (extraParams.z >= 3.5) ? 12 : 11;
    float4 globalScalars2 = miscRaw[miscIdx + 1];
    float4 globalScalars3 = miscRaw[miscIdx + 2];

    bool hasValidDepth = (extraParams.x > 0.5);
    bool hasShadowTex = (extraParams.y > 0.5);
    bool hasSpecTex = (fmod(floor(extraParams.z + 0.5), 2.0) > 0.5);
    bool hasStencilTex = (fmod(floor(extraParams.z * 0.5 + 0.1), 2.0) > 0.5);

    int2 pxCoord = int2(inputData.svPosition.xy);
    float4 maskSample = VTOON_TAP(vtoonMaskTex, pxCoord);
    // Atlas UV derivatives for the glitter cells, before any discard; a jump to another region or the background is no slope
    float4 atlasUvDeriv = float4(ddx(maskSample.zw), ddy(maskSample.zw));
    atlasUvDeriv = (max(max(abs(atlasUvDeriv.x), abs(atlasUvDeriv.y)), max(abs(atlasUvDeriv.z), abs(atlasUvDeriv.w))) > 0.02) ? float4(0.0, 0.0, 0.0, 0.0) : atlasUvDeriv;

    // Reject untouched pixels always, and depth-test only when t12 is bound for this directional pass
    float maskCharId = floor(maskSample.x + 0.01);
    if (maskCharId < 0.5 || abs(maskCharId - charParams.x) > 0.25) {
        discard;
    }
    if (hasValidDepth) {
        float sceneDepth = VTOON_TAP(gBufDepthTex, pxCoord).x;
        if (sceneDepth > 0.00001 && abs(sceneDepth - maskSample.y) > 0.0015) {
            discard;
        }
    }

    float4 encAlbedo = VTOON_TAP(gBufAlbedoTex, pxCoord);
    float4 encNormal = VTOON_TAP(gBufNormalTex, pxCoord);
    float4 encSpec   = hasSpecTex ? VTOON_TAP(gBufSpecTex, pxCoord) : float4(0.0, 0.0, 0.0, 0.0);
    float4 encAoEm   = VTOON_TAP(gBufAoEmTex, pxCoord);
    uint stencilVal  = hasStencilTex ? VTOON_TAP(gBufStencilTex, pxCoord).y : 0u;
    // The tag survives where scenery is drawn over the character afterwards, and this pass often has no depth to
    // tell. The game's material bits say what ended up on top: peds are `stencil & 7 == 1` (debug_mode=13 shows them).
    if (hasStencilTex && (stencilVal & 7u) != 1u && !(extraParams.w > 12.5 && extraParams.w < 13.5)) {
        discard;
    }

    float rawByteW = round(encNormal.w * 255.0);
    float fracX = floor(rawByteW / 32.0);
    float remVal = rawByteW - fracX * 32.0;
    float fracY = floor(remVal / 4.0);
    float fracZ = remVal - fracY * 4.0;
    float3 subFrac = float3(fracX * 0.125, fracY * 0.125, fracZ * 0.25);
    float3 baseDecoded = round(encNormal.xyz * 255.0);
    float3 worldNormal = normalize(((baseDecoded + subFrac) / 255.999) * 2.0 - 1.0);

    float2 screenUv = inputData.texCoord0.xy / inputData.texCoord0.w;
    float3 rayDir = normalize(inputData.texCoord1.xyz / inputData.texCoord1.w);
    float3 viewVec = -rayDir;

    float4 lutMask = float4(0.0, 1.0, 0.5, 0.0);
    float4 featureMask = float4(1.0, 1.0, 1.0, 1.0);
    float4 glitterMask = float4(1.0, 1.0, 1.0, 1.0);
    if (charParams.z > 0.5) {
        lutMask = SampleVToonLut(maskSample.zw, featureMask, glitterMask);
    }
    float4 shadowMap = (charParams.z > 1.5) ? vtoonShadowTex.SampleLevel(vtoonLinearSamp, maskSample.zw, 0) : float4(1.0, 1.0, 1.0, 1.0);
    int slotIdx = clamp((int)round(lutMask.r * 15.0), 0, 15);
    VToonMaterialData matSlot = activeMaterials[slotIdx];
    ApplyVToonFeatureMask(matSlot, featureMask, glitterMask);
    bool isHairSlot = (matSlot.flagsMisc.x > 3.5 && matSlot.flagsMisc.x < 5.5);
    float evalNormZ = isHairSlot ? lerp(worldNormal.z, max(worldNormal.z, 0.20), 0.80) : worldNormal.z;
    float3 evalNormal = isHairSlot ? normalize(float3(worldNormal.xy, evalNormZ)) : worldNormal;

    // Screen-space lilToon outline (_OutlineColor/_OutlineWidth of the slot): a pixel is on the line when a tap
    // outlineParams.y px away sees a farther surface (background or a farther part of the character). Depth is
    // reversed (0 = sky), so the ratio test needs no projection; occluders in front of the character draw no line.
    // With the camera lens known (outlineParams.w) the width is lilToon's: _OutlineWidth cm at this pixel's
    // distance (depth = near / viewDepth), so it thins far away and fades out below one pixel like a thin shell.
    bool onOutline = false;
    float outlineCover = 1.0;
    if (outlineParams.x > 0.5 && matSlot.outlineColor.w > 0.0001 && extraParams.w < 0.5) {
        uint maskW = 1u, maskH = 1u;
        VTOON_DIMS(maskW, maskH);
        float heightScale = (float)maskH / 1080.0;
        float widthPx = (outlineParams.w > 0.0)
            ? matSlot.outlineColor.w * 0.01 * outlineParams.w * (float)maskH * maskSample.y
            : outlineParams.y * clamp(matSlot.outlineColor.w / 0.05, 0.5, 1.5) * heightScale;
        outlineCover = saturate(widthPx);
        float tapPx = clamp(round(widthPx), 1.0, max(1.0, round(outlineParams.y * 2.0 * heightScale)));
        float farLimit = maskSample.y / (1.0 + outlineParams.z);
        const float2 tapDirs[8] = {float2(1.0, 0.0), float2(-1.0, 0.0), float2(0.0, 1.0), float2(0.0, -1.0),
            float2(0.7071, 0.7071), float2(-0.7071, 0.7071), float2(0.7071, -0.7071), float2(-0.7071, -0.7071)};
        [unroll] for (int tapIdx = 0; tapIdx < 8; ++tapIdx) {
            int2 tapAt = clamp(pxCoord + int2(round(tapDirs[tapIdx] * tapPx)), int2(0, 0), int2(maskW, maskH) - 1);
            float4 tapMask = VTOON_TAP(vtoonMaskTex, tapAt);
            float tapDepth = (abs(floor(tapMask.x + 0.01) - maskCharId) < 0.25) ? tapMask.y : 0.0;
            if (hasValidDepth) tapDepth = VTOON_TAP(gBufDepthTex, tapAt).x;
            onOutline = onOutline || (tapDepth < farLimit);
        }
        onOutline = onOutline && outlineCover > 0.02;
    }

    // Exact GTA V natural + interior/exterior ambient calculation from directional.asm
    // lilToon lights an avatar with one light colour; only the cel steps follow the pixel normal. Taking the ambient
    // from each normal modelled noses and mouths like clay.
    float3 lightNormal = normalize(lerp(evalNormal, normalize(float3(viewVec.xy, length(viewVec.xy) * 0.5 + 1e-4)), saturate(lightParams.x)) + float3(0.0, 0.0, 1e-4));
    float ambFactor = max(0.0, lightNormal.z + gLightNaturalAmbient0.w) * gLightNaturalAmbient1.w;
    float3 intAmb = gLightArtificialInt0.xyz * ambFactor + gLightArtificialInt1.xyz;
    float3 extAmb = gLightArtificialExt0.xyz * ambFactor + gLightArtificialExt1.xyz;
    float3 natBase = gLightNaturalAmbient0.xyz * ambFactor + gLightNaturalAmbient1.xyz;
    float natTmp = saturate(encAoEm.x * encAoEm.x * 2.0);
    float artTmp = saturate(encAoEm.y * encAoEm.y * 2.0);
    bool isInterior = hasStencilTex
        ? (((stencilVal & 8u) != 0u) || (globalScalars2.z > 0.5 && natTmp < 0.25))
        : (globalScalars2.z > 0.5);
    float3 dirAxis = float3(gLightArtificialInt1.w, gLightArtificialExt0.w, gLightArtificialExt1.w);
    float3 skyAmb = gDirectionalAmbientColour.xyz * saturate(dot(dirAxis, lightNormal)) + natBase;
    float ssaoVal = hasShadowTex ? saturate(gDeferredShadowTex.SampleLevel(gShadowSamp, screenUv, 0).x) : 1.0;
    float ssaoMod = isHairSlot ? lerp(0.95, 1.0, ssaoVal) : lerp(0.78, 1.0, ssaoVal);
    // the G-buffer natural occlusion carries the same per-normal hemisphere term; the screen space one carves faces
    float hemiPixel = saturate((worldNormal.z * 0.5 + 0.5) * 0.65 + 0.35);
    float hemiFlat = saturate((lightNormal.z * 0.5 + 0.5) * 0.65 + 0.35);
    float natFlat = saturate(natTmp * hemiFlat / max(hemiPixel, 0.2));
    bool isFaceOrSkinSlot = (matSlot.flagsMisc.x > 0.5 && matSlot.flagsMisc.x < 2.5);
    if (isFaceOrSkinSlot) ssaoMod = lerp(ssaoMod, 1.0, saturate(lightParams.x));
    natTmp = lerp(natTmp, natFlat, saturate(lightParams.x));
    // the artificial (interior) occlusion too: MainPedGBuffer scales it by the normal's height plus 0.3
    float artPixel = saturate(worldNormal.z * 0.5 + 0.5) + 0.3;
    float artFlat = saturate(artTmp * (saturate(lightNormal.z * 0.5 + 0.5) + 0.3) / artPixel);
    artTmp = lerp(artTmp, artFlat, saturate(lightParams.x));
    float naturalAo = natTmp * natTmp;
    float artAo = artTmp * artTmp;
    float3 artAmb = (isInterior ? intAmb : extAmb) * (artAo * ssaoMod);
    float3 combinedAmbient = artAmb + skyAmb * (naturalAo * ssaoMod);

#ifdef VTOON_MSAA
    uint csmSampleIdx = inputData.sampleIndex;
#else
    uint csmSampleIdx = 0u;
#endif
    float csmShadow = hasSpecTex ? SoftVToonCsm(pxCoord, encSpec.w, maskCharId, csmSampleIdx) : (isInterior ? 0.0 : 1.0);
    float sunGate = isInterior ? 0.0 : saturate(natTmp * 3.0);
    float3 sunDir = normalize(float3(0.35, -0.45, 0.82));
    float3 sunCol = float3(0.0, 0.0, 0.0);
    if (charParams.y > 0.5) {
        float3 rawSunDir = -deferredLightParams[1].xyz;
        if (dot(rawSunDir, rawSunDir) > 1e-5) {
            sunDir = normalize(rawSunDir);
        }
        sunCol = max(deferredLightParams[3].xyz, float3(0.0, 0.0, 0.0)) * sunGate;
    }

    float3 camRight = normalize(cross(rayDir, float3(0.0, 0.0, 1.0) + float3(1e-5, 0.0, 0.0)));
    float3 camUp = normalize(cross(camRight, rayDir));

    float specMaskVal = saturate((maskSample.x - maskCharId) * 4.0);
    float3 linearAlbedo = max(encAlbedo.rgb, 0.0) * max(encAlbedo.rgb, 0.0);
    if (onOutline) {
        // lilToon lights the outline colour as a plain surface: no matcap, rim, specular or eye glow; a sub-pixel
        // line only covers part of the pixel
        linearAlbedo = lerp(linearAlbedo * matSlot.colorTint.rgb, matSlot.outlineColor.rgb, outlineCover);
        matSlot.colorTint.rgb = float3(1.0, 1.0, 1.0);
        matSlot.tuningC *= 1.0 - outlineCover;
        lutMask.a *= 1.0 - outlineCover;
        shadowMap = lerp(shadowMap, float4(1.0, 1.0, 1.0, 1.0), outlineCover);
        specMaskVal *= 1.0 - outlineCover;
    }
    float3 shadedHdr = EvaluateLilToonSurface(
        linearAlbedo,
        evalNormal,
        viewVec,
        sunDir,
        sunCol,
        combinedAmbient,
        csmShadow,
        naturalAo,
        globalParams0.y,
        globalParams0.z,
        globalParams0.w,
        globalParams1.x,
        globalParams1.y,
        globalParams1.z,
        lutMask,
        shadowMap,
        matSlot,
        vtoonMatcapTex,
        vtoonLinearSamp,
        charParams.w,
        camRight,
        camUp,
        specMaskVal,
        maskSample.zw,
        atlasUvDeriv
    );

    if (!onOutline) shadedHdr += VToonAnimEmission(maskSample.zw); // emission is light of its own: added unlit

    if (extraParams.w > 0.5 && extraParams.w < 1.5) {
        // Optional debug visualization mode via INI debug_mode=1 (show slot ID color); 2..4 are ped_alpha views
        shadedHdr = float3((float)slotIdx / 15.0, lutMask.g, lutMask.b);
    } else if (extraParams.w > 4.5 && extraParams.w < 5.5) {
        // debug_mode=5: occlusion inputs of the ambient term (r = screen-space AO, g = natural AO, b = artificial AO)
        shadedHdr = float3(ssaoVal, natTmp, artTmp) * 0.5;
    } else if (extraParams.w > 12.5 && extraParams.w < 13.5) {
        // debug_mode=13: G-Buffer stencil bits 0 / 1 / 2 as r / g / b (GTA's ped-only lights test stencil & 7 == 1)
        shadedHdr = float3(stencilVal & 1u, (stencilVal >> 1) & 1u, (stencilVal >> 2) & 1u) * 0.5 + 0.02;
    } else if (extraParams.w > 13.5 && extraParams.w < 14.5) {
        shadedHdr = float3(0.0, 0.0, 0.0); // debug_mode=14: black, so only GTA's ped-only lights show on top
    } else if (extraParams.w > 14.5 && extraParams.w < 15.5) {
        shadedHdr = (worldNormal * 0.5 + 0.5) * 0.6; // debug_mode=15: G-Buffer world normal as colour
    }

    return float4(shadedHdr * max(globalScalars3.z, 0.001), 0.0);
}
)HLSL";

} // namespace gtav_vtoon
