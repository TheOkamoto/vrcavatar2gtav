/*
 * vtoon_matcap2nd_hlsl.hpp
 * ========================
 * lilToon MatCap 2nd (`lilGetMatCap2nd` in lil_common_frag.hlsl). One string literal piece #included in
 * kVToonCoreEvalHlsl after vtoon_reflection_hlsl.hpp (it uses BlendLilColor from there; no include guard on
 * purpose). The textures sit in a 4x4 grid in the right half of the 1024x512 matcap PNG (layout 3); each slot
 * stores its tile, -1 = colour only. Inputs: ini keys matcap2nd_*, written by common_tools/vtoon_matcap2nd.py.
 * The main MatCap of a slot with its own texture (ini key matcap_tile) samples the same grid via MatCapGridUv.
 * Generic: no per-avatar values. _MatCap2ndBlendMask via vtoon_feature_mask_hlsl.hpp. Not supported: _MatCap2ndBumpMap, backface mask, LOD.
 */
R"HLSL(
// UV of grid tile `tileIdx` (0..15) in the right half of the matcap PNG for a view-space MatCap uv
float2 MatCapGridUv(float tileIdx, float2 capUv) {
    float2 tileCell = float2(fmod(tileIdx, 4.0), floor(tileIdx / 4.0));
    float2 innerUv = clamp(capUv, 0.02, 0.98);
    return float2(0.5 + (tileCell.x + innerUv.x) * 0.125, (tileCell.y + innerUv.y) * 0.25);
}

// m2Color: rgb = _MatCap2ndColor (linear), w = its alpha (0 = off)
// m2Params: x = _MatCap2ndBlend, y = _MatCap2ndBlendMode, z = _MatCap2ndEnableLighting, w = _MatCap2ndShadowMask
// m2Extra: x = _MatCap2ndMainStrength, y = grid tile (-1 = no texture)
float3 ApplyLilMatCap2nd(float3 litColor, float3 albedo, float3 worldNorm, float3 camRightVec, float3 camUpVec,
                         float3 lightColor, float shadowMix, Texture2D matcapTex, SamplerState linearSamp,
                         float matcapLayout, float4 m2Color, float4 m2Params, float4 m2Extra) {
    if (m2Color.w <= 0.001) return litColor;
    float4 capColor = float4(m2Color.rgb, m2Color.w);
    if (matcapLayout > 2.5 && m2Extra.y > -0.5) {
        float2 capUv = float2(dot(worldNorm, camRightVec) * 0.5 + 0.5, 0.5 - dot(worldNorm, camUpVec) * 0.5);
        capColor.rgb *= matcapTex.SampleLevel(linearSamp, MatCapGridUv(m2Extra.y, capUv), 0).rgb;
    }
    capColor.rgb = lerp(capColor.rgb, capColor.rgb * lightColor, saturate(m2Params.z));
    capColor.a = lerp(capColor.a, capColor.a * saturate(shadowMix), saturate(m2Params.w));
    capColor.rgb = lerp(capColor.rgb, capColor.rgb * albedo, saturate(m2Extra.x));
    float blendAmount = m2Params.x * capColor.a;
    return BlendLilColor(litColor, capColor.rgb, float3(blendAmount, blendAmount, blendAmount), m2Params.y);
}
)HLSL"
