// vtoon_shadow_harness.cpp
// ========================
// Offline check of the REAL VToon HLSL: compiles EvaluateLilToonSurface (the shader text of GTAVVToon.asi, vtoon_shaders_hlsl.hpp) into a
// pixel shader, draws one pixel per case on a WARP (software) device and prints the colour of each case twice: as given, and with the
// shadow strength forced to 0 (= the lit colour, which cancels the light terms). The suite (test_suite_vtoon_features_layer.py) feeds it
// seeded random materials and compares the ratio with a lilToon-order reference written apart from the shader.
// Build: cl /nologo /EHsc /std:c++17 /utf-8 /I<scripts\vtoon_asi> vtoon_shadow_harness.cpp /link d3d11.lib d3dcompiler.lib dxgi.lib
// Run:   vtoon_shadow_harness.exe cases.txt out.txt        (a case = 144 floats on one line: 29 float4 of VToonMaterialData, then 7 float4 of
//        light and texture inputs; the layout is in test_suite_vtoon_features_layer.py)
#include <windows.h>
#include <d3d11.h>
#include <d3dcompiler.h>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <sstream>
#include <string>
#include <vector>

#include "vtoon_shaders_hlsl.hpp"
#include "vtoon_local_receive_hlsl.hpp"

using namespace gtav_vtoon;

static const char* kWrapper = R"HLSL(
cbuffer TestCb : register(b0) {
    VToonMaterialData slotData;
    float4 normalCsm;     // xyz = world normal, w = csmShadow
    float4 sunDirAo;      // xyz = sun direction, w = naturalAo
    float4 sunColorIn;    // rgb
    float4 ambientIn;     // rgb
    float4 albedoIn;      // rgb
    float4 lutMaskIn;     // the LUT sample (g = shadow strength, a must be 0)
    float4 shadowMapIn;   // rgb = AO mask, a = strength mask
};
Texture2D dummyTex : register(t0);
SamplerState dummySamp : register(s0);

float4 VsMain(uint vertexId : SV_VertexID) : SV_Position {
    float2 corner = float2((vertexId << 1) & 2, vertexId & 2);
    return float4(corner * 2.0 - 1.0, 0.0, 1.0);
}

float4 PsMain(float4 svPos : SV_Position) : SV_Target {
    float3 color = EvaluateLilToonSurface(
        albedoIn.rgb, normalize(normalCsm.xyz), float3(0.0, 0.0, 1.0), normalize(sunDirAo.xyz), sunColorIn.rgb, ambientIn.rgb,
        normalCsm.w, sunDirAo.w, 1.0, 0.0, 64.0, 1.0, 1.0, 1.0, lutMaskIn, shadowMapIn, slotData, dummyTex, dummySamp, 0.0,
        float3(1.0, 0.0, 0.0), float3(0.0, 1.0, 0.0), 0.0, float2(0.5, 0.5), float4(0.0, 0.0, 0.0, 0.0));
    return float4(color, 1.0);
}
)HLSL";

template <typename ResourceType> static void SafeRelease(ResourceType*& ptr) { if (ptr) { ptr->Release(); ptr = nullptr; } }

static ID3DBlob* Compile(const std::string& src, const char* entry, const char* profile) {
    ID3DBlob *code = nullptr, *errors = nullptr;
    HRESULT compileResult = D3DCompile(src.c_str(), src.size(), "shadow_harness", nullptr, nullptr, entry, profile, D3DCOMPILE_OPTIMIZATION_LEVEL0, 0, &code, &errors);
    if (FAILED(compileResult)) {
        std::fprintf(stderr, "compile failed (%s): %s\n", entry, errors ? static_cast<const char*>(errors->GetBufferPointer()) : "unknown");
        std::exit(2);
    }
    SafeRelease(errors);
    return code;
}

// `--compile`: the shader variants GTAVVToon.asi compiles when the game loads (CompileAllVToonShaders), same sources, entries, profiles and
// macros. A failure there keeps the whole VToon off in the game, so it has to show up in the suite.
static bool CheckVariant(const char* label, const std::string& source, const char* entry, const char* profile, const D3D_SHADER_MACRO* macros) {
    ID3DBlob *code = nullptr, *errors = nullptr;
    const HRESULT compileResult = D3DCompile(source.c_str(), source.size(), "vtoon_hlsl", macros, nullptr, entry, profile, D3DCOMPILE_OPTIMIZATION_LEVEL3, 0, &code, &errors);
    const bool good = SUCCEEDED(compileResult) && code != nullptr;
    if (!good && errors) std::printf("%s\n", static_cast<const char*>(errors->GetBufferPointer()));
    std::printf("%s %s %s %s\n", good ? "ok  " : "FAIL", label, entry, profile);
    SafeRelease(code);
    SafeRelease(errors);
    return good;
}

static int CompileGameVariants() {
    const std::string overlay = std::string(kVToonCoreEvalHlsl) + "\n" + kVToonDeferredOverlayHlsl;
    const std::string forward = std::string(kVToonCoreEvalHlsl) + "\n" + kVToonForwardAlphaHlsl;
    const std::string receive = overlay + "\n" + kVToonLocalReceiveHlsl;
    const D3D_SHADER_MACRO msaa[] = {{"VTOON_MSAA", "1"}, {nullptr, nullptr}};
    const D3D_SHADER_MACRO transferSingle[] = {{"VTOON_LIGHT_TRANSFER", "1"}, {nullptr, nullptr}};
    const D3D_SHADER_MACRO transferMsaa[] = {{"VTOON_LIGHT_TRANSFER", "1"}, {"VTOON_MSAA", "1"}, {"VTOON_LIT_MSAA", "1"}, {nullptr, nullptr}};
    const D3D_SHADER_MACRO transferResolved[] = {{"VTOON_LIGHT_TRANSFER", "1"}, {"VTOON_MSAA", "1"}, {nullptr, nullptr}};
    const D3D_SHADER_MACRO coverage[] = {{"VTOON_A2C_MASK", "1"}, {nullptr, nullptr}};
    const D3D_SHADER_MACRO standard[] = {{"VTOON_PED_STD", "1"}, {nullptr, nullptr}};
    int variants = 0, failures = 0;
    auto run = [&](const char* label, const std::string& source, const char* entry, const char* profile, const D3D_SHADER_MACRO* macros) {
        ++variants;
        if (!CheckVariant(label, source, entry, profile, macros)) ++failures;
    };
    run("gbuffer", kVToonPedGBufferHlsl, "MainPedGBuffer", "ps_4_0", nullptr);
    run("gbuffer-standard", kVToonPedGBufferHlsl, "MainPedGBuffer", "ps_4_0", standard);
    run("gbuffer-coverage", kVToonPedGBufferHlsl, "MainPedGBuffer", "ps_5_0", coverage);
    run("overlay", overlay, "MainDeferredOverlay", "ps_4_0", nullptr);
    run("overlay-msaa", overlay, "MainDeferredOverlay", "ps_5_0", msaa);
    run("forward", forward, "MainForwardAlpha", "ps_4_0", nullptr);
    run("receive-local", receive, "MainLocalReceive", "ps_4_0", nullptr);
    run("receive-local-msaa", receive, "MainLocalReceive", "ps_5_0", msaa);
    run("receive-ambient", receive, "MainAmbientSsao", "ps_4_0", nullptr);
    run("receive-ambient-msaa", receive, "MainAmbientSsao", "ps_5_0", msaa);
    run("transfer-single", forward, "MainForwardAlpha", "ps_5_0", transferSingle);
    run("transfer-msaa", forward, "MainForwardAlpha", "ps_5_0", transferMsaa);
    run("transfer-resolved", forward, "MainForwardAlpha", "ps_5_0", transferResolved);
    std::printf("variants=%d failures=%d\n", variants, failures);
    return failures == 0 ? 0 : 1;
}

static bool IsFlag(const wchar_t* argument, const char* flag) {
    const std::wstring wide(flag, flag + std::strlen(flag));  // the flag is plain ASCII
    return wide == argument;
}

int wmain(int argc, wchar_t** argv) {
    if (argc >= 2 && IsFlag(argv[1], "--compile")) return CompileGameVariants();
    if (argc < 3) { std::fprintf(stderr, "usage: vtoon_shadow_harness cases.txt out.txt | --compile\n"); return 1; }
    const std::string source = std::string(kVToonCoreEvalHlsl) + "\n" + kWrapper;
    ID3DBlob* vsBlob = Compile(source, "VsMain", "vs_4_0");
    ID3DBlob* psBlob = Compile(source, "PsMain", "ps_4_0");

    ID3D11Device* device = nullptr;
    ID3D11DeviceContext* context = nullptr;
    D3D_FEATURE_LEVEL level{};
    D3D_FEATURE_LEVEL wanted[] = {D3D_FEATURE_LEVEL_11_0, D3D_FEATURE_LEVEL_10_1, D3D_FEATURE_LEVEL_10_0};
    if (FAILED(D3D11CreateDevice(nullptr, D3D_DRIVER_TYPE_WARP, nullptr, 0, wanted, 3, D3D11_SDK_VERSION, &device, &level, &context))) {
        std::fprintf(stderr, "WARP device failed\n");
        return 3;
    }
    ID3D11VertexShader* vertexShader = nullptr;
    ID3D11PixelShader* pixelShader = nullptr;
    device->CreateVertexShader(vsBlob->GetBufferPointer(), vsBlob->GetBufferSize(), nullptr, &vertexShader);
    device->CreatePixelShader(psBlob->GetBufferPointer(), psBlob->GetBufferSize(), nullptr, &pixelShader);

    D3D11_TEXTURE2D_DESC targetDesc{};
    targetDesc.Width = targetDesc.Height = 1;
    targetDesc.MipLevels = targetDesc.ArraySize = 1;
    targetDesc.Format = DXGI_FORMAT_R32G32B32A32_FLOAT;
    targetDesc.SampleDesc.Count = 1;
    targetDesc.BindFlags = D3D11_BIND_RENDER_TARGET;
    ID3D11Texture2D *target = nullptr, *staging = nullptr;
    device->CreateTexture2D(&targetDesc, nullptr, &target);
    targetDesc.BindFlags = 0;
    targetDesc.Usage = D3D11_USAGE_STAGING;
    targetDesc.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
    device->CreateTexture2D(&targetDesc, nullptr, &staging);
    ID3D11RenderTargetView* rtv = nullptr;
    device->CreateRenderTargetView(target, nullptr, &rtv);

    const UINT floatsPerCase = 144;
    D3D11_BUFFER_DESC cbDesc{};
    cbDesc.ByteWidth = floatsPerCase * sizeof(float);
    cbDesc.Usage = D3D11_USAGE_DYNAMIC;
    cbDesc.BindFlags = D3D11_BIND_CONSTANT_BUFFER;
    cbDesc.CPUAccessFlags = D3D11_CPU_ACCESS_WRITE;
    ID3D11Buffer* constantBuffer = nullptr;
    device->CreateBuffer(&cbDesc, nullptr, &constantBuffer);

    D3D11_TEXTURE2D_DESC dummyDesc{};
    dummyDesc.Width = dummyDesc.Height = 1;
    dummyDesc.MipLevels = dummyDesc.ArraySize = 1;
    dummyDesc.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
    dummyDesc.SampleDesc.Count = 1;
    dummyDesc.BindFlags = D3D11_BIND_SHADER_RESOURCE;
    const uint32_t whitePixel = 0xFFFFFFFFu;
    D3D11_SUBRESOURCE_DATA dummyData{&whitePixel, 4, 4};
    ID3D11Texture2D* dummyTex = nullptr;
    device->CreateTexture2D(&dummyDesc, &dummyData, &dummyTex);
    ID3D11ShaderResourceView* dummySrv = nullptr;
    device->CreateShaderResourceView(dummyTex, nullptr, &dummySrv);
    D3D11_SAMPLER_DESC sampDesc{};
    sampDesc.Filter = D3D11_FILTER_MIN_MAG_MIP_LINEAR;
    sampDesc.AddressU = sampDesc.AddressV = sampDesc.AddressW = D3D11_TEXTURE_ADDRESS_CLAMP;
    sampDesc.MaxLOD = D3D11_FLOAT32_MAX;
    ID3D11SamplerState* samp = nullptr;
    device->CreateSamplerState(&sampDesc, &samp);

    D3D11_RASTERIZER_DESC rasterDesc{};
    rasterDesc.FillMode = D3D11_FILL_SOLID;
    rasterDesc.CullMode = D3D11_CULL_NONE;
    rasterDesc.DepthClipEnable = TRUE;
    ID3D11RasterizerState* rasterState = nullptr;
    device->CreateRasterizerState(&rasterDesc, &rasterState);
    context->RSSetState(rasterState);
    D3D11_VIEWPORT viewport{0, 0, 1, 1, 0, 1};
    context->RSSetViewports(1, &viewport);
    context->OMSetRenderTargets(1, &rtv, nullptr);
    context->VSSetShader(vertexShader, nullptr, 0);
    context->PSSetShader(pixelShader, nullptr, 0);
    context->PSSetConstantBuffers(0, 1, &constantBuffer);
    context->PSSetShaderResources(0, 1, &dummySrv);
    context->PSSetSamplers(0, 1, &samp);
    context->IASetPrimitiveTopology(D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);

    auto runCase = [&](const std::vector<float>& values, float* outRgb) {
        D3D11_MAPPED_SUBRESOURCE mapped{};
        context->Map(constantBuffer, 0, D3D11_MAP_WRITE_DISCARD, 0, &mapped);
        std::memcpy(mapped.pData, values.data(), floatsPerCase * sizeof(float));
        context->Unmap(constantBuffer, 0);
        const float clearColor[4] = {-1.0f, -1.0f, -1.0f, -1.0f};
        context->ClearRenderTargetView(rtv, clearColor);
        context->Draw(3, 0);
        context->CopyResource(staging, target);
        D3D11_MAPPED_SUBRESOURCE readback{};
        context->Map(staging, 0, D3D11_MAP_READ, 0, &readback);
        const float* texel = static_cast<const float*>(readback.pData);
        outRgb[0] = texel[0]; outRgb[1] = texel[1]; outRgb[2] = texel[2];
        context->Unmap(staging, 0);
    };

    std::ifstream input(argv[1]);
    std::ofstream output(argv[2]);
    std::string line;
    int caseCount = 0;
    while (std::getline(input, line)) {
        std::istringstream stream(line);
        std::vector<float> values;
        float number = 0.0f;
        while (stream >> number) values.push_back(number);
        if (values.size() != floatsPerCase) continue;
        float shaded[3], lit[3];
        runCase(values, shaded);
        values[6 * 4 + 0] = 0.0f;  // tuningA.x = shadow strength 0: the lit colour
        runCase(values, lit);
        char text[256];
        std::snprintf(text, sizeof(text), "%.9g %.9g %.9g %.9g %.9g %.9g\n", shaded[0], shaded[1], shaded[2], lit[0], lit[1], lit[2]);
        output << text;
        ++caseCount;
    }
    std::printf("cases=%d feature_level=0x%x\n", caseCount, static_cast<unsigned>(level));
    return 0;
}
