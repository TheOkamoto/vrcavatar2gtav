/*
 * vtoon_feature_mask_hlsl.hpp
 * ===========================
 * Per-pixel lilToon feature masks for VToon. One string literal piece #included right after the vtoonLutTex /
 * vtoonLinearSamp declarations of the forward ped shader and of the deferred overlay (no include guard on purpose).
 * The LUT PNG is 512 px wide (classic), 1024 px (2-strip: classic LUT + feature mask), or 1536 px (3-strip:
 * classic LUT + feature mask + _GlitterColorTex RGBA), written by common_tools/vtoon_feature_mask_lut.py:
 *   Strip 2: R = _MetallicGlossMap, G = _MatCap2ndBlendMask (0 = material without MatCap 2nd), B = _ReflectionColorTex,
 *            A = _SmoothnessTex.
 *   Strip 3: RGBA = _GlitterColorTex (sRGB RGB + alpha; 1,1,1,1 where material has no _GlitterColorTex).
 * Generic: no per-avatar values.
 */
R"HLSL(
float4 SampleVToonLut(float2 atlasUv, out float4 featureMask, out float4 glitterMask) {
    float lutW, lutH;
    vtoonLutTex.GetDimensions(lutW, lutH);
    if (lutW > lutH * 2.5) {
        // 3-strip layout: [classic LUT | feature mask | _GlitterColorTex]
        float thirdW = 1.0 / 3.0;
        float2 lutUv = float2(clamp(atlasUv.x * thirdW, 0.5 / lutW, thirdW - 0.5 / lutW), atlasUv.y);
        featureMask = vtoonLutTex.SampleLevel(vtoonLinearSamp, lutUv + float2(thirdW, 0.0), 0);
        glitterMask = vtoonLutTex.SampleLevel(vtoonLinearSamp, lutUv + float2(thirdW * 2.0, 0.0), 0);
        return vtoonLutTex.SampleLevel(vtoonLinearSamp, lutUv, 0);
    }
    bool hasMaskHalf = (lutW > lutH * 1.5);
    // Keep bilinear taps inside each half so the classic LUT never blends with the mask half
    float2 lutUv = hasMaskHalf ? float2(clamp(atlasUv.x * 0.5, 0.5 / lutW, 0.5 - 0.5 / lutW), atlasUv.y) : atlasUv;
    float4 maskTap = vtoonLutTex.SampleLevel(vtoonLinearSamp, lutUv + float2(0.5, 0.0), 0);
    featureMask = hasMaskHalf ? maskTap : float4(1.0, 1.0, 1.0, 1.0);
    glitterMask = float4(1.0, 1.0, 1.0, 1.0);
    return vtoonLutTex.SampleLevel(vtoonLinearSamp, lutUv, 0);
}

float4 SampleVToonLut(float2 atlasUv, out float4 featureMask) {
    float4 unusedGlitter;
    return SampleVToonLut(atlasUv, featureMask, unusedGlitter);
}

// lilToon multiplies these properties by their mask textures per pixel
void ApplyVToonFeatureMask(inout VToonMaterialData matSlot, float4 featureMask, float4 glitterMask) {
    matSlot.reflectionParams.y *= featureMask.r;      // _Metallic * _MetallicGlossMap.r
    matSlot.matcap2ndColor.w *= featureMask.g;        // MatCap 2nd strength * _MatCap2ndBlendMask.r
    matSlot.reflectionColor.rgb *= featureMask.b;     // _ReflectionColor * _ReflectionColorTex (luminance)
    matSlot.reflectionParams.x *= featureMask.a;      // _Smoothness * _SmoothnessTex.r
    // lilToon multiplies _GlitterColor by _GlitterColorTex per pixel (sRGB RGB -> linear, straight alpha)
    matSlot.glitterColor.rgb *= pow(max(glitterMask.rgb, 0.0), 2.2) * glitterMask.a;
}
)HLSL"
