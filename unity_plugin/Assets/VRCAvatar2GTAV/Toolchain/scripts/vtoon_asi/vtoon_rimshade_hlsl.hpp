/*
 * vtoon_rimshade_hlsl.hpp
 * =======================
 * lilToon Rim Shade (`lilGetRimShade` in lil_common_frag.hlsl). One string literal piece #included at the
 * start of kVToonCoreEvalHlsl (no include guard on purpose). It darkens the lit colour towards the
 * silhouette with a fresnel term, after lighting and before rim light and other additive terms.
 * Inputs: ini keys rim_shade_color / rim_shade_border / rim_shade_blur / rim_shade_fresnel, written by
 * common_tools/vtoon_rimshade.py. Generic: no per-avatar values.
 */
R"HLSL(
// shadeColor: rgb = _RimShadeColor (linear), w = its alpha (0 = off)
// shadeParams: x = _RimShadeBorder, y = _RimShadeBlur, z = _RimShadeFresnelPower
float3 ApplyLilRimShade(float3 litColor, float3 worldNorm, float3 viewVec, float4 shadeColor, float4 shadeParams) {
    if (shadeColor.w <= 0.001) return litColor;
    float fresnelVal = pow(max(saturate(1.0 - abs(dot(worldNorm, viewVec))), 1e-5), max(shadeParams.z, 0.01));
    float halfBlur = max(shadeParams.y * 0.5, 0.002);
    float shadeAmount = smoothstep(shadeParams.x - halfBlur, shadeParams.x + halfBlur, fresnelVal) * saturate(shadeColor.w);
    return lerp(litColor, litColor * shadeColor.rgb, shadeAmount);
}
)HLSL"
