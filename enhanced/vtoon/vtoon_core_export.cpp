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
