// lilToon Fur, pixel side (lil_common_frag.hlsl OVERRIDE_FUR): the fin pixel is cut by the tiled noise, and the fur AO and rim go into the
// albedo of the G-buffer. Needs vtoon_fur_data.hlsli. `furData` is what the geometry shader wrote (x = furLayer 0 root .. 1 tip, y = rim
// fresnel). Returns false when the noise cuts the pixel; otherwise `albedoGamma` (gamma-2 encoded, like the G-buffer reads it) is updated.
bool VToonFurPixel(uint bankOffset, uint sliceCount, float2 atlasUv, float2 furData, float texAlpha, inout float3 albedoGamma) {
    const float4 regionTap = FurMapTap(bankOffset, 0u, atlasUv);
    const float4 shapeTap = FurMapTap(bankOffset, 1u, atlasUv);
    const float4 maskTap = FurMapTap(bankOffset, 3u, atlasUv);
    const float layerWidth = fwidth(furData.x);
    const float2 noiseTiling = exp2(regionTap.ga * 13.0);
    const float noiseVal = FurNoise(bankOffset, clamp(uint(round(regionTap.r * 255.0)), 4u, sliceCount - 1u), atlasUv * noiseTiling); // the region map holds the absolute slice index; the file is data, so the read is kept inside the bank
    const float furLayer = saturate(furData.x);
    const float rootOffset = -shapeTap.b;
    const float layerShift = furLayer - furLayer * rootOffset + rootOffset;
    const float layerAbs = abs(layerShift);
    const bool isCutout = ((uint)round(shapeTap.a * 255.0) & 4u) != 0u;
    float furAlpha = isCutout ? saturate(noiseVal - layerShift * layerAbs * layerAbs * layerAbs + 0.25)
                              : saturate(noiseVal - layerShift * layerAbs * layerAbs);
    furAlpha *= maskTap.r * texAlpha;
    if ((isCutout ? saturate(furAlpha * 5.0 - 2.0) : furAlpha) < 0.5) return false;
    const float aoAmount = isCutout ? shapeTap.g * saturate(1.0 - layerWidth) : shapeTap.g;
    const float aoScale = isCutout ? furLayer * aoAmount * 2.0 + 1.0 - aoAmount
                                   : saturate(1.0 - noiseVal + noiseVal * furLayer) * aoAmount * 1.25 + 1.0 - aoAmount;
    albedoGamma = sqrt(max(albedoGamma * albedoGamma * aoScale + furLayer * furData.y * maskTap.a, 0.0));
    return true;
}
