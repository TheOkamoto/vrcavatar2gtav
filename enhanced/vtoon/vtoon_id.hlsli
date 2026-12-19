// Read the builder's two BC-aligned blocks from the base mip of a UNORM atlas.
// An sRGB view needs conversion back to encoded values before decoding the ID.
uint VToonCharacterId(Texture2D<float4> atlas) {
    uint width, height;
    atlas.GetDimensions(width, height);
    if (width < 16 || height < 16) return 0;
    uint3 first = uint3(round(saturate(atlas.Load(int3(width - 6, height - 2, 0)).rgb) * 255));
    uint3 second = uint3(round(saturate(atlas.Load(int3(width - 2, height - 2, 0)).rgb) * 255));
    if (first.r < 210 || first.g > 45 || first.b < 210 || second.g < 210 || second.b > 48) return 0;
    return (((second.r + 8) / 16) & 15) + (second.b >= 32 ? 16 : 0);
}
