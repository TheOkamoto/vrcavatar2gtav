// Blinking / scrolling lilToon emission of the deferred overlay (port of Legacy vtoon_emission_anim_hlsl.hpp).
// vtoon_gen9_profiles.py packs one blob per character (the VMC2 directory when there are several), laid out as:
//   u32 effects, u32 slices, u32 slice size, u32 reserved, 8 x 16 float effect numbers (atlas rect, tiling + offset,
//   scroll + rotation, blink), then RGBA8 slices stacked top to bottom: slice 0 = marker (R = effect number + 1,
//   G = blend mask), slice 1..N = the emission map of each effect, already multiplied by its colour.
ByteAddressBuffer emisBuf : register(t4, space3);

static const uint kVToonEmisNone = 0xFFFFFFFFu;

uint VToonEmisBankBase(uint bank) {
    if (emisBuf.Load(0) == 0x32434D56u) { // "VMC2": directory of (byte offset, byte length) per character
        if (bank >= emisBuf.Load(4)) return kVToonEmisNone;
        return emisBuf.Load(8u + bank * 8u);
    }
    return bank == 0u ? 0u : kVToonEmisNone;
}

uint VToonEmisPacked(uint stripBase, uint sliceSize, uint slice, uint2 xy) {
    return emisBuf.Load(stripBase + ((slice * sliceSize + xy.y) * sliceSize + xy.x) * 4u);
}

float3 VToonEmisTexel(uint stripBase, uint sliceSize, uint slice, int2 xy) {
    // clamp to the edge texel like the Legacy sampler (the animated uv is already wrapped with frac)
    uint2 edge = uint2(clamp(xy, int2(0, 0), int2(int(sliceSize) - 1, int(sliceSize) - 1)));
    uint packed = VToonEmisPacked(stripBase, sliceSize, slice, edge);
    return float3(packed & 255u, (packed >> 8u) & 255u, (packed >> 16u) & 255u) * (1.0 / 255.0);
}

float3 VToonAnimEmission(float2 atlasUv, uint bank, float seconds) {
    uint base = VToonEmisBankBase(bank);
    if (base == kVToonEmisNone) return float3(0.0, 0.0, 0.0);
    uint count = emisBuf.Load(base);
    uint slices = emisBuf.Load(base + 4u);
    uint sliceSize = emisBuf.Load(base + 8u);
    if (count == 0u || slices < 2u || sliceSize < 4u) return float3(0.0, 0.0, 0.0);
    const uint stripBase = base + 16u + 512u;
    uint marker = VToonEmisPacked(stripBase, sliceSize, 0u, uint2(saturate(atlasUv) * float(sliceSize - 1u)));
    int effect = int(marker & 255u) - 1;
    if (effect < 0 || effect >= int(count) || uint(effect) + 1u >= slices) return float3(0.0, 0.0, 0.0);
    float blendMask = float((marker >> 8u) & 255u) * (1.0 / 255.0);
    uint numbers = base + 16u + uint(effect) * 64u;
    float4 rect = asfloat(emisBuf.Load4(numbers));
    float4 st = asfloat(emisBuf.Load4(numbers + 16u));
    float4 scroll = asfloat(emisBuf.Load4(numbers + 32u));
    float4 blink = asfloat(emisBuf.Load4(numbers + 48u));
    // lilCalcUV, in Unity's bottom-up material UV: tiling, rotation about the middle, then scroll
    float2 local = saturate((atlasUv - rect.xy) / max(rect.zw - rect.xy, float2(1e-5, 1e-5)));
    float2 effectUv = float2(local.x, 1.0 - local.y) * st.xy + st.zw;
    float si = 0.0, co = 1.0;
    sincos(scroll.z + scroll.w * seconds, si, co);
    float2 centred = effectUv - 0.5;
    effectUv = float2(centred.x * co - centred.y * si, centred.x * si + centred.y * co) + 0.5 + frac(scroll.xy * seconds);
    effectUv = frac(effectUv);
    // bilinear fetch of the effect slice, wrapping like a repeat sampler
    float2 texel = float2(effectUv.x, 1.0 - effectUv.y) * float(sliceSize) - 0.5;
    int2 corner = int2(floor(texel));
    float2 blend = texel - floor(texel);
    uint slice = uint(effect) + 1u;
    float3 top = lerp(VToonEmisTexel(stripBase, sliceSize, slice, corner), VToonEmisTexel(stripBase, sliceSize, slice, corner + int2(1, 0)), blend.x);
    float3 bottom = lerp(VToonEmisTexel(stripBase, sliceSize, slice, corner + int2(0, 1)), VToonEmisTexel(stripBase, sliceSize, slice, corner + int2(1, 1)), blend.x);
    float3 emission = lerp(top, bottom, blend.y);
    float wave = sin(seconds * blink.z + blink.w) * 0.5 + 0.5; // lilCalcBlink
    if (blink.y > 0.5) wave = round(wave);
    return emission * emission * blendMask * lerp(1.0, wave, blink.x);
}
