/*
 * vtoon_matcap2nd_hlsl.hpp
 * ========================
 * lilToon MatCap 2nd (`lilGetMatCap2nd` in lil_common_frag.hlsl). One string literal piece #included in
 * kVToonCoreEvalHlsl after vtoon_reflection_hlsl.hpp (it uses BlendLilColor from there; no include guard on
 * purpose). The textures sit in a 4x4 grid in the right half of the 1024x512 matcap PNG (layout 3); each slot
 * stores its tile, -1 = colour only. Inputs: ini keys matcap2nd_*, written by common_tools/vtoon_matcap2nd.py.
 * Generic: no per-avatar values. _MatCap2ndBlendMask via vtoon_feature_mask_hlsl.hpp. Not supported: _MatCap2ndBumpMap, backface mask, LOD.
 */
R"HLSL(
// m2Color: rgb = _MatCap2ndColor (linear), w = its alpha (0 = off)
// m2Params: x = _MatCap2ndBlend, y = _MatCap2ndBlendMode, z = _MatCap2ndEnableLighting, w = _MatCap2ndShadowMask
// m2Extra: x = _MatCap2ndMainStrength, y = grid tile (-1 = no texture)
float3 ApplyLilMatCap2nd(float3 litColor, float3 albedo, float3 worldNorm, float3 camRightVec, float3 camUpVec,
                         float3 lightColor, float shadowMix, Texture2D matcapTex, SamplerState linearSamp,
                         float matcapLayout, float4 m2Color, float4 m2Params, float4 m2Extra) {
    if (m2Color.w <= 0.001) return litColor;
    float4 capColor = float4(m2Color.rgb, m2Color.w);
    if (matcapLayout > 2.5 && m2Extra.y > -0.5) {
        float2 capUv = clamp(float2(dot(worldNorm, camRightVec) * 0.5 + 0.5, 0.5 - dot(worldNorm, camUpVec) * 0.5), 0.02, 0.98);
        float2 tileCell = float2(fmod(m2Extra.y, 4.0), floor(m2Extra.y / 4.0));
        capColor.rgb *= matcapTex.SampleLevel(linearSamp, float2(0.5 + (tileCell.x + capUv.x) * 0.125, (tileCell.y + capUv.y) * 0.25), 0).rgb;
    }
    capColor.rgb = lerp(capColor.rgb, capColor.rgb * lightColor, saturate(m2Params.z));
    capColor.a = lerp(capColor.a, capColor.a * saturate(shadowMix), saturate(m2Params.w));
    capColor.rgb = lerp(capColor.rgb, capColor.rgb * albedo, saturate(m2Extra.x));
    float blendAmount = m2Params.x * capColor.a;
    return BlendLilColor(litColor, capColor.rgb, float3(blendAmount, blendAmount, blendAmount), m2Params.y);
}
)HLSL"
