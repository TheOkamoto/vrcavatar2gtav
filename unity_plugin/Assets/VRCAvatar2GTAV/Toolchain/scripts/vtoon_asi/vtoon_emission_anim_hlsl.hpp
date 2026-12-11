/*
 * vtoon_emission_anim_hlsl.hpp
 * ----------------------------
 * HLSL string piece: lilToon's blinking / scrolling emission, drawn by the VToon pass (vtoon_emission_anim.py writes
 * the strip and its numbers). Include after the VToonGlobalCB declaration (with `emisAnim`) and `vtoonLinearSamp`.
 */
R"HLSL(
Texture2DArray vtoonEmisTex : register(t24); // slice 0: effect number (r) + blend mask (g); 1..N: emission maps

float3 VToonAnimEmission(float2 atlasUv) {
    int count = (int)emisAnim[0].y;
    if (count <= 0) return float3(0.0, 0.0, 0.0);
    float width = 0.0, height = 0.0, layers = 0.0;
    vtoonEmisTex.GetDimensions(width, height, layers);
    float4 marker = vtoonEmisTex.Load(int4(int2(saturate(atlasUv) * float2(width - 1.0, height - 1.0)), 0, 0));
    int effect = (int)round(marker.r * 255.0) - 1;
    if (effect < 0 || effect >= count) return float3(0.0, 0.0, 0.0);
    float4 rect = emisAnim[1 + effect * 4];
    float4 st = emisAnim[2 + effect * 4];
    float4 scroll = emisAnim[3 + effect * 4];
    float4 blink = emisAnim[4 + effect * 4];
    float seconds = emisAnim[0].x;
    // lilCalcUV, in Unity's bottom-up material UV: tiling, rotation about the middle, then scroll
    float2 local = saturate((atlasUv - rect.xy) / max(rect.zw - rect.xy, float2(1e-5, 1e-5)));
    float2 uv = float2(local.x, 1.0 - local.y) * st.xy + st.zw;
    float si = 0.0, co = 1.0;
    sincos(scroll.z + scroll.w * seconds, si, co);
    float2 centred = uv - 0.5;
    uv = float2(centred.x * co - centred.y * si, centred.x * si + centred.y * co) + 0.5 + frac(scroll.xy * seconds);
    uv = frac(uv);
    float3 emission = vtoonEmisTex.SampleLevel(vtoonLinearSamp, float3(uv.x, 1.0 - uv.y, effect + 1), 0).rgb;
    float wave = sin(seconds * blink.z + blink.w) * 0.5 + 0.5; // lilCalcBlink
    if (blink.y > 0.5) wave = round(wave);
    return emission * emission * marker.g * lerp(1.0, wave, blink.x);
}
)HLSL"
