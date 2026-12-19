// GTAV Enhanced Story Mode only. One bounded diagnostic session, no per-frame I/O.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <cstring>
#include <share.h>
#include <algorithm>
#include <dxgi1_4.h>
#include <string>
#include "vtoon_live.hpp"
#include "vtoon_scene.hpp"
#include "vtoon_pipeline.hpp"

namespace vtoon_live {
void ReportRoot(FILE* log, uintptr_t id) {
    if (!id) return;
    static bool reported[_countof(roots)]{};
    for (UINT i = (std::min)(rootCount.load(), UINT(_countof(roots))); i > 0; --i) {
        const auto& root = roots[i - 1];
        if (root.id.load(std::memory_order_acquire) != id) continue;
        if (reported[i - 1]) return;
        reported[i - 1] = true;
        std::fprintf(log, " rootBytes=%zu", root.length);
        ComPtr<ID3D12VersionedRootSignatureDeserializer> reader;
        if (FAILED(D3D12CreateVersionedRootSignatureDeserializer(root.bytes, root.length, IID_PPV_ARGS(&reader)))) return;
        const D3D12_VERSIONED_ROOT_SIGNATURE_DESC* version{};
        if (FAILED(reader->GetRootSignatureDescAtVersion(D3D_ROOT_SIGNATURE_VERSION_1_0, &version))) return;
        const auto& desc = version->Desc_1_0;
        std::fprintf(log, "\nroot=%llX flags=%X staticSamplers=%u params=%u", static_cast<unsigned long long>(id),
                     desc.Flags, desc.NumStaticSamplers, desc.NumParameters);
        for (UINT n = 0; n < desc.NumParameters; ++n) {
            const auto& param = desc.pParameters[n];
            if (param.ShaderVisibility != D3D12_SHADER_VISIBILITY_ALL &&
                param.ShaderVisibility != D3D12_SHADER_VISIBILITY_PIXEL) continue;
            std::fprintf(log, "\n  param=%u visibility=%u type=%u", n, param.ShaderVisibility, param.ParameterType);
            if (param.ParameterType == D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE) {
                for (UINT j = 0; j < param.DescriptorTable.NumDescriptorRanges; ++j) {
                    const auto& range = param.DescriptorTable.pDescriptorRanges[j];
                    std::fprintf(log, " [%c%u space=%u count=%u offset=%u]", "tubs"[range.RangeType],
                        range.BaseShaderRegister, range.RegisterSpace, range.NumDescriptors, range.OffsetInDescriptorsFromTableStart);
                }
            } else if (param.ParameterType == D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS) {
                std::fprintf(log, " b%u space=%u words=%u", param.Constants.ShaderRegister,
                    param.Constants.RegisterSpace, param.Constants.Num32BitValues);
            } else {
                std::fprintf(log, " reg=%u space=%u", param.Descriptor.ShaderRegister, param.Descriptor.RegisterSpace);
            }
        }
        return;
    }
    std::fprintf(log, " root-not-observed");
}

void Report(FILE* log) {
    for (auto& slot : samples) {
        unsigned ready = 2;
        if (!slot.ready.compare_exchange_strong(ready, 3)) continue;
        const auto& info = slot.data;
        std::fprintf(log, "indices=%u instances=%u stride=%u bytes=%u RT=%u depth=%d ",
            slot.indices, slot.instances, info.stride, info.bytes, info.targets, info.depth);
        bool found = false;
        for (UINT pos = (std::min)(created.load(), UINT(_countof(records))); pos > 0; --pos) {
            auto& record = records[pos - 1];
            if (!info.state || record.state.load() != info.state) continue;
            std::fprintf(log, "%s VS=%016llX PS=%016llX formats=", record.origin, record.vertexKey, record.pixelKey);
            for (UINT idx = 0; idx < record.count; ++idx) std::fprintf(log, "%u,", record.targets[idx]);
            std::fprintf(log, " DSV=%u samples=%u blend=%d root=%llX", record.depth, record.samples,
                record.blend, static_cast<unsigned long long>(record.root));
            const auto pass = Classify(record, info, slot.indices, slot.instances);
            std::fprintf(log, " candidate=%s", pass == Gen9Pass::Opaque ? "opaque" :
                pass == Gen9Pass::Alpha ? "alpha" : "other");
            if (pass == Gen9Pass::Alpha) {
                for (auto& item : previews)
                    if (item.source.load() == info.state && item.forward)
                        std::fprintf(log, " stage=%s hr=%08lX inputs=[%s]",item.stage,item.status,item.inputs);
                const auto& a = record.alpha;
                std::fprintf(log," independent=%d a2c=%d zTest=%d zWrite=%d zFunc=%d cull=%d",
                    a.independent,a.coverage,a.depthTest,a.depthWrite,a.depthFunc,a.cull);
                for (int i=0; i<5; ++i) {
                    const auto& t = a.targets[i];
                    std::fprintf(log," rt%d[mask=%d blend=%d rgb=%d/%d/%d alpha=%d/%d/%d]",
                        i,t.mask,t.blend,t.src,t.dst,t.op,t.srcA,t.dstA,t.opA);
                }
            }
            if (pass != Gen9Pass::Other) ReportRoot(log, record.root);
            found = true;
            break;
        }
        std::fprintf(log, "%s\n", found ? "" : "PSO unknown");
        std::fflush(log);
    }
}

DWORD WINAPI Run(void* module) {
    wchar_t path[MAX_PATH]{};
    const DWORD length = GetModuleFileNameW(static_cast<HMODULE>(module), path, MAX_PATH);
    if (!length || length >= MAX_PATH) return 0;
    const std::wstring folder = std::wstring(path).substr(0, std::wstring(path).find_last_of(L"\\/") + 1);
    FILE* config{};
    if (_wfopen_s(&config, (folder + L"VToonTrace.txt").c_str(), L"r") != 0) return 0;
    UINT value{};
    while (countSize < _countof(counts) && fscanf_s(config, "%u", &value) == 1 && value)
        counts[countSize++] = value;
    char mode[32]{};
    if (fscanf_s(config, "%31s", mode, unsigned(sizeof(mode))) == 1) {
        atlasEnabled = !std::strcmp(mode, "preview-atlas");
        inputsEnabled = !std::strcmp(mode, "preview-inputs");
        litEnabled = !std::strcmp(mode, "vtoon-lit");
        allowUntagged = !std::strcmp(mode, "vtoon-untagged");
        forwardEnabled = !std::strcmp(mode, "vtoon-forward");
        parityEnabled = forwardEnabled || !std::strcmp(mode, "vtoon-parity");
        materialEnabled = allowUntagged || parityEnabled || !std::strcmp(mode, "vtoon-material");
        previewEnabled = materialEnabled || litEnabled || inputsEnabled || atlasEnabled || !std::strcmp(mode, "preview-uv");
    }
    Geometry row{};
    while (geometryCount < _countof(geometry) &&
           fscanf_s(config,"%u %u %u",&row.indices,&row.stride,&row.bytes) == 3) {
        if ((row.stride != 64 && row.stride != 72) || !row.indices || !row.bytes || row.bytes % row.stride) {
            fclose(config);
            return 0;
        }
        geometry[geometryCount++] = row;
    }
    fclose(config);
    if (previewEnabled && !geometryCount) return 0;
    if (!countSize) return 0;
    FILE* log = _wfsopen((folder + L"VToonTrace.log").c_str(), L"w", _SH_DENYWR);
    if (!log) return 0;
    setvbuf(log, nullptr, _IONBF, 0);
    std::fprintf(log, "VToon DX12 native trace, %u candidate counts\n", countSize);
    if (forwardEnabled) {
        opacity = vtoon_gen9::Opacity::Load(folder + L"VToonTrace.ini");
        std::fprintf(log,"alpha_boost=%.4f hair_unity_alpha=%d hair_zwrite=%d\n",
                     opacity.boost,opacity.unityHair,opacity.writeHair);
    }
    HMODULE shv{};
    for (int tries = 0; tries < 600 && !(shv = GetModuleHandleW(L"ScriptHookV.dll")); ++tries) Sleep(100);
    if (!shv) { fclose(log); return 0; }
    const auto self = static_cast<HMODULE>(module);
    if (materialEnabled && !vtoon_gen9::Subscribe(shv,self)) {
        std::fprintf(log,"Scene callback unavailable\n");
        fclose(log);
        return 0;
    }
    Sleep(1500);
    for (int tick = 0; tick < 1200; ++tick) {
        if (tick >= 4 && GetModuleHandleW(L"D3D12Core.dll")) break;
        Sleep(250);
    }
    ComPtr<Device> device;
    if (GetModuleHandleW(L"D3D12Core.dll")) {
        // D3D12 returns the adapter singleton. Only observed indexed game draws confirm a match.
        HRESULT status = D3D12CreateDevice(nullptr, D3D_FEATURE_LEVEL_11_0, IID_PPV_ARGS(&device));
        std::fprintf(log, "default adapter HRESULT=%08lX\n", status);
    }
    if (device && materialEnabled) {
        auto resource = FindResourceW(self,MAKEINTRESOURCEW(101),MAKEINTRESOURCEW(10));
        auto loaded = resource ? LoadResource(self,resource) : nullptr;
        HRESULT status = loaded ? vtoon_gen9::Upload(device.Get(),LockResource(loaded),SizeofResource(self,resource)) : E_FAIL;
        std::fprintf(log,"Material panels HRESULT=%08lX\n",status);
        if (FAILED(status)) { fclose(log); return 0; }
    }
    if (device && Start(device.Get(), true, true)) {
        ComPtr<ID3D12RootSignature> signature;
        HRESULT rootStatus = vtoon_dx12::CreateRoot(device.Get(), &signature);
        std::fprintf(log, "trace started, VToon root HRESULT=%08lX\n", rootStatus);
        std::fprintf(log, "root=%d library=%d cached-stream=%d\n", !!methods[6].address, !!methods[7].address, !!methods[8].address);
        bool reported = false;
        for (int tick = 0; tick < 600; ++tick) {
            Sleep(500);
            if (!reported && anyDraw.load()) {
                std::fprintf(log, "Indexed drawing active, PSOs=%u\n", created.load());
                reported = true;
            }
            if (tick % 20 == 0) {
                std::fprintf(log, "tick=%d cached=%u returned=%u PSOs=%u invalidHeaders=%u invalidStreams=%u overflow=%u roots=%u\n",
                    tick, streamCalls.load(), streamReturns.load(), created.load(), invalidHeaders.load(), invalidStreams.load(), overflow.load(), rootCount.load());
            }
            if (tick % 20 == 0 && previewEnabled) {
                std::fprintf(log, "%s pipelines=%u draws=%u", mode, previewCount.load(), replayCount.load());
                if (forwardEnabled)
                    std::fprintf(log," alpha=%u split=%u",alphaDraws.load(),splitDraws.load());
                if (materialEnabled) {
                    const UINT vp = materialViewport.load(std::memory_order_relaxed);
                    std::fprintf(log," viewport=%ux%u", vp >> 16, vp & 65535u);
                    auto frame = vtoon_gen9::Decode(vtoon_gen9::frame.load());
                    std::fprintf(log," skipped=%u hour=%.2f outside=%.0f yawXY=%.2f,%.2f",missedTables.load(),
                                 frame.time,frame.outdoor,frame.back[0],frame.back[1]);
                }
                for (auto& entry : previews) if (entry.source.load()) std::fprintf(log, " %08lX", entry.status);
                std::fprintf(log, "\n");
            }
            Report(log);
        }
        // Limit diagnostics to five minutes. The material pass remains
        // installed for the remainder of the Story Mode session.
        if (!materialEnabled) Stop();
    }
    std::fprintf(log, "done draws=%d PSOs=%u\n", int(anyDraw.load()), created.load());
    fclose(log);
    return 0;
}
}

BOOL WINAPI DllMain(HMODULE module, DWORD reason, LPVOID) {
    if (reason == DLL_PROCESS_ATTACH) {
        HANDLE worker = CreateThread(nullptr, 0, vtoon_live::Run, module, 0, nullptr);
        if (worker) CloseHandle(worker);
    }
    return TRUE;
}
