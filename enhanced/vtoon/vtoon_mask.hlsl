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
float4 PackedMatcap(float2 uv) {
    return Panel(vtoonActivePanelBase + 1536u * 512u + 2048u * 2048u, 1024u, int2(1024, 512), uv);
}
#include "vtoon_wet_gen9.hlsli"
#include "vtoon_buffer_core.hlsli"
#include "vtoon_profiles.hlsli"
#ifdef VTOON_USE_TBN
#include "vtoon_bump_gen9.hlsli"
#include "vtoon_tbn_inputs.hlsli"
#endif

[earlydepthstencil]
#ifdef VTOON_USE_TBN
void MainMaskOnly(float4 pos : SV_Position, float2 uv : TEXCOORD0, float3 normal : TEXCOORD1,
                  VTOON_TBN_INPUTS) {
#else
void MainMaskOnly(float4 pos : SV_Position, float2 uv : TEXCOORD0, float3 normal : TEXCOORD1) {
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

    uint packedBase = uint(round(saturate(base.r) * 255.0)) |
                      (uint(round(saturate(base.g) * 255.0)) << 8) |
                      (uint(round(saturate(base.b) * 255.0)) << 16) |
                      ((slotIdx & 0xFFu) << 24);
    uint meta = (maskTag & 0xFFFFu) | ((charBank & 0xFFu) << 16) |
                (hair ? (1u << 24) : 0u) | (cloth ? (1u << 25) : 0u) |
                (skin ? (1u << 26) : 0u) | (face ? (1u << 27) : 0u) |
                (uint(round(wet * 15.0)) << 28); // wetness in 4 bits for the overlay (gloss)
    const float3 lumaWeights = float3(0.2126, 0.7152, 0.0722);
    float preDeferredLum = dot(base * base, lumaWeights);

    uint maskOff = MaskEntryOffset(px, maskW);
    opaqueMask.Store4(maskOff, uint4(packedBase, asuint(pos.z), meta, asuint(preDeferredLum)));
    uint packedNxy = f32tof16(n.x) | (f32tof16(n.y) << 16);
    uint packedNzS = f32tof16(n.z) | (f32tof16(saturate(m.tuningC.w)) << 16);
    opaqueMask.Store4(maskOff + 16u, uint4(asuint(uv.x), asuint(uv.y), packedNxy, packedNzS));
}
