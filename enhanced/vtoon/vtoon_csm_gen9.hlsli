// Sun shadow of the character, ported from Legacy vtoon_csm_soft_hlsl.hpp (SoftVToonCsm).
// GTA V resolves its cascaded sun shadow into the alpha of the G-buffer specular target; on a close-up ped the
// cascade texels are larger than the features of the face, so the term is averaged over a small screen-space disk
// using only pixels of the same character. The includer defines:
//   VTOON_CSM_SHADOW(at)                  the game's sun shadow of a pixel
//   VTOON_CSM_SAME(at, width, tag, bank)  the pixel belongs to this character in this frame
static const float2 kVToonCsmDisk[12] = {
    float2(-0.326, -0.406), float2(-0.840, -0.074), float2(-0.696, 0.457), float2(-0.203, 0.621),
    float2(0.962, -0.195), float2(0.473, -0.480), float2(0.519, 0.767), float2(0.185, -0.893),
    float2(0.507, 0.064), float2(0.896, 0.412), float2(-0.322, -0.933), float2(-0.792, -0.598)
};

float SoftVToonCsm(int2 pxCoord, int2 size, uint tag, uint bank) {
    float radiusPx = max(2.0, (float)size.y * 0.008);
    float sumVal = saturate(VTOON_CSM_SHADOW(pxCoord));
    float sumWeight = 1.0;
    [unroll] for (int tapIdx = 0; tapIdx < 12; ++tapIdx) {
        int2 tapAt = clamp(pxCoord + int2(round(kVToonCsmDisk[tapIdx] * radiusPx)), int2(0, 0), size - 1);
        float tapWeight = VTOON_CSM_SAME(tapAt, (uint)size.x, tag, bank) ? 1.0 : 0.0;
        sumVal += saturate(VTOON_CSM_SHADOW(tapAt)) * tapWeight;
        sumWeight += tapWeight;
    }
    return sumVal / sumWeight;
}
