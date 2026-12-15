/*
 * vtoon_light_transfer_hlsl.hpp
 * =============================
 * One string literal piece of the ped_alpha forward shader, #included inside kVToonForwardAlphaHlsl
 * (no include guard on purpose). With VTOON_LIGHT_TRANSFER, translucent fragments continue the deferred
 * lighting of the adjacent opaque surface of the same character and material slot.
 * Generic: no per-avatar slots, UVs or colours.
 */
R"HLSL(
struct PedAlphaInput {
    float2 texCoord0   : TEXCOORD0;
    float3 worldNormal : TEXCOORD1;
    float4 worldPos    : TEXCOORD2;
    float4 vertColor0  : TEXCOORD3;
#ifdef VTOON_LIGHT_TRANSFER
    // Rest of the ped_alpha VS output, declared so SV_Position lands on the same register (v7)
    float3 unused4     : TEXCOORD4;
    float3 unused5     : TEXCOORD5;
    float3 unused6     : TEXCOORD6;
    float4 svPosition  : SV_Position;
#endif
};

#ifdef VTOON_LIGHT_TRANSFER
// Scene colour copied right before this ped_alpha draw (opaque pixels already carry every
// deferred light, shadow and AO term) and the VToon ped mask written by the G-Buffer pass
// The mask follows the G-Buffer sample count; the forward target may be multisampled or already resolved
#ifdef VTOON_MSAA
Texture2DMS<float4> gFwdMaskTex  : register(t20);
#define VTOON_LOAD_MASK(p) gFwdMaskTex.Load((p), 0)
#else
Texture2D gFwdMaskTex            : register(t20);
#define VTOON_LOAD_MASK(p) gFwdMaskTex.Load(int3((p), 0))
#endif
#ifdef VTOON_LIT_MSAA
Texture2DMS<float4> gLitSceneTex : register(t19);
#define VTOON_LOAD_LIT(p) gLitSceneTex.Load((p), 0)
#else
Texture2D gLitSceneTex           : register(t19);
#define VTOON_LOAD_LIT(p) gLitSceneTex.Load(int3((p), 0))
#endif

// The forward light list of ped_alpha (max 8 per draw, no shadows) does not match what the deferred
// passes applied to the opaque part of the same mesh, which shows up as a dark seam. This continues the
// lighting of the opaque surface into the translucent one: in several screen directions it finds the
// closest opaque pixel of the same character and material slot, takes lighting = deferred-lit colour /
// albedo there and blends those by inverse squared distance, so it is exact at the seam and smooth inside.
#define VTOON_XFER_DIRS 12
#define VTOON_XFER_STEPS 14
static const float kVToonAlbedoFloor = 0.02; // keeps near-black albedo channels from amplifying noise

struct VToonXferFrame {
    float2 screenSize;
    float  pxDepth;
    int    slotIdx;
};

// True when the pixel at pxPos is usable; depthWeight favours surfaces at the fragment's own distance
bool VToonXferProbe(VToonXferFrame frame, float2 pxPos, out float2 tapUv, out float depthWeight) {
    tapUv = float2(0.0, 0.0);
    depthWeight = 0.0;
    if (pxPos.x < 0.0 || pxPos.y < 0.0 || pxPos.x >= frame.screenSize.x || pxPos.y >= frame.screenSize.y) {
        return false;
    }
    float4 maskTap = VTOON_LOAD_MASK(int2(pxPos));
    if (abs(floor(maskTap.x + 0.01) - charParams.x) > 0.25 || maskTap.y <= 0.0) {
        return false;
    }
    // Reversed-Z: ratio of device depths is the ratio of view distances
    float depthRel = abs(frame.pxDepth / maskTap.y - 1.0);
    if (depthRel > 0.25) {
        return false;
    }
    float4 tapFeatureMask;
    int tapSlot = clamp((int)round(SampleVToonLut(maskTap.zw, tapFeatureMask).r * 15.0), 0, 15);
    if (tapSlot != frame.slotIdx) {
        return false;
    }
    tapUv = maskTap.zw;
    float depthTerm = depthRel / 0.04;
    depthWeight = 1.0 / (1.0 + depthTerm * depthTerm);
    return true;
}

// Lighting is only carried this far (world metres) from the opaque boundary; beyond it a large translucent
// part (e.g. a whole see-through garment) keeps its own forward lighting instead of blotches taken from
// distant opaque patches that face elsewhere
static const float kVToonXferReachFull = 0.04;
static const float kVToonXferReachNone = 0.12;

// Returns rgb = matched colour, a = confidence (0 when no usable opaque neighbour exists)
float4 TransferDeferredLight(float2 pxPos, float pxDepth, float2 xferDerivs, float3 ownAlbedo, int slotIdx, float outputScale, float wetAmount) {
    float albedoLod = xferDerivs.x;
    uint scrW, scrH;
#ifdef VTOON_LIT_MSAA
    uint scrSamples;
    gLitSceneTex.GetDimensions(scrW, scrH, scrSamples);
#else
    gLitSceneTex.GetDimensions(scrW, scrH);
#endif
    const float3 kLum = float3(0.2126, 0.7152, 0.0722);
    VToonXferFrame frame;
    frame.screenSize = float2((float)scrW, (float)scrH);
    frame.pxDepth = pxDepth;
    frame.slotIdx = slotIdx;
    float pixelScale = frame.screenSize.y / 1080.0;

    float3 irradianceSum = float3(0.0, 0.0, 0.0);
    float gainSum = 0.0;
    float weightSum = 0.0;
    float confidence = 0.0;
    float nearestHit = 1e6;
    [loop] for (int dirIdx = 0; dirIdx < VTOON_XFER_DIRS; ++dirIdx) {
        float angle = ((float)dirIdx + 0.5) * (6.28318531 / VTOON_XFER_DIRS);
        float2 dirVec = float2(cos(angle), sin(angle));
        float2 tapUv;
        float depthWeight;
        float missDist = 0.0;
        float hitDist = -1.0;
        float radius = 1.5 * pixelScale;
        [loop] for (int stepIdx = 0; stepIdx < VTOON_XFER_STEPS; ++stepIdx) {
            if (VToonXferProbe(frame, pxPos + dirVec * radius, tapUv, depthWeight)) {
                hitDist = radius;
                break;
            }
            missDist = radius;
            radius *= 1.5; // reaches about 440 px at 1080p
        }
        if (hitDist < 0.0) {
            continue;
        }
        // Bisect to the boundary so the distance (and therefore the blend) varies continuously
        [loop] for (int refineIdx = 0; refineIdx < 5; ++refineIdx) {
            float midDist = (missDist + hitDist) * 0.5;
            if (VToonXferProbe(frame, pxPos + dirVec * midDist, tapUv, depthWeight)) {
                hitDist = midDist;
            } else {
                missDist = midDist;
            }
        }
        float3 dirIrradiance = float3(0.0, 0.0, 0.0);
        float dirGain = 0.0;
        float dirDepthWeight = 0.0;
        // A few pixels just inside the boundary, to not depend on a single (possibly rim-lit) pixel
        [loop] for (int sampleIdx = 0; sampleIdx < 3; ++sampleIdx) {
            float2 samplePos = pxPos + dirVec * (hitDist + (float)sampleIdx * 2.0 * pixelScale);
            if (!VToonXferProbe(frame, samplePos, tapUv, depthWeight)) {
                continue;
            }
            // the lit scene was shaded with the wet albedo, so the neighbour's albedo must be wet too or the darkening counts twice
            float3 tapBase = VToonWetAlbedo(saturate(diffuseTex.SampleLevel(diffuseSamp, tapUv, albedoLod).rgb * matColorScale[0].x), wetAmount);
            float3 tapAlbedo = tapBase * tapBase;
            float3 tapLit = max(VTOON_LOAD_LIT(int2(samplePos)).rgb, float3(0.0, 0.0, 0.0)) / outputScale;
            float tapGain = dot(tapLit, kLum) / max(dot(tapAlbedo, kLum), 0.01);
            // Lighting carries over reliably only between similar texels (e.g. not from black trim,
            // where the lit colour is mostly highlight and dividing by albedo would amplify it)
            float tapLum = dot(tapAlbedo, kLum);
            float ownLum = dot(ownAlbedo, kLum);
            float mismatch = 3.0 * (tapLum - ownLum) / (tapLum + ownLum + kVToonAlbedoFloor);
            depthWeight *= 1.0 / (1.0 + mismatch * mismatch);
            dirIrradiance += (tapLit + kVToonAlbedoFloor * tapGain) / (tapAlbedo + kVToonAlbedoFloor) * depthWeight;
            dirGain += tapGain * depthWeight;
            dirDepthWeight += depthWeight;
        }
        if (dirDepthWeight <= 0.0) {
            continue;
        }
        // Steep falloff: the closest boundary (usually the opaque continuation of the same strand) dominates,
        // so other opaque patches further away (side locks in shadow, other faces) barely pull the colour
        float normDist = max(hitDist / pixelScale, 1.0);
        float normDistSq = normDist * normDist;
        float dirWeight = (dirDepthWeight / 3.0) / (normDistSq * normDistSq);
        nearestHit = min(nearestHit, hitDist);
        irradianceSum += dirIrradiance / dirDepthWeight * dirWeight;
        gainSum += dirGain / dirDepthWeight * dirWeight;
        weightSum += dirWeight;
        // One good direction is enough: a hit already passed the character, slot and depth checks. Requiring two
        // left pixels inside a band (only the boundary above is reachable) or at strand edges half-transferred,
        // which showed up as dark dots. Dissimilar or far-in-depth neighbours still count less
        confidence += saturate(dirDepthWeight);
    }
    if (weightSum <= 0.0) {
        return float4(0.0, 0.0, 0.0, 0.0);
    }
    float3 matched = (ownAlbedo + kVToonAlbedoFloor) * (irradianceSum / weightSum)
        - kVToonAlbedoFloor * (gainSum / weightSum);
    float reach = 1.0 - smoothstep(kVToonXferReachFull, kVToonXferReachNone, nearestHit * xferDerivs.y);
    return float4(max(matched, float3(0.0, 0.0, 0.0)), saturate(confidence) * reach);
}

// x = mip level of this fragment (reused to read neighbour albedo), y = world metres per screen pixel at the
// fragment's distance. Taken from the view ray, not from ddx(worldPos): strands seen edge-on would otherwise
// get a huge size per pixel and lose the transfer in patches. Uses derivatives: call from uniform control flow
float2 VToonXferDerivs(float2 uv, float3 worldPos) {
    float texW, texH;
    diffuseTex.GetDimensions(texW, texH);
    float2 texelDx = ddx(uv) * float2(texW, texH);
    float2 texelDy = ddy(uv) * float2(texW, texH);
    float albedoLod = clamp(0.5 * log2(max(max(dot(texelDx, texelDx), dot(texelDy, texelDy)), 1.0)), 0.0, 3.0);
    float3 camToFrag = worldPos - viewInverseMtx[3].xyz;
    float viewDist = length(camToFrag);
    float3 rayDirN = camToFrag / max(viewDist, 1e-4);
    float radPerPx = 0.5 * (length(ddx(rayDirN)) + length(ddy(rayDirN)));
    return float2(albedoLod, clamp(viewDist * radPerPx, 1e-5, 0.05));
}

// Replaces shadedHdr with the matched lighting where an opaque neighbour exists; returns the luminance gain
float ApplyDeferredLightTransfer(float4 svPos, float2 xferDerivs, float3 albedo, int slotIdx, float outputScale,
                                 float wetAmount, inout float3 shadedHdr, out float outConfidence) {
    float4 transfer = TransferDeferredLight(svPos.xy, svPos.z, xferDerivs, albedo, slotIdx, outputScale, wetAmount);
    outConfidence = transfer.a;
    if (transfer.a <= 0.0) {
        return 1.0;
    }
    float3 matchedHdr = clamp(lerp(shadedHdr, transfer.rgb, transfer.a), 0.0, 64.0);
    float gain = dot(matchedHdr, float3(0.2126, 0.7152, 0.0722))
        / max(dot(shadedHdr, float3(0.2126, 0.7152, 0.0722)), 0.0001);
    shadedHdr = matchedHdr;
    return gain;
}
#endif

// INI [Global] debug_mode for ped_alpha draws (F10 reloads it in game):
//   2 = every ped_alpha pixel in opaque magenta (shows which polygons are routed to the forward pass)
//   3 = light transfer confidence, opaque: red = no opaque neighbour found, green = full transfer,
//       blue = transfer not applied (variant off, glass slot or alpha_light_transfer=0)
//   4 = the forward colour without blending (alpha forced to 1)
float4 VToonForwardDebugView(float debugMode, float3 shadedHdr, float compAlpha, float xferConfidence) {
    if (debugMode < 1.5) {
        return float4(shadedHdr, compAlpha);
    }
    float lumRef = max(dot(shadedHdr, float3(0.2126, 0.7152, 0.0722)), 0.05) * 2.0;
    if (debugMode < 2.5) {
        return float4(float3(1.0, 0.0, 1.0) * lumRef, 1.0);
    }
    if (debugMode < 3.5) {
        float3 viewCol = (xferConfidence < 0.0) ? float3(0.0, 0.0, 1.0)
            : lerp(float3(1.0, 0.0, 0.0), float3(0.0, 1.0, 0.0), saturate(xferConfidence));
        return float4(viewCol * lumRef, 1.0);
    }
    return float4(shadedHdr, 1.0);
}
)HLSL"
