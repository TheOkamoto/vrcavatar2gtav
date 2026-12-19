// Gen9 material table. Only replay the known 4K avatar.
Texture2D<float4> atlas : register(t0, space1);
float4 MainAtlas(float4 position : SV_Position, float2 uv : TEXCOORD0) : SV_Target0 {
    uint w, h;
    atlas.GetDimensions(w, h);
    if (w != 4096 || h != 4096) discard;
    float3 color = atlas.Load(int3(frac(uv) * float2(w, h), 0)).rgb;
    // Green/blue swap makes the binding test visible even on a matching albedo.
    return float4(color.rbg, position.z);
}
