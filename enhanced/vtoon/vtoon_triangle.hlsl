// Offscreen test inputs only. No assumption about the game's vertex layout.
struct Vertex {
#ifndef TEST_ALPHA
    float4 position : SV_Position;
#endif
#ifdef TEST_OVERLAY
    float4 screen : TEXCOORD0;
    float4 ray : TEXCOORD1;
#else
    float2 atlas : TEXCOORD0;
    float3 normal : TEXCOORD1;
#ifdef TEST_ALPHA
    float4 world : TEXCOORD2;
#endif
    float4 color : TEXCOORD3;
#ifdef TEST_ALPHA
    // MainForwardAlpha starts TEXCOORD0 at register 0.
    float4 position : SV_Position;
#endif
#ifdef TEST_STANDARD
    float3 extra : TEXCOORD4;
    float3 tangent : TEXCOORD5;
    float3 bitangent : TEXCOORD6;
#endif
#endif
};

Vertex MainTriangle(uint index : SV_VertexID) {
    float2 coord = float2((index << 1) & 2, index & 2);
    Vertex output;
    output.position = float4(coord * float2(2, -2) + float2(-1, 1), 0.75, 1);
#ifdef TEST_OVERLAY
    output.screen = float4(coord, 0, 1);
    output.ray = float4(0, 1, -1, 1);
#else
    output.atlas = coord;
    output.normal = float3(0, 0, 1);
#ifdef TEST_ALPHA
    output.world = float4(0, 0, 0, 1);
#endif
    output.color = 1;
#ifdef TEST_STANDARD
    output.extra = 0;
    output.tangent = float3(1, 0, 0);
    output.bitangent = float3(0, 1, 0);
#endif
#endif
    return output;
}
