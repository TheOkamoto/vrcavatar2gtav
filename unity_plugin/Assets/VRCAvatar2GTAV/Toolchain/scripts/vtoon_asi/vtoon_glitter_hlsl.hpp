/*
 * vtoon_glitter_hlsl.hpp
 * ======================
 * lilToon Glitter (`lilCalcGlitter` / `lilVoronoi` / `lilHashRGB4` in lil_common_functions*.hlsl and `lilGlitter` in
 * lil_common_frag.hlsl). One string literal piece #included in kVToonCoreEvalHlsl (no include guard on purpose).
 * Voronoi cells over the atlas UV times the per-region tiling (common_tools/vtoon_glitter.py), each cell a random facet
 * that sparkles when the view direction lines up with it. Inputs: ini keys glitter_*. The UV derivatives come from the
 * caller (taken before any discard), zero where the UV jumps to another region or the background.
 * Generic: no per-avatar values. Not supported: colour / shape textures, scale randomize, backface mask, animation.
 */
R"HLSL(
// lilHashRGB4 + lilVoronoi: nearest of the 4 cell points around cellPos; xyz = its random values, w = squared distance
float4 VToonGlitterVoronoi(float2 cellPos) {
    const uint3 hashMul = uint3(1597334677u, 3812015801u, 2912667907u);
    uint2 cellIdx = (uint2)cellPos;
    uint4 hashIn = uint4(cellIdx.x, cellIdx.y, cellIdx.x + 1u, cellIdx.y + 1u) * uint4(hashMul.x, hashMul.y, hashMul.x, hashMul.y);
    const float hashNorm = 1.0 / 4294967295.0;
    float3 noiseA = float3((hashIn.x ^ hashIn.y) * hashMul) * hashNorm;
    float3 noiseB = float3((hashIn.z ^ hashIn.y) * hashMul) * hashNorm;
    float3 noiseC = float3((hashIn.x ^ hashIn.w) * hashMul) * hashNorm;
    float3 noiseD = float3((hashIn.z ^ hashIn.w) * hashMul) * hashNorm;
    float4 fracPos = frac(cellPos).xyxy + float4(0.5, 0.5, -0.5, -0.5);
    float2 diffA = fracPos.xy - noiseA.xy;
    float2 diffB = fracPos.zy - noiseB.xy;
    float2 diffC = fracPos.xw - noiseC.xy;
    float2 diffD = fracPos.zw - noiseD.xy;
    float4 dist4 = float4(dot(diffA, diffA), dot(diffB, diffB), dot(diffC, diffC), dot(diffD, diffD));
    float4 nearA = dist4.x < dist4.y ? float4(noiseA, dist4.x) : float4(noiseB, dist4.y);
    float4 nearB = dist4.z < dist4.w ? float4(noiseC, dist4.z) : float4(noiseD, dist4.w);
    return nearA.w < nearB.w ? nearA : nearB;
}

// glColor: rgb = _GlitterColor (linear HDR), w = its alpha (0 = off)
// glParams1: xy = cell tiling in atlas UV, z = particle size, w = contrast (_GlitterParams1)
// glParams2: x = _GlitterShadowMask, y = angle, z = light direction, w = random colour (_GlitterParams2.yzw)
// glExtra: x = _GlitterSensitivity, y = _GlitterPostContrast, z = _GlitterMainStrength, w = _GlitterEnableLighting
// uvDeriv: xy = ddx(atlasUv), zw = ddy(atlasUv)
float3 ApplyLilGlitter(float3 litColor, float3 albedo, float3 worldNorm, float3 viewVec, float3 sunDir, float3 lightColor,
                       float shadowMix, float2 atlasUv, float4 uvDeriv, float4 glColor, float4 glParams1, float4 glParams2,
                       float4 glExtra) {
    if (glColor.w <= 0.001 || glParams1.x <= 0.0 || glParams1.y <= 0.0) return litColor;
    // lilToon GLITTER_MIPMAP: merge cells where several fall in one pixel
    float2 cellPos = atlasUv * glParams1.xy;
    float2 cellWidth = abs(uvDeriv.xy * glParams1.xy) + abs(uvDeriv.zw * glParams1.xy);
    float mipJitter = frac(sin(dot(floor(cellPos / floor(cellWidth + 3.0)), float2(12.9898, 78.233))) * 46203.4357) + 0.5;
    float2 mipMerge = floor(cellWidth + mipJitter * 0.5);
    float2 mipStep = max(mipMerge, 1.0);
    cellPos = cellPos / mipStep + glParams1.xy * mipMerge;
    float4 nearCell = VToonGlitterVoronoi(cellPos);

    // Facet normal of the cell against the view direction
    float3 facetNorm = normalize(abs(frac(nearCell.xyz * 14.274) * 2.0 - 1.0) * 2.0 - 1.0);
    float sparkle = abs(frac(dot(facetNorm, viewVec) * glExtra.x + glExtra.x) - 0.5) * 4.0 - 1.0;
    sparkle = saturate(1.0 - (sparkle * glParams1.w + glParams1.w));
    sparkle = pow(sparkle, max(glExtra.y, 0.001));
    // Round particle with a one-pixel soft edge (GLITTER_ANTIALIAS; fwidth of the squared distance from the cell width)
    float2 posWidth = cellWidth / mipStep;
    float distWidth = max(2.0 * sqrt(nearCell.w) * max(posWidth.x, posWidth.y), 1e-4);
    sparkle *= saturate((glParams1.z - nearCell.w) / distWidth);
    // Angle: towards the half vector of view and light
    float3 halfDir = normalize(viewVec + sunDir * glParams2.z);
    float nDotH = saturate(dot(worldNorm, halfDir));
    sparkle = saturate(sparkle * saturate(nDotH * glParams2.y + 1.0 - glParams2.y));
    float3 sparkleRgb = sparkle - sparkle * frac(nearCell.xyz * 278.436) * glParams2.w;

    float4 glitterCol = float4(glColor.rgb * sparkleRgb, glColor.w);
    glitterCol.rgb = lerp(glitterCol.rgb, glitterCol.rgb * albedo, saturate(glExtra.z));
    glitterCol.a = lerp(glitterCol.a, glitterCol.a * saturate(shadowMix), saturate(glParams2.x));
    glitterCol.rgb = lerp(glitterCol.rgb, glitterCol.rgb * lightColor, saturate(glExtra.w));
    // Unity shows an HDR sparkle clipped to white on its LDR target; here it stops at twice a lit white surface
    float lightLum = max(dot(lightColor, float3(0.2126, 0.7152, 0.0722)), 1e-3);
    return litColor + min(glitterCol.rgb * glitterCol.a, float3(lightLum, lightLum, lightLum) * 2.0);
}
)HLSL"
