// Diagnostic for Gen9 UV routing only. No textures or samplers needed.
float4 MainUV(float4 position : SV_Position, float2 uv : TEXCOORD0) : SV_Target0 {
    return float4(frac(uv.xy), 0.35 + 0.25 * position.z, 1);
}
