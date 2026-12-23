// Main Normal Map (t1, space3) and lilToon Normal Map 2nd (t2, space3) sampled from
// immutable RGBA8 mip-chained ByteAddressBuffers so Enhanced never replaces the game's
// bindless descriptor heaps. Matches Legacy vtoon_shaders_hlsl.hpp and vtoon_bump2nd_hlsl.hpp.
ByteAddressBuffer mainNormalBuf : register(t1, space3);
ByteAddressBuffer bump2ndBuf : register(t2, space3);

float4 ReadPackedRgba(ByteAddressBuffer srcBuf, uint pixelIndex) {
    uint packedVal = srcBuf.Load(pixelIndex * 4u);
    return float4(uint4(packedVal, packedVal >> 8u, packedVal >> 16u, packedVal >> 24u) & 255u) * (1.0 / 255.0);
}

uint MipLevelOffset(uint widthVal, uint heightVal, uint mipIndex) {
    uint pixelOffset = 0u;
    uint curWidth = widthVal;
    uint curHeight = heightVal;
    [loop] for (uint stepIdx = 0u; stepIdx < mipIndex; ++stepIdx) {
        pixelOffset += curWidth * curHeight;
        curWidth = max(curWidth >> 1u, 1u);
        curHeight = max(curHeight >> 1u, 1u);
    }
    return pixelOffset;
}

float4 SampleMipBilinear(ByteAddressBuffer srcBuf, uint baseOffset, uint widthVal, uint heightVal, float2 texUv, bool wrapMode) {
    float2 coordUv = wrapMode ? frac(texUv) : saturate(texUv);
    float2 maxDim = float2((float)widthVal, (float)heightVal);
    float2 texPos = coordUv * maxDim - 0.5;
    int2 coordLow = int2(floor(texPos));
    int2 coordHigh = coordLow + 1;
    if (wrapMode) {
        int dimWid = max((int)widthVal, 1);
        int dimHei = max((int)heightVal, 1);
        coordLow = int2(((coordLow.x % dimWid) + dimWid) % dimWid, ((coordLow.y % dimHei) + dimHei) % dimHei);
        coordHigh = int2(((coordHigh.x % dimWid) + dimWid) % dimWid, ((coordHigh.y % dimHei) + dimHei) % dimHei);
    } else {
        coordLow = clamp(coordLow, int2(0, 0), int2(max((int)widthVal, 1) - 1, max((int)heightVal, 1) - 1));
        coordHigh = clamp(coordHigh, int2(0, 0), int2(max((int)widthVal, 1) - 1, max((int)heightVal, 1) - 1));
    }
    float2 fracMix = frac(texPos);
    uint rowLow = baseOffset + (uint)coordLow.y * widthVal;
    uint rowHigh = baseOffset + (uint)coordHigh.y * widthVal;
    float4 tap00 = ReadPackedRgba(srcBuf, rowLow + (uint)coordLow.x);
    float4 tap10 = ReadPackedRgba(srcBuf, rowLow + (uint)coordHigh.x);
    float4 tap01 = ReadPackedRgba(srcBuf, rowHigh + (uint)coordLow.x);
    float4 tap11 = ReadPackedRgba(srcBuf, rowHigh + (uint)coordHigh.x);
    return lerp(lerp(tap00, tap10, fracMix.x), lerp(tap01, tap11, fracMix.x), fracMix.y);
}

float4 SampleTrilinearBuffer(
    ByteAddressBuffer srcBuf,
    uint headerOffset,
    uint widthVal,
    uint heightVal,
    uint mipCount,
    float2 texUv,
    float2 derivX,
    float2 derivY,
    bool wrapMode
) {
    float2 scaleDim = float2((float)widthVal, (float)heightVal);
    float2 scaledDx = derivX * scaleDim;
    float2 scaledDy = derivY * scaleDim;
    float maxGradSq = max(dot(scaledDx, scaledDx), dot(scaledDy, scaledDy));
    float maxLod = (float)(max(mipCount, 1u) - 1u);
    float lodVal = clamp(0.5 * log2(max(maxGradSq, 1e-12)), 0.0, maxLod);
    uint mipLow = (uint)floor(lodVal);
    uint mipHigh = min(mipLow + 1u, max(mipCount, 1u) - 1u);
    float lodMix = frac(lodVal);
    uint widthLow = max(widthVal >> mipLow, 1u);
    uint heightLow = max(heightVal >> mipLow, 1u);
    uint offLow = headerOffset + MipLevelOffset(widthVal, heightVal, mipLow);
    float4 sampleLow = SampleMipBilinear(srcBuf, offLow, widthLow, heightLow, texUv, wrapMode);
    if (mipHigh == mipLow || lodMix <= 0.001) return sampleLow;
    uint widthHigh = max(widthVal >> mipHigh, 1u);
    uint heightHigh = max(heightVal >> mipHigh, 1u);
    uint offHigh = headerOffset + MipLevelOffset(widthVal, heightVal, mipHigh);
    float4 sampleHigh = SampleMipBilinear(srcBuf, offHigh, widthHigh, heightHigh, texUv, wrapMode);
    return lerp(sampleLow, sampleHigh, lodMix);
}

// 0xFFFFFFFF: this avatar has no bank here (a file from a build with fewer avatars, or a single-avatar file asked for another one),
// and the callers return no detail instead of borrowing the first avatar's map.
static const uint kNoBank = 0xFFFFFFFFu;
uint VToonBankBaseWord(ByteAddressBuffer srcBuf, uint charBank) {
    if (srcBuf.Load(0u) != 0x32434D56u) return (charBank == 0u) ? 0u : kNoBank;
    uint count = srcBuf.Load(4u);
    if (charBank >= count) return kNoBank;
    return srcBuf.Load((4u + charBank) * 4u);
}

float2 VToonMainNormalXyBank(float2 atlasUv, float4 atlasDeriv, uint charBank) {
    uint baseWord = VToonBankBaseWord(mainNormalBuf, charBank);
    if (baseWord == kNoBank) return float2(0.0, 0.0);
    uint widthVal = mainNormalBuf.Load((baseWord + 0u) * 4u);
    uint heightVal = mainNormalBuf.Load((baseWord + 1u) * 4u);
    uint mipCount = mainNormalBuf.Load((baseWord + 2u) * 4u);
    if (widthVal < 4u || heightVal < 4u || mipCount == 0u) return float2(0.0, 0.0);
    float4 normalTap = SampleTrilinearBuffer(
        mainNormalBuf, baseWord + 4u, widthVal, heightVal, mipCount, atlasUv, atlasDeriv.xy, atlasDeriv.zw, false);
    return normalTap.xy * 2.0 - 1.0;
}

float2 VToonMainNormalXy(float2 atlasUv, float4 atlasDeriv) {
    return VToonMainNormalXyBank(atlasUv, atlasDeriv, 0u);
}

float2 VToonBump2ndXyBank(float2 atlasUv, float4 atlasDeriv, uint charBank) {
    uint baseWord = VToonBankBaseWord(bump2ndBuf, charBank);
    if (baseWord == kNoBank) return float2(0.0, 0.0);
    uint sliceSize = bump2ndBuf.Load((baseWord + 0u) * 4u);
    uint sliceCount = bump2ndBuf.Load((baseWord + 1u) * 4u);
    uint mipCount = bump2ndBuf.Load((baseWord + 2u) * 4u);
    if (sliceSize < 4u || sliceCount < 2u || mipCount == 0u) return float2(0.0, 0.0);
    uint slicePixels = bump2ndBuf.Load((baseWord + 3u) * 4u);
    int2 regionTexel = clamp(
        int2(saturate(atlasUv) * (float)(sliceSize - 1u) + 0.5),
        int2(0, 0), int2((int)sliceSize - 1, (int)sliceSize - 1));
    uint regionIndex = baseWord + 4u + (uint)regionTexel.y * sliceSize + (uint)regionTexel.x;
    float4 regionTap = ReadPackedRgba(bump2ndBuf, regionIndex);
    float sliceFloat = round(regionTap.r * 255.0);
    if (sliceFloat < 0.5 || sliceFloat >= (float)sliceCount) return float2(0.0, 0.0);
    uint sliceIndex = (uint)sliceFloat;
    float2 detailTiling = exp2(regionTap.ga * 13.0);
    float2 detailUv = atlasUv * detailTiling;
    uint sliceBase = baseWord + 4u + sliceIndex * slicePixels;
    float4 detailTap = SampleTrilinearBuffer(
        bump2ndBuf, sliceBase, sliceSize, sliceSize, mipCount,
        detailUv, atlasDeriv.xy * detailTiling, atlasDeriv.zw * detailTiling, true);
    return (detailTap.xy * 2.0 - 1.0) * (regionTap.b * 2.0);
}

float2 VToonBump2ndXy(float2 atlasUv, float4 atlasDeriv) {
    return VToonBump2ndXyBank(atlasUv, atlasDeriv, 0u);
}

float3 ApplyVToonNormalMapsBank(
    float3 surfNormal,
    float3 worldTan,
    float3 worldBitan,
    float2 atlasUv,
    float4 atlasDeriv,
    float mainBumpScale,
    uint bumpMode,
    uint charBank
) {
    bool useMain = (bumpMode & 1u) != 0u && mainBumpScale > 0.01;
    bool useDetail = (bumpMode & 2u) != 0u;
    if (!useMain && !useDetail) return surfNormal;
    if (!all(isfinite(worldTan)) || !all(isfinite(worldBitan))) return surfNormal;
    float tanLenSq = dot(worldTan, worldTan);
    float bitanLenSq = dot(worldBitan, worldBitan);
    if (tanLenSq < 1e-5 || bitanLenSq < 1e-5) return surfNormal;
    float2 mainXy = useMain ? VToonMainNormalXyBank(atlasUv, atlasDeriv, charBank) * clamp(mainBumpScale, 0.0, 1.5) : float2(0.0, 0.0);
    float2 detailXy = useDetail ? VToonBump2ndXyBank(atlasUv, atlasDeriv, charBank) : float2(0.0, 0.0);
    float2 bumpXy = mainXy + detailXy;
    if (dot(bumpXy, bumpXy) <= 1e-6) return surfNormal;
    float bumpZ = sqrt(max(1.0 - saturate(dot(bumpXy, bumpXy)), 0.01));
    float3 perturbedNorm = surfNormal * bumpZ + worldTan * bumpXy.x + worldBitan * bumpXy.y;
    return (dot(perturbedNorm, perturbedNorm) > 0.05) ? normalize(perturbedNorm) : surfNormal;
}

float3 ApplyVToonNormalMaps(
    float3 surfNormal,
    float3 worldTan,
    float3 worldBitan,
    float2 atlasUv,
    float4 atlasDeriv,
    float mainBumpScale,
    uint bumpMode
) {
    return ApplyVToonNormalMapsBank(surfNormal, worldTan, worldBitan, atlasUv, atlasDeriv, mainBumpScale, bumpMode, 0u);
}
