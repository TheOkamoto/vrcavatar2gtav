/*
 * vtoon_bump2nd_hlsl.hpp
 * ======================
 * lilToon Normal Map 2nd (tiled detail normal) for the VToon G-buffer shader. One string literal piece #included
 * inside kVToonPedGBufferHlsl under VTOON_PED_STD (no include guard on purpose).
 * vtoonBump2ndTex (t22) is the Texture2DArray written by common_tools/vtoon_bump2nd.py and loaded by vtoon_bump2nd.hpp:
 *   slice 0  = region map in atlas UV: R = detail slice (0 = none), G / A = log2(atlas tiling u / v) / 13,
 *              B = _Bump2ndScale * _Bump2ndScaleMask / 2
 *   slice 1+ = detail normal maps (Unity convention, like the atlas normal), sampled with mips and wrap (s14).
 * A character without Normal Map 2nd binds no texture: Load returns 0 and nothing changes.
 * lilToon blends the 2nd normal by adding its xy to the main normal (lilBlendNormal), done by the caller.
 */
R"HLSL(
Texture2DArray vtoonBump2ndTex : register(t22);
SamplerState vtoonBump2ndSamp : register(s14);

float2 VToonBump2ndXy(float2 atlasUv) {
    uint mapW, mapH, mapSlices;
    vtoonBump2ndTex.GetDimensions(mapW, mapH, mapSlices);
    int2 regionTexel = int2(saturate(atlasUv) * float2(max(mapW, 1u) - 1u, max(mapH, 1u) - 1u) + 0.5);
    float4 regionTap = vtoonBump2ndTex.Load(int4(regionTexel, 0, 0));
    float sliceIdx = round(regionTap.r * 255.0);
    float2 detailTiling = exp2(regionTap.ga * 13.0);
    float2 detailUv = atlasUv * detailTiling;
    // Gradients scaled by the region's tiling: no mip spike where neighbouring regions have another tiling
    float4 detailTap = vtoonBump2ndTex.SampleGrad(vtoonBump2ndSamp, float3(detailUv, sliceIdx),
                                                  ddx(atlasUv) * detailTiling, ddy(atlasUv) * detailTiling);
    bool hasDetail = (sliceIdx > 0.5) && (sliceIdx < (float)mapSlices);
    return hasDetail ? (detailTap.xy * 2.0 - 1.0) * (regionTap.b * 2.0) : float2(0.0, 0.0);
}
)HLSL"
