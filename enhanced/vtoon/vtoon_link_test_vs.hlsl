// Offline test only: a full-screen triangle with the output layout of the game's character vertex shader.
// Pixel shaders link by register, so the semantics and their order here must stay the game's.
struct GameVertex {
    float4 pos : SV_Position;
    float4 uv : TEXCOORD0;
    float4 normal : TEXCOORD1;
    float4 extra3 : TEXCOORD3;
    float3 extra4 : TEXCOORD4;
    float3 tangent : TEXCOORD5;
    float3 bitangent : TEXCOORD6;
    float4 extra7 : TEXCOORD7;
    float3 extra2 : TEXCOORD2;
    float4 extra10 : TEXCOORD10;
};

GameVertex MainLinkVertex(uint vertex : SV_VertexID) {
    GameVertex o = (GameVertex)0;
    const float2 corner = float2((vertex << 1) & 2, vertex & 2);
    o.pos = float4(corner * float2(2.0, -2.0) + float2(-1.0, 1.0), 0.5, 1.0);
    o.uv = float4(0.25, 0.25, 0.0, 0.0);
    o.normal = float4(0.0, 0.0, 1.0, 0.0);
    o.tangent = float3(1.0, 0.0, 0.0);
    o.bitangent = float3(0.0, 1.0, 0.0);
    o.extra7 = float4(0.5, 0.5, 0.2, 0.0);  // the damage coordinates of a ped with a wound: u, v, zone scale, zone offset
    return o;
}

// ped_alpha (translucent) layout: TEXCOORD0..6 on registers 0..6 and the position last.
struct GameAlphaVertex {
    float2 uv : TEXCOORD0;
    float3 normal : TEXCOORD1;
    float4 world : TEXCOORD2;
    float4 color : TEXCOORD3;
    float3 extra4 : TEXCOORD4;
    float3 tangent : TEXCOORD5;
    float3 bitangent : TEXCOORD6;
    float4 pos : SV_Position;
};

GameAlphaVertex MainLinkAlphaVertex(uint vertex : SV_VertexID) {
    GameAlphaVertex o = (GameAlphaVertex)0;
    const float2 corner = float2((vertex << 1) & 2, vertex & 2);
    o.pos = float4(corner * float2(2.0, -2.0) + float2(-1.0, 1.0), 0.5, 1.0);
    return o;
}
