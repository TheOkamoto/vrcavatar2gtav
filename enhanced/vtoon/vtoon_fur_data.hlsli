// lilToon Fur data (VToonTrace_fur.bin, see vtoon_fur_gen9.hpp): the parameter maps and noise slices of every avatar that has fur, read as raw
// RGBA8 from a root SRV so the geometry shader and the pixel shader need no descriptor heap. The layout of the slices is the one the
// Legacy writes (common_tools/vtoon_fur.py): 0 = region map (R noise slice, G/A log2 noise tiling u/v, B fin length), 1 = shape (R gravity,
// G AO, B -root offset, A layers + 4 cutout + 8 fur only), 2 = RGB fur direction in tangent space, A randomize, 3 = R mask, G length mask,
// B rim power, A rim strength; from slice 4 on the noise textures (R).
ByteAddressBuffer furBuf : register(t6, space3);

static const uint kFurSize = 512u;
static const uint kFurHeaderBytes = 512u;

// x = the byte offset of the slices of the avatar whose id was read from the atlas, y = how many slices it has; (0, 0) = this avatar has no fur
uint2 FurBank(uint charId) {
    uint banks = min(furBuf.Load(4u), 16u);
    for (uint bank = 0u; bank < banks; ++bank) {
        uint4 entry = furBuf.Load4(64u + 16u * bank);
        if (entry.z == charId && entry.y != 0u) return entry.xy;
    }
    return uint2(0u, 0u);
}
uint FurBankOffset(uint charId) { return FurBank(charId).x; }
float4 FurTexel(uint bankOffset, uint slice, int2 texel) {
    uint raw = furBuf.Load(bankOffset + ((slice * kFurSize + uint(texel.y)) * kFurSize + uint(texel.x)) * 4u);
    return float4(raw & 255u, (raw >> 8u) & 255u, (raw >> 16u) & 255u, raw >> 24u) * (1.0 / 255.0);
}
// a map in atlas space: the texel of this atlas uv, like the Legacy's FurStripTap
float4 FurMapTap(uint bankOffset, uint slice, float2 atlasUv) {
    return FurTexel(bankOffset, slice, int2(saturate(atlasUv) * float(kFurSize - 1u) + 0.5));
}
// a noise slice, repeating, bilinear at mip 0 (the Legacy sampled the array with a wrapping sampler)
float FurNoise(uint bankOffset, uint slice, float2 uv) {
    float2 at = uv * float(kFurSize) - 0.5;
    float2 mixAt = frac(at);
    int2 first = int2(floor(at)) & int2(kFurSize - 1u, kFurSize - 1u);
    int2 second = (first + 1) & int2(kFurSize - 1u, kFurSize - 1u);
    float topLeft = FurTexel(bankOffset, slice, first).r, topRight = FurTexel(bankOffset, slice, int2(second.x, first.y)).r;
    float bottomLeft = FurTexel(bankOffset, slice, int2(first.x, second.y)).r, bottomRight = FurTexel(bankOffset, slice, second).r;
    return lerp(lerp(topLeft, topRight, mixAt.x), lerp(bottomLeft, bottomRight, mixAt.x), mixAt.y);
}
