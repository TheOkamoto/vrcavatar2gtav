// Build tool only. No game, D3D11 device or runtime shader compilation.
#include <windows.h>
#include <dxcapi.h>
#include <fstream>
#include <d3d12shader.h>
#include <wrl/client.h>
#include <cstdio>
#include <string>
#include "vtoon_shaders_hlsl.hpp"
#include "vtoon_constants.hpp"

using Microsoft::WRL::ComPtr;
using namespace vtoon_dx12;

static bool Compile(const std::string& source, const wchar_t* entry, const wchar_t* output,
                    bool standard = false) {
    ComPtr<IDxcUtils> utils;
    ComPtr<IDxcCompiler3> compiler;
    if (FAILED(DxcCreateInstance(CLSID_DxcUtils, IID_PPV_ARGS(&utils))) ||
        FAILED(DxcCreateInstance(CLSID_DxcCompiler, IID_PPV_ARGS(&compiler)))) return false;
    DxcBuffer input{source.data(), source.size(), DXC_CP_UTF8};
    const wchar_t* args[] = {L"-E", entry, L"-T", L"ps_6_0", L"-HV", L"2018", L"-O3", L"-WX",
                             L"-D", L"VTOON_PED_STD=1"};
    ComPtr<IDxcResult> result;
    if (FAILED(compiler->Compile(&input, args, static_cast<UINT>(_countof(args)) - (standard ? 0u : 2u), nullptr, IID_PPV_ARGS(&result)))) return false;
    ComPtr<IDxcBlobUtf8> errors;
    if (SUCCEEDED(result->GetOutput(DXC_OUT_ERRORS, IID_PPV_ARGS(&errors), nullptr)) && errors)
        std::fputs(errors->GetStringPointer(), stderr);
    HRESULT status{};
    if (FAILED(result->GetStatus(&status)) || FAILED(status)) return false;
    ComPtr<IDxcBlob> code, metadata;
    if (FAILED(result->GetOutput(DXC_OUT_OBJECT, IID_PPV_ARGS(&code), nullptr)) ||
        FAILED(result->GetOutput(DXC_OUT_REFLECTION, IID_PPV_ARGS(&metadata), nullptr))) return false;
    DxcBuffer data{metadata->GetBufferPointer(), metadata->GetBufferSize(), 0};
    ComPtr<ID3D12ShaderReflection> reflection;
    if (FAILED(utils->CreateReflection(&data, IID_PPV_ARGS(&reflection)))) return false;
    D3D12_SHADER_DESC desc{};
    if (FAILED(reflection->GetDesc(&desc))) return false;
    for (UINT idx = 0; idx < desc.BoundResources; ++idx) {
        D3D12_SHADER_INPUT_BIND_DESC binding{};
        if (FAILED(reflection->GetResourceBindingDesc(idx, &binding))) return false;
        if (binding.Type != D3D_SIT_CBUFFER) continue;
        D3D12_SHADER_BUFFER_DESC buffer{};
        auto layout = reflection->GetConstantBufferByName(binding.Name);
        if (FAILED(layout->GetDesc(&buffer))) return false;
        if (binding.BindPoint == 7) {
            D3D12_SHADER_VARIABLE_DESC materials{}, light{};
            if (buffer.Size != sizeof(GlobalConstants) ||
                FAILED(layout->GetVariableByName("activeMaterials")->GetDesc(&materials)) ||
                materials.StartOffset != offsetof(GlobalConstants, activeMaterials) ||
                materials.Size != sizeof(GlobalConstants::activeMaterials) ||
                FAILED(layout->GetVariableByName("lightParams")->GetDesc(&light)) ||
                light.StartOffset != offsetof(GlobalConstants, lightParams)) {
                std::fprintf(stderr, "%ls: VToonGlobalCB layout mismatch\n", entry);
                return false;
            }
        }
        if (binding.BindPoint == 9 && buffer.Size != sizeof(DrawConstants)) return false;
    }
    std::ofstream stream(output, std::ios::binary);
    stream.write(static_cast<const char*>(code->GetBufferPointer()), code->GetBufferSize());
    stream.close();
    std::printf("%ls  %ls  %zu bytes\n", output, entry, code->GetBufferSize());
    return stream.good();
}

int main() {
    using namespace gtav_vtoon;
    const std::string core = std::string(kVToonCoreEvalHlsl) + "\n";
    return Compile(kVToonPedGBufferHlsl, L"MainPedGBuffer", L"vtoon_cutout.cso") &&
           Compile(kVToonPedGBufferHlsl, L"MainPedGBuffer", L"vtoon_standard.cso", true) &&
           Compile(core + kVToonDeferredOverlayHlsl, L"MainDeferredOverlay", L"vtoon_overlay.cso") &&
           Compile(core + kVToonForwardAlphaHlsl, L"MainForwardAlpha", L"vtoon_alpha.cso") ? 0 : 1;
}
