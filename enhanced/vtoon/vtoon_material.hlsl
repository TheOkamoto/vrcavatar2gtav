#include "vtoon_id.hlsli"
#include "vtoon_mask_layout.hlsli"
#include "vtoon_xfer_gen9.hlsli"
#include "vtoon_camera_gen9.hlsli"
// Raw, immutable RGBA8 panels from the avatar package. Offsets in pixels.
ByteAddressBuffer panels : register(t0, space3);
cbuffer Scene : register(b0, space3) {
    float3 viewBack; float outdoor;
    float3 viewRight; float hour;
    uint allowUntagged; float alphaBoost; uint unityHair; uint layer;
    float bumpiness; uint bumpMode; uint reservedOne; uint reservedTwo;
};
// Generic deferred-light transfer buffers (space3 root SRV/UAV, zero bindless heap changes).
ByteAddressBuffer litScene : register(t3, space3);
RWByteAddressBuffer opaqueMask : register(u0, space3);
SamplerState atlasSampler : register(s0, space3);
Texture2D<float4> diffuseAtlas : register(t0, space1);
// Confirmed on GTA5_Enhanced.exe 1.0.1158.16 via probe-cb:
// b5[12] = globalScalars2 (.y interior weight, .z outdoor weight);
// b6 = Legacy lighting_globals layout (b6[00] = -sunDir, b6[01] = HDR sun/moon RGB, b6[43..49] = ambient).
#ifdef VTOON_FORWARD
#include "vtoon_emission_gen9.hlsli"
#endif
#if defined(VTOON_FORWARD) || defined(VTOON_PARITY)
#include "vtoon_wet_core_gen9.hlsli"
#include "vtoon_underwater_gen9.hlsli"
cbuffer Gen9DrawMatrices : register(b2, space0) { float4 g9DrawMtx[16]; };
cbuffer Gen9PedConstants : register(b7, space0) { float4 g9PedConst[16]; };
cbuffer Gen9PedWater     : register(b9, space0) { float4 g9PedWater[18]; };
#ifdef VTOON_FORWARD
#include "vtoon_sunshadow_gen9.hlsli"
#endif
#endif
cbuffer Gen9MiscGlobals : register(b5, space0) {
    float4 g9Misc[25];
};
cbuffer Gen9LightingGlobals : register(b6, space0) {
    float4 g9DirLight;
    float4 g9DirColour;
    float4 g9PadMid[41];
    float4 g9NatAmb0;
    float4 g9NatAmb1;
    float4 g9IntAmb0;
    float4 g9IntAmb1;
    float4 g9ExtAmb0;
    float4 g9ExtAmb1;
    float4 g9DirAmbColour;
};

float4 Texel(uint i) {
    uint v = panels.Load(i * 4);
    return float4(uint4(v,v>>8,v>>16,v>>24) & 255) / 255.0;
}
float4 Panel(uint startIndex, uint stride, int2 size, float2 uv) {
    float2 p = saturate(uv) * size - 0.5;
    int2 a = int2(floor(p));
    int2 b = clamp(a+1,0,size-1);
    a = max(a,0);
    float2 t = frac(p);
    uint lo = startIndex + a.y * stride;
    uint hi = startIndex + b.y * stride;
    return lerp(lerp(Texel(lo+a.x), Texel(lo+b.x), t.x), lerp(Texel(hi+a.x), Texel(hi+b.x), t.x), t.y);
}
static uint vtoonActivePanelBase = 0u;
#include "vtoon_packed_matcap.hlsli"
#include "vtoon_buffer_core.hlsli"
#include "vtoon_profile_data.hlsli"
#include "vtoon_bump_gen9.hlsli"
#include "vtoon_tbn_inputs.hlsli"

#ifdef VTOON_PED_GBUFFER
// The game's own opaque ped algorithm (E2) runs first in this shader; it reads the buffers declared above under their names here.
#define VTOON_PED_SHARED
#define gMisc g9Misc
#define gMore g9PedConst
#define gPed g9PedWater
#define gDiffuse diffuseAtlas
#define PED_LIGHT_INT_AMB_W g9IntAmb0.w
#define PED_LIGHT_DIR_AMB_W g9DirAmbColour.w
#include "vtoon_ped_native_a.hlsli"
#endif

#if defined(VTOON_DAMAGE) && !(defined(VTOON_PARITY) && defined(VTOON_USE_TBN) && !defined(VTOON_FORWARD))
#error VTOON_DAMAGE belongs to the opaque tangent-frame variant: TEXCOORD7 follows the tangent inputs
#endif
// The wounds and the blood of the game's ped shader on the atlas colour (vtoon_damage_gen9.hlsli): the opaque variant that has the damage input of the
// game's vertex shader (VTOON_DAMAGE) and the avatar G-buffer shader, whose native pixel shader's colour is replaced by the atlas's.
#if defined(VTOON_PARITY) && defined(VTOON_USE_TBN) && !defined(VTOON_FORWARD) && (defined(VTOON_DAMAGE) || defined(VTOON_PED_GBUFFER))
#define VTOON_DAMAGE_ON
#define VTOON_DAMAGE_PED g9PedWater
#include "vtoon_damage_gen9.hlsli"
#endif
#ifdef VTOON_DAMAGE
#define VTOON_DAMAGE_INPUT , float4 damageUv : TEXCOORD7
#else
#define VTOON_DAMAGE_INPUT
#endif

#ifdef VTOON_PARITY
// Identical GBuffer albedo scaling used on opaque pixels and matched on forward light transfer
// so seams keep 1:1 luminance and hue without per-channel clipping.
float3 ApplyParityGbufScale(float3 lit, bool cloth, bool skin, bool hair, bool face,
                            float3 base, float3 n, float3 key, float direct) {
    // When VToonDeferredOverlay replaces DirectionalLighting, gBufAlbedo mainly feeds
    // GTA V's additive LocalLighting (spot/point lamps). Keep night/interior albedo
    // restrained so close patio/headlight spots do not turn white outfits into a beacon.
    if (cloth) {
        float3 diffuse = base * base;
        lit = min(lit, diffuse + 0.68 * max(lit - diffuse, 0.0));
        float peak = max(max(lit.r, lit.g), lit.b);
        float clothGain = lerp(0.46, 0.78, direct);
        lit *= min(clothGain * clothGain, rcp(max(peak, 1e-5)));
    } else if (skin) {
        float peak = max(max(lit.r, lit.g), lit.b);
        float skinGain = lerp(0.50, 0.78, direct);
        lit *= min(skinGain * skinGain, rcp(max(peak, 1e-5)));
    } else if (hair || face) {
        float peak = max(max(lit.r, lit.g), lit.b);
        float hairSunComp = lerp(0.78, 0.64, saturate(dot(n, key)));
        float gain = hair ? lerp(0.50, hairSunComp, direct) : lerp(0.52, 0.82, direct);
        lit *= min(gain * gain, rcp(max(peak, 1e-5)));
    }
    return saturate(lit);
}
#endif

#ifdef VTOON_FORWARD
#include "vtoon_opacity.hlsli"
static const float kXferAlbedoFloor = 0.02;
static const float kXferPreLumFloor = 0.002;
static const float kXferReachFullM = 0.08;
static const float kXferReachNoneM = 0.22;
static const float kXferReachFullPx = 48.0;
static const float kXferReachFadePx = 220.0;
static const float kXferChromaMax = 0.18;
// The sun of the translucent pass of the Legacy is 2.077 times the colour in its forward lighting buffer (vtoon_shaders_hlsl.hpp: sunCol = gDirectionalColour * (2.077 * sunGate)):
// that buffer carries about half of what the deferred pass lights with. The Enhanced took the sun at 1.0, so a sheer garment came out darker, greyer and cooler than the opaque
// cloth next to it (the Miltina's dress at 13h: the cups 0.82 of the skirt in linear light, 0.89 now, which is what their albedo says). Only cloth takes it, see SheerCloth.
static const float kFwdSunScale = 2.077;
// A sheer garment (slot kind 0) is lit here like the opaque cloth beside it (the sun above, the ambient of the deferred overlay below) and takes no light from its neighbours:
// with the Legacy's sun the own light of the Miltina's cups is the light the opaque cloth would have there, and the transfer, which copies the light of the opaque pieces
// around (darker, in the shade of the cleavage), left grey patches with a jagged edge where the Legacy and the Unity show soft white (26/12/2026, F10 A/B at the airport at 13h).
// The bangs, the face and the skin keep the transfer: they do not change (measured at 13h, 18h and 23h).
static bool SheerCloth(float slotKind) { return slotKind < 0.5; }
float3 LoadLitScenePx(int2 px, uint rowPitch) {
    uint2 raw = litScene.Load2(uint(px.y) * rowPitch + uint(px.x) * 8u);
    return float3(f16tof32(raw.x & 0xFFFFu), f16tof32(raw.x >> 16), f16tof32(raw.y & 0xFFFFu));
}
float XferChromaDist(float3 ownAlbedo, float3 tapAlbedo) {
    float ownSum = ownAlbedo.r + ownAlbedo.g + ownAlbedo.b;
    float tapSum = tapAlbedo.r + tapAlbedo.g + tapAlbedo.b;
    if (ownSum < 0.03 || tapSum < 0.03) return 0.0;
    return length(tapAlbedo / tapSum - ownAlbedo / ownSum);
}
bool XferProbeGen9(int2 tap, float pxDepth, float3 ownAlbedo, uint charBank, uint slotIdx,
                   uint scrW, uint scrH, uint frameTag,
                   out float3 tapAlbedo, out float tapPreLum, out float depthW, out float chromaDist) {
    tapAlbedo = float3(0.0, 0.0, 0.0);
    tapPreLum = 0.0;
    depthW = 0.0;
    chromaDist = 0.0;
    if (tap.x < 0 || tap.y < 0 || tap.x >= int(scrW) || tap.y >= int(scrH)) return false;
    uint4 m = opaqueMask.Load4(MaskEntryOffset(tap, reservedTwo >> 16));
    if ((m.z & 0xFFFFu) != frameTag) return false;
    if (((m.z >> 16) & 0xFFu) != (charBank & 0xFFu)) return false;
    if (((m.x >> 24) & 0xFFu) != slotIdx) return false;
    float tapDepth = asfloat(m.y);
    if (tapDepth <= 0.0) return false;
    float preLum = asfloat(m.w);
    if (!isfinite(preLum) || preLum <= kXferPreLumFloor) return false;
    float depthRel = abs(pxDepth / tapDepth - 1.0);
    if (depthRel > 0.20) return false;
    float3 tapBase = float3(float(m.x & 0xFFu), float((m.x >> 8) & 0xFFu), float((m.x >> 16) & 0xFFu)) / 255.0;
    tapAlbedo = tapBase * tapBase;
    chromaDist = XferChromaDist(ownAlbedo, tapAlbedo);
    if (chromaDist > kXferChromaMax) return false;
    tapPreLum = preLum;
    float depthTerm = depthRel / 0.04;
    depthW = 1.0 / (1.0 + depthTerm * depthTerm);
    return true;
}
// Cost / quality of the light a translucent pixel takes from its opaque neighbours. At 1080p with the avatar filling the screen the old
// setting (24 directions, 3 samples of a 3x3 block) cost 9 to 14 ms of a frame, almost all of the VToon's cost. Measured in game on face
// close-ups (FPS at 13h, old setting: 48/56/42): the directions and the block reads are what costs, and what keeps the bangs smooth at low
// sun (18h) is NOT the 24 directions but the absence of per-pixel jitter: 12 directions, 3 samples and a 5-read block (centre and corners)
// have the same roughness as the old setting at 18h and run at 71/78/85 FPS against 59/63/42; the jitter (or 6 or 4 directions) leaves
// visible blotches and a chequer pattern. build_trace.bat takes -D overrides from VTOON_XFER_DEFS to try other settings.
#ifndef VTOON_XFER_DIRS
#define VTOON_XFER_DIRS 12      // search directions (the Legacy: 12)
#endif
#ifndef VTOON_XFER_SAMPLES
#define VTOON_XFER_SAMPLES 3    // neighbour samples inside the boundary, per direction (the Legacy: 3)
#endif
#ifndef VTOON_XFER_TAPS
#define VTOON_XFER_TAPS 5       // reads per sample: 9 = 3x3 block, 5 = centre and the four corners
#endif
#if VTOON_XFER_TAPS != 5 && VTOON_XFER_TAPS != 9
#error VTOON_XFER_TAPS is 5 (centre and corners) or 9 (3x3 block)
#endif
#ifndef VTOON_XFER_JITTER
#define VTOON_XFER_JITTER 0     // 1: odd pixels start half a step later (cheaper, but blotches the bangs at low sun)
#endif
float4 TransferDeferredLightGen9(int2 pxPos, float pxDepth, float worldPerPx, bool hasWorldPos,
                                 float3 ownAlbedo, float3 ownGbufLit,
                                 uint charBank, uint slotIdx,
                                 uint scrW, uint scrH, uint rowPitch, uint frameTag,
                                 bool xferDebug) {
    const float3 kLum = float3(0.2126, 0.7152, 0.0722);
    const float pixelScale = float(scrH) / 1080.0;
    float3 irradianceSum = float3(0.0, 0.0, 0.0);
    float gainSum = 0.0;
    float weightSum = 0.0;
    float confidence = 0.0;
    float nearestDist = 1e6;
    const float ownLum = dot(ownAlbedo, kLum);
    const float dirPhase = VTOON_XFER_JITTER ? 0.5 * float((pxPos.x + pxPos.y) & 1) : 0.0;
    [loop] for (int dirIdx = 0; dirIdx < VTOON_XFER_DIRS; ++dirIdx) {
        float angle = (float(dirIdx) + 0.5 + dirPhase) * (6.28318530718 / float(VTOON_XFER_DIRS));
        float2 dirVec = float2(cos(angle), sin(angle));
        float3 tapAlbedo;
        float tapPreLum;
        float depthW;
        float chromaDist;
        float missDist = 0.0;
        float hitDist = -1.0;
        float radius = 1.5 * pixelScale;
        [loop] for (int stepIdx = 0; stepIdx < 14; ++stepIdx) {
            int2 tap = pxPos + int2(round(dirVec * radius));
            if (XferProbeGen9(tap, pxDepth, ownAlbedo, charBank, slotIdx, scrW, scrH, frameTag, tapAlbedo, tapPreLum, depthW, chromaDist)) {
                hitDist = radius;
                break;
            }
            missDist = radius;
            radius *= 1.5;
        }
        if (hitDist < 0.0) continue;
        [loop] for (int refineIdx = 0; refineIdx < 5; ++refineIdx) {
            float midDist = (missDist + hitDist) * 0.5;
            int2 tap = pxPos + int2(round(dirVec * midDist));
            if (XferProbeGen9(tap, pxDepth, ownAlbedo, charBank, slotIdx, scrW, scrH, frameTag, tapAlbedo, tapPreLum, depthW, chromaDist)) {
                hitDist = midDist;
            } else {
                missDist = midDist;
            }
        }
        float3 dirIrradiance = float3(0.0, 0.0, 0.0);
        float dirGain = 0.0;
        float dirW = 0.0;
        [loop] for (int sampleIdx = 0; sampleIdx < VTOON_XFER_SAMPLES; ++sampleIdx) {
            int2 samplePos = pxPos + int2(round(dirVec * (hitDist + float(sampleIdx) * 5.0 * pixelScale)));
            if (!XferProbeGen9(samplePos, pxDepth, ownAlbedo, charBank, slotIdx, scrW, scrH, frameTag, tapAlbedo, tapPreLum, depthW, chromaDist))
                continue;
            // Smooth 3x3 HDR lit average strictly gated by slotIdx, depth, and RGB chromaticity
            // so adjacent differently-colored parts sharing a slot (e.g. inner ear fluff vs hair)
            // never bleed hue or brightness into translucent bangs.
            float3 tapIrrSum = float3(0.0, 0.0, 0.0);
            float tapGainSum = 0.0;
            float tapLitCnt = 0.0;
            [unroll] for (int oy = -1; oy <= 1; ++oy) {
                [unroll] for (int ox = -1; ox <= 1; ++ox) {
                    if (VTOON_XFER_TAPS == 5 && ((ox == 0) != (oy == 0))) continue; // the cross is left out: centre and corners remain
                    // strided block: a wider footprint smooths the strand detail that each search direction copies
                    int2 sp = clamp(samplePos + int2(ox, oy) * max(int(round(4.0 * pixelScale)), 1), int2(0, 0),
                                    int2(int(scrW) - 1, int(scrH) - 1));
                    uint4 sm = opaqueMask.Load4(MaskEntryOffset(sp, reservedTwo >> 16));
                    if ((sm.z & 0xFFFFu) != frameTag || ((sm.z >> 16) & 0xFFu) != (charBank & 0xFFu)) continue;
                    if (((sm.x >> 24) & 0xFFu) != slotIdx) continue;
                    float smDepth = asfloat(sm.y);
                    if (smDepth <= 0.0 || abs(pxDepth / smDepth - 1.0) > 0.15) continue;
                    float3 smBase = float3(float(sm.x & 0xFFu), float((sm.x >> 8) & 0xFFu), float((sm.x >> 16) & 0xFFu)) / 255.0;
                    if (XferChromaDist(ownAlbedo, smBase * smBase) > kXferChromaMax) continue;
                    float3 sl = max(LoadLitScenePx(sp, rowPitch), 0.0);
                    if (!all(isfinite(sl))) continue;
                    float smPreLum = asfloat(sm.w);
                    if (dot(sl, kLum) < 1e-6 || !isfinite(smPreLum) || smPreLum <= kXferPreLumFloor) continue;
                    float smGain = 0.0;
                    tapIrrSum += XferIrradiance(sl, smBase * smBase, smPreLum, kXferAlbedoFloor, smGain);
                    tapGainSum += smGain;
                    tapLitCnt += 1.0;
                }
            }
            if (tapLitCnt <= 0.5) continue;
            // Legacy vtoon_light_transfer_hlsl full RGB irradiance vector transfer:
            // matches BOTH luminance AND hue/shading of adjacent opaque same-chroma hair pixels.
            float tapGain = tapGainSum / tapLitCnt;
            float tapLum = dot(tapAlbedo, kLum);
            float mismatch = 3.0 * (tapLum - ownLum) / (tapLum + ownLum + kXferAlbedoFloor);
            float chromaTerm = chromaDist / 0.08;
            depthW *= (1.0 / (1.0 + mismatch * mismatch)) * (1.0 / (1.0 + chromaTerm * chromaTerm));
            dirIrradiance += (tapIrrSum / tapLitCnt) * depthW;
            dirGain += tapGain * depthW;
            dirW += depthW;
        }
        if (dirW <= 1e-5) continue;
        float normDist = max(hitDist / (16.0 * pixelScale), 1.0);
        float normDistSq = normDist * normDist;
        // Match Legacy inverse-squared distance falloff (smooth spatial blend, zero 1/d^4 snow).
        float w = (dirW / float(VTOON_XFER_SAMPLES)) / normDistSq;
        nearestDist = min(nearestDist, hitDist);
        irradianceSum += (dirIrradiance / dirW) * w;
        gainSum += (dirGain / dirW) * w;
        weightSum += w;
        confidence += saturate(dirW);
    }
    if (weightSum <= 1e-18) return xferDebug ? float4(0.0, 0.0, 1.0, 1.0) : float4(0.0, 0.0, 0.0, 0.0);
    float3 meanIrr = irradianceSum / weightSum;
    float meanGain = clamp(gainSum / weightSum, 0.0, 8.0);
    if (xferDebug) {
        return float4(saturate(meanIrr * 0.25), 1.0);
    }
    float3 matched = (ownAlbedo + kXferAlbedoFloor) * meanIrr - kXferAlbedoFloor * meanGain;
    matched = clamp(max(matched, float3(0.0, 0.0, 0.0)), 0.0, 12.0);
    float reachFade = hasWorldPos
        ? (1.0 - smoothstep(kXferReachFullM, kXferReachNoneM, nearestDist * worldPerPx))
        : saturate(1.0 - max(nearestDist - kXferReachFullPx * pixelScale, 0.0) /
                         max(kXferReachFadePx * pixelScale, 1.0));
    float conf = saturate(confidence) * reachFade;
    return float4(matched, conf);
}
#endif
struct MaterialOutput {
    float4 albedo : SV_Target0;
#if defined(VTOON_PARITY) && !defined(VTOON_FORWARD)
    float4 specular : SV_Target2;
    float4 ambientMix : SV_Target3;
#endif
};
#ifdef VTOON_FORWARD
// Match GTA V Enhanced ped_alpha VS output register order: TEXCOORD0..6 at v0..v6, SV_Position at v7.
MaterialOutput MainMaterial(float2 uv : TEXCOORD0, float3 normal : TEXCOORD1,
                            float4 worldPos : TEXCOORD2, float4 vertColor0 : TEXCOORD3,
                            float3 unused4 : TEXCOORD4, float3 tangent : TEXCOORD5,
                            float3 bitangent : TEXCOORD6, float4 pos : SV_Position) {
#elif defined(VTOON_PED_GBUFFER)
// The same opaque avatar body as a function: the shader that replaces the game's draws it only on avatar pixels.
MaterialOutput PedAvatarBody(float4 pos, float2 uv, float3 normal, float3 tangent, float3 bitangent, float4 damageUv, out bool avatar) {
    avatar = true;
#else
#ifdef VTOON_USE_TBN
MaterialOutput MainMaterial(float4 pos : SV_Position, float2 uv : TEXCOORD0, float3 normal : TEXCOORD1,
                            VTOON_TBN_INPUTS VTOON_DAMAGE_INPUT) {
#else
MaterialOutput MainMaterial(float4 pos : SV_Position, float2 uv : TEXCOORD0, float3 normal : TEXCOORD1) {
#endif
#endif
    float4 deriv = float4(ddx(uv), ddy(uv));
#ifdef VTOON_FORWARD
    // the screen derivatives of the world position, taken here, before any discard: the sun shadow turns them into its slope bias
    const float3 dWorldDx = ddx(worldPos.xyz), dWorldDy = ddy(worldPos.xyz);
    float3 camToFrag = worldPos.xyz - g9Misc[3].xyz;
    float viewDist = length(camToFrag);
    float3 rayDirN = camToFrag / max(viewDist, 1e-4);
    float radPerPx = 0.5 * (length(ddx(rayDirN)) + length(ddy(rayDirN)));
    float worldPerPx = clamp(viewDist * radPerPx, 1e-5, 0.05);
    bool hasWorldPos = (dot(g9Misc[3].xyz, g9Misc[3].xyz) > 1e-4) &&
                       (dot(worldPos.xyz, worldPos.xyz) > 1e-4) &&
                       isfinite(worldPerPx);
#endif
    uint width,height;
    diffuseAtlas.GetDimensions(width,height);
#ifdef VTOON_PED_GBUFFER
    // not an avatar: the native output stays, nothing here may discard the ped
    if ((width != 2048 && width != 4096 && width != 8192) || width != height) { avatar = false; return (MaterialOutput)0; }
#else
    if ((width != 2048 && width != 4096 && width != 8192) || width != height) discard;
#endif
    uint character = VToonCharacterId(diffuseAtlas);
    bool charSupported = VToonSupportsChar(character);
#ifdef VTOON_PED_GBUFFER
    if (!charSupported && !(character == 0 && allowUntagged)) { avatar = false; return (MaterialOutput)0; }
#else
    if (!charSupported && !(character == 0 && allowUntagged)) discard;
#endif
    uint charBank = charSupported ? VToonCharBank(character) : 0u;
    const uint kVToonPanelBankPixels = 1536u * 512u + 2048u * 2048u + 1024u * 512u;
    const uint panelBase = charBank * kVToonPanelBankPixels;
    vtoonActivePanelBase = panelBase;
    float4 texel = diffuseAtlas.SampleGrad(atlasSampler,uv,deriv.xy,deriv.zw);
    float3 base = texel.rgb;
#ifdef VTOON_FORWARD
    // wet like the opaque parts: rain_wetness rides in reservedTwo bits 11..15 (31 steps of 0.05 up to 1.5); the height above the
    // feet is the world position against the ped origin, as in the Legacy translucent pass
    const float rainStrength = float((reservedTwo >> 11) & 31u) * (1.5 / 31.0);
    const float wet = VToonWetFrom(g9PedConst[3].z, g9PedWater[0], worldPos.z - g9DrawMtx[3].z + kVToonPedOriginAboveFeet, rainStrength);
    base = VToonWetAlbedo(base, wet);
#elif defined(VTOON_PARITY)
    // The opaque pass writes the albedo the game's local lights read: wet like MainMaskOnly (height from the screen position,
    // rain_wetness in alphaBoost, which only the translucent pass reads as an opacity boost)
    base = VToonWetAlbedo(base, VToonWetFrom(g9PedConst[3].z, g9PedWater[0],
        VToonHeightFromScreen(g9DrawMtx[11], g9DrawMtx[10], pos.y, g9Misc[15].y) + kVToonPedOriginAboveFeet, alphaBoost));
#endif
    float4 mask = Panel(panelBase,1536,int2(512,512),uv);
    // Select the discrete profile without interpolating slot numbers at seams.
    uint2 pixel = min(uint2(saturate(uv)*512),511u);
    uint id = (panels.Load(4*(panelBase + pixel.y*1536+pixel.x)) & 255u);
    uint slotIdx = min((id+8u)/17u,15u);
    VToonMaterialData m = ProfileForBank(charBank, slotIdx);
    float4 feature = Panel(panelBase + 512,1536,int2(512,512),uv);
    float4 glitter = Panel(panelBase + 1024,1536,int2(512,512),uv);
    ApplyVToonFeatureMask(m,feature,glitter);
    float4 shadow = Panel(panelBase + 1536*512,2048,int2(2048,2048),uv);
    float3 n = normalize(normal);
    float3 camBack = viewBack;
    float3 camRight = viewRight;
#ifdef VTOON_FORWARD
    VToonCameraFromGpu(g9Misc[4].xyz, hasWorldPos && dot(rayDirN, g9Misc[4].xyz) > 0.3, camBack, camRight);
    // the view ray of this pixel, like the Legacy forward pass (vtoon_shaders_hlsl.hpp: rayDir from the pixel, camRight = cross(rayDir, Z))
    if (hasWorldPos && dot(rayDirN, g9Misc[4].xyz) > 0.3) {
        camBack = -rayDirN;
        if (abs(rayDirN.z) < 0.999) camRight = normalize(cross(rayDirN, float3(0.0, 0.0, 1.0)));
    }
#endif
    float3 view = normalize(camBack);
    if (dot(n,view)<0) n = -n;
#if defined(VTOON_USE_TBN) && !defined(VTOON_FORWARD)
    // Match Legacy MainPedGBuffer order: perturb with Main + 2nd normal before hair normal bias.
    // Legacy MainForwardAlpha keeps raw vertex normals on translucent hair.
    n = ApplyVToonNormalMapsBank(n, tangent, bitangent, uv, deriv, bumpiness * VToonMainBumpiness(charBank), bumpMode, charBank);
#endif
#ifdef VTOON_DAMAGE_ON
    // the game's blood, bruise and wound relief on this pixel, where the ped has damage (skin and face: the material kinds the game's own shader calls skin)
    VToonPedDamage(damageUv, tangent, bitangent, abs(m.flagsMisc.x - 1.0) < 0.5 || abs(m.flagsMisc.x - 2.0) < 0.5, base, n);
#endif
#ifdef VTOON_PARITY
    // Same up-facing hair normal bias used by Legacy MainForwardAlpha.
    bool hair = m.flagsMisc.x > 3.5 && m.flagsMisc.x < 5.5;
    // The translucent hair (the bangs) is lit like the opaque hair beside it: the sun of the Legacy forward pass (x2.077), the ambient of the opaque overlay and the softened sun shadow with the
    // weight 0.65 the overlay gives the hair. Without them the bangs came out much darker than the rest of the hair in the shade, a hard shadow over the face (Shinano and Mafuyu, 13h and 18h,
    // F10 A/B of 29/12/2026: the bangs match the hair now). Found by agy.
    const bool hairAlign = hair;
    if (hair) n = normalize(float3(n.xy,lerp(n.z,max(n.z,0.20),0.80)));
#endif
#ifdef VTOON_FORWARD
    // Same two layer IDs as Legacy. Shinano's HIGH vertex alpha is 255. (bits 8..22 of layer carry the camera depth under water)
    const uint layerId = layer & 0xFFu;
    if ((layerId == 1 && !hair) || (layerId == 2 && hair)) discard;
    float opacity = saturate(texel.a * alphaBoost);
    if (opacity < 0.008) discard;
#endif
    float3 up = normalize(cross(view, camRight));
    float3 key;
    float3 sunRgb;
    float3 ambRgb;
    float direct;
    const float3 lumaWeights = float3(0.2126, 0.7152, 0.0722);
    bool hasRealG9Light = (dot(g9DirLight.xyz, g9DirLight.xyz) > 1e-4) &&
                          (dot(g9NatAmb1.xyz, float3(1.0, 1.0, 1.0)) > 1e-6 ||
                           dot(g9IntAmb1.xyz, float3(1.0, 1.0, 1.0)) > 1e-6 ||
                           dot(g9ExtAmb1.xyz, float3(1.0, 1.0, 1.0)) > 1e-6);
    float rawAmbLum = 1.0;
    float naturalAoFwd = 1.0;
    if (hasRealG9Light) {
        // EXACT 1:1 parity with VToonDeferredOverlay & Legacy MainForwardAlpha:
        // real physical ambient + real GTA V sun colour, zero fake normalization!
        float natScale = saturate(g9Misc[12].z);
        float portalFlag = g9Misc[13].z;
        float isIndoors = max((portalFlag > 0.5) ? smoothstep(0.45, 0.16, natScale) : 0.0, 1.0 - saturate(outdoor));
        direct = 1.0 - isIndoors;
        key = normalize(-g9DirLight.xyz);
        // flat_light (ini, bits 8..15 of unityHair): 1 = one light direction per view like lilToon, 0 = the pixel's own normal
        const float flatLight = float((unityHair >> 8) & 255u) * (1.0 / 255.0);
        float3 lightNormal = normalize(lerp(n, normalize(float3(view.xy, length(view.xy) * 0.5 + 1e-4)), flatLight) + float3(0.0, 0.0, 1e-4));
        float ambFactor = max(0.0, lightNormal.z + g9NatAmb0.w) * g9NatAmb1.w;
        float3 natBase = g9NatAmb0.xyz * ambFactor + g9NatAmb1.xyz;
        float3 intAmb = g9IntAmb0.xyz * ambFactor + g9IntAmb1.xyz;
        float3 extAmb = g9ExtAmb0.xyz * ambFactor + g9ExtAmb1.xyz;
        float3 dirAxis = float3(g9IntAmb1.w, g9ExtAmb0.w, g9ExtAmb1.w);
        float3 skyAmb = g9DirAmbColour.xyz * saturate(dot(dirAxis, lightNormal)) + natBase;
#ifdef VTOON_FORWARD
        // The translucent pass lights like the Legacy MainForwardAlpha, from the game's own constants: b5[12] = globalScalars (.y the
        // artificial scale, 0 outdoors and 0.75 in a room; .z the natural one) and b5[13].z = the portal flag (globalScalars2.z), with the
        // vertex colour as ambient occlusion. The factors this pass used before (a fixed 0.45 of the exterior artificial ambient, 12
        // times the interior one) gave bangs the lamp colour at night while the opaque part of the hair was already lit the Legacy way.
        const float ambientZ = saturate(lightNormal.z * 0.5 + 0.5);
        const float vertexAo = (dot(vertColor0, vertColor0) > 1e-4) ? max(vertColor0.r, 0.25) : 1.0;
        const float hemiNat = (abs(g9PedConst[3].x) + abs(g9PedConst[3].y) > 0.001)
            ? saturate(ambientZ * g9PedConst[3].y + g9PedConst[3].x)
            : saturate(ambientZ * 0.65 + 0.35);
        const float natRaw = saturate(vertexAo * natScale * hemiNat + g9IntAmb0.w);
        const float intWeight = (portalFlag > 0.5) ? smoothstep(0.32, 0.16, natRaw) : 0.0;
        const float artGate = saturate(portalFlag + g9DirAmbColour.w);
        const float artRaw = saturate(vertexAo * g9Misc[12].y * (ambientZ + 0.3) * max(artGate, 0.25));
        const float occlusionMod = hair ? 0.975 : 0.89;
        direct = 1.0 - intWeight;
        naturalAoFwd = natRaw * natRaw;
        ambRgb = max(lerp(extAmb, intAmb, intWeight) * (artRaw * artRaw * occlusionMod) + skyAmb * (naturalAoFwd * occlusionMod), 0.001);
        if (SheerCloth(m.flagsMisc.x) || hairAlign) {  // the ambient of the opaque overlay: natScale outdoors (its square indoors), no squared occlusion, no occlusion factor
            naturalAoFwd = 1.0;
            ambRgb = max(lerp(extAmb, intAmb, intWeight) * (artRaw * artRaw) + skyAmb * lerp(natScale, natScale * natScale, isIndoors), 0.001);
        }
        rawAmbLum = dot(ambRgb, lumaWeights);
        float sunGate = direct * saturate(natRaw * 3.0);
        float fwdGain = (bumpiness > 0.01 && bumpiness <= 4.0) ? bumpiness : 1.0;
        sunRgb = max(g9DirColour.xyz, 0.0) * (sunGate * fwdGain * ((SheerCloth(m.flagsMisc.x) || hairAlign) ? kFwdSunScale : 1.0));
#else
        // Match Legacy combinedAmbient indoors using native outdoor flag (0 indoors, 1 outdoors/patio).
        // Remove natScale^2 crush and match VToonDeferredOverlay outdoor sun-to-sky bounce.
        float natAoSky = natScale;
        float3 intAmbLum = dot(intAmb, lumaWeights).xxx;
        float3 intAmbBal = lerp(intAmb, intAmbLum, 0.35);
        float3 artAmb = lerp(extAmb * 0.45, max(intAmbBal, 0.55) * 12.00, isIndoors);
        float sunBounce = dot(max(g9DirColour.xyz, 0.0), lumaWeights) *
                          0.025 * (1.0 - isIndoors) * saturate(natScale * 2.0);
        ambRgb = max(skyAmb * natAoSky + artAmb + sunBounce.xxx, 0.001);
        rawAmbLum = dot(ambRgb, lumaWeights);

        float sunGate = direct * saturate(natScale * 3.0);
        float fwdGain = (bumpiness > 0.01 && bumpiness <= 4.0) ? bumpiness : 1.0;
        sunRgb = max(g9DirColour.xyz, 0.0) * (sunGate * fwdGain);
#endif
    } else {
        float phase = (hour-12.0) * (3.14159265/12.0);
        float daylight = saturate(cos(phase)*2.0);
        direct = daylight * outdoor;
        rawAmbLum = lerp(0.012, 2.20, direct);
        float3 sky = normalize(float3(-sin(phase),-0.40,max(cos(phase),0.1)));
        float3 fill = normalize(view + float3(0.01,0.01,0.85));
        key = normalize(lerp(fill,sky,direct * 0.86));
        sunRgb = lerp(0.004, 3.20, direct).xxx;
        ambRgb = lerp(0.012, 2.20, direct).xxx;
    }
#ifdef VTOON_PARITY
    // Metallic cloth presets produce a second broad highlight in the native
    // deferred pass. Keep the skin, face, hair, accessories and nails separate.
    bool cloth = m.flagsMisc.x < 0.5;
    if (cloth) {
        m.tuningC.w *= 0.70;
        m.reflectionParams.y *= 0.65;
        m.reflectionApply.x *= 0.70;
        m.matcapColor.w *= 0.80;
        m.matcap2ndParams.x *= 0.80;
    }
#endif
    float4 charLight0 = VToonLighting0(charBank);
    float4 charLight1 = VToonLighting1(charBank);
#ifdef VTOON_FORWARD
    float natAo = hasRealG9Light ? naturalAoFwd : 1.0; // the Legacy hands the natural occlusion it computed (natRaw squared) to the core
#else
    float natAo = 1.0;
#endif
#ifdef VTOON_FORWARD
    // the sun shadow the game's own translucent shader computes (cascades in t14): a see-through garment in shade is no longer sunlit.
    // The ini key (bit 1 of unityHair) is the one uniform per draw: with it off nothing of this runs. The function has no screen derivatives
    // (they come in as arguments, taken above) and reads the map with an explicit level, so it may sit behind this per-pixel condition.
    // Indoors the Legacy uses the exterior weight itself and never reads the map (extWeight <= 0.05): `direct` is that weight here. Without
    // the game's own light constants (hasRealG9Light false) `direct` is only a guess from the clock, so the map decides.
    float sunShadowRaw = 1.0;
    float sunShadowFwd = 1.0;
    if (hasWorldPos && (unityHair & 2u) != 0u) {
        if (!hasRealG9Light || direct > 0.05) {
            sunShadowRaw = VToonSunShadowTranslucent(worldPos.xyz, dWorldDx, dWorldDy);
            sunShadowFwd = saturate(sunShadowRaw);
            if (hairAlign) sunShadowFwd = lerp(1.0, sunShadowFwd, 0.65);  // the weight the opaque overlay gives the hair
        } else {
            sunShadowFwd = direct;
        }
    }
#else
    const float sunShadowFwd = 1.0;
#endif
    float3 lit = EvaluateLilToonSurface(base*base,n,view,key,sunRgb,ambRgb,
        sunShadowFwd,natAo,charLight0.x,charLight0.y,charLight0.z,charLight0.w,charLight1.x,charLight1.y,
        mask,shadow,m,diffuseAtlas,atlasSampler,3.0,camRight,up,0.0,uv,deriv);
#ifdef VTOON_FORWARD
    // camera under the water: the lit colour fades with the depth (half value bits in bits 8..22 of layer), the emission below does not
    lit *= VToonUnderwaterLight(f16tof32((layer >> 8) & 0x7FFFu));
    // emission is light of its own, added unlit like the Legacy MainForwardAlpha; bumpMode carries the clock (see Draw)
    lit += VToonAnimEmission(uv, charBank, asfloat(bumpMode));
#endif
#if defined(VTOON_PARITY) && !defined(VTOON_FORWARD)
    if (!all(isfinite(lit))) lit = base * base;
#else
    if (!all(isfinite(lit))) discard;
#endif
    MaterialOutput result;
#ifdef VTOON_FORWARD
    // Use straight HDR RGB for the native SRC_ALPHA blend. The other MRTs
    // are still produced by the original shader, with RGB output 0 masked.
    // Compute the exact pre-deferred GBuffer albedo scale so deferred light transfer
    // matches opaque seams 1:1 while preserving MatCap, cel steps, rim, and highlights.
    const uint xferW = reservedOne & 0xFFFFu;
    const uint xferH = (reservedOne >> 16) & 0xFFFFu;
    const uint xferPitch = (reservedTwo & 0xFFu) << 8;
    const bool xferValid = ((reservedTwo >> 8) & 1u) != 0u && xferW > 0u && xferH > 0u && xferPitch > 0u;
    const bool xferDebug = ((reservedTwo >> 9) & 1u) != 0u;
    // Pass raw EvaluateLilToonSurface HDR `lit` (NOT ApplyParityGbufScale 0.50^2) so
    // TransferDeferredLightGen9 matches MainDeferredOverlay luminance 1:1 without crushing bangs.
    // like the Legacy MainForwardAlpha, glass (slot type 8) takes no light from the opaque neighbours: its own emission would be wiped out
    // A sheer garment takes the light transfer only when the sun is low or gone (night, dusk, a room): then the light of the opaque cloth next to it is mostly ambient and local lamps, which the
    // translucent pass does not have, and without the transfer the cups of the Miltina came out dark grey with a jagged edge at 22h (F10 A/B of 29/12/2026: transfer on = clean veil). With the sun up
    // (9h 24, 13h 55, 18h 14 in the units of g9DirColour) the weight is 0 and the 13h tuning above stays exactly as it was.
    const float sheerXferWeight = SheerCloth(m.flagsMisc.x) ? (1.0 - smoothstep(1.0, 6.0, dot(sunRgb, lumaWeights) / kFwdSunScale)) : 1.0;
    if (xferValid && m.flagsMisc.x <= 7.5 && sheerXferWeight > 0.001) {
        // read only here: without the buffers nothing is bound to opaqueMask
        const uint xferTag = MaskTagOf(opaqueMask.Load(kMaskLitFrame));
        int2 pxPos = clamp(int2(pos.xy), int2(0, 0), int2(int(xferW) - 1, int(xferH) - 1));
        float4 xfer = TransferDeferredLightGen9(pxPos, pos.z, worldPerPx, hasWorldPos,
                                                max(base * base, 0.0), lit,
                                                charBank, slotIdx,
                                                xferW, xferH, xferPitch, xferTag, xferDebug);
        if (xferDebug) {
            result.albedo = float4(xfer.rgb, 1.0);
            return result;
        }
        if (xfer.a > 0.001) {
            lit = lerp(lit, xfer.rgb, xfer.a * sheerXferWeight);
        }
    }
    float refLum = max(dot(ambRgb, lumaWeights) + 0.25 * dot(sunRgb, lumaWeights), 0.05);
    float alpha = LegacyOpacity(opacity, hair, m.flagsMisc.x > 7.5,
                                (unityHair & 1u) != 0u, lit, refLum);
    result.albedo = float4(max(lit,0.0),saturate(alpha));
    // translucent pass probes (ini alpha_probe, F10): which stage of the face lines loses their strength
    const uint alphaProbe = (layer >> 24) & 15u;
    if (alphaProbe == 1u) result.albedo = float4(max(base * base, 0.0), saturate(alpha));  // unlit albedo, the computed alpha
    else if (alphaProbe == 2u) result.albedo = float4(max(lit, 0.0), 1.0);                 // the lit colour, alpha forced to 1
    else if (alphaProbe == 3u) result.albedo = float4(texel.a, texel.a, texel.a, 1.0);      // the raw atlas alpha as grey (before alpha_boost)
    else if (alphaProbe == 4u) result.albedo = float4(max(lit, 0.0), saturate(opacity));    // the raw alpha, no opacity compensation
    else if (alphaProbe == 5u) {  // the sun shadow of the cascades as grey (1 = sun); red where it is not a number, blue where it is exactly 0
        // red where something that feeds the shadow is not a number: the result itself (saturate and the compare taps turn NaN into 0), or the inputs
        result.albedo = (!isfinite(sunShadowRaw) || !all(isfinite(worldPos.xyz)) || !all(isfinite(dWorldDx)) || !all(isfinite(dWorldDy))) ? float4(1.0, 0.0, 0.0, 1.0)
                      : (sunShadowFwd == 0.0 ? float4(0.0, 0.0, 1.0, 1.0) : float4(sunShadowFwd, sunShadowFwd, sunShadowFwd, 1.0));
    }
#else
#ifdef VTOON_PARITY
    // MainPedGBuffer suppresses the second native specular lobe. The shared
    // core already includes the material-specific specular and MatCap.
    result.specular = 0;
    // Recover some headroom in the diffuse term before native deferred light.
    // Match ambient AO smoothing across face, hair/ears, skin, and cloth so
    // interiors do not crush outfits while keeping hair highlights balanced outdoors.
    bool skin = abs(m.flagsMisc.x - 1.0) < 0.5;
    bool face = abs(m.flagsMisc.x - 2.0) < 0.5;
    // Legacy stores natural and artificial ambient terms as sqrt(ao/2).
    // Give skin and cloth proportional ambient recovery so outfits stay legible
    // alongside hair and cat ears until VToonDeferredOverlay is ported.
    float ambientZ = face ? 0.84 : (hair ? 0.58 : (skin ? 0.72 : 0.70));
    float2 ambientTerms = sqrt(0.5 * saturate(float2(ambientZ * 0.65 + 0.35, ambientZ + 0.30)));
    float weight = face ? 0.45 : (hair ? 0.38 : (skin ? 0.50 : 0.48));
    float outAmbX = face ? 0.88 : (hair ? 0.82 : (skin ? 0.82 : 0.80));
    float outWeight = face ? 0.72 : (hair ? 0.60 : (skin ? 0.42 : 0.36));
    ambientTerms.x = lerp(ambientTerms.x, outAmbX, direct);
    weight = lerp(weight, outWeight, direct);
    result.ambientMix = float4(ambientTerms, 0, weight);
    float gbufDay = direct * (hasRealG9Light ? smoothstep(0.35, 2.20, rawAmbLum) : 1.0);
    // When VToonDeferredOverlay replaces DirectionalLighting (bit 10 of reservedTwo), store unlit
    // albedo in GBuffer (matching Legacy MainPedGBuffer) so a missed overlay pixel can never
    // double-light into a bright white flash.
    bool defOverlayOn = ((reservedTwo >> 10) & 1u) != 0u;
    float3 gbufSrc = defOverlayOn ? max(base * base, 0.0) : lit;
    // With the overlay on, the G-buffer albedo only feeds the game's local lights (street lamps, apron lights, car lights); the Legacy
    // MainPedGBuffer writes it unscaled and so does this path outdoors: the parity scale left the avatar about 25% too dark at night,
    // where only those lights are left (NiS cheek 71 72 99 against 87 99 133, 81 95 134 unscaled). Indoors the scale stays: unscaled the
    // face came out 14% too bright (179 163 142 against 157 142 123) because the interior ambient of the overlay is still above the
    // Legacy's, which derives its own artificial occlusion; `direct` is the outdoor weight of this pixel.
    float3 scaledGbuf = ApplyParityGbufScale(gbufSrc, cloth, skin, hair, face, base, n, key, gbufDay);
    const float gbufOutdoor = hasRealG9Light ? direct : saturate(outdoor); // without real light `direct` is the daylight estimate, not the outdoor weight
    float3 gbufLinear = defOverlayOn ? lerp(scaledGbuf, saturate(gbufSrc), gbufOutdoor) : scaledGbuf;
    // opaqueMask is written by dedicated [earlydepthstencil] MainMaskOnly (vtoon_mask.hlsl)
    // so hardware DepthFunc=EQUAL rejects occluded teeth, tongue, and body skin BEFORE Store4.
    lit = gbufLinear;
#endif
    result.albedo = float4(sqrt(saturate(lit)),pos.z);
#endif
    return result;
}
#ifdef VTOON_PED_GBUFFER
// What replaces the game's opaque ped draw: its own algorithm for every pixel and, where the atlas is an avatar's, what the replay of
// MainMaterial used to add on top (albedo RGB, no native specular, the two ambient terms blended over the native ones), in the same draw.
#ifdef VTOON_FUR
#include "vtoon_fur_data.hlsli"
#include "vtoon_fur_ps.hlsli"
cbuffer FurDraw : register(b1, space3) { float4 furCamera; }  // y = mode (3: draw the fins with an empty pixel shader, a cost probe)
// The fin pass. A fin pixel is cut by the fur noise BEFORE anything expensive runs, and the pixels that stay take the atlas colour with the
// fur AO and rim on top, written straight into the G-buffer (FinGBuffer): neither the native ped shader nor the avatar's lilToon evaluation
// runs for a fin, the overlay shades the pixel from the G-buffer, the way the Legacy's cheap G-buffer pass leaves it to its overlay.
GBufferOut MainPedGBuffer(PedInput i) {
    if (furCamera.y > 2.5 && furCamera.y < 3.5) discard;  // probe 3
    uint atlasWidth, atlasHeight;
    diffuseAtlas.GetDimensions(atlasWidth, atlasHeight);
    if ((atlasWidth != 2048 && atlasWidth != 4096 && atlasWidth != 8192) || atlasWidth != atlasHeight) discard;
    const uint4 furBankInfo = FurBank(VToonCharacterId(diffuseAtlas));
    const uint furBank = furBankInfo.x;
    if (furBank == 0u) discard;
    const float2 finUv = i.uvWet.xy;
    const float4 texel = diffuseAtlas.SampleGrad(atlasSampler, finUv, ddx(finUv), ddy(finUv));
    float3 furAlbedo = texel.rgb;
    const bool followFade = furCamera.y < 6.5 || furCamera.y > 7.5;  // probe 7: no ped fade in the fins
    if (furCamera.y > 4.5 && furCamera.y < 5.5) return FinGBuffer(i, texel.rgb, followFade);  // probe 5: no cut, only the G-buffer write
    if (!VToonFurPixel(furBank, furBankInfo.y, furBankInfo.w, finUv, i.furData, texel.a, furAlbedo)) discard;
    if (furCamera.y > 3.5 && furCamera.y < 4.5) discard;  // probe 4: the whole cut ran, nothing is written
    return FinGBuffer(i, furAlbedo, followFade);
}
#else
GBufferOut MainPedGBuffer(PedInput i) {
    GBufferOut o = NativePedA(i);
    bool avatar;
    const MaterialOutput m = PedAvatarBody(i.pos, i.uvWet.xy, i.normalTat.xyz, i.tangent, i.bitangent, i.damage, avatar);
    if (avatar) {
        o.t0.rgb = m.albedo.rgb;
        o.t2.rgb = 0.0f;
        // the replay blended over the value the render target kept, which the hardware had saturated (a NaN became 0)
        o.t3.xy = lerp(saturate(o.t3.xy), saturate(m.ambientMix.xy), saturate(m.ambientMix.w));
    }
    return o;
}
#endif
#endif
