// Export only the existing shared shading functions for the DXC build.
#include <fstream>
#include <cstring>
#include "vtoon_shaders_hlsl.hpp"

int main() {
    std::ofstream output("vtoon_core.hlsli", std::ios::binary);
    output << gtav_vtoon::kVToonCoreEvalHlsl;
    output.close();
    if (!output) return 1;
    // Only adapt the two MatCap fetches. Keep the shared VToon equations.
    std::string core = gtav_vtoon::kVToonCoreEvalHlsl;
    for (std::string uv : {"mcSampleUv", "MatCapGridUv(m2Extra.y, capUv)"}) {
        const std::string before = "matcapTex.SampleLevel(linearSamp, " + uv + ", 0)";
        const auto pos = core.find(before);
        if (pos == std::string::npos) return 2;
        core.replace(pos, before.size(), "PackedMatcap(" + uv + ")");
    }
    // Enhanced-only metallic environment reflection (lilToon _ApplyReflection stand-in, agy 29/12/2026): ApplyLilReflection zeroes the diffuse by (1 - metallic) and the pass has no
    // reflection probe, so a metallic surface (silver rings, chains, buckles with _UseMatCap = 0) came out pitch black. This adds a procedural environment (ground, horizon band, sky dome,
    // the key light and a studio fill above the camera), scaled strictly by metallicVal: non-metals are bit for bit what they were. The Legacy keeps its own file.
    const std::string metalHelper = R"HLSL(
float3 ApplyLilMetalEnv(float3 outCol, float3 albedo, float3 worldNorm, float3 viewVec, float3 lightDir,
                        float3 lightColor, float shadowAtten, float4 reflColor, float4 reflParams) {
    float metallicVal = saturate(reflParams.y);
    if (metallicVal <= 0.001) return outCol;
    float smoothVal = saturate(reflParams.x);
    float perceptualRough = 1.0 - smoothVal;
    float roughVal = perceptualRough * perceptualRough;
    float dotNV = saturate(dot(worldNorm, viewVec));
    float3 reflDir = reflect(-viewVec, worldNorm);
    float reflZ = reflDir.z;
    float skyBand = smoothstep(-0.15 - 0.35 * perceptualRough, 0.25 + 0.35 * perceptualRough, reflZ);
    float horizonGlow = exp(-reflZ * reflZ * lerp(14.0, 2.5, perceptualRough)) * lerp(0.55, 0.15, perceptualRough);
    float upperDome = smoothstep(0.25, 0.90, reflZ) * lerp(0.35, 0.10, perceptualRough);
    float reflSun = pow(saturate(dot(reflDir, lightDir)), lerp(24.0, 4.0, perceptualRough)) * lerp(0.25, 0.85, saturate(shadowAtten));
    float3 studioDir = normalize(viewVec + float3(0.0, 0.0, 0.65));
    float reflStudio = pow(saturate(dot(reflDir, studioDir)), lerp(8.0, 2.0, perceptualRough)) * 0.45;
    float envScalar = lerp(0.22, 0.95, skyBand) + horizonGlow + upperDome + reflSun + reflStudio;
    float surfaceReduction = 1.0 / (roughVal * roughVal + 1.0);
    float grazingTerm = saturate(smoothVal + lerp(saturate(reflParams.z), 1.0, metallicVal));
    float fresnel = pow(saturate(1.0 - dotNV), 4.0);
    float3 envReflect = (lightColor * envScalar) * reflColor.rgb * (surfaceReduction * lerp(albedo, float3(grazingTerm, grazingTerm, grazingTerm), fresnel));
    float envBlend = (reflParams.w > 2.5) ? 1.0 : reflParams.w;  // the Multiply mode would zero a black metallic base
    return BlendLilColor(outCol, min(envReflect, lightColor * 4.0), min(metallicVal * reflColor.w, 1.0).xxx, envBlend);
}
)HLSL";
    const std::string reflDecl = "float3 ApplyLilReflection(";
    const auto declPos = core.find(reflDecl);
    if (declPos == std::string::npos) return 8;
    core.insert(declPos, metalHelper + "\n");
    const std::string metalAnchor = "float3 outCol = litColor - metallicVal * litColor;";
    const auto metalPos = core.find(metalAnchor);
    if (metalPos == std::string::npos) return 9;
    core.replace(metalPos, metalAnchor.size(), metalAnchor + "\n    outCol = ApplyLilMetalEnv(outCol, albedo, worldNorm, viewVec, lightDir, lightColor, shadowAtten, reflColor, reflParams);");
    const std::string masks =
#include "vtoon_feature_mask_hlsl.hpp"
    ;
    const auto start = masks.find("void ApplyVToonFeatureMask(");
    if (start == std::string::npos) return 3;
    std::ofstream adapted("vtoon_buffer_core.hlsli", std::ios::binary);
    adapted << core << "\n" << masks.substr(start);
    adapted.close();
    if (!adapted) return 4;

    // Share the Legacy opacity curve, including the optional perceptual
    // compensation. Keep the input fade and lighting acquisition API-specific.
    const std::string forward = gtav_vtoon::kVToonForwardAlphaHlsl;
    auto begin = forward.find("float hdrShoulder =");
    auto end = forward.find("float4 debugView = VToonForwardDebugView(",begin);
    if (begin == std::string::npos || end == std::string::npos || end <= begin) return 5;
    auto curve = forward.substr(begin,end-begin);
    auto unity = curve.find("zwritePass.y > 0.5");
    if (unity == std::string::npos) return 6;
    curve.replace(unity, std::strlen("zwritePass.y > 0.5"), "unityHair");
    std::ofstream alpha("vtoon_opacity.hlsli", std::ios::binary);
    alpha << "float LegacyOpacity(float finalAlpha, bool isHairSlot, bool isGlassSlot, "
             "bool unityHair, float3 shadedHdr, float sceneRefLum) {\n"
          << curve << "return compAlpha;\n}\n";
    alpha.close();
    return alpha ? 0 : 7;
}
