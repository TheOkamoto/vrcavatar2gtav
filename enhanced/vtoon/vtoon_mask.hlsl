#include "vtoon_id.hlsli"
#include "vtoon_mask_layout.hlsli"
// Hardware early-Z 32-byte opaqueMask writer for DX12 VToonDeferredOverlay.
// ZERO discard statements so [earlydepthstencil] is strictly enforced by D3D12:
// occluded teeth, tongue, inner mouth, and body skin under clothes NEVER execute Store4.
ByteAddressBuffer panels : register(t0, space3);
cbuffer Scene : register(b0, space3) {
    float3 viewBack; float outdoor;
    float3 viewRight; float hour;
    uint allowUntagged; float alphaBoost; uint unityHair; uint layer;
    float bumpiness; uint bumpMode; uint reservedOne; uint reservedTwo;
};
RWByteAddressBuffer opaqueMask : register(u0, space3);
SamplerState atlasSampler : register(s0, space3);
Texture2D<float4> diffuseAtlas : register(t0, space1);

float4 Texel(uint i) {
    uint v = panels.Load(i * 4u);
    return float4(uint4(v, v >> 8, v >> 16, v >> 24) & 255u) / 255.0;
}
float4 Panel(uint startIndex, uint stride, int2 size, float2 uv) {
    float2 p = saturate(uv) * size - 0.5;
    int2 a = int2(floor(p));
    int2 b = clamp(a + 1, 0, size - 1);
    a = max(a, 0);
    float2 t = frac(p);
    uint lo = startIndex + a.y * stride;
    uint hi = startIndex + b.y * stride;
    return lerp(lerp(Texel(lo + a.x), Texel(lo + b.x), t.x), lerp(Texel(hi + a.x), Texel(hi + b.x), t.x), t.y);
}
static uint vtoonActivePanelBase = 0u;
#include "vtoon_packed_matcap.hlsli"
#include "vtoon_wet_gen9.hlsli"
#include "vtoon_buffer_core.hlsli"
#include "vtoon_profile_data.hlsli"
#ifdef VTOON_DAMAGE
#if !defined(VTOON_USE_TBN) || defined(VTOON_FUR)
#error VTOON_DAMAGE belongs to the tangent-frame variant without fur: TEXCOORD7 follows the tangent inputs, and the fins already declare it
#endif
// the wounds and the blood of the game's ped shader on the mask colour the overlay lights from (vtoon_damage_gen9.hlsli)
#define VTOON_DAMAGE_PED g9PedWater
#include "vtoon_damage_gen9.hlsli"
#define VTOON_DAMAGE_INPUT , float4 damageUv : TEXCOORD7
#else
#define VTOON_DAMAGE_INPUT
#endif
#ifdef VTOON_USE_TBN
#include "vtoon_bump_gen9.hlsli"
#include "vtoon_tbn_inputs.hlsli"
#endif
#ifdef VTOON_FUR
// the fins' share of the mask (behind the fur geometry shader): the overlay shades from the mask colour, so the fur AO and rim of the fin go in it
#include "vtoon_fur_data.hlsli"
#include "vtoon_fur_ps.hlsli"
// The pixel shader must take the geometry shader's outputs on the same hardware registers or the pipeline is refused (E_INVALIDARG, "Semantic
// 'TEXCOORD' is defined for mismatched hardware registers"): registers follow the order and the types of the declared inputs, so the whole
// output of vtoon_fur_gs.hlsl is declared here, in its order and with its types, whether this shader reads the element or not.
#ifdef VTOON_USE_TBN
#define VTOON_FUR_MID   // VTOON_TBN_INPUTS declares TEXCOORD3 to TEXCOORD6 with the same types
#else
#define VTOON_FUR_MID , float4 vertexIn : TEXCOORD3, float3 toEyeIn : TEXCOORD4, float3 tangentIn : TEXCOORD5, float3 bitangentIn : TEXCOORD6
#endif
#define VTOON_FUR_INPUT VTOON_FUR_MID , float4 damageIn : TEXCOORD7, float3 colorTermsIn : TEXCOORD2, float4 prevClipIn : TEXCOORD10, float2 furData : TEXCOORD11
#define VTOON_UV_NORMAL float4 uvFull : TEXCOORD0, float4 normalFull : TEXCOORD1
#else
#define VTOON_FUR_INPUT
#define VTOON_UV_NORMAL float2 uv : TEXCOORD0, float3 normal : TEXCOORD1
#endif

[earlydepthstencil]
#ifdef VTOON_USE_TBN
void MainMaskOnly(float4 pos : SV_Position, VTOON_UV_NORMAL,
                  VTOON_TBN_INPUTS VTOON_FUR_INPUT VTOON_DAMAGE_INPUT) {
#else
void MainMaskOnly(float4 pos : SV_Position, VTOON_UV_NORMAL VTOON_FUR_INPUT) {
#endif
#ifdef VTOON_FUR
    const float2 uv = uvFull.xy;
    const float3 normal = normalFull.xyz;
#endif
    // derivatives before any early return: the overlay shades the mip the screen size asks for, not mip 0
    const float2 uvAlongX = ddx(uv), uvAlongY = ddy(uv);
    const uint maskW = reservedOne & 0xFFFFu;
    const uint maskH = (reservedOne >> 16) & 0xFFFFu;
    if (maskW == 0u || maskH == 0u) return;
    const uint maskTag = MaskTagOf(opaqueMask.Load(kMaskCurrentFrame));

    int2 px = int2(pos.xy);
    if (px.x < 0 || px.y < 0 || px.x >= int(maskW) || px.y >= int(maskH)) return;

    uint width, height;
    diffuseAtlas.GetDimensions(width, height);
    if ((width != 2048u && width != 4096u && width != 8192u) || width != height) return;

    uint character = VToonCharacterId(diffuseAtlas);
    bool charSupported = VToonSupportsChar(character);
    if (!charSupported && !(character == 0u && allowUntagged != 0u)) return;

    uint charBank = charSupported ? VToonCharBank(character) : 0u;
    const uint kVToonPanelBankPixels = 1536u * 512u + 2048u * 2048u + 1024u * 512u;
    const uint panelBase = charBank * kVToonPanelBankPixels;
    vtoonActivePanelBase = panelBase;

    float4 texel = diffuseAtlas.SampleGrad(atlasSampler, uv, uvAlongX, uvAlongY);
    // rain_wetness travels in alphaBoost, which only the translucent pass reads
    const float wet = VToonPedWetness(pos.y, alphaBoost);
    float3 base = VToonWetAlbedo(texel.rgb, wet);
#ifdef VTOON_FUR
    {
        const uint4 furBankInfo = FurBank(character);  // the depth test already kept only the fin pixels the noise did not cut
        if (furBankInfo.x != 0u && (layer & (1u << 24)) == 0u) VToonFurPixel(furBankInfo.x, furBankInfo.y, furBankInfo.w, uv, furData, texel.a, base);
    }
#endif
    uint2 pixel = min(uint2(saturate(uv) * 512.0), 511u);
    uint id = (panels.Load(4u * (panelBase + pixel.y * 1536u + pixel.x)) & 255u);
    uint slotIdx = min((id + 8u) / 17u, 15u);
    VToonMaterialData m = ProfileForBank(charBank, slotIdx);

    bool cloth = m.flagsMisc.x < 0.5;
    bool skin = abs(m.flagsMisc.x - 1.0) < 0.5;
    bool face = abs(m.flagsMisc.x - 2.0) < 0.5;
    bool hair = m.flagsMisc.x > 3.5 && m.flagsMisc.x < 5.5;

    float3 n = normalize(normal); // not turned towards the camera: MainDeferredOverlay does that
#ifdef VTOON_USE_TBN
#ifdef VTOON_TEST_BUMPINESS
    const float mainBump = bumpiness; // offline test: the package built here may have no normal map
#else
    const float mainBump = bumpiness * VToonMainBumpiness(charBank);
#endif
    // Main + 2nd normal maps, as Legacy writes them into its G-buffer
    n = ApplyVToonNormalMapsBank(n, tangent, bitangent, uv, float4(uvAlongX, uvAlongY), mainBump, bumpMode, charBank);
#endif

#ifdef VTOON_DAMAGE
    // before the colour is packed: the overlay lights this pixel from the mask, so the blood has to be in it
    VToonPedDamage(damageUv, tangent, bitangent, skin || face, base, n);
#endif
    uint packedBase = uint(round(saturate(base.r) * 255.0)) |
                      (uint(round(saturate(base.g) * 255.0)) << 8) |
                      (uint(round(saturate(base.b) * 255.0)) << 16) |
                      ((slotIdx & 0xFFu) << 24);
    uint meta = (maskTag & 0xFFFFu) | ((charBank & 0xFFu) << 16) |
                (hair ? (1u << 24) : 0u) | (cloth ? (1u << 25) : 0u) |
                (skin ? (1u << 26) : 0u) | (face ? (1u << 27) : 0u);
    const float3 lumaWeights = float3(0.2126, 0.7152, 0.0722);
    float preDeferredLum = dot(base * base, lumaWeights);

    uint maskOff = MaskEntryOffset(px, maskW);
    opaqueMask.Store4(maskOff, uint4(packedBase, asuint(pos.z), meta, asuint(preDeferredLum)));
    uint packedNxy = f32tof16(n.x) | (f32tof16(n.y) << 16);
    uint packedNzS = f32tof16(n.z) | (f32tof16(saturate(m.tuningC.w)) << 16);
    opaqueMask.Store4(maskOff + 16u, uint4(asuint(uv.x), asuint(uv.y), packedNxy, packedNzS));
}
