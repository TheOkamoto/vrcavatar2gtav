// The wounds and the blood of the game's own opaque ped shader (vtoon_ped_native_a.hlsli, read from its DXIL), put on the colour and the normal
// of an avatar. The game paints a ped's damage in a texture of its own (t8, one layer for blood, bruise and the mask of what is left clean) and
// the pixel shader looks it up with the second UV set of the mesh (TEXCOORD7: u, v, zone scale, zone offset); the avatar's passes (the
// G-buffer replay, the overlay mask) light from the atlas colour instead of the game's albedo, so without this the blood stayed in the game's
// own albedo and never reached the screen: the wounds only showed as particles and as pools on the floor.
//
// Same maths as the damage block of NativePedA (the differential test of the replica proves that block against the native shader on WARP, and
// vtoon_damage_diff_test.cpp proves this function against it with the tattoo off): the blood colour (b9[6].rgb) over the clean part of the
// colour, the bruise tint (b9[7].rgb) on cloth only, and the relief the game gives a wound to the normal (b9[16].y).
// The tattoo is left out: the atlas of an avatar already has the tattoos the user drew.
//
// The includer declares the game's b9 (the ped constants, 18 vectors) and defines VTOON_DAMAGE_PED as its name. The standalone replica and the
// avatar G-buffer shader (and the test probe) include vtoon_ped_native_a.hlsli first, which declares t8, the samplers and their indices; the
// other passes get them here.
#ifndef VTOON_DAMAGE_GEN9_HLSLI
#define VTOON_DAMAGE_GEN9_HLSLI
#ifndef VTOON_PED_NATIVE_RESOURCES  // the replica's header declares them
cbuffer SamplerIndices : register(b3, space0) { uint4 gDynSamp[4]; }  // bindless sampler indices (integers)
SamplerState gSamplers[] : register(s0, space2);
Texture2D<float4> gDamage : register(t8, space0);
#endif

// albedo: the colour in the encoding of the G-buffer (gamma), normal: the world normal of the pixel before the damage relief. Returns false
// (and changes nothing) where the ped has no damage on this pixel: the game's own condition, the product of the ped's damage weight and the
// zone weight of the vertex. A tangent frame that is not finite or has no length leaves the normal as it was.
bool VToonPedDamage(float4 damageUv, float3 tangent, float3 bitangent, bool skin, inout float3 albedo, inout float3 normal) {
    const float4 config = VTOON_DAMAGE_PED[16];
    if ((config.x * damageUv.z) == 0.0f) return false;
    const float u = frac(damageUv.x);
    const float v = frac(damageUv.y);
    const float bloodV = abs(damageUv.z) * v + abs(damageUv.w);
    const float2 bloodUv = (frac(config.z) > 0.1f) ? float2(bloodV, 1.0f - u) : float2(u, bloodV);
    SamplerState damageSampler = gSamplers[gDynSamp[1].y];
    const float4 damage = gDamage.SampleLevel(damageSampler, bloodUv, 0.0f);

    const float4 bloodConfig = VTOON_DAMAGE_PED[6];
    const float4 bruiseConfig = VTOON_DAMAGE_PED[7];
    const float bruiseWeight = skin ? 0.0f : damage.g;
    const float3 bruised = lerp(albedo, albedo * bruiseConfig.rgb, bruiseWeight);
    albedo = bruised * damage.b + bloodConfig.rgb * damage.r;

    if (config.y != 0.0f && (skin || damage.b < 1.0f)) {  // on clean cloth both gradients are exactly zero (skinF and invBlue are 0): the two taps are skipped
        const bool rotated = frac(config.z) > 0.1f;
        const bool bigZ = damageUv.z > 0.15f;
        const float stepU = frac(config.w);
        const float stepV = stepU * 0.4f;
        const float2 step = rotated ? float2(stepV, stepU) : float2(stepU, stepV);
        const bool flip = bigZ != rotated;
        const float2 axis1 = flip ? float2(0.0f, -1.0f) : float2(1.0f, 0.0f);
        const float2 axis2 = float2(axis1.y, axis1.x);
        const float4 tap1 = gDamage.SampleLevel(damageSampler, bloodUv + step * axis1, 0.0f);
        const float4 tap2 = gDamage.SampleLevel(damageSampler, bloodUv + step * axis2, 0.0f);
        const float skinF = skin ? 1.0f : 0.0f;
        const float invBlue = 1.0f - damage.b;
        const float dU = (tap2.a - damage.a) * skinF + (tap2.r - damage.r) * invBlue;
        const float dV = (tap1.a - damage.a) * skinF + (tap1.r - damage.r) * invBlue;
        const float gU = dU * config.y;
        const float gV = dV * config.y;
        const float gZ = saturate(1.0f - (gU * gU + gV * gV));
        const bool negZ = damageUv.z < 0.0f;
        const bool negW = damageUv.w < 0.0f;
        const float tangentOffset = (negZ || negW) ? gV : gU;
        const float bitangentOffset = negZ ? -gU : (negW ? gU : gV);
        const float3 bent = tangentOffset * tangent + bitangentOffset * bitangent + gZ * normal;
        const float bentSquared = dot(bent, bent);
        if (isfinite(bentSquared) && bentSquared > 1e-12f) normal = bent * rsqrt(bentSquared);  // the game's normalize, without turning a degenerate frame into NaN
    } else if (config.y != 0.0f) {
        normal = normalize(normal);  // what the game computes with zero gradients
    }
    return true;
}
#endif
