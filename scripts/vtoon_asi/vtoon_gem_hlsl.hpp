/*
 * vtoon_gem_hlsl.hpp
 * ==================
 * lilToon Gem (`lts_gem` / `ltsmulti_gem`, lil_pass_forward_gem.hlsl). One string literal piece #included in
 * kVToonCoreEvalHlsl (no include guard on purpose). lilToon draws a gem as albedo * nv * 0.75 times a REFRACTION of
 * the background (a GrabPass, with chromatic aberration and `_GemEnvContrast`), plus an environment reflection with
 * Fresnel and, on back faces, facet "particles". GTA V gives this pass neither a scene copy nor a reflection probe,
 * so the refracted background is stood in for by the scene's own light (ambient + a share of the sun), the
 * reflection by a sky-to-ground gradient along the reflected view, and the facets are added at a reduced strength
 * on every face (the pass does not know which face it draws), and the reflection is tinted with the gem colour (lilToon does so on back faces). Inputs: ini keys gem_*, written by
 * common_tools/vtoon_gem.py; packed in the reserved fields reflectionToon.w (contrast, 0 = not a gem) and
 * reflectionApply.yzw (particle loop, chromatic aberration, particle strength). Generic: no per-avatar values.
 */
R"HLSL(
// gemContrast: _GemEnvContrast (0 = the material is not a gem); gemParams: x = _GemParticleLoop, y = _GemChromaticAberration, z = _GemParticleColor strength
float3 ApplyLilGem(float3 litColor, float3 albedo, float3 worldNorm, float3 viewVec, float3 ambientColor, float3 lightColor,
                   float gemContrast, float3 gemParams) {
    if (gemContrast < 0.999) return litColor;
    float contrast = max(gemContrast, 1.0);
    float invContrast = saturate(1.0 / contrast);
    float nv = saturate(abs(dot(worldNorm, viewVec)));

    // the background seen through the stone, stood in for by the light of the scene
    float3 backdrop = saturate(ambientColor + lightColor * 0.35);
    float3 refractColor = pow(max(backdrop, 1e-5), float3(contrast, contrast, contrast)) * contrast;
    refractColor = lerp(float3(1.0, 1.0, 1.0) * dot(refractColor, float3(0.3333, 0.3333, 0.3333)), refractColor, invContrast);
    float3 body = albedo * nv * 0.75 * refractColor;

    // environment: lighter towards the sky (GTA V is Z-up), split per channel by the chromatic aberration
    float3 reflDir = reflect(-viewVec, worldNorm);
    float skyMix = saturate(reflDir.z * 0.5 + 0.5);
    float3 envBase = lerp(ambientColor * 0.6, ambientColor + lightColor * 0.5, skyMix);
    float spread = gemParams.y * (1.0 - nv) * 0.25;
    float3 envColor = saturate(envBase * float3(1.0 - spread, 1.0, 1.0 + spread));
    envColor = pow(max(envColor, 1e-5), float3(contrast, contrast, contrast)) * contrast;
    envColor = lerp(float3(1.0, 1.0, 1.0) * dot(envColor, float3(0.3333, 0.3333, 0.3333)), envColor, invContrast);
    // lilToon tints the reflection seen from inside the stone (back faces) with the colour of the gem; this pass cannot tell
    // the faces apart, so the reflection takes most of that colour (brightest channel normalised, else it washes out to white)
    float3 gemHue = albedo / max(max(albedo.r, max(albedo.g, albedo.b)), 0.05);
    envColor *= lerp(float3(1.0, 1.0, 1.0), gemHue, 0.75);

    // facets: the stripes of nv along three view axes line up into small cells that glint as the stone turns
    float loopVal = max(gemParams.x, 0.01);
    float nv1 = abs(dot(worldNorm, viewVec));
    float nv2 = abs(dot(worldNorm, viewVec.yzx));
    float nv3 = abs(dot(worldNorm, viewVec.zxy));
    float particle = step(0.5, frac(nv1 * loopVal)) * step(0.5, frac(nv2 * loopVal)) * step(0.5, frac(nv3 * loopVal));
    float glint = 1.0 + particle * min(gemParams.z, 8.0) * 0.25;

    float fresnelVal = lerp(0.04, 1.0, pow(max(saturate(1.0 - nv), 1e-5), 5.0));
    float3 gemColor = body + (fresnelVal + 0.5) * 0.5 * glint * envColor;
    // GTA V HDR guard, as in the other pieces
    return min(gemColor, float3(4.0, 4.0, 4.0));
}
)HLSL"
