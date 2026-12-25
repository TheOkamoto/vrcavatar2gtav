// Sun shadow of the translucent ped pass (the bangs, the veils, the sheer clothes): the Legacy's SampleForwardCsmShadow
// (scripts/vtoon_asi/vtoon_shaders_hlsl.hpp) on the Gen9 resources. Until now this pass lit with a sun shadow of 1, so a see-through garment
// in the shade of a tree or a house kept the sun on it, which the Legacy does not.
// The game's own pixel shader for these draws (PS_PedTextured_Four_..., the three Gen9Pass::Alpha pairs of PassFor; dump of 25/12/2026,
// research/handoff_enhanced.md) reads the same resources, so the registers are the game's:
//   b16 (g9Shadow)       rows 0..2 xyz  basis that takes the camera-relative position into shadow space (the Legacy's gCsmVars[0..2])
//                        row 0 w, row 1 w  distance fade; row 3: x, y, z  height fade (w = number of cascades)
//                        rows 8..11 xyz  scale of each cascade (gCsmVars[4..7]), rows 12..15 xyz  offset (gCsmVars[8..11])
//                        row 16  depth bias of each cascade (gCsmDepthBias), row 17  slope bias (gCsmDepthSlopeBias)
//                        row 18 zw  the texel step of one cascade (gCsmRes.zw)
//   t14 (g9SunShadowMap) the four cascades stacked in one texture, each 1/4 of the height
//   s10 space1           the game's comparison sampler
//   b2 rows 14 and 15    the camera forward axis and the camera position (g9DrawMtx, declared by the includer)
// Differences from the shader of the game, taken from the Legacy: a depth bias that grows with the slope of the surface (it needs
// derivatives, so the function is called by every pixel, never inside a branch), eight taps, the result squared.
cbuffer Gen9ShadowGlobals : register(b16, space0) { float4 g9Shadow[36]; };
Texture2D<float> g9SunShadowMap : register(t14, space0);
SamplerComparisonState g9SunShadowCmp : register(s10, space1);

// 1 = lit by the sun, 0 = in the shadow of the game's cascades. A frame in which the game did not hand over its shadow constants
// (everything zero) is lit: the old behaviour.
float VToonSunShadowTranslucent(float3 worldPos) {
    const float3 fromCamera = worldPos - g9DrawMtx[15].xyz;
    const float3 lightCoord = fromCamera.x * g9Shadow[0].xyz + fromCamera.y * g9Shadow[1].xyz + fromCamera.z * g9Shadow[2].xyz;
    const float3 casc0 = lightCoord * g9Shadow[8].xyz + g9Shadow[12].xyz;
    const float3 casc1 = lightCoord * g9Shadow[9].xyz + g9Shadow[13].xyz;
    const float3 casc2 = lightCoord * g9Shadow[10].xyz + g9Shadow[14].xyz;
    float3 casc3 = lightCoord * g9Shadow[11].xyz + g9Shadow[15].xyz;
    if (int(g9Shadow[3].w) == 3) casc3 = casc2;  // three cascades: the fourth slot repeats the third
    const float2 tapStep = g9Shadow[18].zw;
    const float boundHalf = (1.0 - tapStep.x * 1.5) * 0.5;
    int cascIdx = 3;
    float3 chosenCoord = casc3;
    float biasVal = g9Shadow[16].w;
    float slopeBiasVal = g9Shadow[17].w;
    if (max(abs(casc2.x), abs(casc2.y)) < boundHalf) { cascIdx = 2; chosenCoord = casc2; biasVal = g9Shadow[16].z; slopeBiasVal = g9Shadow[17].z; }
    if (max(abs(casc1.x), abs(casc1.y)) < boundHalf) { cascIdx = 1; chosenCoord = casc1; biasVal = g9Shadow[16].y; slopeBiasVal = g9Shadow[17].y; }
    if (max(abs(casc0.x), abs(casc0.y)) < boundHalf) { cascIdx = 0; chosenCoord = casc0; biasVal = g9Shadow[16].x; slopeBiasVal = g9Shadow[17].x; }
    const float2 sampleUv = float2(chosenCoord.x + 0.5, chosenCoord.y * 0.25 + (float(cascIdx) + 0.5) * 0.25);
    // slope-scaled bias: how fast the shadow-space depth changes across the screen (the Legacy's, one pixel at a time)
    const float dUdx = ddx(chosenCoord.x), dVdx = ddx(chosenCoord.y * 0.25), dZdx = ddx(chosenCoord.z);
    const float dUdy = ddy(chosenCoord.x), dVdy = ddy(chosenCoord.y * 0.25), dZdy = ddy(chosenCoord.z);
    const float det = dUdx * dVdy - dVdx * dUdy;
    float slopeTerm = 0.0;
    if (abs(det) > 1e-8 && (abs(biasVal) > 1e-7 || abs(slopeBiasVal) > 1e-7)) {
        const float invDet = 1.0 / det;
        const float dZdU = clamp(abs((dZdx * dVdy - dVdx * dZdy) * invDet), 0.0, 0.5);
        const float dZdV = clamp(abs((dUdx * dZdy - dZdx * dUdy) * invDet), 0.0, 0.5);
        slopeTerm = slopeBiasVal * (dZdU + dZdV);
    } else if (abs(slopeBiasVal) > 1e-7) {
        slopeTerm = abs(slopeBiasVal) * 0.25;
    }
    const float cmpDepth = chosenCoord.z - biasVal - slopeTerm;
    float pcfSum = 0.0;
    pcfSum += g9SunShadowMap.SampleCmpLevelZero(g9SunShadowCmp, sampleUv + float2(-0.35, 0.33) * tapStep, cmpDepth);
    pcfSum += g9SunShadowMap.SampleCmpLevelZero(g9SunShadowCmp, sampleUv + float2( 0.52,-0.25) * tapStep, cmpDepth);
    pcfSum += g9SunShadowMap.SampleCmpLevelZero(g9SunShadowCmp, sampleUv + float2(-0.48,-0.24) * tapStep, cmpDepth);
    pcfSum += g9SunShadowMap.SampleCmpLevelZero(g9SunShadowCmp, sampleUv + float2( 0.34, 0.24) * tapStep, cmpDepth);
    pcfSum += g9SunShadowMap.SampleCmpLevelZero(g9SunShadowCmp, sampleUv + float2(-0.82,-0.08) * tapStep, cmpDepth);
    pcfSum += g9SunShadowMap.SampleCmpLevelZero(g9SunShadowCmp, sampleUv + float2( 0.80, 0.08) * tapStep, cmpDepth);
    pcfSum += g9SunShadowMap.SampleCmpLevelZero(g9SunShadowCmp, sampleUv + float2( 0.06,-0.78) * tapStep, cmpDepth);
    pcfSum += g9SunShadowMap.SampleCmpLevelZero(g9SunShadowCmp, sampleUv + float2(-0.08, 0.80) * tapStep, cmpDepth);
    const float pcfVal = pcfSum * 0.125;
    const float rawShadow = pcfVal * pcfVal;
    const float camDepth = dot(fromCamera, g9DrawMtx[14].xyz);
    const float rangeFade = 1.0 - saturate(camDepth * g9Shadow[0].w + g9Shadow[1].w);
    const float edgeMask = saturate(max(abs(casc3.x), abs(casc3.y)) * 15.0 - 6.3);
    const float shadowed = min(rawShadow + rangeFade * edgeMask, 1.0);
    const float heightFade = sqrt(saturate(worldPos.z * g9Shadow[3].x + g9Shadow[3].y)) * g9Shadow[3].z;
    // no shadow constants from the game this frame: lit
    const bool haveConstants = dot(abs(g9Shadow[8].xyz) + abs(g9Shadow[9].xyz) + abs(g9Shadow[10].xyz), float3(1.0, 1.0, 1.0)) > 1e-6;
    return haveConstants ? saturate(shadowed - heightFade * shadowed) : 1.0;
}
