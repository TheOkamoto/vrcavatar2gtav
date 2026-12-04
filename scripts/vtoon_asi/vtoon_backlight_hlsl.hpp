/*
 * vtoon_backlight_hlsl.hpp
 * ========================
 * lilToon Backlight (`lilBacklight` in lil_common_frag.hlsl). One string literal piece #included in
 * kVToonCoreEvalHlsl (no include guard on purpose). Adds a light-coloured contour where the sun comes
 * from behind the character, after Rim Shade. Inputs: ini keys backlight_color / backlight_border /
 * backlight_blur / backlight_directivity / backlight_view_strength / backlight_main_strength /
 * backlight_receive_shadow, written by common_tools/vtoon_backlight.py. Generic: no per-avatar values.
 * Not supported: _BacklightColorTex, _BacklightNormalStrength and _BacklightBackfaceMask.
 */
R"HLSL(
// backColor: rgb = _BacklightColor (linear HDR), w = its alpha (0 = off)
// backParams: x = _BacklightBorder, y = _BacklightBlur, z = _BacklightDirectivity, w = _BacklightViewStrength
// backExtra: x = _BacklightMainStrength, y = _BacklightReceiveShadow
float3 ApplyLilBacklight(float3 litColor, float3 worldNorm, float3 viewVec, float3 lightDir, float3 lightColor,
                         float3 albedo, float shadowAtten, float4 backColor, float4 backParams, float4 backExtra) {
    if (backColor.w <= 0.001) return litColor;
    float backFactor = pow(saturate(-dot(worldNorm, lightDir) * 0.5 + 0.5), max(backParams.z, 0.01));
    float backLn = dot(normalize(-viewVec * backParams.w + lightDir + float3(0.0, 0.0, 1e-5)), worldNorm) * 0.5 + 0.5;
    backLn *= lerp(1.0, saturate(shadowAtten), step(0.5, backExtra.y));
    float halfBlur = max(backParams.y * 0.5, 0.002);
    float backAmount = saturate(backFactor * smoothstep(backParams.x - halfBlur, backParams.x + halfBlur, backLn));
    float3 backTint = lerp(backColor.rgb, backColor.rgb * albedo, saturate(backExtra.x));
    // GTA V HDR guard: the contour may reach a few times the light, never an unbounded spike
    float3 backAdd = min(backAmount * backColor.w * backTint * lightColor, lightColor * 2.0);
    return litColor + backAdd;
}
)HLSL"
