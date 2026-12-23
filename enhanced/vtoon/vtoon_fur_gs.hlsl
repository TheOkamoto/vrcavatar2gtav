// lilToon Fur, geometry shader of the Enhanced: between the game's ped vertex shader and our pixel shader it grows the fins of lilToon's fur
// shaders (lil_common_vert_fur.hlsl) from every triangle whose material has fur. It emits ONLY the fins, as strips with their roots on the
// triangle and their tips moved along the fur vector: the base surface is drawn by the draw that was already there. The draw runs with
// the cull mode off, so a fin is seen from both sides.
//
// The game's root signature has three descriptor tables visible to every stage, so the shader reads what the pixel shader reads: the atlas
// (t0 space1, whose watermark names the avatar) and the camera of the misc globals (b5). The tip is moved in clip space with the camera of
// the frame: x and y by the right and up axes, w by the forward axis, z untouched (the game's depth is reversed and infinite, so z / w
// is near / w), scaled by the projection of the rendered camera (b1 space3, set by the ASI per draw).
#include "vtoon_id.hlsli"
#include "vtoon_fur_data.hlsli"

Texture2D<float4> diffuseAtlas : register(t0, space1);
cbuffer MiscGlobals : register(b5, space0) { float4 gMisc[25]; }
cbuffer FurDraw : register(b1, space3) {
    float4 furCamera;  // x = 1 / tan(fov / 2) of the rendered camera, y = mode (2: emit nothing, a cost probe)
}

struct FurGsInput {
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
struct FurGsOutput {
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
    float2 furData : TEXCOORD11;  // x = lilToon furLayer (0 root, 1 tip), y = fur rim fresnel
};

// lilToon fin factors for _FurLayerNum 2 (first 6) and 3 (all 12); layer 1 uses the three corners
static const float3 kFurFactors[12] = {
    float3(1.0, 0.0, 0.0), float3(0.0, 0.5, 0.5), float3(0.0, 1.0, 0.0), float3(0.5, 0.0, 0.5),
    float3(0.0, 0.0, 1.0), float3(0.5, 0.5, 0.0), float3(1.0, 4.0, 1.0) / 6.0, float3(0.0, 0.5, 0.5),
    float3(1.0, 1.0, 4.0) / 6.0, float3(0.5, 0.0, 0.5), float3(4.0, 1.0, 1.0) / 6.0, float3(0.5, 0.5, 0.0)
};
static const float3 kFurCorners[3] = {float3(1.0, 0.0, 0.0), float3(0.0, 1.0, 0.0), float3(0.0, 0.0, 1.0)};

// a zero vector (a degenerate triangle, a vertex without tangent) stays zero instead of becoming NaN
float3 SafeNormalize(float3 vec) { return vec * rsqrt(max(dot(vec, vec), 1e-12)); }

// Stable per-vertex random direction (lilToon hashes the vertex id; the atlas uv is as stable here)
float3 FurVertexNoise(float2 keyUv) {
    uint2 keyBits = asuint(keyUv);
    uint3 hashVal = (keyBits.x * 3u + keyBits.y * 7u + 1u) * uint3(1597334677u, 3812015801u, 2912667907u);
    float3 noiseVec = float3(hashVal) * (2.0 / 4294967295.0) - 1.0;
    return noiseVec / max(length(noiseVec), 1e-4);
}

FurGsOutput FurBlend(FurGsInput tri[3], float3 factor) {
    FurGsOutput o;
    o.pos = tri[0].pos * factor.x + tri[1].pos * factor.y + tri[2].pos * factor.z;
    o.uvWet = tri[0].uvWet * factor.x + tri[1].uvWet * factor.y + tri[2].uvWet * factor.z;
    o.normalTat = tri[0].normalTat * factor.x + tri[1].normalTat * factor.y + tri[2].normalTat * factor.z;
    o.vertex = tri[0].vertex * factor.x + tri[1].vertex * factor.y + tri[2].vertex * factor.z;
    o.toEye = tri[0].toEye * factor.x + tri[1].toEye * factor.y + tri[2].toEye * factor.z;
    o.tangent = tri[0].tangent * factor.x + tri[1].tangent * factor.y + tri[2].tangent * factor.z;
    o.bitangent = tri[0].bitangent * factor.x + tri[1].bitangent * factor.y + tri[2].bitangent * factor.z;
    o.damage = tri[0].damage * factor.x + tri[1].damage * factor.y + tri[2].damage * factor.z;
    o.colorTerms = tri[0].colorTerms * factor.x + tri[1].colorTerms * factor.y + tri[2].colorTerms * factor.z;
    o.prevClip = tri[0].prevClip * factor.x + tri[1].prevClip * factor.y + tri[2].prevClip * factor.z;
    o.furData = float2(0.0, 0.0);
    return o;
}

[maxvertexcount(26)]
void MainFurGs(triangle FurGsInput tri[3], inout TriangleStream<FurGsOutput> stream) {
    if (furCamera.y > 1.5 && furCamera.y < 2.5) return;
    const uint bankOffset = FurBankOffset(VToonCharacterId(diffuseAtlas));
    if (bankOffset == 0u) return;
    const float2 centerUv = (tri[0].uvWet.xy + tri[1].uvWet.xy + tri[2].uvWet.xy) * (1.0 / 3.0);
    const float4 regionTap = FurMapTap(bankOffset, 0u, centerUv);
    if (!(regionTap.r > 0.5 / 255.0 && regionTap.b > 0.5 / 255.0)) return; // no fur on this material
    const float4 shapeTap = FurMapTap(bankOffset, 1u, centerUv);
    const uint flagBits = (uint)round(shapeTap.a * 255.0);

    // the camera of the frame in game world space (Z up), as the overlay builds it from the same cbuffer
    if (abs(length(gMisc[4].xyz) - 1.0) > 0.02 || abs(gMisc[4].z) > 0.999) return; // the camera of this frame is not the one this draw knows
    float3 forward = normalize(float3(gMisc[4].xyz));
    float3 right = normalize(float3(forward.y, -forward.x, 0.0));
    float3 up = normalize(cross(-forward, right));
    const float projY = furCamera.x, projX = furCamera.x * gMisc[15].y / max(gMisc[15].x, 1.0); // gMisc[15].xy is the screen size

    // lilToon vertex: furVector in tangent space * length, gravity, per-vertex randomize, length mask
    const float furLength = regionTap.b * 0.2;
    float4 clipDir[3];
    float rimFresnel[3];
    [unroll] for (uint v = 0u; v < 3u; ++v) {
        const float4 vecTap = FurMapTap(bankOffset, 2u, tri[v].uvWet.xy);
        const float4 maskTap = FurMapTap(bankOffset, 3u, tri[v].uvWet.xy);
        const float3 normalDir = SafeNormalize(tri[v].normalTat.xyz);
        const float3 tanSpace = vecTap.xyz * 2.0 - 1.0;
        float3 furDir = tanSpace.x * SafeNormalize(tri[v].tangent) + tanSpace.y * SafeNormalize(tri[v].bitangent) + tanSpace.z * normalDir;
        furDir = SafeNormalize(furDir) * furLength;
        furDir.z -= shapeTap.r * furLength;
        furDir += FurVertexNoise(tri[v].uvWet.xy) * furLength * vecTap.a * 2.0;
        furDir *= maskTap.g;
        clipDir[v] = float4(dot(furDir, right) * projX, dot(furDir, up) * projY, 0.0, dot(furDir, forward));
        rimFresnel[v] = pow(saturate(1.0 - abs(dot(normalDir, forward))), max(maskTap.b * 50.0, 0.01));
    }

    const uint layerCount = clamp(flagBits & 3u, 1u, 3u);
    const uint stepCount = (layerCount == 1u) ? 3u : ((layerCount == 2u) ? 6u : 12u);
    for (uint step = 0u; step <= stepCount; ++step) {
        const float3 factor = (step == stepCount) ? float3(1.0, 0.0, 0.0) : ((layerCount == 1u) ? kFurCorners[min(step, 2u)] : kFurFactors[min(step, 11u)]);
        FurGsOutput fin = FurBlend(tri, factor);
        fin.furData = float2(0.0, rimFresnel[0] * factor.x + rimFresnel[1] * factor.y + rimFresnel[2] * factor.z);
        stream.Append(fin);
        // the tip moves in clip space; its previous-frame position moves by the same number of pixels, or the motion vector of a still ped
        // would be the length of the fur (the pixel shader writes prevClip.xy / prevClip.w - pos.xy as the motion)
        const float4 tipClip = fin.pos + clipDir[0] * factor.x + clipDir[1] * factor.y + clipDir[2] * factor.z;
        const float2 rootNdc = fin.pos.xy / max(fin.pos.w, 1e-4), tipNdc = tipClip.xy / max(tipClip.w, 1e-4);
        fin.prevClip.xy += (tipNdc - rootNdc) * float2(0.5, -0.5) * gMisc[15].xy * fin.prevClip.w;
        fin.pos = tipClip;
        fin.furData.x = 1.0;
        stream.Append(fin);
    }
    stream.RestartStrip();
}
