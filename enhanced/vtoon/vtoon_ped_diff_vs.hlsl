// Test vertex shader for vtoon_ped_diff_test.cpp: a quad whose ten interpolants per corner come from a constant buffer (b14, space1 is part
// of the game's root signature), so the pixel shaders see arbitrary but identical inputs. Output order and types match the ped pixel shaders.
cbuffer Corners : register(b14, space1) { float4 gCorner[40]; }  // per corner: position, then the nine interpolants in register order

struct PedVertex {
    float4 pos : SV_Position;
    float4 uvWet : TEXCOORD0;
    float4 normalTat : TEXCOORD1;
    float4 vertex : TEXCOORD3;
    float3 toEye : TEXCOORD4;
    float3 tangent : TEXCOORD5;
    float3 bitangent : TEXCOORD6;
    float4 damage : TEXCOORD7;
    float3 colorTerms : TEXCOORD2;
    float4 prevClip : TEXCOORD10;
};

PedVertex MainPedDiffVs(uint id : SV_VertexID) {
    static const uint order[6] = {0, 1, 2, 2, 1, 3};
    const uint c = order[id] * 10u;
    PedVertex o;
    o.pos = gCorner[c + 0];
    o.uvWet = gCorner[c + 1];
    o.normalTat = gCorner[c + 2];
    o.vertex = gCorner[c + 3];
    o.toEye = gCorner[c + 4].xyz;
    o.tangent = gCorner[c + 5].xyz;
    o.bitangent = gCorner[c + 6].xyz;
    o.damage = gCorner[c + 7];
    o.colorTerms = gCorner[c + 8].xyz;
    o.prevClip = gCorner[c + 9];
    return o;
}
