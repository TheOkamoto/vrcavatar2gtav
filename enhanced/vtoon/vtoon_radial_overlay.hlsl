// The radial wheel of the expression menu, drawn in screen space over the frame of the game (the D3D12 twin of the D3D11 shader of the Legacy,
// scripts/vtoon_asi/u2r/u2r_radial_overlay.hpp): coloured triangles in the first pass, the icon atlas and the text texture (alpha over colour) in the others.
// Built by build_trace.bat (dxc, vs_6_0 and ps_6_0) into vtoon_radial_vs.inc / vtoon_radial_ps.inc.
cbuffer RadialMode : register(b0) {
    float4 modeParams;  // x > 0.5: the pixel is the colour times the texture
};
Texture2D<float4> overlayTex : register(t0);
SamplerState overlaySampler : register(s0);

struct RadialVertexIn {
    float2 posNdc : POSITION;
    float2 texUv : TEXCOORD0;
    float4 color : COLOR0;
};
struct RadialVertexOut {
    float4 svPos : SV_Position;
    float2 texUv : TEXCOORD0;
    float4 color : COLOR0;
};

RadialVertexOut MainRadialVs(RadialVertexIn input) {
    RadialVertexOut output;
    output.svPos = float4(input.posNdc, 0.0, 1.0);
    output.texUv = input.texUv;
    output.color = input.color;
    return output;
}

float4 MainRadialPs(RadialVertexOut input) : SV_Target0 {
    float4 color = input.color;
    if (modeParams.x > 0.5) color *= overlayTex.Sample(overlaySampler, input.texUv);
    return color;
}
