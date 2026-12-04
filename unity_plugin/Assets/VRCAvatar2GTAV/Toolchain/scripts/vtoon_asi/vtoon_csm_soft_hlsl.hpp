/*
 * vtoon_csm_soft_hlsl.hpp
 * =======================
 * Softened sun shadow for the VToon deferred overlay. One string literal piece #included right after the overlay's
 * texture declarations (no include guard on purpose).
 * GTA V resolves its cascaded sun shadow into the alpha of the G-buffer spec target per pixel. On a close-up ped the
 * cascade texels are larger than the features of the face, so bangs and ears cast blocky, flickering patches that
 * lilToon's cel border turns into hard white blotches (seen around the mouth and chin in front sun). The term is
 * averaged over a small screen-space disk (radius ~0.8 % of the screen height) using only pixels of the same
 * character (VToon mask), so the background's shadow never bleeds in. Generic: nothing per avatar.
 */
R"HLSL(
static const float2 kVToonCsmDisk[12] = {
    float2(-0.326, -0.406), float2(-0.840, -0.074), float2(-0.696, 0.457), float2(-0.203, 0.621),
    float2(0.962, -0.195), float2(0.473, -0.480), float2(0.519, 0.767), float2(0.185, -0.893),
    float2(0.507, 0.064), float2(0.896, 0.412), float2(-0.322, -0.933), float2(-0.792, -0.598)
};

float SoftVToonCsm(int2 pxCoord, float centerCsm, float charId, uint sampleIdx) {
    uint dimW, dimH;
#ifdef VTOON_MSAA
    uint dimSamples;
    vtoonMaskTex.GetDimensions(dimW, dimH, dimSamples);
#else
    vtoonMaskTex.GetDimensions(dimW, dimH);
#endif
    float radiusPx = max(2.0, (float)dimH * 0.008);
    float sumVal = saturate(centerCsm);
    float sumWeight = 1.0;
    [unroll] for (int tapIdx = 0; tapIdx < 12; ++tapIdx) {
        int2 tapAt = pxCoord + int2(round(kVToonCsmDisk[tapIdx] * radiusPx));
#ifdef VTOON_MSAA
        float tapChar = floor(vtoonMaskTex.Load(tapAt, sampleIdx).x + 0.01);
        float tapCsm = gBufSpecTex.Load(tapAt, sampleIdx).w;
#else
        float tapChar = floor(vtoonMaskTex.Load(int3(tapAt, 0)).x + 0.01);
        float tapCsm = gBufSpecTex.Load(int3(tapAt, 0)).w;
#endif
        float tapWeight = (abs(tapChar - charId) < 0.25) ? 1.0 : 0.0; // outside the screen the mask reads 0
        sumVal += saturate(tapCsm) * tapWeight;
        sumWeight += tapWeight;
    }
    return sumVal / sumWeight;
}
)HLSL"
