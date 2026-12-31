// A replica of the game's standard opaque ped pixel shader (pair A, the one every avatar mesh is drawn with), written from the DXIL
// disassembly (E1 of replacing that shader, research/agy_e1_saida.md). It runs on the game's own root signature extended by the plugin
// (the three descriptor tables stay bound as the game left them), reads the same constant buffers, textures and bindless samplers, and writes
// the five G-buffer targets in the game's encodings. Step E2 only checks that it matches the native shader pixel for pixel; the avatar's own
// albedo and normal come later.
//
// Targets: 0 albedo (gamma) and coverage/flag byte, 1 world normal in 8.3/8.3/8.2 bits, 2 specular, 3 ambient occlusion and the skin/env flag,
// 4 motion vector in pixels (R16G16_FLOAT).

// Included by vtoon_ped_replica_a.hlsl (the standalone replica, E2) and by vtoon_material.hlsl (the avatar shader, E3). In the second the host
// already declares the game's b5, b6, b7, b9 and the diffuse texture under other names and defines VTOON_PED_SHARED with the aliases.
cbuffer SamplerIndices : register(b3, space0) { uint4 gDynSamp[4]; }       // bindless sampler indices (integers)
cbuffer DetailLocals : register(b11, space1) { float4 gDetail; }            // x diffuse strength, y normal strength, z tiling
cbuffer PedLocals2 : register(b12, space1) { float4 gLocals2; }             // x bumpiness, y fresnel, z falloff scale, w intensity scale

SamplerState gSamplers[] : register(s0, space2);
#define VTOON_PED_NATIVE_RESOURCES  // t8, b3 and the samplers are declared: vtoon_damage_gen9.hlsli does not declare them again
SamplerState gTattooSampler : register(s6, space1);
SamplerState gDetailSampler : register(s7, space1);

Texture2DArray<float> gBlueNoise : register(t2, space0);
Texture2D<float4> gTattoo : register(t7, space0);
Texture2D<float4> gDamage : register(t8, space0);
Texture3D<float4> gMicro : register(t9, space1);
Texture2D<float4> gBump : register(t10, space1);
Texture2D<float4> gSpec : register(t11, space1);

#ifndef VTOON_PED_SHARED
cbuffer MiscGlobals : register(b5, space0) { float4 gMisc[25]; }            // fade mask, scalars, screen size, frame counter, flags
cbuffer LightingGlobals : register(b6, space0) { float4 gLighting[50]; }
cbuffer MoreStuff : register(b7, space0) { float4 gMore[4]; }
cbuffer PedShared : register(b9, space0) { float4 gPed[18]; }
Texture2D<float4> gDiffuse : register(t0, space1);
#define PED_LIGHT_INT_AMB_W gLighting[45].w
#define PED_LIGHT_DIR_AMB_W gLighting[49].w
#endif

struct PedInput {
    float4 pos : SV_Position;
    float4 uvWet : TEXCOORD0;       // xy uv, z wetness, w tattoo v scale
    float4 normalTat : TEXCOORD1;   // xyz world normal, w tattoo v offset
    float4 vertex : TEXCOORD3;      // x vertex ambient occlusion, w vertex alpha
    float3 toEye : TEXCOORD4;
    float3 tangent : TEXCOORD5;
    float3 bitangent : TEXCOORD6;
    float4 damage : TEXCOORD7;
    float3 colorTerms : TEXCOORD2;  // x rim, y bend towards the eye, z environment weight
    float4 prevClip : TEXCOORD10;
#ifdef VTOON_FUR
    float2 furData : TEXCOORD11;    // the fin pass only (vtoon_fur_gs.hlsl): x layer 0 root .. 1 tip, y rim fresnel
#endif
    bool front : SV_IsFrontFace;
};

struct GBufferOut {
    float4 t0 : SV_Target0;
    float4 t1 : SV_Target1;
    float4 t2 : SV_Target2;
    float4 t3 : SV_Target3;
    float2 t4 : SV_Target4;
};

// fade / LOD cross-fade by dither: the native draw's only discard, shared with the fur fins so a fading ped takes its fur along
bool PedFadeDropped(PedInput i) {
    bool dropped;
    if ((asuint(gMisc[22].z) & 0x40000u) != 0u) {
        const uint frame = asuint(gMisc[22].y) & 15u;
        const float noise = gBlueNoise.Load(int4(int2(i.pos.xy) & 63, 0, 0));
        const float animated = frac(noise + float(frame) * 1.618034f);
        const float fade = gMisc[24].y;
        const float sign01 = (fade > 0.0f ? 1.0f : 0.0f) - (fade < 0.0f ? 1.0f : 0.0f);
        dropped = (animated * sign01) > fade;
    } else {
        const uint cell = (uint(i.pos.x) & 1u) | ((uint(i.pos.y) & 1u) << 1);
        dropped = gMisc[0][cell] < 1.0f;
    }
    return dropped;
}

GBufferOut NativePedA(PedInput i) {
    if (PedFadeDropped(i)) discard;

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
    const float material16 = spec.b * 16.0f;
    const float skinFlag = (material16 < 13.0f) ? 0.0f : 1.0f;
    const bool notSkinSss = abs(14.0f - material16) > 1.0f;
    float specIntensity = spec.r * spec.r * gLocals2.w;
    float specFalloff = spec.g * spec.g * gLocals2.z;

    // ambient occlusion terms use the normal map's z before damage and detail change the normal
    const float baseAlpha = diffuse.a * i.vertex.w;
    const float naturalVertex = gMisc[12].z * i.vertex.x;
    const float halfZ = bumped.z * 0.5f;
    const float hemiBase = gMore[3].x;
    const float hemiSlope = gMore[3].y;
    const float artificialBoost = saturate(hemiBase - 0.5f) * 1.4f;
    const float naturalHemi = hemiSlope * (halfZ + 0.5f) + hemiBase;
    const float artificialHemi = halfZ + 0.8f + artificialBoost;
    const float naturalAo = naturalVertex * naturalHemi;

    float3 albedo = diffuse.rgb;
    float3 normal = bumped;
    float damageMask = 1.0f;
    const float4 damageConfig = gPed[16];
    if ((damageConfig.x * i.damage.z) != 0.0f) {
        const float u = frac(i.damage.x);
        const float v = frac(i.damage.y);
        const float bloodV = abs(i.damage.z) * v + abs(i.damage.w);
        const float tattooV = v * i.uvWet.w + i.normalTat.w;
        const float2 bloodUv = (frac(damageConfig.z) > 0.1f) ? float2(bloodV, 1.0f - u) : float2(u, bloodV);
        const float2 tattooUv = (damageConfig.z >= 1.0f) ? float2(tattooV, 1.0f - u) : float2(u, tattooV);
        const bool skin = skinFlag > 0.0f;
        SamplerState damageSampler = gSamplers[gDynSamp[1].y];
        const float4 tattoo = gTattoo.SampleLevel(gTattooSampler, tattooUv, 0.0f);
        const float4 damage = gDamage.SampleLevel(damageSampler, bloodUv, 0.0f);

        const float half8 = 128.0f / 255.0f;
        const bool tattooSide = skin ? (tattoo.a >= half8) : (tattoo.a <= half8);
        const bool tattooOn = tattooSide && (gPed[16].x > 0.0f);
        const float3 tattooColour = tattooOn ? tattoo.rgb : float3(0.0f, 0.0f, 0.0f);
        const float tattooWeight = tattooOn ? abs(tattoo.a * 2.0f - 1.0f) : 0.0f;

        const float invBlue = 1.0f - damage.b;
        const float bloodWeight = invBlue * invBlue * damage.r;
        const float4 bloodConfig = gPed[6];
        const float4 bruiseConfig = gPed[7];
        specFalloff = lerp(specFalloff, bloodConfig.w, bloodWeight);
        specIntensity = lerp(specIntensity, bruiseConfig.w, bloodWeight);

        const float3 tattooBase = skin ? diffuse.rgb : float3(1.0f, 1.0f, 1.0f);
        const float3 tattooed = tattooColour * tattooBase + (1.0f - tattooWeight) * diffuse.rgb;
        const float bruiseWeight = skin ? 0.0f : damage.g;
        const float3 bruised = lerp(tattooed, tattooed * bruiseConfig.rgb, bruiseWeight);
        albedo = bruised * damage.b + bloodConfig.rgb * damage.r;
        damageMask = damage.b;

        if (gPed[16].y != 0.0f) {
            const bool rotated = frac(gPed[16].z) > 0.1f;
            const bool bigZ = i.damage.z > 0.15f;
            const float stepU = frac(gPed[16].w);
            const float stepV = stepU * 0.4f;
            const float2 step = rotated ? float2(stepV, stepU) : float2(stepU, stepV);
            const bool flip = bigZ != rotated;
            const float2 axis1 = flip ? float2(0.0f, -1.0f) : float2(1.0f, 0.0f);
            const float2 axis2 = float2(axis1.y, axis1.x);
            const float4 tap1 = gDamage.SampleLevel(damageSampler, bloodUv + step * axis1, 0.0f);
            const float4 tap2 = gDamage.SampleLevel(damageSampler, bloodUv + step * axis2, 0.0f);
            const float skinF = skin ? 1.0f : 0.0f;
            const float dU = (tap2.a - damage.a) * skinF + (tap2.r - damage.r) * invBlue;
            const float dV = (tap1.a - damage.a) * skinF + (tap1.r - damage.r) * invBlue;
            const float gU = dU * gPed[16].y;
            const float gV = dV * gPed[16].y;
            const float gZ = saturate(1.0f - (gU * gU + gV * gV));
            const bool negZ = i.damage.z < 0.0f;
            const bool negW = i.damage.w < 0.0f;
            const float tangentOffset = (negZ || negW) ? gV : gU;
            const float bitangentOffset = negZ ? -gU : (negW ? gU : gV);
            normal = normalize(tangentOffset * i.tangent + bitangentOffset * i.bitangent + gZ * bumped);
        }
    }

    // 3D micro detail: the slice is the material id of the specular map
    const float detailMask = damageMask * spec.a;
    const float detailGlobal = gPed[3].z;
    if (detailGlobal != 0.0f) {
        const bool skin = skinFlag != 0.0f;
        const float blend = gPed[5].x;
        const float tiling = gDetail.z;
        const float3 first = gMicro.Sample(gDetailSampler, float3(uv * tiling, spec.b)).rgb;
        float detailR = first.r;
        float2 detailN = first.gb * 2.0f - 1.0f;
        if (blend != 1.0f) {
            const float3 second = gMicro.Sample(gDetailSampler, float3(uv * (skin ? 2.0f : 3.0f), spec.b)).rgb;
            detailR = lerp(second.r, detailR, blend);
            detailN = lerp(second.gb * 2.0f - 1.0f, detailN, blend);
        }
        const float baseScale = skin ? 2.0f : 1.0f;
        const float diffuseStrength = lerp(baseScale, gDetail.x, blend);
        const float globalStrength = lerp(baseScale, detailGlobal, blend);
        albedo *= 1.0f + (detailR * 2.0f - 1.0f) * detailMask * diffuseStrength * globalStrength;
        const float baseBump = skin ? 2.0f : 1.5f;
        const float bumpStrength = lerp(baseBump, gDetail.y, blend);
        const float3 world = detailN.x * i.tangent + detailN.y * i.bitangent;
        normal = normalize(normal + world * (detailMask * globalStrength * bumpStrength));
    }

    // wetness, material scale, rim
    const float wet = i.uvWet.z;
    const float wetDark = saturate(wet * 4.0f);
    const float wetGloss = saturate((wet - 0.75f) * 4.0f);
    const bool cloth = skinFlag == 0.0f;
    const float4 wetParams = gPed[17];
    if (cloth) albedo *= (1.0f - wetDark * wetParams.x);
    specFalloff += wetParams.y * wetGloss;
    const float wetSpecular = wetParams.z * wetGloss;
    const float4 scale = gPed[4];
    albedo *= scale.x;
    const float specFloor = cloth ? 0.0f : 0.01f;
    specIntensity = (specIntensity - specFloor + wetSpecular) * scale.z + specFloor;

    const float3 view = normalize(i.toEye);
    const float3 unit = normalize(normal);
    const float facing = saturate(dot(view, unit));
    const float rimT = saturate((0.5f - facing) * 2.5f);
    const float rim = rimT * rimT * (3.0f - 2.0f * rimT);
    const float upMask = saturate((normal.z + 1.0f) * 0.5f - 0.3f) * (10.0f / 7.0f);
    const float rimFactor = rim * upMask * saturate(i.colorTerms.x) * scale.y;
    const float3 outAlbedo = albedo * (1.0f + rimFactor);
    const float3 outNormal = lerp(normal, view, saturate(i.colorTerms.y));
    const float envBase = lerp(saturate(i.colorTerms.z), gPed[8].y, 1.0f - damageMask);

    // packing
    const float alpha = saturate(baseAlpha * gMisc[12].x);
    const uint flags = (asuint(gMisc[24].z) << 6) & 0xC0u;
    const float3 scaled = outNormal * 128.0f + 128.0f;
    const float3 whole = floor(scaled);
    const float3 fraction = floor((scaled - whole) * float3(8.0f, 8.0f, 4.0f));
    const float artificialGate = saturate(gMisc[13].z + PED_LIGHT_DIR_AMB_W);

    GBufferOut o;
    o.t0 = float4(outAlbedo, float(flags | uint(alpha * 7.0f)) * (1.0f / 255.0f));
    o.t1 = float4(whole * (1.0f / 256.0f), dot(fraction, float3(32.0f, 4.0f, 1.0f)) * (1.0f / 255.0f));
    o.t2 = float4(sqrt(specIntensity), sqrt(specFalloff * (1.0f / 512.0f)), gLocals2.y, 1.0f);
    o.t3 = float4(sqrt((naturalAo + PED_LIGHT_INT_AMB_W) * 0.5f),
                  sqrt((i.vertex.x * 0.5f) * gMisc[12].y * artificialHemi * artificialGate),
                  0.0f,
                  (notSkinSss ? (envBase + 260.0f / 255.0f) : envBase) * (126.5f / 255.0f));
    o.t4 = (i.prevClip.xy / i.prevClip.w) + gMisc[15].xy * 0.5f - i.pos.xy;
    return o;
}

#ifdef VTOON_FUR
// The G-buffer of a fur fin: what NativePedA would write for an avatar pixel, without running it. The fin is an extra surface on top of
// the garment, so there is no map to read: the colour is the atlas colour (with the fur AO and rim), the normal is the interpolated one, the
// specular is off like on every avatar pixel, and the ambient terms follow the same hemisphere as the native shader. Costs a few
// instructions where NativePedA reads seven textures, which is what makes thousands of overlapping fins affordable.
GBufferOut FinGBuffer(PedInput i, float3 albedo, bool followFade) {
    if (followFade && PedFadeDropped(i)) discard;
    const float3 normal = normalize(lerp(normalize(i.normalTat.xyz), normalize(i.toEye), saturate(i.colorTerms.y)));  // the bend towards the eye of the native shader
    const float halfZ = normal.z * 0.5f;
    const float hemiBase = gMore[3].x;
    const float hemiSlope = gMore[3].y;
    const float artificialBoost = saturate(hemiBase - 0.5f) * 1.4f;
    const float naturalAo = gMisc[12].z * i.vertex.x * (hemiSlope * (halfZ + 0.5f) + hemiBase);
    const float artificialHemi = halfZ + 0.8f + artificialBoost;
    const float artificialGate = saturate(gMisc[13].z + PED_LIGHT_DIR_AMB_W);
    const uint flags = (asuint(gMisc[24].z) << 6) & 0xC0u;
    const float3 scaled = normal * 128.0f + 128.0f;
    const float3 whole = floor(scaled);
    const float3 fraction = floor((scaled - whole) * float3(8.0f, 8.0f, 4.0f));
    GBufferOut o;
    o.t0 = float4(albedo, float(flags | 7u) * (1.0f / 255.0f));
    o.t1 = float4(whole * (1.0f / 256.0f), dot(fraction, float3(32.0f, 4.0f, 1.0f)) * (1.0f / 255.0f));
    o.t2 = float4(0.0f, 0.0f, 0.0f, 1.0f);
    o.t3 = float4(sqrt((naturalAo + PED_LIGHT_INT_AMB_W) * 0.5f),
                  sqrt((i.vertex.x * 0.5f) * gMisc[12].y * artificialHemi * artificialGate),
                  0.0f,
                  (saturate(i.colorTerms.z) + 260.0f / 255.0f) * (126.5f / 255.0f));  // the environment weight of an undamaged, non-skin pixel
    o.t4 = (i.prevClip.xy / i.prevClip.w) + gMisc[15].xy * 0.5f - i.pos.xy;
    return o;
}
#endif
