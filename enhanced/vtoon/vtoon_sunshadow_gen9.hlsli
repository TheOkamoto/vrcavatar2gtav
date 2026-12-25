// Sun shadow of the translucent ped pass (the bangs, the veils, the sheer clothes): the Legacy's SampleForwardCsmShadow
// (scripts/vtoon_asi/vtoon_shaders_hlsl.hpp) on the Gen9 resources. Until now this pass lit with a sun shadow of 1, so a see-through garment
// in the shade of a tree or a house kept the sun on it, which the Legacy does not.
// The game's own pixel shaders for these draws (PS_PedTextured_Four_..., the three Gen9Pass::Alpha pairs of PassFor; dump of 25/12/2026,
// research/handoff_enhanced.md; all three bind cb16, t14 and s10 space1) read the same resources, so the registers are the game's:
//   b16 (g9Shadow)       rows 0..2 xyz  basis that takes the camera-relative position into shadow space (the Legacy's gCsmVars[0..2])
//                        row 0 w, row 1 w  distance fade; row 3: x, y, z  height fade (w = number of cascades, read by the game as fptosi == 3)
//                        rows 8..11 xyz  scale of each cascade (gCsmVars[4..7]), rows 12..15 xyz  offset (gCsmVars[8..11])
//                        row 16  depth bias of each cascade (gCsmDepthBias), row 18 zw  the texel step of one cascade (gCsmRes.zw)
//                        row 17  slope bias of each cascade (gCsmDepthSlopeBias): NOT read by the game's translucent shaders, which have no slope
//                        term; it is the Legacy's layout of the same constants and its values were not checked in a game dump. If a frame
//                        shows banding on a sloped garment, look here first.
//   t14 (g9SunShadowMap) the four cascades stacked in one texture, each 1/4 of the height
//   s10 space1           the game's comparison sampler
//   b2 rows 14 and 15    the camera axis and the camera position (g9DrawMtx, declared by the includer). Row 14 is row 2 of the game's inverse view
//                        matrix; the game's shader and the Legacy take the depth as dot(camera - pixel, row 14).
// Differences from the shader of the game, taken from the Legacy: a depth bias that grows with the slope of the surface, eight taps, the result
// squared. The slope needs the screen derivatives of the position in shadow space; they come from the derivatives of the WORLD position, taken
// by the caller before any discard (the projection is affine in the world position, so this is exact inside a cascade), which makes this
// function free of ddx/ddy: it can sit behind a branch.
cbuffer Gen9ShadowGlobals : register(b16, space0) { float4 g9Shadow[36]; };
Texture2D<float> g9SunShadowMap : register(t14, space0);
SamplerComparisonState g9SunShadowCmp : register(s10, space1);

// 1 = lit by the sun, 0 = in the shadow of the game's cascades; NOT saturated (the caller saturates, so a probe can still see a NaN).
// A frame in which the game did not hand over its shadow constants (everything zero) is lit: the old behaviour.
float VToonSunShadowTranslucent(float3 worldPos, float3 dWorldDx, float3 dWorldDy) {
    const bool haveConstants = dot(abs(g9Shadow[8].xyz) + abs(g9Shadow[9].xyz) + abs(g9Shadow[10].xyz), float3(1.0, 1.0, 1.0)) > 1e-6;
    if (!haveConstants) return 1.0;  // the constants are uniform: nothing below runs for a frame without them
    const float3 fromCamera = worldPos - g9DrawMtx[15].xyz;
    const float3 lightCoord = fromCamera.x * g9Shadow[0].xyz + fromCamera.y * g9Shadow[1].xyz + fromCamera.z * g9Shadow[2].xyz;
    const float3 casc0 = lightCoord * g9Shadow[8].xyz + g9Shadow[12].xyz;
    const float3 casc1 = lightCoord * g9Shadow[9].xyz + g9Shadow[13].xyz;
    const float3 casc2 = lightCoord * g9Shadow[10].xyz + g9Shadow[14].xyz;
    float3 casc3 = lightCoord * g9Shadow[11].xyz + g9Shadow[15].xyz;
    float3 scale3 = g9Shadow[11].xyz;
    // three cascades: the game copies the third into the fourth slot and keeps the fourth as the index of everything beyond (its strip of
    // the map is the one nothing was drawn into, so beyond the last cascade the sample is lit). The dump of the game's shader does the same.
    if (int(g9Shadow[3].w) == 3) { casc3 = casc2; scale3 = g9Shadow[10].xyz; }
    const float2 tapStep = g9Shadow[18].zw;
    const float boundHalf = (1.0 - tapStep.x * 1.5) * 0.5;
    int cascIdx = 3;
    float3 chosenCoord = casc3, chosenScale = scale3;
    float biasVal = g9Shadow[16].w;
    float slopeBiasVal = g9Shadow[17].w;
    if (max(abs(casc2.x), abs(casc2.y)) < boundHalf) { cascIdx = 2; chosenCoord = casc2; chosenScale = g9Shadow[10].xyz; biasVal = g9Shadow[16].z; slopeBiasVal = g9Shadow[17].z; }
    if (max(abs(casc1.x), abs(casc1.y)) < boundHalf) { cascIdx = 1; chosenCoord = casc1; chosenScale = g9Shadow[9].xyz; biasVal = g9Shadow[16].y; slopeBiasVal = g9Shadow[17].y; }
    if (max(abs(casc0.x), abs(casc0.y)) < boundHalf) { cascIdx = 0; chosenCoord = casc0; chosenScale = g9Shadow[8].xyz; biasVal = g9Shadow[16].x; slopeBiasVal = g9Shadow[17].x; }
    const float2 sampleUv = float2(chosenCoord.x + 0.5, chosenCoord.y * 0.25 + (float(cascIdx) + 0.5) * 0.25);
    // slope-scaled bias: how fast the shadow-space depth changes across the screen, from the world derivatives through the affine projection
    const float3 dLightDx = dWorldDx.x * g9Shadow[0].xyz + dWorldDx.y * g9Shadow[1].xyz + dWorldDx.z * g9Shadow[2].xyz;
    const float3 dLightDy = dWorldDy.x * g9Shadow[0].xyz + dWorldDy.y * g9Shadow[1].xyz + dWorldDy.z * g9Shadow[2].xyz;
    const float3 dCascDx = dLightDx * chosenScale, dCascDy = dLightDy * chosenScale;
    const float dUdx = dCascDx.x, dVdx = dCascDx.y * 0.25, dZdx = dCascDx.z;
    const float dUdy = dCascDy.x, dVdy = dCascDy.y * 0.25, dZdy = dCascDy.z;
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
    const float camDepth = dot(-fromCamera, g9DrawMtx[14].xyz);  // camera minus pixel, as the game's shader and the Legacy do
    const float rangeFade = 1.0 - saturate(camDepth * g9Shadow[0].w + g9Shadow[1].w);
    const float edgeMask = saturate(max(abs(casc3.x), abs(casc3.y)) * 15.0 - 6.3);
    const float shadowed = min(rawShadow + rangeFade * edgeMask, 1.0);
    const float heightFade = sqrt(saturate(worldPos.z * g9Shadow[3].x + g9Shadow[3].y)) * g9Shadow[3].z;
    return shadowed - heightFade * shadowed;
}
