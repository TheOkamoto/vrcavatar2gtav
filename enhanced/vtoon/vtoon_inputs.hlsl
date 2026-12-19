// Validate Gen9 interpolators and candidate frame constants independently.
cbuffer Lighting : register(b3) { float4 sun; float4 sunRGB; };
cbuffer Matrices : register(b1) { float4 matrixRows[16]; };
struct Surface {
    float4 position : SV_Position;
    float2 uv : TEXCOORD0;
    float3 normal : TEXCOORD1;
};
bool Unit(float3 n) { return abs(dot(n,n) - 1.0) < 0.03; }
float4 MainInputs(Surface i) : SV_Target0 {
    float3 n = normalize(i.normal);
    float3 color = 0.5 + 0.5 * n;
    // Repeat the same strips every 256 pixels to cover body and head shots.
    uint band = uint(i.position.y) % 256;
    if (band < 20) color = Unit(sun.xyz) ? 0.5 - 0.5 * sun.xyz : float3(1,0,1);
    else if (band < 40) color = saturate(sunRGB.xyz);
    else if (band < 60) {
        float3 right = matrixRows[12].xyz, up = matrixRows[13].xyz, back = matrixRows[14].xyz;
        bool valid = Unit(right) && Unit(up) && Unit(back) && abs(dot(right,up)) < 0.01;
        color = valid ? 0.5 + 0.5 * back : float3(1,0,1);
    }
    else if (band < 80) color = abs(length(i.normal)-1) < 0.2 ? float3(0,1,0) : float3(1,0,0);
    return float4(color, i.uv.x);
}
