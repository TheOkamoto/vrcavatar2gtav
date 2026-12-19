#include "vtoon_id.hlsli"

Texture2D<float4> diffuseTex : register(t0);

float4 MainProbe() : SV_Target0 {
    return float4(VToonCharacterId(diffuseTex), 0, 0, 1);
}
