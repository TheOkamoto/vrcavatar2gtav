// lilToon Fur data (VToonTrace_fur.bin, see vtoon_fur_gen9.hpp): the parameter maps and noise slices of every avatar that has fur, read as raw
// RGBA8 from a root SRV so the geometry shader and the pixel shader need no descriptor heap. The layout of the slices is the one the
// Legacy writes (common_tools/vtoon_fur.py): 0 = region map (R noise slice, G/A log2 noise tiling u/v, B fin length), 1 = shape (R gravity,
// G AO, B -root offset, A layers + 4 cutout + 8 fur only), 2 = RGB fur direction in tangent space, A randomize, 3 = R mask, G length mask,
// B rim power, A rim strength; from slice 4 on the noise textures (R).
ByteAddressBuffer furBuf : register(t6, space3);

static const uint kFurSize = 512u;
static const uint kFurHeaderBytes = 512u;

// the header entry of the avatar whose id was read from the atlas: x = byte offset of its slices, y = how many slices, z = its id, w = byte
// offset of the mip chains of its noise slices (0 = none); all zero = this avatar has no fur
uint4 FurBank(uint charId) {
    uint banks = min(furBuf.Load(4u), 24u);  // kFurMaxBanks of vtoon_fur_validate.hpp = kProfileMaxBanks: the contract test keeps the three together
    for (uint bank = 0u; bank < banks; ++bank) {
        uint4 entry = furBuf.Load4(64u + 16u * bank);
        if (entry.z == charId && entry.y != 0u) return entry;
    }
    return uint4(0u, 0u, 0u, 0u);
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
// The mip chains of the noise slices (levels 1..9 of 512 down to 1, R only): one chain per noise slice, 349524 bytes each, level L after the
// (4^9 - 4^(10-L)) / 3 texels of the levels before it. The Legacy samples the array with mips, so a far fur stays an average and does not flicker.
static const uint kFurMipBytes = 349524u;
float FurNoiseMip(uint mipArea, uint noiseIndex, uint level, float2 uv) {
    level = clamp(level, 1u, 9u);  // the address below is computed from the level: it never leaves the chain
    const uint size = kFurSize >> level;
    const uint before = (262144u - (1u << (2u * (10u - level)))) / 3u;
    const float2 at = uv * float(size) - 0.5;
    const float2 mixAt = frac(at);
    const int2 first = int2(floor(at)) & int2(size - 1u, size - 1u);
    const int2 second = (first + 1) & int2(size - 1u, size - 1u);
    const uint chain = mipArea + noiseIndex * kFurMipBytes + before * 4u;
    const float topLeft = float(furBuf.Load(chain + (uint(first.y) * size + uint(first.x)) * 4u) & 255u);
    const float topRight = float(furBuf.Load(chain + (uint(first.y) * size + uint(second.x)) * 4u) & 255u);
    const float bottomLeft = float(furBuf.Load(chain + (uint(second.y) * size + uint(first.x)) * 4u) & 255u);
    const float bottomRight = float(furBuf.Load(chain + (uint(second.y) * size + uint(second.x)) * 4u) & 255u);
    return lerp(lerp(topLeft, topRight, mixAt.x), lerp(bottomLeft, bottomRight, mixAt.x), mixAt.y) * (1.0 / 255.0);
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

// trilinear: `lod` is the mip the screen footprint asks for (0 = the closest, negative the same); old files without mips stay at level 0.
// `lod` comes from derivatives, which are undefined for a pixel whose neighbours already returned (the mask shader returns early): a NaN or
// infinity must land on level 0 and never on an index computed from it, because the level decides an address in a root SRV buffer, where a
// read outside the buffer is a GPU fault (the game answers ERR_GFX_STATE).
float FurNoiseLod(uint bankOffset, uint mipArea, uint slice, float2 uv, float lod) {
    if (mipArea == 0u || !(lod > 0.0) || !isfinite(lod)) return FurNoise(bankOffset, slice, uv);
    lod = min(lod, 8.999);
    const uint lower = min((uint)floor(lod), 8u);
    const float lowerNoise = (lower == 0u) ? FurNoise(bankOffset, slice, uv) : FurNoiseMip(mipArea, slice - 4u, lower, uv);
    return lerp(lowerNoise, FurNoiseMip(mipArea, slice - 4u, lower + 1u, uv), frac(lod));
}
