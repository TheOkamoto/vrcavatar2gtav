/*
 * vtoon_feature_mask_hlsl.hpp
 * ===========================
 * Per-pixel lilToon feature masks for VToon. One string literal piece #included right after the vtoonLutTex /
 * vtoonLinearSamp declarations of the forward ped shader and of the deferred overlay (no include guard on purpose).
 * The LUT PNG is 512 px wide (classic) or twice as wide when any material has a feature mask: classic LUT on the
 * left, mask half on the right, written by common_tools/vtoon_feature_mask_lut.py:
 *   R = _MetallicGlossMap, G = _MatCap2ndBlendMask (0 = material without MatCap 2nd), B = _ReflectionColorTex,
 *   A = _SmoothnessTex. Generic: no per-avatar values.
 */
R"HLSL(
float4 SampleVToonLut(float2 atlasUv, out float4 featureMask) {
    float lutW, lutH;
    vtoonLutTex.GetDimensions(lutW, lutH);
    bool hasMaskHalf = (lutW > lutH * 1.5);
    // Keep bilinear taps inside each half so the classic LUT never blends with the mask half
    float2 lutUv = hasMaskHalf ? float2(clamp(atlasUv.x * 0.5, 0.5 / lutW, 0.5 - 0.5 / lutW), atlasUv.y) : atlasUv;
    float4 maskTap = vtoonLutTex.SampleLevel(vtoonLinearSamp, lutUv + float2(0.5, 0.0), 0);
    featureMask = hasMaskHalf ? maskTap : float4(1.0, 1.0, 1.0, 1.0);
    return vtoonLutTex.SampleLevel(vtoonLinearSamp, lutUv, 0);
}

// lilToon multiplies these properties by their mask textures per pixel
void ApplyVToonFeatureMask(inout VToonMaterialData matSlot, float4 featureMask) {
    matSlot.reflectionParams.y *= featureMask.r;      // _Metallic * _MetallicGlossMap.r
    matSlot.matcap2ndColor.w *= featureMask.g;        // MatCap 2nd strength * _MatCap2ndBlendMask.r
    matSlot.reflectionColor.rgb *= featureMask.b;     // _ReflectionColor * _ReflectionColorTex (luminance)
    matSlot.reflectionParams.x *= featureMask.a;      // _Smoothness * _SmoothnessTex.r
}
)HLSL"
