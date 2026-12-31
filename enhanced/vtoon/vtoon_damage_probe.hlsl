// Test only (vtoon_damage_diff_test.cpp): the colour and the normal the game's ped shader gives a pixel, from the function the avatar's passes use
// (VToonPedDamage in vtoon_damage_gen9.hlsli), written in the encodings of the G-buffer. The native shader's detail, wetness, scale, rim and tattoo
// are switched off by the test's constants, so what is left of its result is the damage on the colour and the normal of the pixel.
#include "vtoon_ped_native_a.hlsli"
#define VTOON_DAMAGE_PED gPed
#include "vtoon_damage_gen9.hlsli"

GBufferOut MainDamageProbe(PedInput i) {
    SamplerState bumpSampler = gSamplers[gDynSamp[3].w];
    SamplerState specSampler = gSamplers[gDynSamp[1].w];
    SamplerState diffuseSampler = gSamplers[gDynSamp[0].x];
    const float2 uv = i.uvWet.xy;
    const float4 diffuse = gDiffuse.Sample(diffuseSampler, uv);
    const float2 bumpRaw = gBump.Sample(bumpSampler, uv).xy;
    const float2 bumpXY = bumpRaw * 2.0f - 1.0f;
    const float bumpZ = sqrt(abs(1.0f - dot(bumpXY, bumpXY)));
    const float bumpScale = max(0.001f, gLocals2.x);
    const float3 bumped = normalize((bumpXY.x * bumpScale) * i.tangent + (bumpXY.y * bumpScale) * i.bitangent + bumpZ * i.normalTat.xyz);
    const float4 spec = gSpec.Sample(specSampler, uv);
    const bool skin = (spec.b * 16.0f) >= 13.0f;

    float3 albedo = diffuse.rgb;
    float3 normal = bumped;
    VToonPedDamage(i.damage, i.tangent, i.bitangent, skin, albedo, normal);

    const float3 scaled = normal * 128.0f + 128.0f;
    const float3 whole = floor(scaled);
    const float3 fraction = floor((scaled - whole) * float3(8.0f, 8.0f, 4.0f));
    GBufferOut o = (GBufferOut)0;
    o.t0 = float4(albedo, 0.0f);
    o.t1 = float4(whole * (1.0f / 256.0f), dot(fraction, float3(32.0f, 4.0f, 1.0f)) * (1.0f / 255.0f));
    return o;
}
