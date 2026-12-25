/*
 * vtoon_tooning_hlsl.hpp
 * ======================
 * lilToon `lilTooningScale` (lil_common_functions.hlsl) for every cel step of the VToon shader. One string literal
 * piece #included first in kVToonCoreEvalHlsl (no include guard on purpose), so Rim Shade, Backlight, Reflection and
 * the shadow block all share one definition.
 *   - both edges of the ramp are clamped to 0..1 before the ramp is built (lilToon `saturate(border -+ blur / 2)`), so
 *     a border close to 0 or 1 never opens a ramp that starts below 0 (it used to light the middle of a surface);
 *   - the ramp is linear, like lilToon, not a smoothstep;
 *   - lilToon adds `fwidth(value) * _AAStrength` to the ramp width for anti-aliasing. That needs screen derivatives,
 *     which are undefined inside the early returns of the feature functions, so a fixed 0.004 floor stands in for it
 *     (the same width the old `max(blur * 0.5, 0.002)` floor gave).
 * `ComputeTooningRaw` is `lilTooningNoSaturateScale`: the shadow block multiplies it by the AO mask before the clamp
 * when _ShadowPostAO is on (lil_common_frag.hlsl 1019-1026). `rangeVal` is _ShadowBorderRange: the lower edge of the
 * ramp sits `rangeVal` further down (the ramp of lilToon `lns.w`, used for the border colour); 0 for a plain step.
 */
R"HLSL(
float ComputeTooningRaw(float lightVal, float borderVal, float blurVal, float rangeVal) {
    float borderMin = saturate(borderVal - blurVal * 0.5 - rangeVal);
    float borderMax = saturate(borderVal + blurVal * 0.5);
    return (lightVal - borderMin) / max(borderMax - borderMin, 0.004);
}

float ComputeTooningStep(float lightVal, float borderVal, float blurVal) {
    return saturate(ComputeTooningRaw(lightVal, borderVal, blurVal, 0.0));
}
)HLSL"
