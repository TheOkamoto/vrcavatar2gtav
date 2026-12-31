// GTAV Enhanced Story Mode only. One bounded diagnostic session, no per-frame I/O.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <cstring>
#include <share.h>
#include <algorithm>
#include <dxgi1_4.h>
#include <memory>
#include <string>
#include <vector>
#include "vtoon_live.hpp"
#include "vtoon_scene.hpp"
#include "vtoon_pipeline.hpp"
#include "u2r_host_gen9.hpp"
#include "u2r_radial_overlay_gen9.hpp"
#include "u2r_particle_overlay_gen9.hpp"
#include "vtoon_crash_recorder.hpp"

namespace {
// M4: the sprites of the particle runtime of the host, for the particle overlay (render thread; null frame when there is nothing to draw)
bool ParticleFrameSource(u2r_particle12::Frame& out) {
    gtav_vtoon::U2RParticleFrame frame;
    if (!gtav_vtoon::U2RParticleRuntime::Instance().CopyFrame(frame) || !frame.defs) return false;
    out.defs = std::move(frame.defs);
    out.bundleDir = std::move(frame.bundleDir);
    out.sprites = std::move(frame.sprites);
    out.view = frame.view;
    return true;
}
// The particles run alone inside a guard (no C++ object with a destructor in this function): a fault in them stops the particles, not the wheel of the menu
void ParticlesGuarded(IDXGISwapChain* chain, ID3D12CommandQueue* queue) {
    __try {
        u2r_particle12::OnPresent(chain, queue);
    } __except (EXCEPTION_EXECUTE_HANDLER) {
        u2r_particle12::g_frameSource.store(nullptr, std::memory_order_release);
        vtoon_u2r_host::g_particlesOn.store(false);  // the simulation (and its natives) stops too
        vtoon_u2r_host::Log("particle overlay: access violation, the particles are off");
    }
}
// What the hook of Present draws over the game, in this order: the particles of the avatar, then the wheel of the menu on top of them
void OnOverlayPresent(IDXGISwapChain* chain, ID3D12CommandQueue* queue) {
    ParticlesGuarded(chain, queue);
    u2r_radial12::OnGamePresent(chain, queue);
}
void ParticleFailure(const char* why) {
    vtoon_u2r_host::g_particlesOn.store(false);  // the renderer will not draw again: the simulation (and its natives) stops
    vtoon_u2r_host::Log("particle overlay gave up: %s", why);
}
}  // namespace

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
        std::fprintf(log, "indices=%u instances=%u stride=%u bytes=%u RT=%u depth=%d vp=%ux%u ",
            slot.indices, slot.instances, info.stride, info.bytes, info.targets, info.depth, info.viewport >> 16, info.viewport & 65535u);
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
                        std::fprintf(log, " hr=%08lX pedMain=%d fur=%d%d furHr=%08lX/%08lX lossy=%d inputs=[%s]", item.status, int(item.pedMain != nullptr), int(item.furFins != nullptr), int(item.furMask != nullptr), item.furFinsStatus, item.furMaskStatus, int(record.lossy), item.inputs);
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

// F10 reloads VToonTrace.ini while the game runs, like GTAVVToon.ini in the Legacy. Values read at every draw take effect
// (outline, overlay gain, alpha boost, bump mode, hair alpha). The ones that shape pipelines, hooks or probes at start-up keep
// their start-up value and need a restart: deferred_overlay, deferred_pass, hair_zwrite, def_cb_probe, dump_native. Each reload
// is appended to VToonTrace_reload.log.
struct HotReloadPaths {
    std::wstring ini;
    std::wstring log;
    vtoon_gen9::Opacity startup;
};

// F10 is also a debugger and menu key: only react while the game window is the foreground one.
bool GameHasFocus() {
    DWORD owner = 0;
    GetWindowThreadProcessId(GetForegroundWindow(), &owner);
    return owner == GetCurrentProcessId();
}

// An editor that is saving can leave the file empty for a moment, and an empty file reads as all defaults.
bool IniReadable(const std::wstring& ini) {
    wchar_t section[8]{};
    return GetPrivateProfileSectionW(L"Global", section, 8, ini.c_str()) > 0;
}

DWORD WINAPI HotReloadLoop(void* argument) {
    const HotReloadPaths* paths = static_cast<const HotReloadPaths*>(argument);
    bool wasDown = false;
    for (unsigned count = 1;; Sleep(30)) {
        const bool isDown = (GetAsyncKeyState(VK_F10) & 0x8000) != 0 && GameHasFocus();
        if (isDown && !wasDown) {
            const bool readable = IniReadable(paths->ini);
            vtoon_gen9::Opacity fresh = readable ? vtoon_gen9::Opacity::Load(paths->ini) : CurrentOpacity();
            fresh.writeHair = paths->startup.writeHair;
            fresh.deferredOverlay = paths->startup.deferredOverlay;
            fresh.deferredPass = paths->startup.deferredPass;
            fresh.defCbProbe = paths->startup.defCbProbe;
            fresh.dumpNative = paths->startup.dumpNative;
            PublishOpacity(fresh);
            FILE* out = _wfsopen(paths->log.c_str(), L"a", _SH_DENYNO);
            if (out) {
                std::fprintf(out, "F10 #%u %s: alpha_boost=%.4f hair_unity_alpha=%d translucent_sun_shadow=%d alpha_light_transfer=%d bump_mode=%u deferred_gain=%.3f outline=%d(px=%.2f,d=%.3f,distance=%d,scale=%.2f) flat_light=%.2f skin_hue_restore=%.2f rain_wetness=%.2f fur=%u alpha_probe=%u overlay_probe=%u restart-only: hair_zwrite=%d deferred_pass=%u\n",
                             count, readable ? "reloaded" : "INI unreadable, kept the current values", fresh.boost, fresh.unityHair,
                             int(fresh.translucentSunShadow), int(fresh.alphaLightTransfer), fresh.bumpMode, fresh.deferredGain, int(fresh.outline), fresh.outlinePx, fresh.outlineDepth,
                             int(fresh.outlineDistance), fresh.outlineScale, fresh.flatLight, fresh.skinHueRestore, fresh.rainWetness, fresh.furMode,
                             fresh.alphaProbe, fresh.overlayProbe, fresh.writeHair, fresh.deferredPass);
                std::fclose(out);
            }
            ++count;
        }
        wasDown = isDown;
    }
}

// The panels, normal maps and emission banks (about 35 MB per avatar) are read once from files beside the ASI, here on the init
// thread, never on a game or draw thread. Embedding them made the ASI 138 MB; the Legacy ASI reads its images from disk too.
std::vector<uint8_t> ReadSidecar(const std::wstring& path, long long limit = 1ll << 31) {
    std::vector<uint8_t> bytes;
    FILE* raw{};
    if (_wfopen_s(&raw, path.c_str(), L"rb") != 0 || !raw) return bytes;
    const std::unique_ptr<FILE, int (*)(FILE*)> file(raw, &fclose); // closed even when resize throws
    if (_fseeki64(file.get(), 0, SEEK_END) == 0) {
        const long long length = _ftelli64(file.get());
        if (length > 0 && length < limit && _fseeki64(file.get(), 0, SEEK_SET) == 0) {
            bytes.resize(static_cast<size_t>(length));
            if (std::fread(bytes.data(), 1, bytes.size(), file.get()) != bytes.size()) bytes.clear();
        }
    }
    return bytes;
}

DWORD WINAPI RunBody(void* module) {
    // Pinned before anything starts: the hooks and the thread of the deferred attach of the present (vtoon_live.hpp) run code of this module for the whole session, and a
    // FreeLibrary must never unmap it under them (audits of 29/12/2026: Opus, Codex and agy). The reloader pins it again later: a second pin changes nothing.
    HMODULE pinnedAtStart{};
    // A plugin that cannot be pinned does not start: nothing has been hooked yet, and hooks or a thread over a module that can be unmapped are worse than no plugin (Codex #6).
    if (!GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_PIN | GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS, reinterpret_cast<LPCWSTR>(&RunBody), &pinnedAtStart) || !pinnedAtStart) return 0;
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
    BuildFilterTables();
    FILE* log = _wfsopen((folder + L"VToonTrace.log").c_str(), L"w", _SH_DENYWR);
    if (!log) return 0;
    setvbuf(log, nullptr, _IONBF, 0);
    std::fprintf(log, "VToon DX12 native trace, %u candidate counts, %u geometries\n", countSize, geometryCount);
    if (GetPrivateProfileIntW(L"Global", L"crash_report", 1, (folder + L"VToonTrace.ini").c_str()) != 0)
        std::fprintf(log, "crash_report=1: a heap corruption writes VToonTrace_crash_<time>.txt and .dmp beside the plugin (%s)\n", vtoon_crash::Install(folder.c_str()) ? "handler installed" : "NOT installed");
    vtoon_gen9::Opacity startup{};
    if (forwardEnabled) {
        startup = vtoon_gen9::Opacity::Load(folder + L"VToonTrace.ini");
        // diagnostic: replica of the opaque ped pixel shader checked against the native one (E2); off unless the ini asks for it
        pedCompareMode = GetPrivateProfileIntW(L"Global", L"ped_compare", 0, (folder + L"VToonTrace.ini").c_str());
        pedCompareOn = pedCompareMode == 1 || pedCompareMode == 2;
        pedReplaceOn = GetPrivateProfileIntW(L"Global", L"ped_replace", 0, (folder + L"VToonTrace.ini").c_str()) != 0;
        if (pedReplaceOn && pedCompareOn) {  // the comparison needs the game's own draw as the reference
            std::fprintf(log, "ped_compare ignored: ped_replace = 1 removes the draw it compares against\n");
            pedCompareOn = false;
            pedCompareMode = 0;
        }
        vtoon_gen9::g_gbufTrack.store(pedCompareOn);
        PublishOpacity(startup);
        dumpNative = startup.dumpNative;
        deferredEnabled = !cbProbeEnabled && !vtoon_gen9::g_defProbeEnabled && startup.deferredOverlay;
        std::fprintf(log,"alpha_boost=%.4f hair_unity_alpha=%d translucent_sun_shadow=%d alpha_light_transfer=%d hair_zwrite=%d bump_mode=%u deferred_overlay=%d deferred_pass=%u deferred_gain=%.3f outline=%d(px=%.2f,d=%.3f,distance=%d,scale=%.2f) skin_hue_restore=%.2f\n",
                     startup.boost,startup.unityHair,int(startup.translucentSunShadow),int(startup.alphaLightTransfer),startup.writeHair,startup.bumpMode,
                     int(deferredEnabled),startup.deferredPass,startup.deferredGain,int(startup.outline),startup.outlinePx,startup.outlineDepth,
                     int(startup.outlineDistance),startup.outlineScale,startup.skinHueRestore);
        // a probe left on in the ini changes what is drawn: say so at start
        if (startup.alphaProbe || startup.overlayProbe)
            std::fprintf(log,"WARNING: alpha_probe=%u overlay_probe=%u are ON, the shading is not the normal one\n",startup.alphaProbe,startup.overlayProbe);
    }
    HMODULE shv{};
    for (int tries = 0; tries < 600 && !(shv = GetModuleHandleW(L"ScriptHookV.dll")); ++tries) Sleep(100);
    if (!shv) { std::fprintf(log, "ScriptHookV.dll was not found: the animator host (u2r_host) and the M2 do not start, the avatars are drawn as converted\n"); fclose(log); return 0; }
    const auto self = static_cast<HMODULE>(module);
    if (materialEnabled && !vtoon_gen9::Subscribe(shv,self)) {
        std::fprintf(log,"Scene callback unavailable\n");
        fclose(log);
        return 0;
    }
    // M1 of the parity plan: the Legacy's animator runtime as a ScriptHookV script (headless: it evaluates the layers and logs, nothing is applied yet)
    bool hostRegistered = false;  // the M2 below needs the host's script to be there, not only the ini line
    bool particlesWanted = false;  // u2r_particles = 1: turned on only when the M2 that draws them is there (below)
    if (GetPrivateProfileIntW(L"Global", L"u2r_host", 1, (folder + L"VToonTrace.ini").c_str()) != 0) {
        vtoon_u2r_host::g_menuOn.store(GetPrivateProfileIntW(L"Global", L"u2r_menu", 1, (folder + L"VToonTrace.ini").c_str()) != 0);
        if (vtoon_u2r_host::g_menuOn.load() && GetPrivateProfileIntW(L"Global", L"u2r_menu_test", 0, (folder + L"VToonTrace.ini").c_str()) != 0) vtoon_u2r_host::g_menuTestPath = folder + L"VToonTrace_menu_test.txt";
        // no M2 will ever draw the wheel with m2_morph = 0: the menu is off before the script of the host starts and reads this once (the M2 is wired later now, after the loads: audit 68, agy 5)
        if (GetPrivateProfileIntW(L"Global", L"m2_morph", 1, (folder + L"VToonTrace.ini").c_str()) == 0 && vtoon_u2r_host::g_menuTestPath.empty()) vtoon_u2r_host::g_menuOn.store(false);
        vtoon_u2r_host::g_poseOn.store(GetPrivateProfileIntW(L"Global", L"u2r_pose", 1, (folder + L"VToonTrace.ini").c_str()) != 0);
        vtoon_u2r_host::g_vanillaEmotes.store(GetPrivateProfileIntW(L"Global", L"u2r_emote_fallback", 0, (folder + L"VToonTrace.ini").c_str()) != 0);
        u2r_pose_job::g_chainsAlways.store(GetPrivateProfileIntW(L"Global", L"u2r_chains_always", 1, (folder + L"VToonTrace.ini").c_str()) != 0);
        if (vtoon_u2r_host::g_poseOn.load()) u2r_morph_rt::g_clothPoseSnapshot.store(&u2r_pose_job::ClothPoseSnapshot, std::memory_order_release);  // the cloth reads the finished pose of an animation frame
        if (vtoon_u2r_host::g_poseOn.load()) std::fprintf(log, "u2r_pose=1: the body pose of the animations is written after the game's pose job (exe+22D6C00, VToonAnimatorSkeleton of the Legacy)\n");
        if (vtoon_u2r_host::g_menuOn.load()) {
            // the wheel is drawn by the hook of Present (the same one that drives the M2), so it needs the M2 to be on: m2_morph=1 and an avatar with a morph file
            u2r_radial12::g_enabled.store(true);
            vtoon_u2r_host::g_overlayStatus = &u2r_radial12::Status;
            vtoon_live::g_overlayPresent.store(&OnOverlayPresent, std::memory_order_release);
            vtoon_u2r_host::g_overlayUsable.store(+[]() -> bool {
                return vtoon_live::g_m2Ready.load(std::memory_order_acquire) && vtoon_live::g_overlayPresent.load(std::memory_order_acquire) && vtoon_live::m2PresentHooked.load(std::memory_order_acquire) &&
                       vtoon_live::m2Main.load(std::memory_order_acquire) && !vtoon_live::m2MainRefused.load(std::memory_order_acquire) && u2r_radial12::Usable();
            }, std::memory_order_release);
            std::fprintf(log, "u2r_menu=1: the wheel is drawn over the game in the hook of Present (needs m2_morph=1)\n");
        }
        if (GetPrivateProfileIntW(L"Global", L"u2r_particles", 1, (folder + L"VToonTrace.ini").c_str()) != 0) {
            // the particle effects of the avatar: simulated on the script thread of the host, drawn by the hook of Present (the same one that draws the wheel and drives the M2)
            particlesWanted = true;
            std::fprintf(log, "u2r_particles=1: the particle effects of the avatar are drawn over the game in the hook of Present (needs m2_morph=1)\n");
        }
        hostRegistered = vtoon_u2r_host::Register(shv, self, folder + L"VToonTrace_u2r.log");
        std::fprintf(log, "u2r_host=1: animator script %s (log VToonTrace_u2r.log)\n", hostRegistered ? "registered" : "NOT registered: ScriptHookV has no script API");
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
        // Only what needs no file first (the buffers of the light transfer are GPU memory): the hook of RTVs in Start needs them. The files wait until the hooks are in (loadAssets, below).
        HRESULT xferStatus = vtoon_gen9::InitTransferBuffers(device.Get(), 3840, 2160); // 4K: a smaller buffer cut the character
        std::fprintf(log,"Light transfer buffers HRESULT=%08lX cap=%ux%u pitch=%u\n",
            xferStatus, vtoon_gen9::g_transfer.capacityW, vtoon_gen9::g_transfer.capacityH, vtoon_gen9::g_transfer.litPitch);
        if (SUCCEEDED(xferStatus) && deferredEnabled) {
            if (startup.defCbProbe) {
                HRESULT dcbHr = vtoon_gen9::InitDefCbProbe(device.Get());
                std::fprintf(log, "Def CB probe HRESULT=%08lX\n", dcbHr);
            }
        }
    }
    // The heavy part, the files of the plugin (about 625 MB beside the ASI): read AFTER the hooks of D3D12 are in. On a cold 5400 rpm disk it takes tens of seconds, and the game creates its pipelines
    // in that time: a plugin that is not hooked yet sees none of them and VToon stays off for the whole session. Until g_assetsReady is set the draw hooks leave the game's draws alone.
    auto loadAssets = [&]() -> bool {
        if (!device || cbProbeEnabled || !materialEnabled) return true;
        // Every avatar is data: VToonTrace_profiles.bin names how many avatars there are and the size and CRC32 of the four blobs it was
        // generated with. The shaders index all of them by avatar bank with no bound, so anything that does not match stops the pass.
        const auto profiles = ReadSidecar(folder + L"VToonTrace_profiles.bin", 4ll << 20);
        vtoon_gen9::ProfileInfo info;
        if (!vtoon_gen9::ParseProfiles(profiles.data(), profiles.size(), info)) {
            std::fprintf(log,"VToonTrace_profiles.bin is missing or malformed (bytes=%zu): VToon stays off\n",profiles.size());
            return false;
        }
        const std::wstring blobNames[4] = {L"VToonTrace_panels.bin", L"VToonTrace_normal.bin", L"VToonTrace_bump2nd.bin", L"VToonTrace_emission.bin"};
        std::vector<uint8_t> blobs[4];
        for (int part = 0; part < 4; ++part) {
            // read exactly what the profile file declares (it is at most kProfileMaxBlobBytes), and a missing or empty file never fits
            blobs[part] = ReadSidecar(folder + blobNames[part], static_cast<long long>(info.sizes[part]) + 1);
            const bool fits = !blobs[part].empty() && blobs[part].size() == info.sizes[part] &&
                              vtoon_gen9::Crc32(blobs[part].data(), blobs[part].size()) == info.crcs[part];
            if (!fits || (part == 0 && blobs[0].size() != static_cast<size_t>(vtoon_gen9::kPanelBankBytes) * info.banks)) {
                std::fprintf(log,"%ls does not belong with VToonTrace_profiles.bin (bytes=%zu, expected %u): VToon stays off\n",
                             blobNames[part].c_str(),blobs[part].size(),info.sizes[part]);
                return false;
            }
        }
        HRESULT profileStatus = vtoon_gen9::UploadProfiles(device.Get(),profiles.data(),profiles.size());
        std::fprintf(log,"Avatar profiles HRESULT=%08lX avatars=%u\n",profileStatus,info.banks);
        if (FAILED(profileStatus)) { return false; }
        if (const uint32_t staleBanks = vtoon_gen9::CountBanksWithoutSecondShadow(profiles.data(), profiles.size(), info))
            std::fprintf(log,"profiles: the 2nd shadow strength is 0 in every slot of %u of %u avatars (data files older than this plugin?): "
                         "run the builder again so the data and the plugin match\n",staleBanks,info.banks);
        const auto& panels = blobs[0];
        HRESULT status = vtoon_gen9::Upload(device.Get(),panels.data(),panels.size());
        std::fprintf(log,"Material panels HRESULT=%08lX bytes=%zu banks=%u\n",status,panels.size(),info.banks);
        if (FAILED(status)) { return false; }
        const auto& mainNormal = blobs[1];
        const auto& secondBump = blobs[2];
        HRESULT bumpStatus = vtoon_gen9::UploadBumpMaps(
            device.Get(),
            mainNormal.empty() ? nullptr : mainNormal.data(), mainNormal.size(),
            secondBump.empty() ? nullptr : secondBump.data(), secondBump.size());
        std::fprintf(log,"Bump maps HRESULT=%08lX main=%ux%u(real=%d) bump2nd=%ux%u(real=%d)\n",
            bumpStatus,
            vtoon_gen9::bumpMaps.mainWidth, vtoon_gen9::bumpMaps.mainHeight, int(vtoon_gen9::bumpMaps.hasMainNormal),
            vtoon_gen9::bumpMaps.secondSize, vtoon_gen9::bumpMaps.secondSlices, int(vtoon_gen9::bumpMaps.hasBumpSecond));
        if (FAILED(bumpStatus)) { return false; }
        const auto& emission = blobs[3];
        HRESULT emisStatus = vtoon_gen9::UploadEmission(device.Get(), emission.empty() ? nullptr : emission.data(), emission.size());
        std::fprintf(log,"Emission HRESULT=%08lX bytes=%zu\n", emisStatus, emission.size());
        if (FAILED(emisStatus)) { return false; }
        if (info.furSize) { // optional: a fur file that does not belong with the profiles only leaves the avatars without fins
            const auto fur = ReadSidecar(folder + L"VToonTrace_fur.bin", static_cast<long long>(info.furSize) + 1);
            const bool furFits = fur.size() == info.furSize && vtoon_gen9::Crc32(fur.data(), fur.size()) == info.furCrc;
            vtoon_gen9::lastUploadInGpuMemory.store(false);  // a refused file must not report the previous upload's answer
            const HRESULT furStatus = furFits ? vtoon_gen9::UploadFur(device.Get(), fur.data(), fur.size(), info.banks) : E_INVALIDARG;
            std::fprintf(log,"Fur HRESULT=%08lX bytes=%zu banks=%08X gpuMemory=%d%s\n", furStatus, fur.size(), vtoon_gen9::furBankMask.load(), int(vtoon_gen9::lastUploadInGpuMemory.load()),
                         furFits ? "" : " (VToonTrace_fur.bin does not belong with VToonTrace_profiles.bin)");
        }
        return true;
    };
    // The M2 and what is drawn on top of it (particles, the wheel of the menu) are loaded and wired AFTER the hooks of D3D12 are in: the files are the slow part on a cold disk, and a plugin that
    // hooks late has missed the pipelines and the vertex pools the game creates in its first seconds (29/12/2026: no VToon and no M2 for a whole session, and a load that stalled).
    static u2r_morph_rt::Runtime m2Runtime;
    bool hooksIn = false;  // Start succeeded: only then are the hooks of the M2 attached (audit 68: Opus 5)
    auto wireM2 = [&]() {
        // M2: the vertices of the avatars (blendshapes, toggles, loops) written into the game's vertex pool. Needs the M1 host for the shape values.
        if (GetPrivateProfileIntW(L"Global", L"m2_morph", 1, (folder + L"VToonTrace.ini").c_str()) != 0) {
            if (!hostRegistered) {
                std::fprintf(log, "m2_morph=1 needs the animator host (u2r_host=1 and its script registered: it supplies the shape values): the vertices are not written\n");
            } else {
                char narrow[MAX_PATH]{};
                WideCharToMultiByte(CP_ACP, 0, folder.c_str(), -1, narrow, MAX_PATH, nullptr, nullptr);
                const size_t loaded = m2Runtime.Load(std::string(narrow) + "animator_profiles\\", &vtoon_u2r_host::Log);
                std::fprintf(log, "m2_morph=1: %zu avatars with a morph file and a u2r_gen9_vertices.bin (log VToonTrace_u2r.log)\n", loaded);
                if (loaded) {
                    // The device first: once g_m2 is published the pool hook sends every new buffer straight to the runtime, and it only does so for the device it knows (no buffer is lost between
                    // the publication and StartM2; the ones the game made before are handed over by HandOverEarlyPools)
                    if (device) m2Runtime.SetDevice(device.Get());
                    m2Runtime.SetPresentDriven(true);  // the hook of IDXGISwapChain::Present (vtoon_live.hpp) drives it; the runtime hands the work back to the script thread if nothing fires
                    m2Runtime.EnableCloth(GetPrivateProfileIntW(L"Global", L"m2_cloth", 1, (folder + L"VToonTrace.ini").c_str()) != 0);
                    m2Runtime.EnablePerfLog(GetPrivateProfileIntW(L"Global", L"m2_perf", 0, (folder + L"VToonTrace.ini").c_str()) != 0);
                    vtoon_live::g_m2 = &m2Runtime;  // published last: everything the hooks may read is set (audit 68: agy 2)
                    // The evaluation and the cloth step run once per PRESENTED frame, as the Legacy does it in Present; the script thread only publishes.
                    using PresentRegister = void (*)(void (*)(void*));
                    const auto registerPresent = reinterpret_cast<PresentRegister>(GetProcAddress(shv, "?presentCallbackRegister@@YAXP6AXPEAX@Z@Z"));
                    if (registerPresent) registerPresent([](void*) { m2Runtime.OnPresent(); });
                    std::fprintf(log, "m2_morph: present callback %s\n", registerPresent ? "registered (the cloth steps once per presented frame)" : "NOT available: the script thread steps it");
                }
            }
        }
        // The callbacks of the particles and of the wheel are published BEFORE the hook of Present goes in: a failure that turns the overlay off must not be undone by a later configuration (audit 68: Codex 6)
        if (particlesWanted && vtoon_live::g_m2 && device && hooksIn) {
            // the sprites are drawn by the hook of Present that the M2 attaches: only with it there the simulation (and its natives) runs
            u2r_particle12::g_failureSink.store(&ParticleFailure, std::memory_order_release);  // the sink before the source: a failure of the first frame finds it
            u2r_particle12::g_frameSource.store(&ParticleFrameSource, std::memory_order_release);
            vtoon_live::g_overlayPresent.store(&OnOverlayPresent, std::memory_order_release);
            vtoon_u2r_host::g_particlesOn.store(true);
        } else if (particlesWanted) {
            std::fprintf(log, "u2r_particles: no M2 or no hook of Present to draw the sprites (m2_morph=0, no avatar with a morph file, or the hooks did not go in): the particles are off\n");
        }
        if (vtoon_u2r_host::g_menuOn.load() && !vtoon_live::g_m2) {
            // the wheel is drawn in the hook of Present that the M2 attaches: without it F7 would open an invisible wheel (slow motion, controls taken). The script of the test
            // (no screen needed) keeps the menu on: the host ignores the keys while the overlay cannot be drawn (g_overlayUsable), it checks that at every tick
            std::fprintf(log, "u2r_menu: no M2 to draw the wheel (m2_morph=0, or no avatar with a morph file): the keys are ignored%s\n", vtoon_u2r_host::g_menuTestPath.empty() ? "" : ", the test script still runs");
            if (vtoon_u2r_host::g_menuTestPath.empty()) vtoon_u2r_host::g_menuOn.store(false);
            vtoon_live::g_overlayPresent.store(nullptr, std::memory_order_release);
        }
        if (vtoon_live::g_m2 && device && hooksIn) {
            // The queue and the present of the M2 go in now (the pool hook has been in since the start), and the buffers the game created while the files were read go to the runtime
            // The script thread publishes into the runtime from the moment the frame hook is set, and the watchdog of the runtime counts those publishes against the presents of the hook of Present:
            // while the attach of that hook is pending (Streamline: 1.5 s, 10 s, 60 s or no limit) the frames are not counted (audit 68, Opus 2 and 4, Codex 2)
            m2Runtime.WatchPresentAttach(&vtoon_live::m2PresentAttachDone);
            vtoon_live::StartM2(device.Get());
            const vtoon_live::EarlyPoolReport pools = vtoon_live::HandOverEarlyPools();
            std::fprintf(log, "m2_morph: pools of the game kept while the files were read: %u kept, %u handed over to the runtime, %u let go (released by the game, over the limit, or not wanted)\n", pools.kept, pools.handed, pools.dropped);
        }
        if (vtoon_live::g_m2) {
            vtoon_u2r_host::g_frameHook = [](const std::string& ped, const gtav_vtoon::U2RShapeValues& values, double seconds, gtav_vtoon::VToonNativeInvoker& natives) { (void)seconds; m2Runtime.Publish(ped, values, natives); };
            vtoon_live::g_m2Ready.store(true, std::memory_order_release);  // the whole M2 is wired: the wheel may be drawn
        } else {
            vtoon_live::CloseEarlyPools();  // no M2 (no avatar, m2_morph=0, a refused file): the pool hook stops keeping the game's buffers
        }
        if (vtoon_live::g_m2 && hooksIn) std::fprintf(log, "m2_morph: hook of IDXGISwapChain::Present %s\n", vtoon_live::m2PresentHooked.load() ? "attached (the cloth steps once per presented frame)" : (!vtoon_live::m2PresentAttachDone.load() ? "waiting for Streamline to finish starting (the line of the attach is in VToonTrace_u2r.log)" : "NOT attached: the ScriptHookV callback or the script thread drives it"));
    };
    // The M2 asks Start to keep the pools the game creates (its files are read later)
    vtoon_live::m2EarlyWanted.store(GetPrivateProfileIntW(L"Global", L"m2_morph", 1, (folder + L"VToonTrace.ini").c_str()) != 0 && hostRegistered, std::memory_order_release);
    if (device && Start(device.Get(), true, true)) {
        hooksIn = true;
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
        // Diagnostic (29/12/2026): startup_load_delay_ms in the ini makes the loads below take that much longer, as a cold 5400 rpm disk does (0 = off, the default). Before the hooks were moved ahead of
        // the loads it reproduced on demand the blind start (the game creates its pipelines before the hooks are in); now it proves that the plugin still sees them when the disk is slow.
        const UINT slowDiskMs = GetPrivateProfileIntW(L"Global", L"startup_load_delay_ms", 0, (folder + L"VToonTrace.ini").c_str());
        if (slowDiskMs) {
            std::fprintf(log, "startup_load_delay_ms=%u: the loads wait that long first, as a slow disk would\n", slowDiskMs);
            Sleep(slowDiskMs);
        }
        if (!loadAssets()) {
            vtoon_live::enabled.store(false);  // the hooks stay in (they cannot be taken out of a running game) but do nothing
            vtoon_live::CloseEarlyPools();  // and the pool hook stops keeping the game's buffers
            std::fprintf(log, "the files of the plugin were refused: VToon stays off (the hooks are inert)\n");
            fclose(log);
            return 0;
        }
        vtoon_gen9::g_assetsReady.store(true, std::memory_order_release);
        std::fprintf(log, "files of the plugin loaded: the draw hooks may bind them now\n");
        if (forwardEnabled) {
            // Started only now that the hooks are in AND the files are loaded (a refused file would leave it polling for nothing), and pinned so FreeLibrary can never unmap the code under the polling thread.
            HMODULE pinned{};
            GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_PIN | GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS,
                               reinterpret_cast<LPCWSTR>(&HotReloadLoop), &pinned);
            const HANDLE reloader = CreateThread(nullptr, 0, HotReloadLoop,
                new HotReloadPaths{folder + L"VToonTrace.ini", folder + L"VToonTrace_reload.log", startup}, 0, nullptr);
            if (reloader) CloseHandle(reloader);
        }
        wireM2();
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
                std::fprintf(log, "%s pipelines=%u draws=%u normalMaps=%u refused=%u wounds=%u woundsRefused=%u", mode, previewCount.load(),
                             replayCount.load(), tbnPipelines.load(), tbnFallbacks.load(), woundPipelines.load(), woundFallbacks.load());
                if (forwardEnabled)
                    std::fprintf(log," alpha=%u split=%u xfer=%u defPso=%u defRay=%u(refused=%u hr=0x%08X) defDraw=%u(A=%u,B=%u) lit=%u",
                                 alphaDraws.load(),splitDraws.load(),
                                 vtoon_gen9::g_transfer.copyCount.load(std::memory_order_relaxed),
                                 vtoon_gen9::g_transfer.deferredPipelines.load(std::memory_order_relaxed),
                                 deferredRayPipelines.load(std::memory_order_relaxed),
                                 deferredRayRefused.load(std::memory_order_relaxed),
                                 static_cast<unsigned>(deferredRayRefusedStatus.load(std::memory_order_relaxed)),
                                 vtoon_gen9::g_transfer.deferredDraws.load(std::memory_order_relaxed),
                                 vtoon_gen9::g_transfer.deferredHitsA.load(std::memory_order_relaxed),
                                 vtoon_gen9::g_transfer.deferredHitsB.load(std::memory_order_relaxed),
                                 vtoon_gen9::g_transfer.litFrames.load(std::memory_order_relaxed));
                if (materialEnabled) {
                    const UINT vp = materialViewport.load(std::memory_order_relaxed);
                    std::fprintf(log," viewport=%ux%u underwater=%.2f xferSkip=%u", vp >> 16, vp & 65535u,
                                 vtoon_gen9::cameraDepth.load(std::memory_order_relaxed),
                                 vtoon_gen9::g_transfer.skippedAbsentDraws.load(std::memory_order_relaxed));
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
            if (pedCompareOn) PollPedCompare(log, folder);
            for (UINT i = 0; i < _countof(nativeShaders); ++i) {
                const UINT bytes = nativeShaders[i].size.exchange(0u, std::memory_order_acquire);
                if (!bytes) continue;
                wchar_t name[64]{};
                swprintf_s(name, L"vtoon_native_%016llX.dxil", nativeShaders[i].key);
                FILE* dump{};
                if (_wfopen_s(&dump, (folder + name).c_str(), L"wb") == 0 && dump) {
                    fwrite(nativeShaders[i].bytes.get(), 1, bytes, dump);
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
        } else {
        // no device or the hooks did not go in: the M2 is still wired as before (its script thread works without the hooks), VToon itself has nothing to draw with
        wireM2();
    }
    std::fprintf(log, "done draws=%d PSOs=%u\n", int(anyDraw.load()), created.load());
    fclose(log);
    return 0;
}

// An out-of-memory or other C++ exception on this thread would end the whole game; VToon just stays off instead.
DWORD WINAPI Run(void* module) {
    try {
        return RunBody(module);
    } catch (...) {
        vtoon_live::enabled.store(false);  // an exception after the hooks went in (an allocation that fails while the files are read): the hooks do nothing and the pool hook lets go of what it kept
        vtoon_live::CloseEarlyPools();
        if (vtoon_live::g_m2) vtoon_live::g_m2->DisableInjection("m2: an exception stopped the start of the plugin: injection stopped");  // and the runtime already published writes nothing
        vtoon_u2r_host::g_particlesOn.store(false);  // the sprites have no present hook to draw them any more
        vtoon_live::g_overlayPresent.store(nullptr, std::memory_order_release);  // and nothing is drawn over the game any more (agy 4)
        OutputDebugStringA("VToonTrace: an exception stopped the start of the plugin: the draw hooks and the injection are off\n");
        return 0;
    }
}
}

BOOL WINAPI DllMain(HMODULE module, DWORD reason, LPVOID) {
    if (reason == DLL_PROCESS_ATTACH) {
        HANDLE worker = CreateThread(nullptr, 0, vtoon_live::Run, module, 0, nullptr);
        if (worker) CloseHandle(worker);
    }
    return TRUE;
}
