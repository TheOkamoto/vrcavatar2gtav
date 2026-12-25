#pragma once
/*
 * vtoon_shaders_hlsl.hpp
 * ======================
 * Layer 2 (VToon HLSL Shaders): Embedded HLSL pixel shader sources modeled after
 * open-source lilToon (`lil_common_frag.hlsl`):
 *   - `kVToonPedGBufferHlsl` (standard + MSAA SV_Coverage A2C cutout variants):
 *     Writes calibrated GTA V GBuffer channels (`o0..o3` with `o3.w = 1.0` to bypass
 *     vanilla blurry skin SSS pass) plus `SV_Target4` VToon pixel/UV/depth tag.
 *   - `kVToonCoreEvalHlsl`: lilToon Half-Lambert dual-border cel shading, warm SSS
 *     terminator tint, MatCap/hair highlight, Rim light and anti-blowout HDR calibration,
 *     shared with `kVToonDeferredOverlayHlsl` (vtoon_overlay_hlsl.hpp).
 *   - `kVToonForwardAlphaHlsl`:
 *     Replaces `ped_alpha.sps` forward pass for semi-transparent bangs and glass
 *     so eyelashes/eyebrows remain smoothly visible through wispy hair strands.
 */

#include "vtoon_fur_hlsl.hpp" // kVToonFurGsHlsl + VTOON_FUR_PS_HLSL (lilToon Fur fins)

namespace gtav_vtoon {

inline const char* kVToonPedGBufferHlsl = R"HLSL(
cbuffer misc_globals : register(b2) {
    float4 miscRaw[16];
};

cbuffer lighting_globals : register(b3) {
    float4 lightPadBefore[45];
    float4 lightIntAmb0;
    float4 lightIntAmb1;
    float4 lightExtAmb0;
    float4 lightExtAmb1;
    float4 dirAmbientColour;
};

cbuffer more_stuff : register(b5) {
    float4 morePadBefore[3];
    float4 gDynamicBakesAndWetness;
};

cbuffer rage_matrices : register(b1) {
    row_major float4x4 worldMtx;
    row_major float4x4 worldViewMtx;
    row_major float4x4 worldViewProjMtx;
    row_major float4x4 viewInverseMtx;
};

cbuffer ped_common_shared_locals : register(b13) {
    float4 pedPadBefore[4];
    float4 matColorScale[2];
};

cbuffer ped_common_locals2 : register(b10) {
    float pedBumpiness;
    float pedSpecFresnel;
    float pedSpecFalloff;
    float pedSpecIntMult;
};

cbuffer VToonDrawCB : register(b9) {
    float4 drawCharInfo;
    float4 drawTint;
    float4 drawSlotPad[10];
};

Texture2D diffuseTex : register(t0);
SamplerState diffuseSamp : register(s0);
#ifdef VTOON_PED_STD
Texture2D pedBumpTex : register(t3);
SamplerState pedBumpSamp : register(s3);
Texture2D pedSpecTex : register(t4);
SamplerState pedSpecSamp : register(s4);
)HLSL"
#include "vtoon_bump2nd_hlsl.hpp" // VToonBump2ndXy: tiled lilToon Normal Map 2nd (t22 / s14)
R"HLSL(
#endif
)HLSL"
VTOON_FUR_PS_HLSL // VToonFurPixel: lilToon fur noise / AO / rim on the fins of the fur geometry shader (t23)
#include "vtoon_wet_hlsl.hpp" // VToonRainWet / VToonWetAlbedo / VToonWetGloss
R"HLSL(

struct PedGbufInput {
    float4 svPosition  : SV_Position;
    float2 texCoord0   : TEXCOORD0;
    float3 worldNormal : TEXCOORD1;
    float4 vertColor0  : TEXCOORD3;
#ifdef VTOON_PED_STD
    float3 extraTex4   : TEXCOORD4;
    float3 worldTan    : TEXCOORD5;
    float3 worldBitan  : TEXCOORD6;
#endif
#ifdef VTOON_FUR
    float2 furData     : TEXCOORD7;
#endif
};

struct PedGbufOutput {
    float4 targetAlbedo : SV_Target0;
    float4 targetNormal : SV_Target1;
    float4 targetSpec   : SV_Target2;
    float4 targetAoEm   : SV_Target3;
    float4 targetMask   : SV_Target4;
#ifdef VTOON_A2C_MASK
    uint outCoverage    : SV_Coverage;
#endif
};

float3 EncodeGtaWorldNormal(float3 worldNorm, out float outExtraFrac) {
    float3 unitNorm = normalize(worldNorm);
    float3 packedVec = saturate(unitNorm * 0.5 + 0.5);
    float3 scaledVec = packedVec * 255.999;
    float3 baseByte = min(floor(scaledVec), float3(255.0, 255.0, 255.0));
    float3 fracBits = clamp(floor((scaledVec - baseByte) * float3(8.0, 8.0, 4.0)),
                            float3(0.0, 0.0, 0.0), float3(7.0, 7.0, 3.0));
    outExtraFrac = dot(fracBits, float3(32.0, 4.0, 1.0)) * (1.0 / 255.0);
    return baseByte * (1.0 / 255.0);
}

PedGbufOutput MainPedGBuffer(PedGbufInput inputData) {
    int miscIdx = (drawCharInfo.w > 0.5) ? 12 : 11;
    float4 globalScalars = miscRaw[miscIdx];
    float4 globalScalars2 = miscRaw[miscIdx + 1];

    float4 texSample = diffuseTex.Sample(diffuseSamp, inputData.texCoord0);
    float fadeAlpha = inputData.vertColor0.a * globalScalars.x;
    float effectiveAlpha = texSample.a * fadeAlpha;
    if (drawTint.w > 0.5 && effectiveAlpha < drawCharInfo.y) {
        discard;
    }
#ifdef VTOON_FUR
    if (!VToonFurPixel(inputData.texCoord0, inputData.furData, texSample.a, texSample.rgb)) discard;
#endif

    float3 surfNormal = normalize(inputData.worldNormal);
    float gbufSpecInt = 0.0;
    float gbufSpecExp = 0.04;
    float gbufSpecFres = 0.98;
#ifdef VTOON_PED_STD
    float3 bumpRaw = pedBumpTex.Sample(pedBumpSamp, inputData.texCoord0).xyz;
    float2 detailXy = VToonBump2ndXy(inputData.texCoord0);
    float2 bumpXy = (bumpRaw.xy * 2.0 - 1.0) * clamp(pedBumpiness, 0.0, 1.5) + detailXy;
    float bumpZ = sqrt(max(1.0 - saturate(dot(bumpXy, bumpXy)), 0.01));
    float3 perturbedN = surfNormal * bumpZ + inputData.worldTan * bumpXy.x + inputData.worldBitan * bumpXy.y + inputData.extraTex4 * 1e-6;
    if ((pedBumpiness > 0.01 || dot(detailXy, detailXy) > 1e-6) && dot(perturbedN, perturbedN) > 0.05) {
        surfNormal = normalize(perturbedN);
    }
    float3 specSample = pedSpecTex.Sample(pedSpecSamp, inputData.texCoord0).rgb;
    gbufSpecInt = saturate(specSample.r * clamp(pedSpecIntMult, 0.0, 1.0));
    gbufSpecExp = saturate(specSample.g * clamp(pedSpecFalloff * (1.0 / 512.0), 0.02, 1.0));
    gbufSpecFres = clamp(pedSpecFresnel, 0.5, 0.99);
#endif

    // rain: the game's own wetness of this ped (cb5, written per draw), scaled by the ini key rain_wetness (drawTint.x)
    float rainWet = VToonRainWet(gDynamicBakesAndWetness.z, drawTint.x);
    // water: pixels below the game's wet height (b13) get the same look; height from the screen position (drawTint.y = viewport top, drawTint.z = viewport height)
    float feetHeight = VToonHeightFromScreen(worldViewProjMtx[3], worldViewProjMtx[2], inputData.svPosition.y - drawTint.y, drawTint.z) + kVToonPedOriginAboveFeet;
    rainWet = max(rainWet, VToonWaterWet(pedPadBefore[0], feetHeight, drawTint.x));
    gbufSpecInt = VToonWetGloss(gbufSpecInt, rainWet);

    float extraNormalBits = 0.0;
    float3 encodedNormal = EncodeGtaWorldNormal(surfNormal, extraNormalBits);

    float ambientZ = saturate(surfNormal.z * 0.5 + 0.5);
    float vertAo = max(inputData.vertColor0.r, 0.25);
    float hemiNat = (abs(gDynamicBakesAndWetness.x) + abs(gDynamicBakesAndWetness.y) > 0.001)
        ? saturate(ambientZ * gDynamicBakesAndWetness.y + gDynamicBakesAndWetness.x)
        : saturate(ambientZ * 0.65 + 0.35);
    float naturalAo = saturate(vertAo * globalScalars.z * hemiNat + lightIntAmb0.w);
    float artGate = saturate(globalScalars2.z + dirAmbientColour.w);
    float artAo = saturate(vertAo * globalScalars.y * (ambientZ + 0.3) * max(artGate, 0.25));

    PedGbufOutput outputData;
    outputData.targetAlbedo = float4(VToonWetAlbedo(saturate(texSample.rgb * matColorScale[0].x), rainWet), saturate(effectiveAlpha));
    outputData.targetNormal = float4(encodedNormal, extraNormalBits);
    // Zero targetSpec.xyz so native GTA V point.fxc/spot.fxc/deferred_ambient.fxc never add duplicate
    // Blinn-Phong specular or sky Fresnel reflections only on ped.sps; pack gbufSpecInt into float32 targetMask.x.
    outputData.targetSpec   = float4(0.0, 0.0, 0.0, 1.0);
    // Keep emissive zeroed (.z=0) and .w=0.51 so blurry SSS is skipped without chrome env reflection
    outputData.targetAoEm   = float4(sqrt(naturalAo * 0.5), sqrt(artAo * 0.5), 0.0, 0.51);
    outputData.targetMask   = float4(drawCharInfo.x + gbufSpecInt * 0.25, inputData.svPosition.z, inputData.texCoord0.x, inputData.texCoord0.y);

#ifdef VTOON_A2C_MASK
    float coverageFrac = saturate((texSample.a - drawCharInfo.y) * 2.5 + 0.5);
    uint covBits = 0xFFFFFFFFu;
    if (coverageFrac < 0.99) {
        int activeCount = clamp((int)round(coverageFrac * 8.0), 1, 8);
        covBits = (activeCount >= 8) ? 0xFFFFFFFFu : ((1u << activeCount) - 1u);
    }
    outputData.outCoverage = covBits;
#endif
    return outputData;
}
)HLSL";

inline const char* kVToonCoreEvalHlsl =
#include "vtoon_tooning_hlsl.hpp" // string piece: ComputeTooningRaw / ComputeTooningStep (lilTooningScale)
#include "vtoon_rimshade_hlsl.hpp" // string piece: ApplyLilRimShade
#include "vtoon_backlight_hlsl.hpp" // string piece: ApplyLilBacklight
#include "vtoon_reflection_hlsl.hpp" // string piece: ApplyLilReflection
#include "vtoon_gem_hlsl.hpp" // string piece: ApplyLilGem
#include "vtoon_matcap2nd_hlsl.hpp" // string piece: ApplyLilMatCap2nd
#include "vtoon_glitter_hlsl.hpp" // string piece: ApplyLilGlitter
R"HLSL(
struct VToonMaterialData {
    float4 colorTint;
    float4 shadowColor;
    float4 shadow2ndColor;
    float4 shadowBorderColor;
    float4 rimColor;
    float4 matcapColor;
    float4 tuningA;
    float4 tuningB;
    float4 tuningC;
    float4 flagsMisc;
    float4 outlineColor; // rgb = lilToon _OutlineColor (linear), w = _OutlineWidth, 0 = no outline
    float4 shadow3rdColor; // rgb = _Shadow3rdColor (linear), w = its alpha, 0 = no 3rd shadow
    float4 shadowExtra;    // x = _Shadow3rdBorder, y = _Shadow3rdBlur, z = _ShadowMainStrength, w = _ShadowPostAO
    float4 rimShadeColor;  // rgb = _RimShadeColor (linear), w = its alpha, 0 = no Rim Shade
    float4 rimShadeParams; // x = _RimShadeBorder, y = _RimShadeBlur, z = _RimShadeFresnelPower, w = _Shadow2ndColor alpha (1 = full)
    float4 backlightColor;  // rgb = _BacklightColor (linear HDR), w = its alpha, 0 = no Backlight
    float4 backlightParams; // x = _BacklightBorder, y = _BacklightBlur, z = _BacklightDirectivity, w = _BacklightViewStrength
    float4 backlightExtra;  // x = _BacklightMainStrength, y = _BacklightReceiveShadow
    float4 reflectionColor;  // rgb = _ReflectionColor (linear HDR), w = its alpha, 0 = no lilToon Reflection
    float4 reflectionParams; // x = _Smoothness, y = _Metallic, z = _Reflectance, w = _ReflectionBlendMode
    float4 reflectionToon;   // x = _SpecularToon, y = _SpecularBorder, z = _SpecularBlur
    float4 reflectionApply;  // x = _ApplySpecular
    float4 matcap2ndColor;   // rgb = _MatCap2ndColor (linear), w = its alpha, 0 = no MatCap 2nd
    float4 matcap2ndParams;  // x = _MatCap2ndBlend, y = _MatCap2ndBlendMode, z = _MatCap2ndEnableLighting, w = _MatCap2ndShadowMask
    float4 matcap2ndExtra;   // x = _MatCap2ndMainStrength, y = grid tile (-1 = no texture), z = main MatCap grid tile (-1 = role quadrant)
    float4 glitterColor;     // rgb = _GlitterColor (linear HDR), w = its alpha, 0 = no Glitter
    float4 glitterParams1;   // xy = cell tiling in atlas UV, z = particle size, w = contrast
    float4 glitterParams2;   // x = _GlitterShadowMask, y = angle, z = light direction, w = random colour
    float4 glitterExtra;     // x = _GlitterSensitivity, y = _GlitterPostContrast, z = _GlitterMainStrength, w = _GlitterEnableLighting
};

float3 EvaluateLilToonSurface(
    float3 albedoLinear,
    float3 worldNorm,
    float3 viewVec,
    float3 sunDir,
    float3 sunColor,
    float3 ambientColor,
    float csmShadow,
    float naturalAo,
    float daylightScale,
    float minWorldLum,
    float maxWorldLum,
    float sunSoftCap,
    float ambientBoost,
    float shadowScale,
    float4 lutMaskSample,
    float4 shadowMapSample,
    VToonMaterialData matSlot,
    Texture2D matcapTex,
    SamplerState linearSamp,
    float hasMatcapTex,
    float3 camRightVec,
    float3 camUpVec,
    float specMask,
    float2 atlasUv,
    float4 atlasUvDeriv
) {
    float3 tintedAlbedo = albedoLinear * matSlot.colorTint.rgb;

    // Preserve real physical GTA V HDR radiance scale while compressing extreme sun-to-ambient contrast
    float3 lumaWeights = float3(0.2126, 0.7152, 0.0722);
    float3 boostAmbient = ambientColor * ambientBoost;
    float ambLum = max(dot(boostAmbient, lumaWeights), 1e-4);
    float sunLumRaw = max(dot(sunColor, lumaWeights), 0.0);
    float sunRatio = sunLumRaw / max(ambLum, 0.04);
    float sunCompress = 1.0 / (1.0 + sunRatio * (0.08 / max(sunSoftCap, 0.35)));
    float3 softSun = sunColor * sunCompress;
    float3 totalIncident = boostAmbient + softSun * lerp(0.18, 0.72, csmShadow);
    float rawLum = max(dot(totalIncident, lumaWeights), 1e-4);
    float3 balancedIncident = lerp(totalIncident, float3(rawLum, rawLum, rawLum), 0.30);
    float balLum = max(dot(balancedIncident, lumaWeights), 1e-4);
    float refLum = max(ambLum, balLum);
    float relMin = refLum * max(minWorldLum * 0.55, matSlot.tuningB.x * 0.55);
    float relMax = max(ambLum * 3.8, refLum * max(maxWorldLum, matSlot.tuningB.y * 1.25));
    float clampedLum = clamp(balLum * daylightScale, relMin, relMax);
    float3 lightColor = (balancedIncident / balLum) * clampedLum;

    // Weight directional Half-Lambert by real sun-vs-ambient strength so interiors shade smoothly
    float dotNL = dot(worldNorm, sunDir);
    float halfLambert = saturate(dotNL * 0.5 + 0.5);
    float sunLum = dot(softSun, lumaWeights);
    float dirStrength = saturate(sunLum / max(sunLum + ambLum * 0.85, 1e-4));
    float hemiShade = saturate(worldNorm.z * 0.30 + 0.70);
    float directionalShade = lerp(hemiShade, halfLambert, dirStrength);
    float csmWeight = lerp(1.0, csmShadow, saturate(matSlot.tuningA.w * shadowScale * dirStrength));
    float shadeInput = directionalShade * csmWeight * lerp(0.88, 1.0, naturalAo);

    // lilToon AO map (_ShadowBorderMask rgb, _ShadowAOShift baked at export) darkens the light of the 1st/2nd/3rd
    // shadow before the cel steps, or scales the steps themselves with _ShadowPostAO
    float postAo = step(0.5, matSlot.shadowExtra.w);
    float3 aoBefore = lerp(shadowMapSample.rgb, float3(1.0, 1.0, 1.0), postAo);
    float3 aoAfter = lerp(float3(1.0, 1.0, 1.0), shadowMapSample.rgb, postAo);
    // lilToon (lil_common_frag.hlsl 1016-1026): the steps come out of the ramp unclamped, are multiplied by the AO mask when
    // _ShadowPostAO is on, and only then clamped to 0..1
    float step1 = saturate(ComputeTooningRaw(shadeInput * aoBefore.r, matSlot.shadowColor.w, matSlot.shadow2ndColor.w, 0.0) * aoAfter.r);
    float step2 = saturate(ComputeTooningRaw(shadeInput * aoBefore.g, matSlot.tuningA.y, matSlot.tuningA.z, 0.0) * aoAfter.g);
    float step3 = saturate(ComputeTooningRaw(shadeInput * aoBefore.b, matSlot.shadowExtra.x, matSlot.shadowExtra.y, 0.0) * aoAfter.b);
    // lilToon `lns.w` (_ShadowBorderRange): the 1st step with its lower edge `range` further down. It drives the border
    // colour below, which lilToon mixes TOWARDS the lit colour (a lighter, tinted edge), never darker than the shadow.
    float borderStep = saturate(ComputeTooningRaw(shadeInput * aoBefore.r, matSlot.shadowColor.w, matSlot.shadow2ndColor.w,
                                                  matSlot.shadowBorderColor.w) * aoAfter.r);

    // shadowMapSample.a = lilToon _ShadowStrengthMask (r) of the material under this pixel
    float shadowMaskWeight = saturate(matSlot.tuningA.x * lutMaskSample.g * shadowMapSample.a);
    // lilToon indirect colour, in lilToon's own order (lil_common_frag.hlsl 1103-1133) and at full strength: the 1st shadow,
    // the 2nd and 3rd blended in by their own alpha times (1 - their step), _ShadowMainStrength (shadow colour times the main
    // colour), `min(indirect, direct)`, then the border colour. Only the final mix below takes the shadow strength.
    float3 shadowedAlbedo = tintedAlbedo * matSlot.shadowColor.rgb;
    shadowedAlbedo = lerp(shadowedAlbedo, tintedAlbedo * matSlot.shadow2ndColor.rgb, saturate(matSlot.rimShadeParams.w) * (1.0 - step2));
    shadowedAlbedo = lerp(shadowedAlbedo, tintedAlbedo * matSlot.shadow3rdColor.rgb, saturate(matSlot.shadow3rdColor.w) * (1.0 - step3));
    shadowedAlbedo = lerp(shadowedAlbedo, shadowedAlbedo * tintedAlbedo, saturate(matSlot.shadowExtra.z));
    shadowedAlbedo = min(shadowedAlbedo, tintedAlbedo);
    shadowedAlbedo = lerp(shadowedAlbedo, tintedAlbedo, saturate(borderStep * matSlot.shadowBorderColor.rgb));
    // lilToon `lns.x = lerp(1.0, lns.x, shadowStrength)`; `step1` itself (lilToon `fd.shadowmix`) stays unscaled for rim, MatCap 2nd and glitter
    float3 baseCelAlbedo = lerp(shadowedAlbedo, tintedAlbedo, lerp(1.0, step1, shadowMaskWeight));

    float3 outColor = baseCelAlbedo * lightColor;
    bool isSkinSlot = (matSlot.flagsMisc.x > 0.5 && matSlot.flagsMisc.x < 1.5);
    bool isFaceSlot = (matSlot.flagsMisc.x > 1.5 && matSlot.flagsMisc.x < 2.5);
    bool isSkinOrFace = (isSkinSlot || isFaceSlot);
    bool isHairSlot = (matSlot.flagsMisc.x > 3.5 && matSlot.flagsMisc.x < 5.5);

    // Soft diffuse blowout compression on skin/face proportional to physical scene radiance
    if (isSkinOrFace) {
        float skinCap = clampedLum * max(matSlot.tuningB.y * 1.35, 1.15);
        float3 skinExcess = max(outColor - skinCap * 0.85, 0.0);
        outColor = min(outColor, skinCap * 0.85) + skinExcess / (1.0 + skinExcess / max(skinCap * 0.90, 0.25));
    }

    // lilToon Rim Shade (vtoon_rimshade_hlsl.hpp), before any additive light
    outColor = ApplyLilRimShade(outColor, worldNorm, viewVec, matSlot.rimShadeColor, matSlot.rimShadeParams);
    // lilToon Backlight (vtoon_backlight_hlsl.hpp): contour light where the sun comes from behind
    outColor = ApplyLilBacklight(outColor, worldNorm, viewVec, sunDir, lightColor, tintedAlbedo, csmShadow,
                                 matSlot.backlightColor, matSlot.backlightParams, matSlot.backlightExtra);
    // lilToon Reflection specular (vtoon_reflection_hlsl.hpp); the generic VToon gloss below stands in for the environment part
    outColor = ApplyLilReflection(outColor, tintedAlbedo, worldNorm, viewVec, sunDir, lightColor, csmShadow,
                                  matSlot.reflectionColor, matSlot.reflectionParams, matSlot.reflectionToon, matSlot.reflectionApply);
    // lilToon Gem (vtoon_gem_hlsl.hpp): replaces the toon shading of a gem material
    outColor = ApplyLilGem(outColor, tintedAlbedo, worldNorm, viewVec, ambientColor, lightColor, matSlot.reflectionToon.w, matSlot.reflectionApply.yzw);
    float dotNV = saturate(dot(worldNorm, viewVec));

    // View-space Rim Light (subtle contour glow on oily skin, shadow-masked on hair)
    if (matSlot.tuningC.y > 0.5) {
        float rimRaw = pow(max(saturate(1.0 - dotNV), 1e-5), max(matSlot.tuningB.w, 0.25));
        float rimStep = ComputeTooningStep(rimRaw, matSlot.rimColor.w, matSlot.tuningB.z);
        float3 rimTint = lerp(matSlot.rimColor.rgb, matSlot.rimColor.rgb * tintedAlbedo, matSlot.tuningC.x);
        float rimScale = isSkinOrFace ? 0.22 : (isHairSlot ? 0.26 * lerp(0.18, 1.0, step1) : 0.35);
        float rimMask = saturate(lutMaskSample.b + (isSkinOrFace ? 0.15 : 0.35));
        outColor += rimTint * rimStep * lightColor * (rimMask * rimScale);
    }

    // View-space MatCap (supports 2x2 role-packed MatCap atlas when hasMatcapTex > 1.5)
    if (matSlot.tuningC.z > 0.5) {
        float2 matcapUv = float2(dot(worldNorm, camRightVec) * 0.5 + 0.5, 0.5 - dot(worldNorm, camUpVec) * 0.5);
        float2 mcSampleUv = matcapUv;
        if (hasMatcapTex > 1.5) {
            float2 quadOff = float2(0.5, 0.5);
            if (isSkinOrFace) quadOff = float2(0.5, 0.0);
            else if (isHairSlot) quadOff = float2(0.0, 0.0);
            else if (matSlot.flagsMisc.x < 0.5 || matSlot.flagsMisc.x > 7.5) quadOff = float2(0.0, 0.5);
            mcSampleUv = clamp(matcapUv, 0.015, 0.985) * 0.5 + quadOff;
            if (hasMatcapTex > 2.5) mcSampleUv.x *= 0.5; // role atlas is the left half when the MatCap 2nd grid is present
            if (hasMatcapTex > 2.5 && matSlot.matcap2ndExtra.z > -0.5) mcSampleUv = MatCapGridUv(matSlot.matcap2ndExtra.z, matcapUv); // own MatCap
        }
        float3 mcSample = float3(1.0, 1.0, 1.0);
        if (hasMatcapTex > 0.5) {
            float3 mcRaw = max(matcapTex.SampleLevel(linearSamp, mcSampleUv, 0).rgb, 1e-5);
            mcSample = isHairSlot ? pow(mcRaw, 1.15) : mcRaw;
        } else {
            float fakeSpec = pow(max(saturate(dot(worldNorm, normalize(viewVec + float3(0.0, 0.0, 0.45)))), 1e-5), 14.0);
            mcSample = float3(fakeSpec, fakeSpec, fakeSpec);
        }
        float mcMask = isSkinSlot
            ? lutMaskSample.b * matSlot.matcapColor.w * ((specMask > 0.01) ? lerp(0.55, 1.0, specMask) : 1.0)
            : lutMaskSample.b * matSlot.matcapColor.w;
        float mcGain = (matSlot.flagsMisc.x > 5.5) ? 0.48
                     : (isSkinSlot ? 0.95 : (isFaceSlot ? 0.45 : (isHairSlot ? 0.55 : 0.90)));
        float3 mcTint = lerp(float3(1.0, 1.0, 1.0), tintedAlbedo, saturate(matSlot.backlightExtra.z));
        outColor += mcSample * matSlot.matcapColor.rgb * mcTint * lightColor * (mcMask * mcGain);
    }
    // lilToon MatCap 2nd (vtoon_matcap2nd_hlsl.hpp)
    outColor = ApplyLilMatCap2nd(outColor, tintedAlbedo, worldNorm, camRightVec, camUpVec, lightColor, step1, matcapTex, linearSamp,
                                 hasMatcapTex, matSlot.matcap2ndColor, matSlot.matcap2ndParams, matSlot.matcap2ndExtra);
    // lilToon Glitter (vtoon_glitter_hlsl.hpp)
    outColor = ApplyLilGlitter(outColor, tintedAlbedo, worldNorm, viewVec, sunDir, lightColor, step1, atlasUv, atlasUvDeriv,
                               matSlot.glitterColor, matSlot.glitterParams1, matSlot.glitterParams2, matSlot.glitterExtra);

    // Directional & studio top-fill specular sheen driven strictly by Unity _UseReflection / _Specular / _Smoothness / _UseAnisotropy
    if (matSlot.tuningC.w > 0.02) {
        float3 sunHalfRaw = sunDir + viewVec;
        float3 halfSun = (dot(sunHalfRaw, sunHalfRaw) > 1e-5) ? normalize(sunHalfRaw) : worldNorm;
        float3 fillDir = normalize(float3(-sunDir.x * 0.7, -sunDir.y * 0.7, 0.72));
        float3 fillHalfRaw = fillDir + viewVec;
        float3 halfFill = (dot(fillHalfRaw, fillHalfRaw) > 1e-5) ? normalize(fillHalfRaw) : worldNorm;
        float specPow = isSkinOrFace ? lerp(28.0, 72.0, matSlot.tuningC.w) : lerp(18.0, 56.0, matSlot.tuningC.w);
        float lobeSun = pow(max(saturate(dot(worldNorm, halfSun)), 1e-5), specPow) * lerp(0.35, 1.0, csmWeight);
        float lobeFill = pow(max(saturate(dot(worldNorm, halfFill)), 1e-5), specPow * 0.65) * 0.55;
        float specVal = max(lobeSun, lobeFill);
        float anisoVal = saturate(matSlot.flagsMisc.w);
        if (anisoVal > 0.05) {
            float3 upAxis = (abs(worldNorm.z) > 0.998) ? float3(1.0, 0.0, 0.0) : float3(0.0, 0.0, 1.0);
            float3 anisoTan = normalize(cross(worldNorm, upAxis));
            float3 anisoBitan = normalize(cross(anisoTan, worldNorm));
            float alphaT = lerp(0.16, 0.042, anisoVal);
            float alphaB = lerp(0.16, 0.44, anisoVal);
            float htSun = dot(halfSun, anisoTan) / alphaT;
            float hbSun = dot(halfSun, anisoBitan) / alphaB;
            float hnSun = max(dot(worldNorm, halfSun), 0.05);
            float anisoSun = exp(-(htSun * htSun + hbSun * hbSun) / (hnSun * hnSun)) * saturate(dotNL * 0.65 + 0.45) * lerp(0.40, 1.0, csmWeight);
            float htFill = dot(halfFill, anisoTan) / (alphaT * 1.15);
            float hbFill = dot(halfFill, anisoBitan) / (alphaB * 1.15);
            float hnFill = max(dot(worldNorm, halfFill), 0.05);
            float anisoFill = exp(-(htFill * htFill + hbFill * hbFill) / (hnFill * hnFill)) * 0.52;
            specVal = max(specVal, max(anisoSun, anisoFill));
        }
        float fresnelSheen = 0.28 + 0.72 * pow(max(saturate(1.0 - dotNV), 1e-5), 3.0);
        float specMaskScale = (!isHairSlot && specMask > 0.01) ? lerp(0.45, 1.0, specMask) : 1.0;
        float3 specColor = isSkinOrFace ? lerp(float3(1.0, 0.96, 0.94), tintedAlbedo, 0.15) : lerp(float3(1.0, 1.0, 1.0), tintedAlbedo, 0.25);
        float3 specLight = lightColor * (isSkinSlot ? 1.15 : 1.0);
        float3 specBoost = specColor * specLight * (specVal * fresnelSheen * matSlot.tuningC.w * specMaskScale * (isSkinSlot ? 0.88 : (isHairSlot ? 0.72 : (isFaceSlot ? 0.50 : 0.45))));
        outColor += specBoost;
        if (isSkinOrFace) {
            float oilCeil = clampedLum * 2.15;
            float softStart = clampedLum * 1.55;
            float3 softHead = max(outColor - softStart, 0.0);
            outColor = min(outColor, softStart) + softHead / (1.0 + softHead / max(clampedLum * 0.90, 0.25));
            outColor = min(outColor, float3(oilCeil, oilCeil, oilCeil));
        }
    }

    // Self-illumination / eye highlight & crescent glow protection from LUT alpha mask
    if (lutMaskSample.a > 0.02) {
        float eyeLum = clampedLum * 1.15;
        outColor = max(outColor, tintedAlbedo * eyeLum * saturate(lutMaskSample.a * 1.38));
    }

    return clamp(outColor, float3(0.0, 0.0, 0.0), float3(64.0, 64.0, 64.0));
}
)HLSL";

inline const char* kVToonForwardAlphaHlsl = R"HLSL(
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
    int4   gForwardLightCount;
    float4 gLightPosInvDistSqr[8];
    float4 gLightDirFalloffExp[8];
    float4 gLightColCapsuleExt[8];
    float4 gLightConeScaleArr[8];
    float4 gLightConeOffsetArr[8];
    float4 gLightNaturalAmbient0;
    float4 gLightNaturalAmbient1;
    float4 gLightArtificialInt0;
    float4 gLightArtificialInt1;
    float4 gLightArtificialExt0;
    float4 gLightArtificialExt1;
    float4 gDirectionalAmbientColour;
};

cbuffer more_stuff : register(b5) {
    float4 morePadBefore[3];
    float4 gDynamicBakesAndWetness;
};

cbuffer csmshader : register(b6) {
    float4 gCsmVars[12];
    float4 gCsmDepthBias;
    float4 gCsmDepthSlopeBias;
    float4 gCsmRes;
};

cbuffer ped_common_shared_locals : register(b13) {
    float4 pedPadBefore[4];
    float4 matColorScale[2];
};

cbuffer ped_common_locals2 : register(b10) {
    float pedBumpiness;
    float pedSpecFresnel;
    float pedSpecFalloff;
    float pedSpecIntMult;
};

cbuffer VToonGlobalCB : register(b7) {
    float4 globalParams0;
    float4 globalParams1;
    float4 charParams;
    float4 extraParams;
    VToonMaterialData activeMaterials[16];
    float4 outlineParams; // overlay only; declared to reach the member after it
    float4 emisAnim[33];  // vtoon_emission_anim.hpp
    float4 lightParams;  // x = flat_light (1 = one light direction per view, as lilToon lights an avatar), y = rain_wetness
};

// vtoon_zwrite_pass.hpp: x = 0 every fragment, 1 = hair slots only (depth writes on), 2 = every slot except hair;
// y = 1 hair uses its plain alpha like Unity, 0 = older hair opacity compensation
cbuffer VToonZWritePassCB : register(b12) {
    float4 zwritePass;
};

Texture2D diffuseTex              : register(t0);
SamplerState diffuseSamp          : register(s0);
Texture2D pedSpecTex              : register(t5);
SamplerState pedSpecSamp          : register(s5);
Texture2D gCsmShadowTex           : register(t15);
SamplerComparisonState gCsmShadowSamp : register(s15);
Texture2D vtoonLutTex             : register(t17);
Texture2D vtoonMatcapTex          : register(t18);
Texture2D vtoonShadowTex          : register(t21); // lilToon AO map rgb + shadow strength mask a, atlas UV
SamplerState vtoonLinearSamp      : register(s13);
)HLSL"
#include "vtoon_emission_anim_hlsl.hpp" // VToonAnimEmission: blinking / scrolling emission (t24)
#include "vtoon_wet_hlsl.hpp" // VToonRainWet / VToonWetAlbedo / VToonWetGloss
R"HLSL(

)HLSL"
#include "vtoon_feature_mask_hlsl.hpp" // SampleVToonLut + ApplyVToonFeatureMask: classic LUT + per-pixel feature masks
#include "vtoon_light_transfer_hlsl.hpp" // one more string piece: PedAlphaInput + light transfer
R"HLSL(
float SampleForwardCsmShadow(float3 worldPos) {
    float3 posRelCam = worldPos - viewInverseMtx[3].xyz;
    float3 lightCoord = posRelCam.x * gCsmVars[0].xyz + posRelCam.y * gCsmVars[1].xyz + posRelCam.z * gCsmVars[2].xyz;
    float3 casc0 = lightCoord * gCsmVars[4].xyz + gCsmVars[8].xyz;
    float3 casc1 = lightCoord * gCsmVars[5].xyz + gCsmVars[9].xyz;
    float3 casc2 = lightCoord * gCsmVars[6].xyz + gCsmVars[10].xyz;
    float3 casc3 = lightCoord * gCsmVars[7].xyz + gCsmVars[11].xyz;
    float boundHalf = (1.0 - gCsmRes.z * 1.5) * 0.5;
    int cascIdx = 3;
    float3 chosenCoord = casc3;
    float biasVal = gCsmDepthBias.w;
    float slopeBiasVal = gCsmDepthSlopeBias.w;
    if (max(abs(casc2.x), abs(casc2.y)) < boundHalf) { cascIdx = 2; chosenCoord = casc2; biasVal = gCsmDepthBias.z; slopeBiasVal = gCsmDepthSlopeBias.z; }
    if (max(abs(casc1.x), abs(casc1.y)) < boundHalf) { cascIdx = 1; chosenCoord = casc1; biasVal = gCsmDepthBias.y; slopeBiasVal = gCsmDepthSlopeBias.y; }
    if (max(abs(casc0.x), abs(casc0.y)) < boundHalf) { cascIdx = 0; chosenCoord = casc0; biasVal = gCsmDepthBias.x; slopeBiasVal = gCsmDepthSlopeBias.x; }
    float2 sampleUv = float2(chosenCoord.x + 0.5, chosenCoord.y * 0.25 + ((float)cascIdx + 0.5) * 0.25);
    float dUdx = ddx(chosenCoord.x); float dVdx = ddx(chosenCoord.y * 0.25); float dZdx = ddx(chosenCoord.z);
    float dUdy = ddy(chosenCoord.x); float dVdy = ddy(chosenCoord.y * 0.25); float dZdy = ddy(chosenCoord.z);
    float det = dUdx * dVdy - dVdx * dUdy;
    float slopeTerm = 0.0;
    if (abs(det) > 1e-8 && (abs(biasVal) > 1e-7 || abs(slopeBiasVal) > 1e-7)) {
        float invDet = 1.0 / det;
        float dZdU = clamp(abs((dZdx * dVdy - dVdx * dZdy) * invDet), 0.0, 0.5);
        float dZdV = clamp(abs((dUdx * dZdy - dZdx * dUdy) * invDet), 0.0, 0.5);
        slopeTerm = slopeBiasVal * (dZdU + dZdV);
    } else if (abs(slopeBiasVal) > 1e-7) {
        slopeTerm = abs(slopeBiasVal) * 0.25;
    }
    float cmpDepth = chosenCoord.z - biasVal - slopeTerm;
    float2 tapStep = gCsmRes.zw;
    float pcfSum = 0.0;
    pcfSum += gCsmShadowTex.SampleCmpLevelZero(gCsmShadowSamp, sampleUv + float2(-0.35, 0.33) * tapStep, cmpDepth);
    pcfSum += gCsmShadowTex.SampleCmpLevelZero(gCsmShadowSamp, sampleUv + float2( 0.52,-0.25) * tapStep, cmpDepth);
    pcfSum += gCsmShadowTex.SampleCmpLevelZero(gCsmShadowSamp, sampleUv + float2(-0.48,-0.24) * tapStep, cmpDepth);
    pcfSum += gCsmShadowTex.SampleCmpLevelZero(gCsmShadowSamp, sampleUv + float2( 0.34, 0.24) * tapStep, cmpDepth);
    pcfSum += gCsmShadowTex.SampleCmpLevelZero(gCsmShadowSamp, sampleUv + float2(-0.82,-0.08) * tapStep, cmpDepth);
    pcfSum += gCsmShadowTex.SampleCmpLevelZero(gCsmShadowSamp, sampleUv + float2( 0.80, 0.08) * tapStep, cmpDepth);
    pcfSum += gCsmShadowTex.SampleCmpLevelZero(gCsmShadowSamp, sampleUv + float2( 0.06,-0.78) * tapStep, cmpDepth);
    pcfSum += gCsmShadowTex.SampleCmpLevelZero(gCsmShadowSamp, sampleUv + float2(-0.08, 0.80) * tapStep, cmpDepth);
    float pcfVal = pcfSum * 0.125;
    float rawShadow = pcfVal * pcfVal;
    float camDepth = dot(-posRelCam, viewInverseMtx[2].xyz);
    float rangeFade = 1.0 - saturate(camDepth * gCsmVars[0].w + gCsmVars[1].w);
    float edgeMask = saturate(max(abs(casc3.x), abs(casc3.y)) * 15.0 - 6.3);
    float shadowed = min(rawShadow + rangeFade * edgeMask, 1.0);
    float heightFade = sqrt(saturate(worldPos.z * gCsmVars[3].x + gCsmVars[3].y)) * gCsmVars[3].z;
    return saturate(shadowed - heightFade * shadowed);
}

)HLSL"
R"HLSL(
float4 MainForwardAlpha(PedAlphaInput inputData) : SV_Target0 {
    int miscIdx = (extraParams.z >= 3.5) ? 12 : 11;
    float4 globalScalars = miscRaw[miscIdx];
    float4 globalScalars2 = miscRaw[miscIdx + 1];
    float4 globalScalars3 = miscRaw[miscIdx + 2];

    float4 texSample = diffuseTex.Sample(diffuseSamp, inputData.texCoord0);
    float4 atlasUvDeriv = float4(ddx(inputData.texCoord0), ddy(inputData.texCoord0)); // before any branching (glitter)
#ifdef VTOON_LIGHT_TRANSFER
    float2 xferDerivs = VToonXferDerivs(inputData.texCoord0, inputData.worldPos.xyz); // before any branching
#endif
    float fadeAlpha = inputData.vertColor0.a * globalScalars.x;
    float finalAlpha = saturate(texSample.a * fadeAlpha * globalParams1.w);
    if (finalAlpha < 0.008) {
        discard;
    }

    float3 viewVec = normalize(viewInverseMtx[3].xyz - inputData.worldPos.xyz);
    float3 surfNormal = normalize(inputData.worldNormal);
    if (dot(surfNormal, viewVec) < 0.0) {
        surfNormal = -surfNormal;
    }

    float4 lutMask = float4(0.333, 1.0, 0.6, 0.0);
    float4 featureMask = float4(1.0, 1.0, 1.0, 1.0);
    float4 glitterMask = float4(1.0, 1.0, 1.0, 1.0);
    if (charParams.z > 0.5) {
        lutMask = SampleVToonLut(inputData.texCoord0, featureMask, glitterMask);
    }
    float4 shadowMap = (charParams.z > 1.5) ? vtoonShadowTex.SampleLevel(vtoonLinearSamp, inputData.texCoord0, 0) : float4(1.0, 1.0, 1.0, 1.0);
    int slotIdx = clamp((int)round(lutMask.r * 15.0), 0, 15);
    VToonMaterialData matSlot = activeMaterials[slotIdx];
    ApplyVToonFeatureMask(matSlot, featureMask, glitterMask);
    bool isHairSlot = (matSlot.flagsMisc.x > 3.5 && matSlot.flagsMisc.x < 5.5);
    // Hair is drawn in its own pass with depth writes (lilToon hair keeps ZWrite on in Unity), the rest after it
    if (zwritePass.x > 0.5 && ((zwritePass.x < 1.5) != isHairSlot)) {
        discard;
    }

    float evalNormZ = isHairSlot ? lerp(surfNormal.z, max(surfNormal.z, 0.20), 0.80) : surfNormal.z;
    float3 evalNormal = isHairSlot ? normalize(float3(surfNormal.xy, evalNormZ)) : surfNormal;
    // lilToon lights an avatar with one light colour; only the cel steps follow the pixel normal. Taking the ambient
    // from each normal modelled noses and mouths like clay.
    float3 lightNormal = normalize(lerp(evalNormal, normalize(float3(viewVec.xy, length(viewVec.xy) * 0.5 + 1e-4)), saturate(lightParams.x)) + float3(0.0, 0.0, 1e-4));
    float ambFactor = max(0.0, lightNormal.z + gLightNaturalAmbient0.w) * gLightNaturalAmbient1.w;
    float3 natBase = gLightNaturalAmbient0.xyz * ambFactor + gLightNaturalAmbient1.xyz;
    float3 intAmb = gLightArtificialInt0.xyz * ambFactor + gLightArtificialInt1.xyz;
    float3 extAmb = gLightArtificialExt0.xyz * ambFactor + gLightArtificialExt1.xyz;
    float natScale = saturate(globalScalars.z);
    float ambientZ = saturate(lightNormal.z * 0.5 + 0.5);
    float vertAo = max(inputData.vertColor0.r, 0.25);
    float hemiNat = (abs(gDynamicBakesAndWetness.x) + abs(gDynamicBakesAndWetness.y) > 0.001)
        ? saturate(ambientZ * gDynamicBakesAndWetness.y + gDynamicBakesAndWetness.x)
        : saturate(ambientZ * 0.65 + 0.35);
    float natRaw = saturate(vertAo * natScale * hemiNat + gLightArtificialInt0.w);
    float naturalAo = natRaw * natRaw;
    // Match MainDeferredOverlay doorway rule (interior requires both portal flag and low natural light)
    float intWeight = (globalScalars2.z > 0.5) ? smoothstep(0.32, 0.16, natRaw) : 0.0;
    float extWeight = 1.0 - intWeight;
    float artGate = saturate(globalScalars2.z + gDirectionalAmbientColour.w);
    float artRaw = saturate(vertAo * globalScalars.y * (ambientZ + 0.3) * max(artGate, 0.25));
    float artAo = artRaw * artRaw;
    float3 dirAxis = float3(gLightArtificialInt1.w, gLightArtificialExt0.w, gLightArtificialExt1.w);
    float3 skyAmb = gDirectionalAmbientColour.xyz * saturate(dot(dirAxis, lightNormal)) + natBase;
    float fwdSsaoMod = isHairSlot ? 0.975 : 0.89;
    float3 artAmb = lerp(extAmb, intAmb, intWeight) * (artAo * fwdSsaoMod);
    float3 combinedAmbient = artAmb + skyAmb * (naturalAo * fwdSsaoMod);

    float3 sunDir = normalize(float3(0.35, -0.45, 0.82));
    if (dot(gDirectionalLight.xyz, gDirectionalLight.xyz) > 1e-5) {
        sunDir = normalize(-gDirectionalLight.xyz);
    }
    float sunGate = extWeight * saturate(natRaw * 3.0);
    float3 sunCol = max(gDirectionalColour.xyz, float3(0.0, 0.0, 0.0)) * (2.077 * sunGate);
    float csmShadow = (extraParams.y > 0.5 && extWeight > 0.05)
        ? SampleForwardCsmShadow(inputData.worldPos.xyz)
        : extWeight;
    float3 rayDir = -viewVec;
    float3 camRight = normalize(cross(rayDir, float3(0.0, 0.0, 1.0) + float3(1e-5, 0.0, 0.0)));
    float3 camUp = normalize(cross(camRight, rayDir));
    // rain: the game's own wetness of this ped, scaled by the ini key rain_wetness
    float rainWet = VToonRainWet(gDynamicBakesAndWetness.z, lightParams.y);
    rainWet = max(rainWet, VToonWaterWet(pedPadBefore[0], inputData.worldPos.z - worldMtx[3].z + kVToonPedOriginAboveFeet, lightParams.y));
    float specHairMask = (pedSpecIntMult > 0.001)
        ? saturate(pedSpecTex.Sample(pedSpecSamp, inputData.texCoord0).r * clamp(pedSpecIntMult, 0.0, 1.0))
        : 0.0;
    specHairMask = VToonWetGloss(specHairMask, rainWet);

    float3 baseRgb = VToonWetAlbedo(saturate(texSample.rgb * matColorScale[0].x), rainWet);
    float3 linearAlbedo = baseRgb * baseRgb;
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
        specHairMask,
        inputData.texCoord0,
        atlasUvDeriv
    );
    shadedHdr += VToonAnimEmission(inputData.texCoord0); // emission is light of its own: added unlit

    float3 localLightAccum = float3(0.0, 0.0, 0.0);
    float3 localLightPot = float3(0.0, 0.0, 0.0);
    int numLocalLights = min(max(gForwardLightCount.x, 0), 8);
    for (int lightIdx = 0; lightIdx < numLocalLights; ++lightIdx) {
        float4 posInvR = gLightPosInvDistSqr[lightIdx];
        float4 dirFall = gLightDirFalloffExp[lightIdx];
        float4 colCap = gLightColCapsuleExt[lightIdx];
        float3 deltaVec = posInvR.xyz - inputData.worldPos.xyz;
        if (abs(colCap.w) > 1e-5) {
            float projLen = saturate(dot(-deltaVec, dirFall.xyz) / (colCap.w + 1e-4)) * colCap.w;
            deltaVec = (posInvR.xyz + dirFall.xyz * projLen) - inputData.worldPos.xyz;
        }
        float distSq = dot(deltaVec, deltaVec);
        float3 lightDir = deltaVec * rsqrt(max(distSq, 1e-6));
        float normDist = saturate(1.0 - distSq * posInvR.w);
        float falloff = lerp(dirFall.w, 1.0, normDist);
        float atten = normDist / max(falloff, 1e-4);
        float spotCos = dot(-lightDir, dirFall.xyz);
        float spotFactor = saturate(spotCos * gLightConeScaleArr[lightIdx].x + gLightConeOffsetArr[lightIdx].x);
        float3 lightContrib = max(colCap.xyz, float3(0.0, 0.0, 0.0)) * (atten * spotFactor);
        localLightPot += lightContrib;
        localLightAccum += lightContrib * saturate(dot(surfNormal, lightDir));
    }
    shadedHdr = clamp(shadedHdr + clamp(linearAlbedo * localLightAccum, 0.0, 24.0), 0.0, 64.0);

    bool isGlassSlot = (matSlot.flagsMisc.x > 7.5);
    float lightMatchGain = 1.0;
    float xferConfidence = -1.0; // stays negative when the transfer does not run (debug_mode=3)
#ifdef VTOON_LIGHT_TRANSFER
    if (!isGlassSlot) {
        lightMatchGain = ApplyDeferredLightTransfer(inputData.svPosition, xferDerivs, linearAlbedo, slotIdx,
            max(globalScalars3.z, 0.001), rainWet, shadedHdr, xferConfidence);
    }
#endif
    float3 refIrradiance = combinedAmbient + sunCol * 0.25 + localLightPot * 0.65;
    float sceneRefLum = max(dot(refIrradiance, float3(0.2126, 0.7152, 0.0722)) * lightMatchGain, 0.05);
    float hdrShoulder = saturate(log2(max(sceneRefLum, 1.0)) * 0.28);
    float midAlphaWeight = smoothstep(0.92, 0.42, finalAlpha);
    float transExp = isGlassSlot ? lerp(1.0, 1.35, hdrShoulder) : lerp(1.10, lerp(1.22, 1.52, midAlphaWeight), max(hdrShoulder, 0.35));
    float compAlpha = 1.0 - pow(max(1.0 - finalAlpha, 0.0), transExp);
    if (isHairSlot && zwritePass.y > 0.5) {
        compAlpha = finalAlpha; // lilToon blends hair with its plain (linear) alpha, so eyes show through like in Unity
    } else if (isHairSlot) {
        float fgLum = max(dot(shadedHdr, float3(0.2126, 0.7152, 0.0722)), 0.004);
        float fgMin = max(min(shadedHdr.r, min(shadedHdr.g, shadedHdr.b)), 0.003);
        float fgPerceptRef = lerp(fgLum, fgMin, 0.80);
        float bgEst = max(sceneRefLum * 2.35, fgLum * 1.40 + 0.12);
        float normGain = clamp(2.8 / max(bgEst, 0.25), 0.18, 2.0);
        float fgTonemapY = max(fgPerceptRef * normGain, 0.0);
        float bgTonemapY = max(bgEst * normGain, 0.0);
        float fgDisp = pow(saturate((fgTonemapY * (2.51 * fgTonemapY + 0.03)) / (fgTonemapY * (2.43 * fgTonemapY + 0.59) + 0.14)), 0.4545);
        float bgDisp = pow(saturate((bgTonemapY * (2.51 * bgTonemapY + 0.03)) / (bgTonemapY * (2.43 * bgTonemapY + 0.59) + 0.14)), 0.4545);
        float blendPercept = lerp(bgDisp, fgDisp, finalAlpha);
        float eqTarget = clamp(pow(clamp(blendPercept, 0.001, 0.996), 2.2), 0.001, 0.996);
        float quadA = max(2.51 - 2.43 * eqTarget, 0.01);
        float quadB = 0.03 - 0.59 * eqTarget;
        float quadC = -0.14 * eqTarget;
        float eqHdr = ((-quadB + sqrt(max(quadB * quadB - 4.0 * quadA * quadC, 0.0))) / (2.0 * quadA)) / normGain;
        float perceptComp = saturate((bgEst - eqHdr) / max(bgEst - fgPerceptRef, 0.01));
        float hairExp = lerp(1.12, lerp(1.28, 1.52, midAlphaWeight), max(hdrShoulder, 0.35));
        float hairBaseComp = 1.0 - pow(max(1.0 - finalAlpha, 0.0), hairExp);
        compAlpha = max(hairBaseComp, perceptComp);
    }

    float4 debugView = VToonForwardDebugView(extraParams.w, shadedHdr, compAlpha, xferConfidence);
    return float4(debugView.rgb * max(globalScalars3.z, 0.001), debugView.a);
}
)HLSL";

}  // namespace gtav_vtoon

#include "vtoon_overlay_hlsl.hpp" // kVToonDeferredOverlayHlsl (deferred cel overlay + screen-space outline)
