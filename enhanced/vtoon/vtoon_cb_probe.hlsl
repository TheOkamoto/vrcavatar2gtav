// Read-only GPU probe for GTA V Enhanced constant buffers (opaque pass).
// Captures slot 0 = outdoor daytime (12h-14h), slot 1 = interior daytime (12h-14h).
cbuffer CbMatrices : register(b2, space0) { float4 cbTwo[16]; };
cbuffer CbMisc     : register(b5, space0) { float4 cbFive[32]; };
cbuffer CbLight    : register(b6, space0) { float4 cbSix[64]; };
cbuffer CbSeven    : register(b7, space0) { float4 cbSeven[16]; };
cbuffer CbNine     : register(b9, space0) { float4 cbNine[16]; };
cbuffer CbThree    : register(b3, space0) { float4 cbThree[16]; };

cbuffer ProbeMeta : register(b0, space3) {
    float3 viewBack; float outdoor;
    float3 viewRight; float hour;
    uint allowUntagged; float alphaBoost; uint unityHair; uint layer;
    float bumpiness; uint bumpMode; uint reservedOne; uint reservedTwo;
};
RWByteAddressBuffer cbProbeOut : register(u0, space3);

void WriteVec4(uint baseByte, uint vecIndex, float4 val) {
    cbProbeOut.Store4(baseByte + vecIndex * 16u, asuint(val));
}

#ifdef PROBE_ALPHA
float4 MainCbProbe(float2 texUv : TEXCOORD0, float3 nrm : TEXCOORD1, float4 wp : TEXCOORD2,
                   float4 vc0 : TEXCOORD3, float3 u4 : TEXCOORD4, float3 tan : TEXCOORD5,
                   float3 bitan : TEXCOORD6, float4 pos : SV_Position) : SV_Target0 {
#else
float4 MainCbProbe(float4 pos : SV_Position, float2 texUv : TEXCOORD0) : SV_Target0 {
#endif
    const bool isDay = (hour >= 11.5 && hour <= 14.5);
    const bool isNight = (hour >= 20.0 || hour <= 4.0);
    if (!isDay && !isNight) discard;
    const bool isOutdoor = (outdoor > 0.5);
    const bool useSlot1 = isNight ? isOutdoor : !isOutdoor;
    const uint baseByte = useSlot1 ? 8192u : 0u;
    const uint passTag = isNight ? (isOutdoor ? 3u : 4u) : (isOutdoor ? 1u : 2u);
    uint prevState = 1u;
    cbProbeOut.InterlockedCompareExchange(baseByte, 0u, 1u, prevState);
    if (prevState == 0u) {
        cbProbeOut.Store4(baseByte + 0u, uint4(1u, passTag, asuint(hour), asuint(outdoor)));
        cbProbeOut.Store4(baseByte + 16u, uint4(asuint(viewBack.x), asuint(viewBack.y), asuint(viewBack.z), asuint(viewRight.x)));
        cbProbeOut.Store4(baseByte + 32u, uint4(asuint(viewRight.y), asuint(viewRight.z), asuint(pos.x), asuint(pos.y)));
        uint curVec = 3u;
        uint loopIdx = 0u;
        [unroll] for (loopIdx = 0u; loopIdx < 16u; ++loopIdx) WriteVec4(baseByte, curVec + loopIdx, cbTwo[loopIdx]);
        curVec += 16u;
        [unroll] for (loopIdx = 0u; loopIdx < 32u; ++loopIdx) WriteVec4(baseByte, curVec + loopIdx, cbFive[loopIdx]);
        curVec += 32u;
        [unroll] for (loopIdx = 0u; loopIdx < 64u; ++loopIdx) WriteVec4(baseByte, curVec + loopIdx, cbSix[loopIdx]);
        curVec += 64u;
        [unroll] for (loopIdx = 0u; loopIdx < 16u; ++loopIdx) WriteVec4(baseByte, curVec + loopIdx, cbSeven[loopIdx]);
        curVec += 16u;
        [unroll] for (loopIdx = 0u; loopIdx < 16u; ++loopIdx) WriteVec4(baseByte, curVec + loopIdx, cbNine[loopIdx]);
        curVec += 16u;
        [unroll] for (loopIdx = 0u; loopIdx < 16u; ++loopIdx) WriteVec4(baseByte, curVec + loopIdx, cbThree[loopIdx]);
        cbProbeOut.Store(baseByte, 2u);
    }
    discard;
    return float4(0.0, 0.0, 0.0, 0.0);
}
