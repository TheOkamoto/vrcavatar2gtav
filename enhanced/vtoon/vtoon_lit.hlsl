// Gen9 opaque replay. Keep the native lighting pass, depth, normals, AO
// and motion target. Only the base colour receives the VToon response.
#include "vtoon_core.hlsli"
#include "vtoon_lit_profile.hlsli"

Texture2D<float4> diffuseAtlas : register(t0, space1);
// The shared evaluator accepts a sampler even without a MatCap. With
// hasMatcapTex=0 the texture path must be eliminated at compile time.
SamplerState unusedSampler : register(s0, space2);
cbuffer FrameMatrices : register(b1) { float4 matrixRows[16]; };

float3 Bilinear(float2 uv, int level) {
    int side = int(4096u >> uint(level));
    float2 p = frac(uv) * side - 0.5;
    int2 a = int2(floor(p));
    float2 t = frac(p);
    int2 b = clamp(a + 1, 0, side - 1);
    a = max(a, 0);
    float3 first = lerp(diffuseAtlas.Load(int3(a,level)).rgb,
                        diffuseAtlas.Load(int3(b.x,a.y,level)).rgb,t.x);
    float3 second = lerp(diffuseAtlas.Load(int3(a.x,b.y,level)).rgb,
                         diffuseAtlas.Load(int3(b,level)).rgb,t.x);
    return lerp(first,second,t.y);
}

float4 MainLit(float4 position : SV_Position, float2 uv : TEXCOORD0,
               float3 normal : TEXCOORD1) : SV_Target0 {
    float4 deriv = float4(ddx(uv), ddy(uv));
    uint width, height, levels;
    diffuseAtlas.GetDimensions(0, width, height, levels);
    if (width != 4096 || height != 4096 || !levels) discard;
    float rho2 = max(dot(deriv.xy,deriv.xy), dot(deriv.zw,deriv.zw));
    float lod = clamp(12 + 0.5 * log2(max(1e-12,rho2)),0,float(levels-1));
    int mip = int(lod);
    float3 base = lerp(Bilinear(uv,mip), Bilinear(uv,min(mip+1,int(levels)-1)),frac(lod));
    uint region = Region(uv);
    VToonMaterialData m = Profile(profileIndex[region]);
    float3 n = normalize(normal);
    float3 back = matrixRows[14].xyz;
    float3 view = abs(dot(back,back)-1.0) < 0.03 ? back : n;
    if (dot(n,view) < 0) view = -view;

    // A neutral reference lights the bands. The game still applies actual
    // sun, sky, shadows and local lights to the resulting G-buffer.
    float3 key = normalize(float3(0.35,-0.45,0.82));
    float3 sun = float3(0.68,0.68,0.68);
    float3 ambient = float3(0.56,0.56,0.56);
    float3 lit = EvaluateLilToonSurface(base * base, n, view, key, sun, ambient,
        1.0,1.0,lighting0.x,lighting0.y,lighting0.z,lighting0.w,lighting1.x,lighting1.y,
        materialMask[region],shadowMask[region],m,diffuseAtlas,unusedSampler,0.0,
        matrixRows[12].xyz,matrixRows[13].xyz,0.0,uv,deriv);
    if (!all(isfinite(lit))) discard;
    return float4(sqrt(saturate(lit)),position.z);
}
