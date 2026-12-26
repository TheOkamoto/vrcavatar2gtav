// Evaluate the existing VRChat/NDMF bundle without loading either game.
// Input is the converted drawable's concatenated positions, grouped by VB.
// Output per vertex: xyz displacement and an off flag. Never write NaNs to a YDD.
#define NOMINMAX
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <fstream>
#include <iterator>
#include <iostream>
#include <string>
#include "../../scripts/vtoon_asi/u2r/u2r_animator_runtime.hpp"

namespace gtav_vtoon {
struct U2RStartupPose {
    // `idsPath`: also write, per input point, the int32 id of the vertex in u2r_morph.bin (-1: no shape has it). In that mode the 98% match rule does not apply
    // (the lower LODs of an avatar are matched too, only to be told apart from the vertices no shape moves).
    static int Run(std::string dir, const std::string& ped, const char* vertices,
                   const char* output, const char* overrides, const char* idsPath = nullptr) {
        if (dir.empty()) return 1;
        if (dir.back() != '\\' && dir.back() != '/') dir.push_back('\\');
        JsonValue manifest;
        if (!ParseJsonFile(dir+"animator_manifest.json",manifest)) return 2;
        std::ifstream morph(dir+"u2r_morph.bin",std::ios::binary);
        std::string bytes((std::istreambuf_iterator<char>(morph)),{});
        U2RMorphSet set;
        if (!ParseU2RMorphFile(bytes,set)) return 3;
        auto& runtime = VToonAnimatorRuntime::Instance();
        runtime.persistEnabled_ = false;
        if (!runtime.LoadBundleLocked(dir,ped,0,manifest,false)) return 4;
        runtime.SetParameter("IsLocal",1.f);
        runtime.SetParameter("Grounded",1.f);
        if (overrides) {
            std::ifstream params(overrides);
            if (!params) return 5;
            for (std::string line; std::getline(params,line); ) {
                if (line.empty() || line[0]=='#') continue;
                auto sep = line.rfind('=');
                std::string key = line.substr(0,sep);
                if (sep==std::string::npos || !runtime.params_.count(key)) return 6;
                char* end{};
                float value = std::strtof(line.c_str()+sep+1,&end);
                if (!std::isfinite(value) || end==line.c_str()+sep+1 || *end) return 7;
                runtime.SetParameter(key,value);
            }
        }
        // Deterministic warmup for entry and delayed FX transitions.
        for (int tick=0; tick<60; ++tick) runtime.EvaluateAllLayersLocked(1.f/60.f);
        std::cout << runtime.DescribeStateSummary() << '\n';
        auto factors = U2RMorphRuntime::Factors(set,runtime.evaluatedBlendshapes_);
        auto hidden = U2RHiddenVertices(set,factors);
        auto moved = U2RMorphRuntime::Offsets(set,factors);
        for (size_t i=0; i<factors.size(); ++i)
            if (factors[i] != 0.f)
                std::cout << "factor " << factors[i] << " " << set.shapes[i].name << '\n';
        std::ifstream src(vertices,std::ios::binary);
        std::ofstream dst(output,std::ios::binary);
        std::ofstream idStream;
        if (idsPath) idStream.open(idsPath,std::ios::binary);
        if (!src || !dst || (idsPath && !idStream)) return 8;
        unsigned total=0,matched=0,off=0,changed=0;
        float xyz[3];
        while (src.read(reinterpret_cast<char*>(xyz),sizeof(xyz))) {
            ++total;
            uint32_t id{};
            float result[4]{};
            const bool found = U2RFindVertex(set,xyz,id);
            if (found) {
                ++matched;
                if (hidden[id]) { ++off; result[3]=1; }
                else {
                    std::memcpy(result,&moved[3*id],sizeof(xyz));
                    if (result[0] || result[1] || result[2]) ++changed;
                }
            }
            dst.write(reinterpret_cast<const char*>(result),sizeof(result));
            if (idsPath) {
                const int32_t shown = found ? static_cast<int32_t>(id) : -1;
                idStream.write(reinterpret_cast<const char*>(&shown),sizeof(shown));
            }
        }
        dst.close();
        if (idsPath) idStream.close();
        std::cout << "matched=" << matched << "/" << total << " hidden=" << off << " moved=" << changed << '\n';
        if (!dst || !src.eof() || src.gcount() || !total || (!idsPath && matched*100ull < total*98ull)) return 9;
        if (idsPath && !idStream) return 9;
        return 0;
    }
};
}
int main(int argc,char** argv) {
    // vtoon_animator <animator_runtime dir> <ped> <positions.bin> <pose.bin> [startup_parameters.txt] [--ids <ids.bin>]
    const char* idsPath = nullptr;
    int count = argc;
    if (count >= 7 && std::string(argv[count-2]) == "--ids") { idsPath = argv[count-1]; count -= 2; }
    if (count!=5 && count!=6) return 1;
    return gtav_vtoon::U2RStartupPose::Run(argv[1],argv[2],argv[3],argv[4],count==6?argv[5]:nullptr,idsPath);
}
