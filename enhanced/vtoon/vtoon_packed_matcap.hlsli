// The MatCap read of the shared VToon core (see vtoon_core_export.cpp: the two matcapTex.SampleLevel fetches become PackedMatcap).
// The panel holds the bytes of the MatCap PNG, and the Legacy reads that PNG through an R8G8B8A8_UNORM_SRGB view
// (LoadPngFileToSrv(..., false) in vtoon_texture_preload.hpp; the LUT and the shadow map are UNORM there, like here): every texel is made linear
// BEFORE the bilinear filter. Reading the raw bytes made the MatCap about twice as bright and washed out the dark lines of the face
// (lashes, eye contour) of every avatar. Needs Texel() and vtoonActivePanelBase from the including shader.
float3 McSrgbToLinear(float3 encoded) {
    return lerp(encoded / 12.92, pow((encoded + 0.055) / 1.055, 2.4), step(0.04045, encoded));
}
float4 McTexel(uint index) {
    const float4 raw = Texel(index);
    return float4(McSrgbToLinear(raw.rgb), raw.a);
}
float4 PackedMatcap(float2 uv) {
    const uint start = vtoonActivePanelBase + 1536u * 512u + 2048u * 2048u;
    const int2 size = int2(1024, 512);
    const float2 at = saturate(uv) * size - 0.5;
    int2 first = int2(floor(at));
    const int2 second = clamp(first + 1, 0, size - 1);
    first = max(first, 0);
    const float2 mixAt = frac(at);
    const uint top = start + first.y * 1024u, bottom = start + second.y * 1024u;
    return lerp(lerp(McTexel(top + first.x), McTexel(top + second.x), mixAt.x),
                lerp(McTexel(bottom + first.x), McTexel(bottom + second.x), mixAt.x), mixAt.y);
}
