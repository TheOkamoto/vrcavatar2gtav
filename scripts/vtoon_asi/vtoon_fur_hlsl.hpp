#pragma once
/*
 * vtoon_fur_hlsl.hpp
 * ==================
 * lilToon Fur (lil_common_vert_fur.hlsl geom + OVERRIDE_FUR of lil_common_frag.hlsl) for the VToon G-buffer pass.
 *
 * kVToonFurGsHlsl: geometry shader between GTA's ped VS and the VToon G-buffer PS. Its input is the same register
 * layout the G-buffer PS already reads from the ped VS (PedGbufInput), so it links with any ped VS. Per triangle it
 * re-emits the base triangle (culled by hand with the original rasterizer cull, because the draw runs CULL_NONE for
 * the fins) and, when the triangle's material has fur, lilToon's fin strip: roots on the triangle, tips moved along
 * the fur vector in clip space, same factor sequence as lilToon for _FurLayerNum 1 / 2 / 3.
 * VTOON_FUR_PS_HLSL: string piece #included in kVToonPedGBufferHlsl under VTOON_FUR: lilToon's fur noise alpha
 * (cutout or transparent formula), _FurMask, _FurRootOffset, fur AO and the fur rim, cut at alpha 0.5.
 * vtoonFurTex (t23) is the strip written by common_tools/vtoon_fur.py (slices described there).
 */

namespace gtav_vtoon {

inline const char* kVToonFurGsHlsl = R"HLSL(
cbuffer rage_matrices : register(b1) {
    row_major float4x4 worldMtx;
    row_major float4x4 worldViewMtx;
    row_major float4x4 worldViewProjMtx;
    row_major float4x4 viewInverseMtx;
};

cbuffer VToonFurCull : register(b2) {
    float4 furCull; // x = original D3D11_CULL_MODE (1 none, 2 front, 3 back), y = FrontCounterClockwise
};

Texture2DArray vtoonFurTex : register(t23);

struct FurGsInput {
    float4 svPosition  : SV_Position;
    float2 texCoord0   : TEXCOORD0;
    float3 worldNormal : TEXCOORD1;
    float4 vertColor0  : TEXCOORD3;
#ifdef VTOON_PED_STD
    float3 extraTex4   : TEXCOORD4;
    float3 worldTan    : TEXCOORD5;
    float3 worldBitan  : TEXCOORD6;
#endif
};

struct FurGsOutput {
    float4 svPosition  : SV_Position;
    float2 texCoord0   : TEXCOORD0;
    float3 worldNormal : TEXCOORD1;
    float4 vertColor0  : TEXCOORD3;
#ifdef VTOON_PED_STD
    float3 extraTex4   : TEXCOORD4;
    float3 worldTan    : TEXCOORD5;
    float3 worldBitan  : TEXCOORD6;
#endif
    float2 furData     : TEXCOORD7; // x = lilToon furLayer (-2 base, 0 root, 1 tip), y = fur rim fresnel
};

// lilToon fin factors for _FurLayerNum 2 (first 6) and 3 (all 12); layer 1 uses the three corners
static const float3 kFurFactors[12] = {
    float3(1.0, 0.0, 0.0), float3(0.0, 0.5, 0.5), float3(0.0, 1.0, 0.0), float3(0.5, 0.0, 0.5),
    float3(0.0, 0.0, 1.0), float3(0.5, 0.5, 0.0), float3(1.0, 4.0, 1.0) / 6.0, float3(0.0, 0.5, 0.5),
    float3(1.0, 1.0, 4.0) / 6.0, float3(0.5, 0.0, 0.5), float3(4.0, 1.0, 1.0) / 6.0, float3(0.5, 0.5, 0.0)
};
static const float3 kFurCorners[3] = {float3(1.0, 0.0, 0.0), float3(0.0, 1.0, 0.0), float3(0.0, 0.0, 1.0)};

float4 FurStripTap(float2 atlasUv, int sliceIdx) {
    uint mapW, mapH, mapSlices;
    vtoonFurTex.GetDimensions(mapW, mapH, mapSlices);
    int2 regionTexel = int2(saturate(atlasUv) * float2(max(mapW, 1u) - 1u, max(mapH, 1u) - 1u) + 0.5);
    return vtoonFurTex.Load(int4(regionTexel, sliceIdx, 0));
}

// Stable per-vertex random direction (lilToon hashes the vertex id; the atlas UV is as stable here)
float3 FurVertexNoise(float2 keyUv) {
    uint2 keyBits = asuint(keyUv);
    uint3 hashVal = (keyBits.x * 3u + keyBits.y * 7u + 1u) * uint3(1597334677u, 3812015801u, 2912667907u);
    float3 noiseVec = float3(hashVal) * (2.0 / 4294967295.0) - 1.0;
    return noiseVec / max(length(noiseVec), 1e-4);
}

FurGsOutput FurBlend(FurGsInput inTri[3], float3 factorVal) {
    FurGsOutput outVert;
    outVert.svPosition = inTri[0].svPosition * factorVal.x + inTri[1].svPosition * factorVal.y + inTri[2].svPosition * factorVal.z;
    outVert.texCoord0 = inTri[0].texCoord0 * factorVal.x + inTri[1].texCoord0 * factorVal.y + inTri[2].texCoord0 * factorVal.z;
    outVert.worldNormal = inTri[0].worldNormal * factorVal.x + inTri[1].worldNormal * factorVal.y + inTri[2].worldNormal * factorVal.z;
    outVert.vertColor0 = inTri[0].vertColor0 * factorVal.x + inTri[1].vertColor0 * factorVal.y + inTri[2].vertColor0 * factorVal.z;
#ifdef VTOON_PED_STD
    outVert.extraTex4 = inTri[0].extraTex4 * factorVal.x + inTri[1].extraTex4 * factorVal.y + inTri[2].extraTex4 * factorVal.z;
    outVert.worldTan = inTri[0].worldTan * factorVal.x + inTri[1].worldTan * factorVal.y + inTri[2].worldTan * factorVal.z;
    outVert.worldBitan = inTri[0].worldBitan * factorVal.x + inTri[1].worldBitan * factorVal.y + inTri[2].worldBitan * factorVal.z;
#endif
    outVert.furData = float2(-2.0, 0.0);
    return outVert;
}

bool FurBaseVisible(FurGsInput inTri[3]) {
    if (furCull.x < 1.5) return true;
    float4 clipA = inTri[0].svPosition, clipB = inTri[1].svPosition, clipC = inTri[2].svPosition;
    if (min(min(clipA.w, clipB.w), clipC.w) <= 1e-5) return true; // crosses the camera plane: let the rasterizer clip it
    float2 ndcA = clipA.xy / clipA.w, ndcB = clipB.xy / clipB.w, ndcC = clipC.xy / clipC.w;
    float areaVal = (ndcB.x - ndcA.x) * (ndcC.y - ndcA.y) - (ndcB.y - ndcA.y) * (ndcC.x - ndcA.x);
    // Signed NDC area: verified in game that GTA's front faces (FrontCounterClockwise = FALSE) come out negative here
    bool isFront = (furCull.y > 0.5) ? (areaVal > 0.0) : (areaVal < 0.0);
    return (furCull.x > 2.5) ? isFront : !isFront;
}

[maxvertexcount(29)]
void MainFurGs(triangle FurGsInput inTri[3], inout TriangleStream<FurGsOutput> outStream) {
    float2 centerUv = (inTri[0].texCoord0 + inTri[1].texCoord0 + inTri[2].texCoord0) * (1.0 / 3.0);
    float4 regionTap = FurStripTap(centerUv, 0);
    float4 shapeTap = FurStripTap(centerUv, 1);
    uint flagBits = (uint)round(shapeTap.a * 255.0);
    bool hasFur = regionTap.r > 0.5 / 255.0 && regionTap.b > 0.5 / 255.0;

    if (!(hasFur && (flagBits & 8u) != 0u) && FurBaseVisible(inTri)) { // fur-only shaders draw no base surface
        [unroll] for (uint baseIdx = 0; baseIdx < 3; ++baseIdx) outStream.Append(FurBlend(inTri, kFurCorners[baseIdx]));
        outStream.RestartStrip();
    }
    if (!hasFur) return;

    // lilToon vertex: furVector = normalize(_FurVector) in tangent space * length, gravity, per-vertex randomize,
    // length mask. Directions are built in GTA world space (Z up) and moved to clip space through the ped matrices.
    float furLength = regionTap.b * 0.2;
    float invScaleSq = 1.0 / max(dot(worldMtx[0].xyz, worldMtx[0].xyz), 1e-8);
    float3 camAxis = normalize(viewInverseMtx[2].xyz);
    float4 clipDir[3];
    float rimFresnel[3];
    [unroll] for (uint vertIdx = 0; vertIdx < 3; ++vertIdx) {
        float4 vecTap = FurStripTap(inTri[vertIdx].texCoord0, 2);
        float4 maskTap = FurStripTap(inTri[vertIdx].texCoord0, 3);
        float3 normalDir = normalize(inTri[vertIdx].worldNormal);
#ifdef VTOON_PED_STD
        float3 tanSpace = vecTap.xyz * 2.0 - 1.0;
        float3 furDir = tanSpace.x * normalize(inTri[vertIdx].worldTan) + tanSpace.y * normalize(inTri[vertIdx].worldBitan) + tanSpace.z * normalDir;
#else
        float3 furDir = normalDir; // no tangent frame in this ped shader: straight along the normal
#endif
        furDir = normalize(furDir) * furLength;
        furDir.z -= shapeTap.r * furLength;
        furDir += FurVertexNoise(inTri[vertIdx].texCoord0) * furLength * vecTap.a * 2.0;
        furDir *= maskTap.g;
        clipDir[vertIdx] = mul(float4(mul((float3x3)worldMtx, furDir) * invScaleSq, 0.0), worldViewProjMtx);
        rimFresnel[vertIdx] = pow(saturate(1.0 - abs(dot(normalDir, camAxis))), max(maskTap.b * 50.0, 0.01));
    }

    uint layerCount = clamp(flagBits & 3u, 1u, 3u);
    uint stepCount = (layerCount == 1u) ? 3u : ((layerCount == 2u) ? 6u : 12u);
    for (uint stepIdx = 0; stepIdx <= stepCount; ++stepIdx) {
        float3 factorVal = (stepIdx == stepCount) ? float3(1.0, 0.0, 0.0) : ((layerCount == 1u) ? kFurCorners[min(stepIdx, 2u)] : kFurFactors[min(stepIdx, 11u)]);
        FurGsOutput finVert = FurBlend(inTri, factorVal);
        finVert.furData = float2(0.0, rimFresnel[0] * factorVal.x + rimFresnel[1] * factorVal.y + rimFresnel[2] * factorVal.z);
        outStream.Append(finVert);
        finVert.svPosition += clipDir[0] * factorVal.x + clipDir[1] * factorVal.y + clipDir[2] * factorVal.z;
        finVert.furData.x = 1.0;
        outStream.Append(finVert);
    }
    outStream.RestartStrip();
}
)HLSL";

} // namespace gtav_vtoon

// Pixel shader piece (lilToon OVERRIDE_FUR), spliced into kVToonPedGBufferHlsl by vtoon_shaders_hlsl.hpp
#define VTOON_FUR_PS_HLSL \
R"HLSL(
#ifdef VTOON_FUR
Texture2DArray vtoonFurTex : register(t23);
#ifdef VTOON_PED_STD
#define VTOON_FUR_SAMP vtoonBump2ndSamp
#else
SamplerState vtoonFurSamp : register(s14);
#define VTOON_FUR_SAMP vtoonFurSamp
#endif

// false = the fin pixel is cut by the noise; otherwise applies lilToon's fur AO and rim to the G-buffer albedo
// (gamma-2 encoded like the overlay reads it). Base triangles (furLayer -2) pass untouched.
bool VToonFurPixel(float2 atlasUv, float2 furData, float texAlpha, inout float3 albedoGamma) {
    float2 uvDx = ddx(atlasUv);
    float2 uvDy = ddy(atlasUv);
    float layerWidth = fwidth(furData.x);
    if (furData.x < -1.5) return true;
    uint mapW, mapH, mapSlices;
    vtoonFurTex.GetDimensions(mapW, mapH, mapSlices);
    int2 regionTexel = int2(saturate(atlasUv) * float2(max(mapW, 1u) - 1u, max(mapH, 1u) - 1u) + 0.5);
    float4 regionTap = vtoonFurTex.Load(int4(regionTexel, 0, 0));
    float4 shapeTap = vtoonFurTex.Load(int4(regionTexel, 1, 0));
    float4 maskTap = vtoonFurTex.Load(int4(regionTexel, 3, 0));
    float2 noiseTiling = exp2(regionTap.ga * 13.0);
    float noiseVal = vtoonFurTex.SampleGrad(VTOON_FUR_SAMP, float3(atlasUv * noiseTiling, round(regionTap.r * 255.0)),
                                            uvDx * noiseTiling, uvDy * noiseTiling).r;
    float furLayer = saturate(furData.x);
    float rootOffset = -shapeTap.b;
    float layerShift = furLayer - furLayer * rootOffset + rootOffset;
    float layerAbs = abs(layerShift);
    bool isCutout = ((uint)round(shapeTap.a * 255.0) & 4u) != 0u;
    float furAlpha = isCutout ? saturate(noiseVal - layerShift * layerAbs * layerAbs * layerAbs + 0.25)
                              : saturate(noiseVal - layerShift * layerAbs * layerAbs);
    furAlpha *= maskTap.r * texAlpha;
    if ((isCutout ? saturate(furAlpha * 5.0 - 2.0) : furAlpha) < 0.5) return false;
    float aoAmount = isCutout ? shapeTap.g * saturate(1.0 - layerWidth) : shapeTap.g;
    float aoScale = isCutout ? furLayer * aoAmount * 2.0 + 1.0 - aoAmount
                             : saturate(1.0 - noiseVal + noiseVal * furLayer) * aoAmount * 1.25 + 1.0 - aoAmount;
    albedoGamma = sqrt(max(albedoGamma * albedoGamma * aoScale + furLayer * furData.y * maskTap.a, 0.0));
    return true;
}
#endif
)HLSL"
