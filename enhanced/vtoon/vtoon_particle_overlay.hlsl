// The particle sprites of the avatar, drawn in screen space over the frame of the game (the D3D12 twin of the D3D11 shader of the Legacy, kU2RParticleHlsl in
// scripts/vtoon_asi/u2r/u2r_particle_overlay.hpp): one texture per run of sprites, `colour * texture + plus` where `plus` is the additive colour of the effect.
// Built by build_trace.bat (dxc, vs_6_0 and ps_6_0) into vtoon_particle_vs.inc / vtoon_particle_ps.inc.
Texture2D<float4> spriteTex : register(t0);
SamplerState spriteSampler : register(s0);

struct ParticleVertexIn {
    float2 posNdc : POSITION;
    float2 texUv : TEXCOORD0;
    float4 color : COLOR0;
    float4 plus : COLOR1;
};
struct ParticleVertexOut {
    float4 svPos : SV_Position;
    float2 texUv : TEXCOORD0;
    float4 color : COLOR0;
    float4 plus : COLOR1;
};

ParticleVertexOut MainParticleVs(ParticleVertexIn input) {
    ParticleVertexOut output;
    output.svPos = float4(input.posNdc, 0.0, 1.0);
    output.texUv = input.texUv;
    output.color = input.color;
    output.plus = input.plus;
    return output;
}

float4 MainParticlePs(ParticleVertexOut input) : SV_Target0 {
    return saturate(spriteTex.Sample(spriteSampler, input.texUv) * input.color + float4(input.plus.rgb, 0.0));
}
