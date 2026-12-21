// Pixel inputs of the variants that read the game's tangent frame.
// Pixel shaders link by register: the unused TEXCOORD3 and TEXCOORD4 must be declared so that TEXCOORD5 and
// TEXCOORD6 land on registers 5 and 6, where the game's vertex shader writes them. Without them the pipeline
// is refused and the draw falls back to the shader without normal maps.
#ifndef VTOON_TBN_INPUTS_HLSLI
#define VTOON_TBN_INPUTS_HLSLI
#define VTOON_TBN_INPUTS float4 nativeUv3 : TEXCOORD3, float3 nativeUv4 : TEXCOORD4, \
    float3 tangent : TEXCOORD5, float3 bitangent : TEXCOORD6
#endif
