#include "vtoon_id.hlsli"
// Raw, immutable RGBA8 panels from the avatar package. Offsets in pixels.
ByteAddressBuffer panels : register(t0, space3);
cbuffer Scene : register(b0, space3) {
    float3 viewBack; float outdoor;
    float3 viewRight; float hour;
    uint allowUntagged; float alphaBoost; uint unityHair; uint layer;
};
SamplerState atlasSampler : register(s0, space3);
Texture2D<float4> diffuseAtlas : register(t0, space1);

float4 Texel(uint i) {
    uint v = panels.Load(i * 4);
    return float4(uint4(v,v>>8,v>>16,v>>24) & 255) / 255.0;
}
float4 Panel(uint startIndex, uint stride, int2 size, float2 uv) {
    float2 p = saturate(uv) * size - 0.5;
    int2 a = int2(floor(p));
    int2 b = clamp(a+1,0,size-1);
    a = max(a,0);
    float2 t = frac(p);
    uint lo = startIndex + a.y * stride;
    uint hi = startIndex + b.y * stride;
    return lerp(lerp(Texel(lo+a.x), Texel(lo+b.x), t.x), lerp(Texel(hi+a.x), Texel(hi+b.x), t.x), t.y);
}
float4 PackedMatcap(float2 uv) {
    return Panel(1536*512+2048*2048,1024,int2(1024,512),uv);
}
#include "vtoon_buffer_core.hlsli"
#include "vtoon_profiles.hlsli"

#ifdef VTOON_FORWARD
#include "vtoon_opacity.hlsli"
#endif
struct MaterialOutput {
    float4 albedo : SV_Target0;
#if defined(VTOON_PARITY) && !defined(VTOON_FORWARD)
    float4 specular : SV_Target2;
    float4 ambientMix : SV_Target3;
#endif
};
#ifdef VTOON_FORWARD
MaterialOutput MainMaterial(float2 uv : TEXCOORD0, float3 normal : TEXCOORD1) {
#else
MaterialOutput MainMaterial(float4 pos : SV_Position, float2 uv : TEXCOORD0, float3 normal : TEXCOORD1) {
#endif
    float4 deriv = float4(ddx(uv), ddy(uv));
    uint width,height;
    diffuseAtlas.GetDimensions(width,height);
    if (width != 4096 || height != 4096) discard;
    uint character = VToonCharacterId(diffuseAtlas);
    if (character != 1 && !(character == 0 && allowUntagged)) discard;
    float4 texel = diffuseAtlas.SampleGrad(atlasSampler,uv,deriv.xy,deriv.zw);
    float3 base = texel.rgb;
    float4 mask = Panel(0,1536,int2(512,512),uv);
    // Select the discrete profile without interpolating slot numbers at seams.
    uint2 pixel = min(uint2(saturate(uv)*512),511u);
    uint id = (panels.Load(4*(pixel.y*1536+pixel.x)) & 255u);
    VToonMaterialData m = Profile(min((id+8u)/17u,15u));
    float4 feature = Panel(512,1536,int2(512,512),uv);
    float4 glitter = Panel(1024,1536,int2(512,512),uv);
    ApplyVToonFeatureMask(m,feature,glitter);
    float4 shadow = Panel(1536*512,2048,int2(2048,2048),uv);
    float3 n = normalize(normal);
    float3 view = normalize(viewBack);
    if (dot(n,view)<0) n = -n;
#ifdef VTOON_PARITY
    // Same up-facing hair normal bias used by Legacy MainForwardAlpha.
    bool hair = m.flagsMisc.x > 3.5 && m.flagsMisc.x < 5.5;
    if (hair) n = normalize(float3(n.xy,lerp(n.z,max(n.z,0.20),0.80)));
#endif
#ifdef VTOON_FORWARD
    // Same two layer IDs as Legacy. Shinano's HIGH vertex alpha is 255.
    if ((layer == 1 && !hair) || (layer == 2 && hair)) discard;
    float opacity = saturate(texel.a * alphaBoost);
    if (opacity < 0.008) discard;
#endif
    float3 up = normalize(cross(view, viewRight));
    // Estimate the key from the game clock. Native deferred lighting supplies
    // the actual environmental colour, visibility and intensity afterwards.
    float phase = (hour-12.0) * (3.14159265/12.0);
    float daylight = saturate(cos(phase)*2.0);
    float direct = daylight * outdoor;
    float3 sky = normalize(float3(-sin(phase),-0.40,max(cos(phase),0.1)));
    float3 fill = normalize(view + float3(0.01,0.01,0.85));
    float3 key = normalize(lerp(fill,sky,direct * 0.86));
    float sun = lerp(0.22,0.68,direct);
    float ambient = lerp(0.90,0.56,direct);
#ifdef VTOON_PARITY
    // Metallic cloth presets produce a second broad highlight in the native
    // deferred pass. Keep the skin, face, hair, accessories and nails separate.
    bool cloth = m.flagsMisc.x < 0.5;
    if (cloth) {
        m.tuningC.w *= 0.70;
        m.reflectionParams.y *= 0.65;
        m.reflectionApply.x *= 0.70;
        m.matcapColor.w *= 0.80;
        m.matcap2ndParams.x *= 0.80;
    }
#endif
    float3 lit = EvaluateLilToonSurface(base*base,n,view,key,sun.xxx,ambient.xxx,
        1.0,1.0,lighting0.x,lighting0.y,lighting0.z,lighting0.w,lighting1.x,lighting1.y,
        mask,shadow,m,diffuseAtlas,atlasSampler,3.0,viewRight,up,0.0,uv,deriv);
    if (!all(isfinite(lit))) discard;
    MaterialOutput result;
#ifdef VTOON_FORWARD
    // Use straight HDR RGB for the native SRC_ALPHA blend. The other MRTs
    // are still produced by the original shader, with RGB output 0 masked.
    // Approximate the exposure of the adjacent hair until the opaque lighting
    // transfer buffer is available. Never use this gain on the lenses.
    if (hair) {
        // The forward pass misses the neutral ambient contribution on opaque
        // strands in shade. Compress chroma at constant linear luminance.
        float hairLum = dot(lit, float3(0.2126, 0.7152, 0.0722));
        lit = lerp(hairLum.xxx, lit, lerp(0.70, 1.0, direct));
        lit *= lerp(0.75, 5.75, direct);
        // Hair triangles crossing the alpha cutoff also contain fully opaque
        // texels. Match their forward light to the deferred side of the cut
        // without changing coverage or dimming the transparent tips.
        float join = smoothstep(0.65, 0.98, texel.a);
        float3 matchGain = lerp(float3(0.68, 0.94, 0.85),
                                float3(0.97, 0.91, 0.82), direct);
        lit *= lerp(float3(1,1,1), matchGain, join);
    }
    float refLum = max(ambient + 0.25 * sun, 0.05);
    float alpha = LegacyOpacity(opacity, hair, m.flagsMisc.x > 7.5,
                                unityHair != 0, lit, refLum);
    result.albedo = float4(max(lit,0.0),saturate(alpha));
#else
#ifdef VTOON_PARITY
    // MainPedGBuffer suppresses the second native specular lobe. The shared
    // core already includes the material-specific specular and MatCap.
    result.specular = 0;
    // Recover some headroom in the diffuse term before native deferred light.
    // The face under the bangs and the hair lose most light indoors.
    bool face = abs(m.flagsMisc.x - 2.0) < 0.5;
    // Legacy stores natural and artificial ambient terms as sqrt(ao/2).
    // Gen9 has a different exposure response. Keep native shading and mix
    // only on the face and opaque hair. No exposure boost on forward bangs.
    float ambientZ = face ? 0.84 : 0.61;
    float2 ambientTerms = sqrt(0.5 * saturate(float2(ambientZ * 0.65 + 0.35, ambientZ + 0.30)));
    float weight = face ? 0.45 : (hair ? 0.38 : 0.0);
    ambientTerms.x = lerp(ambientTerms.x, face ? 0.94 : 0.84, direct);
    weight = lerp(weight, face ? 0.86 : (hair ? 0.54 : 0.0), direct);
    result.ambientMix = float4(ambientTerms, 0, weight);
    if (cloth) {
        float3 diffuse = base * base;
        lit = min(lit, diffuse + 0.68 * max(lit - diffuse, 0.0));
    }
    if (hair || face) {
        // Scale all channels together. Per-channel clipping on a saturated
        // strand pushes blue toward cyan under warm interior light.
        float peak = max(max(lit.r,lit.g),lit.b);
        float gain = hair ? lerp(1.70,1.25,direct) : lerp(1.40,1.16,direct);
        lit *= min(gain * gain, rcp(max(peak, 1e-5)));
    }
#endif
    result.albedo = float4(sqrt(saturate(lit)),pos.z);
#endif
    return result;
}
