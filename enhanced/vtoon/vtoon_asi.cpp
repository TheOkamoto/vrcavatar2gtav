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
            if (pass == Gen9Pass::Opaque) {
                for (auto& item : previews)
                    if (item.source.load() == info.state && !item.forward)
                        std::fprintf(log, " hr=%08lX inputs=[%s]", item.status, item.inputs);
            }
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
    for (auto& s : g_cmdVtblSlots) {
        UINT st = 2u;
        if (!s.ready.compare_exchange_strong(st, 3u)) continue;
        char m12[96]{}, m13[96]{};
        DescribeModule(s.slot12, m12, sizeof(m12));
        DescribeModule(s.slot13, m13, sizeof(m13));
        std::fprintf(log, "CMDVTBL vtbl=%p dummy=%p same=%d type=%d slot12=%s slot13=%s\n",
            s.vtbl, g_dummyCmdVtbl, int(s.vtbl == g_dummyCmdVtbl), int(s.type), m12, m13);
        std::fflush(log);
    }
    for (auto& slot : g_defMissSlots) {
        UINT ready = 2u;
        if (!slot.ready.compare_exchange_strong(ready, 3u)) continue;
        for (UINT pos = (std::min)(created.load(), UINT(_countof(records))); pos > 0; --pos) {
            auto& record = records[pos - 1];
            if (record.state.load() != slot.state) continue;
            if (record.targets[0] == DXGI_FORMAT_R16G16B16A16_FLOAT && !record.blend) {
                std::fprintf(log, "DEFMISS fmt=%u DSV=%u vp=%ux%u VS=%016llX PS=%016llX root=%llX\n",
                    record.targets[0], record.depth, slot.vp >> 16, slot.vp & 65535u,
                    record.vertexKey, record.pixelKey, static_cast<unsigned long long>(record.root));
                std::fflush(log);
            }
            break;
        }
    }
    if (!vtoon_gen9::g_defProbeEnabled) return;
    for (auto& slot : vtoon_gen9::g_defProbeSamples) {
        UINT ready = 2u;
        if (!slot.ready.compare_exchange_strong(ready, 3u)) continue;
        std::fprintf(log, "DEFPROBE kind=%s count=%u inst=%u RT=%u depth=%d vp=%ux%u ",
            slot.indexed ? "DII" : "DI", slot.count, slot.instances, slot.targets,
            slot.depth ? 1 : 0, slot.viewport >> 16, slot.viewport & 65535u);
        bool found = false;
        for (UINT pos = (std::min)(created.load(), UINT(_countof(records))); pos > 0; --pos) {
            auto& record = records[pos - 1];
            if (record.state.load() != slot.state) continue;
            std::fprintf(log, "fmt=%u DSV=%u samples=%u blend=%d VS=%016llX PS=%016llX root=%llX",
                record.targets[0], record.depth, record.samples, record.blend ? 1 : 0,
                record.vertexKey, record.pixelKey, static_cast<unsigned long long>(record.root));
            if (record.targets[0] == DXGI_FORMAT_R16G16B16A16_FLOAT) ReportRoot(log, record.root);
            found = true;
            break;
        }
        std::fprintf(log, "%s\n", found ? "" : "PSO unknown");
        std::fflush(log);
    }
}

// F10 reloads VToonTrace.ini while the game runs, like GTAVVToon.ini in the Legacy. Only values read at every draw take
// effect (outline, overlay gain, alpha boost, bump mode, hair flags); deferred_overlay and deferred_pass shape the pipelines
// at start-up and need a restart. Each reload is appended to VToonTrace_reload.log.
struct HotReloadPaths {
    std::wstring ini;
    std::wstring log;
};

DWORD WINAPI HotReloadLoop(void* argument) {
    const HotReloadPaths* paths = static_cast<const HotReloadPaths*>(argument);
    bool wasDown = false;
    for (unsigned count = 1;; Sleep(30)) {
        const bool isDown = (GetAsyncKeyState(VK_F10) & 0x8000) != 0;
        if (isDown && !wasDown) {
            opacity = vtoon_gen9::Opacity::Load(paths->ini);
            FILE* out = _wfsopen(paths->log.c_str(), L"a", _SH_DENYNO);
            if (out) {
                std::fprintf(out, "F10 #%u reloaded: alpha_boost=%.4f hair_unity_alpha=%d hair_zwrite=%d bump_mode=%u deferred_gain=%.3f outline=%d(px=%.2f,d=%.3f)\n",
                             count, opacity.boost, opacity.unityHair, opacity.writeHair, opacity.bumpMode,
                             opacity.deferredGain, int(opacity.outline), opacity.outlinePx, opacity.outlineDepth);
                std::fclose(out);
            }
            ++count;
        }
        wasDown = isDown;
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
        cbProbeEnabled = !std::strcmp(mode, "probe-cb") || !std::strcmp(mode, "probe-cb-alpha");
        cbProbeAlphaMode = !std::strcmp(mode, "probe-cb-alpha");
        if (cbProbeAlphaMode) forwardEnabled = true;
        vtoon_gen9::g_defProbeEnabled = !std::strcmp(mode, "probe-deferred");
        if (vtoon_gen9::g_defProbeEnabled) forwardEnabled = true;
        parityEnabled = forwardEnabled || !std::strcmp(mode, "vtoon-parity");
        materialEnabled = cbProbeEnabled || allowUntagged || parityEnabled || !std::strcmp(mode, "vtoon-material");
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
        CreateThread(nullptr, 0, HotReloadLoop, new HotReloadPaths{folder + L"VToonTrace.ini", folder + L"VToonTrace_reload.log"}, 0, nullptr);
        dumpNative = opacity.dumpNative;
        deferredEnabled = !cbProbeEnabled && !vtoon_gen9::g_defProbeEnabled && opacity.deferredOverlay;
        std::fprintf(log,"alpha_boost=%.4f hair_unity_alpha=%d hair_zwrite=%d bump_mode=%u deferred_overlay=%d deferred_pass=%u deferred_gain=%.3f outline=%d(px=%.2f,d=%.3f)\n",
                     opacity.boost,opacity.unityHair,opacity.writeHair,opacity.bumpMode,
                     int(deferredEnabled),opacity.deferredPass,opacity.deferredGain,int(opacity.outline),opacity.outlinePx,opacity.outlineDepth);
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
    if (device && cbProbeEnabled) {
        HRESULT probeStatus = vtoon_gen9::InitCbProbe(device.Get());
        std::fprintf(log,"CB probe HRESULT=%08lX\n",probeStatus);
        if (FAILED(probeStatus)) { fclose(log); return 0; }
    } else if (device && materialEnabled) {
        auto resource = FindResourceW(self,MAKEINTRESOURCEW(101),MAKEINTRESOURCEW(10));
        auto loaded = resource ? LoadResource(self,resource) : nullptr;
        HRESULT status = loaded ? vtoon_gen9::Upload(device.Get(),LockResource(loaded),SizeofResource(self,resource)) : E_FAIL;
        std::fprintf(log,"Material panels HRESULT=%08lX\n",status);
        if (FAILED(status)) { fclose(log); return 0; }
        auto mainRes = FindResourceW(self,MAKEINTRESOURCEW(102),MAKEINTRESOURCEW(10));
        auto mainLoad = mainRes ? LoadResource(self,mainRes) : nullptr;
        auto secRes = FindResourceW(self,MAKEINTRESOURCEW(103),MAKEINTRESOURCEW(10));
        auto secLoad = secRes ? LoadResource(self,secRes) : nullptr;
        HRESULT bumpStatus = vtoon_gen9::UploadBumpMaps(
            device.Get(),
            mainLoad ? LockResource(mainLoad) : nullptr,
            mainRes ? SizeofResource(self,mainRes) : 0,
            secLoad ? LockResource(secLoad) : nullptr,
            secRes ? SizeofResource(self,secRes) : 0);
        std::fprintf(log,"Bump maps HRESULT=%08lX main=%ux%u(real=%d) bump2nd=%ux%u(real=%d)\n",
            bumpStatus,
            vtoon_gen9::bumpMaps.mainWidth, vtoon_gen9::bumpMaps.mainHeight, int(vtoon_gen9::bumpMaps.hasMainNormal),
            vtoon_gen9::bumpMaps.secondSize, vtoon_gen9::bumpMaps.secondSlices, int(vtoon_gen9::bumpMaps.hasBumpSecond));
        if (FAILED(bumpStatus)) { fclose(log); return 0; }
        auto emisRes = FindResourceW(self,MAKEINTRESOURCEW(104),MAKEINTRESOURCEW(10));
        auto emisLoad = emisRes ? LoadResource(self,emisRes) : nullptr;
        HRESULT emisStatus = vtoon_gen9::UploadEmission(device.Get(), emisLoad ? LockResource(emisLoad) : nullptr, emisRes ? SizeofResource(self,emisRes) : 0);
        std::fprintf(log,"Emission HRESULT=%08lX bytes=%lu\n", emisStatus, emisRes ? SizeofResource(self,emisRes) : 0ul);
        if (FAILED(emisStatus)) { fclose(log); return 0; }
        HRESULT xferStatus = vtoon_gen9::InitTransferBuffers(device.Get(), 3840, 2160); // 4K: a smaller buffer cut the character
        std::fprintf(log,"Light transfer buffers HRESULT=%08lX cap=%ux%u pitch=%u\n",
            xferStatus, vtoon_gen9::g_transfer.capacityW, vtoon_gen9::g_transfer.capacityH, vtoon_gen9::g_transfer.litPitch);
        if (SUCCEEDED(xferStatus) && deferredEnabled) {
            if (opacity.defCbProbe) {
                HRESULT dcbHr = vtoon_gen9::InitDefCbProbe(device.Get());
                std::fprintf(log, "Def CB probe HRESULT=%08lX\n", dcbHr);
            }
        }
    }
    if (device && Start(device.Get(), true, true)) {
        ComPtr<ID3D12RootSignature> signature;
        HRESULT rootStatus = vtoon_dx12::CreateRoot(device.Get(), &signature);
        std::fprintf(log, "trace started, VToon root HRESULT=%08lX\n", rootStatus);
        std::fprintf(log, "root=%d library=%d cached-stream=%d createCmdList=%d\n",
            !!methods[6].address, !!methods[7].address, !!methods[8].address, !!methods[15].address);
        {
            char modDraw[96]{}, modDrawI[96]{}, modState[96]{};
            DescribeModule(reinterpret_cast<void*>(originalDraw), modDraw, sizeof(modDraw));
            DescribeModule(reinterpret_cast<void*>(originalDrawInstanced), modDrawI, sizeof(modDrawI));
            DescribeModule(reinterpret_cast<void*>(originalState), modState, sizeof(modState));
            std::fprintf(log, "HOOKMOD draw=%s drawI=%s state=%s\n",
                modDraw, modDrawI, modState);
            auto dumpPrologue = [&](const char* name, void* fn) {
                if (!fn) return;
                const unsigned char* b = static_cast<const unsigned char*>(fn);
                std::fprintf(log, "PROLOGUE %s:", name);
                for (int bi = 0; bi < 16; ++bi) std::fprintf(log, " %02X", b[bi]);
                std::fprintf(log, "\n");
            };
            dumpPrologue("draw", reinterpret_cast<void*>(originalDraw));
            dumpPrologue("drawI", reinterpret_cast<void*>(originalDrawInstanced));
            std::fflush(log);
        }
        bool reported = false;
        for (int tick = 0; tick < 600; ++tick) {
            Sleep(500);
            if (!reported && anyDraw.load()) {
                std::fprintf(log, "Indexed drawing active, PSOs=%u\n", created.load());
                reported = true;
            }
            if (tick % 20 == 0) {
                std::fprintf(log, "tick=%d cached=%u returned=%u fail=%u parseFail=%u PSOs=%u invalidHeaders=%u invalidStreams=%u overflow=%u migrations=%u roots=%u\n",
                    tick, streamCalls.load(), streamReturns.load(), streamFailed.load(), streamParseFailed.load(), created.load(), invalidHeaders.load(), invalidStreams.load(), overflow.load(), migrations.load(), rootCount.load());
            }
            if (tick % 20 == 0 && previewEnabled) {
                std::fprintf(log, "%s pipelines=%u draws=%u normalMaps=%u refused=%u", mode, previewCount.load(),
                             replayCount.load(), tbnPipelines.load(), tbnFallbacks.load());
                if (forwardEnabled)
                    std::fprintf(log," alpha=%u split=%u xfer=%u defPso=%u defDraw=%u(A=%u,B=%u) lit=%u",
                                 alphaDraws.load(),splitDraws.load(),
                                 vtoon_gen9::g_transfer.copyCount.load(std::memory_order_relaxed),
                                 vtoon_gen9::g_transfer.deferredPipelines.load(std::memory_order_relaxed),
                                 vtoon_gen9::g_transfer.deferredDraws.load(std::memory_order_relaxed),
                                 vtoon_gen9::g_transfer.deferredHitsA.load(std::memory_order_relaxed),
                                 vtoon_gen9::g_transfer.deferredHitsB.load(std::memory_order_relaxed),
                                 vtoon_gen9::g_transfer.litFrames.load(std::memory_order_relaxed));
                if (materialEnabled) {
                    const UINT vp = materialViewport.load(std::memory_order_relaxed);
                    std::fprintf(log," viewport=%ux%u", vp >> 16, vp & 65535u);
                    auto frame = vtoon_gen9::Decode(vtoon_gen9::frame.load());
                    std::fprintf(log," skipped=%u defMiss=%u dSkip=(t:%u,m:%u,v:%u) cmd=%u/%u hour=%.2f outside=%.0f yawXY=%.2f,%.2f",
                                 missedTables.load(),
                                 defMissCount.load(std::memory_order_relaxed),
                                 defSkipTableCount.load(std::memory_order_relaxed),
                                 defSkipMaskCount.load(std::memory_order_relaxed),
                                 defSkipVpCount.load(std::memory_order_relaxed),
                                 cmdListCreatedCount.load(std::memory_order_relaxed),
                                 cmdListDiffVtblCount.load(std::memory_order_relaxed),
                                 frame.time,frame.outdoor,frame.back[0],frame.back[1]);
                }
                for (auto& entry : previews) if (entry.source.load()) {
                    if (entry.status == S_OK) std::fprintf(log, " %08lX", entry.status);
                    else std::fprintf(log, " %c:%s:%08lX", entry.forward ? 'F' : 'O', entry.stage, entry.status);
                }
                if (vtoon_gen9::lastExtendErr[0]) std::fprintf(log, " extendErr=[%s]", vtoon_gen9::lastExtendErr);
                std::fprintf(log, "\n");
            }
            Report(log);
            for (UINT i = 0; i < _countof(nativeShaders); ++i) {
                const UINT bytes = nativeShaders[i].size.exchange(0u, std::memory_order_acquire);
                if (!bytes) continue;
                wchar_t name[64]{};
                swprintf_s(name, L"vtoon_native_%016llX.dxil", nativeShaders[i].key);
                FILE* dump{};
                if (_wfopen_s(&dump, (folder + name).c_str(), L"wb") == 0 && dump) {
                    fwrite(nativeShaders[i].bytes, 1, bytes, dump);
                    fclose(dump);
                    std::fprintf(log, "native shader saved %016llX bytes=%u\n", nativeShaders[i].key, bytes);
                }
            }
            if (cbProbeEnabled) vtoon_gen9::PollCbProbeReadback(log);
            if (vtoon_gen9::g_defCbProbe.enabled.load(std::memory_order_relaxed)) vtoon_gen9::PollDefCbProbeReadback(log);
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
