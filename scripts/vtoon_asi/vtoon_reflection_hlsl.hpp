/*
 * vtoon_reflection_hlsl.hpp
 * =========================
 * lilToon Reflection (`lilReflection` / `lilCalcSpecular` in lil_common_frag.hlsl). One string literal piece
 * #included in kVToonCoreEvalHlsl (no include guard on purpose). Metallic darkening, GGX (or toon) specular
 * from the sun. GTA V gives no reflection probe to this pass and a uniform stand-in only greys the surface,
 * so the environment part (_ApplyReflection) is left to the generic VToon gloss. Inputs: ini keys
 * reflection_*, written by common_tools/vtoon_reflection.py. Generic: no per-avatar values.
 * _SmoothnessTex, _MetallicGlossMap and _ReflectionColorTex come per pixel through vtoon_feature_mask_hlsl.hpp.
 * Not supported: GSAA and anisotropy.
 */
R"HLSL(
float3 BlendLilColor(float3 dstCol, float3 srcCol, float3 srcAlpha, float blendMode) {
    float3 addCol = dstCol + srcCol;
    float3 mulCol = dstCol * srcCol;
    float3 outCol = blendMode < 0.5 ? srcCol : (blendMode < 1.5 ? addCol : (blendMode < 2.5 ? max(addCol - mulCol, dstCol) : mulCol));
    return lerp(dstCol, outCol, srcAlpha);
}

// reflColor: rgb = _ReflectionColor (linear HDR), w = its alpha (0 = off)
// reflParams: x = _Smoothness, y = _Metallic, z = _Reflectance, w = _ReflectionBlendMode
// reflToon: x = _SpecularToon, y = _SpecularBorder, z = _SpecularBlur
// reflApply: x = _ApplySpecular
float3 ApplyLilReflection(float3 litColor, float3 albedo, float3 worldNorm, float3 viewVec, float3 lightDir,
                          float3 lightColor, float shadowAtten,
                          float4 reflColor, float4 reflParams, float4 reflToon, float4 reflApply) {
    if (reflColor.w <= 0.001) return litColor;
    float smoothVal = saturate(reflParams.x);
    float perceptualRough = 1.0 - smoothVal;
    float roughVal = perceptualRough * perceptualRough;
    float metallicVal = saturate(reflParams.y);
    float3 outCol = litColor - metallicVal * litColor;
    float3 specF0 = lerp(float3(reflParams.z, reflParams.z, reflParams.z), albedo, metallicVal);

    if (reflApply.x > 0.5) {
        float3 halfVec = normalize(viewVec + lightDir);
        float dotNH = saturate(dot(worldNorm, halfVec));
        float3 specTerm;
        if (reflToon.x > 0.5) {
            float halfBlur = max(reflToon.z * 0.5, 0.002);
            float toonVal = smoothstep(reflToon.y - halfBlur, reflToon.y + halfBlur, pow(dotNH, 1.0 / max(roughVal, 0.002)));
            specTerm = float3(toonVal, toonVal, toonVal);
        } else {
            float dotNV = saturate(dot(worldNorm, viewVec));
            float dotNL = saturate(dot(worldNorm, lightDir));
            float dotLH = saturate(dot(lightDir, halfVec));
            float roughClamp = max(roughVal, 0.002);
            float lambdaV = dotNL * (dotNV * (1.0 - roughClamp) + roughClamp);
            float lambdaL = dotNV * (dotNL * (1.0 - roughClamp) + roughClamp);
            float roughSq = roughClamp * roughClamp;
            float denomVal = (dotNH * roughSq - dotNH) * dotNH + 1.0;
            float ggxVal = roughSq / (denomVal * denomVal + 1e-7);
            float specScalar = 0.5 / (lambdaV + lambdaL + 1e-5) * ggxVal * dotNL * saturate(shadowAtten);
            float fresnelPow = pow(1.0 - dotLH, 5.0);
            specTerm = specScalar * (specF0 + (1.0 - specF0) * fresnelPow);
        }
        // GTA V HDR guard: a sharp highlight may reach a few times the light, never an unbounded spike
        outCol = BlendLilColor(outCol, reflColor.rgb * lightColor, min(specTerm * reflColor.w, 4.0), reflParams.w);
    }
    return outCol;
}
)HLSL"
