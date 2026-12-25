// Deferred lighting overlay: which native shader is matched, its replacement pipelines and the counters that
// explain a skipped draw. Included by vtoon_live.hpp inside namespace vtoon_live, after PassFor's types.
inline bool IsDeferredLightingMatch(const Pipeline& p) {
    if (p.count != 1 || p.samples != 1 || p.blend ||
        p.targets[0] != DXGI_FORMAT_R16G16B16A16_FLOAT ||
        p.depth != DXGI_FORMAT_D32_FLOAT_S8X24_UINT) return false;
    const bool isDayA = (p.vertexKey == 0x121BCED1198B3D66ull && p.pixelKey == 0x827A3A77CD287E5Bull);
    const bool isNightC = (p.vertexKey == 0xBDD4504DF2D08601ull && p.pixelKey == 0xDEDC7E2F4BF9F163ull);
    const bool isAltB = (p.vertexKey == 0x3DDCC4523345FB7Dull && p.pixelKey == 0xEF350B078FF9A934ull);
    const UINT pass = CurrentOpacity().deferredPass;
    if (pass == 1u) return isDayA || isNightC;
    if (pass == 2u) return isAltB;
    return isDayA || isNightC || isAltB;
}
// Diagnostic (dump_native = 1): copy the game's sun lighting shaders so the worker can save them.
constexpr UINT kNativeShaderMaxBytes = 1u << 21;  // the game's ped pixel shaders are far bigger than its sun lighting ones
struct NativeShader {
    std::atomic<UINT> size{};
    UINT64 key{};
    std::unique_ptr<unsigned char[]> bytes;  // allocated only for a shader that is kept: with dump_native = 0 the plugin holds none of it
};
inline NativeShader nativeShaders[24]{};  // the opaque and the translucent ped shaders and the three sun lighting ones, each once
inline std::atomic<UINT> nativeCount{};
inline bool dumpNative{};
inline std::mutex nativeMutex;
inline void KeepNativeShader(D3D12_SHADER_BYTECODE code, UINT64 key) {
    if (!dumpNative || !code.pShaderBytecode || !code.BytecodeLength || code.BytecodeLength > kNativeShaderMaxBytes) return;
    std::lock_guard<std::mutex> lock(nativeMutex);  // the pipelines are created on several threads: one producer at a time
    for (UINT i = 0; i < _countof(nativeShaders) && i < nativeCount.load(std::memory_order_relaxed); ++i)
        if (nativeShaders[i].key == key) return; // the game creates the same pipeline many times
    std::unique_ptr<unsigned char[]> copy(new (std::nothrow) unsigned char[code.BytecodeLength]);  // inside a hook of the game: no exception may leave
    if (!copy) return;
    const UINT slot = nativeCount.fetch_add(1u);
    if (slot >= _countof(nativeShaders)) return;
    std::memcpy(copy.get(), code.pShaderBytecode, code.BytecodeLength);
    nativeShaders[slot].bytes = std::move(copy);
    nativeShaders[slot].key = key;
    nativeShaders[slot].size.store(UINT(code.BytecodeLength), std::memory_order_release);
}
// The game's opaque ped G-buffer pipelines (the pairs Classify() accepts): keep their vertex and pixel shaders too, to read how each of the
// five targets is written (dump_native = 1, the first step of replacing the pixel shader instead of drawing the ped again).
inline void KeepPedShaders(const Graphics& desc, UINT64 vertexKey, UINT64 pixelKey) {
    if (!dumpNative) return;
    const bool ped = (vertexKey == 0x65358D10FECB8982ull && pixelKey == 0x8569A4BA5A0C9DEEull) ||
                     (vertexKey == 0x22EA234663622D43ull && pixelKey == 0xD0BD1ED22D8C0CACull) ||
                     (vertexKey == 0x99DE5F26AEA95A46ull && pixelKey == 0x095424E1903F4712ull) ||
                     // the ped vertex shader with a fourth pixel shader that Classify rejects (found in the logs of every run, same mesh)
                     (vertexKey == 0x65358D10FECB8982ull && pixelKey == 0x630C747CFAEFD6C8ull) ||
                     // the three translucent pairs PassFor() takes as Gen9Pass::Alpha: how the game lights a see-through ped (sun shadow, local lights)
                     (vertexKey == 0x9B0AF7FD89BA62D7ull && pixelKey == 0x56445B75354D20ECull) ||
                     (vertexKey == 0x8A5A3862D272986Aull && pixelKey == 0x322AC1288BDB5DF8ull) ||
                     (vertexKey == 0x033E35DFFC7BC78Dull && pixelKey == 0x808E8A2D050CFF87ull);
    if (!ped) return;
    KeepNativeShader(desc.PS, pixelKey);
    KeepNativeShader(desc.VS, vertexKey);
}
inline std::atomic<UINT> deferredRayPipelines{};  // overlay pipelines that run with the game's own camera-to-pixel ray
inline std::atomic<UINT> deferredRayRefused{};    // native-ray variants the device refused (those pipelines fall back to the rebuilt ray)
inline std::atomic<LONG> deferredRayRefusedStatus{};  // the HRESULT of the last refusal: the fallback overwrites entry.status
inline std::atomic<UINT> defMissCount{};
inline std::atomic<UINT> defSkipTableCount{};
inline std::atomic<UINT> defSkipMaskCount{};
inline std::atomic<UINT> defSkipVpCount{};
inline std::atomic<UINT> cmdListCreatedCount{};
inline std::atomic<UINT> cmdListDiffVtblCount{};
inline void* g_dummyCmdVtbl{};
struct CmdVtblSlot {
    std::atomic<UINT> ready{};
    void* vtbl{};
    D3D12_COMMAND_LIST_TYPE type{};
    void* slot12{};
    void* slot13{};
};
inline CmdVtblSlot g_cmdVtblSlots[16]{};
inline void DescribeModule(const void* addr, char* out, size_t cap) {
    if (!addr || !cap) { if (cap) out[0] = 0; return; }
    HMODULE mod{};
    if (!GetModuleHandleExA(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
                            static_cast<LPCSTR>(addr), &mod) || !mod) {
        std::snprintf(out, cap, "dyn");
        return;
    }
    char full[MAX_PATH]{};
    DWORD len = GetModuleFileNameA(mod, full, MAX_PATH);
    if (!len) { std::snprintf(out, cap, "unk"); return; }
    const char* slash = std::strrchr(full, '\\');
    const char* base = slash ? slash + 1 : full;
    const uintptr_t off = reinterpret_cast<uintptr_t>(addr) - reinterpret_cast<uintptr_t>(mod);
    std::snprintf(out, cap, "%s+0x%llX", base, static_cast<unsigned long long>(off));
}
inline HRESULT (STDMETHODCALLTYPE* originalCreateCmdList)(
    Device*, UINT, D3D12_COMMAND_LIST_TYPE, ID3D12CommandAllocator*, State*, REFIID, void**);
inline HRESULT STDMETHODCALLTYPE HookCreateCmdList(
    Device* device, UINT nodeMask, D3D12_COMMAND_LIST_TYPE type,
    ID3D12CommandAllocator* alloc, State* initState, REFIID iid, void** outList) {
    HRESULT hr = originalCreateCmdList(device, nodeMask, type, alloc, initState, iid, outList);
    if (SUCCEEDED(hr) && outList && *outList && enabled.load(std::memory_order_relaxed)) {
        cmdListCreatedCount.fetch_add(1u, std::memory_order_relaxed);
        // a new list may reuse the address of a destroyed one: forget what that one had bound
        auto* created = static_cast<List*>(*outList);
        if (auto* info = Current(created, true)) *info = Stats{created, initState};
        void** vtbl = *reinterpret_cast<void***>(*outList);
        if (g_dummyCmdVtbl && vtbl != g_dummyCmdVtbl) {
            cmdListDiffVtblCount.fetch_add(1u, std::memory_order_relaxed);
        }
        const UINT key = static_cast<UINT>(reinterpret_cast<uintptr_t>(vtbl) >> 4) % _countof(g_cmdVtblSlots);
        for (UINT i = 0; i < _countof(g_cmdVtblSlots); ++i) {
            auto& s = g_cmdVtblSlots[(key + i) % _countof(g_cmdVtblSlots)];
            UINT st = s.ready.load(std::memory_order_acquire);
            if (st == 0u && s.ready.compare_exchange_strong(st, 1u)) {
                s.vtbl = vtbl;
                s.type = type;
                s.slot12 = vtbl[12];
                s.slot13 = vtbl[13];
                s.ready.store(2u, std::memory_order_release);
                break;
            }
            if (st >= 2u && s.vtbl == vtbl) break;
        }
    }
    return hr;
}
struct DefMissSlot {
    std::atomic<UINT> ready{};
    State* state{};
    UINT vp{};
};
inline DefMissSlot g_defMissSlots[16]{};
inline void RecordDefMiss(State* state, UINT vp) {
    defMissCount.fetch_add(1u, std::memory_order_relaxed);
    const UINT key = static_cast<UINT>(reinterpret_cast<uintptr_t>(state) >> 5) % _countof(g_defMissSlots);
    for (UINT i = 0; i < _countof(g_defMissSlots); ++i) {
        auto& s = g_defMissSlots[(key + i) % _countof(g_defMissSlots)];
        UINT st = s.ready.load(std::memory_order_acquire);
        if (st == 0u && s.ready.compare_exchange_strong(st, 1u)) {
            s.state = state;
            s.vp = vp;
            s.ready.store(2u, std::memory_order_release);
            return;
        }
        if (st >= 2u && s.state == state) return;
    }
}
inline void BuildDeferredPreview(Device* device, Pipeline& p, const Graphics& desc, State* state) {
    if (!deferredEnabled || !desc.pRootSignature || !desc.VS.pShaderBytecode ||
        !IsDeferredLightingMatch(p)) return;
    const UINT slot = deferredPreviewCount.fetch_add(1);
    if (slot >= _countof(deferredPreviews)) return;
    auto& entry = deferredPreviews[slot];
    entry.root = p.root;
    entry.vertexKey = p.vertexKey;
    entry.pixelKey = p.pixelKey;
    entry.keepSource = state;
    KeepNativeShader(desc.PS, p.pixelKey);
    const bool useDefCbProbe = vtoon_gen9::g_defCbProbe.enabled.load(std::memory_order_relaxed) &&
                               (p.pixelKey == 0x827A3A77CD287E5Bull || p.pixelKey == 0xDEDC7E2F4BF9F163ull);
    entry.status = ExtendDeferredFor(device, p.root, &entry.extended, useDefCbProbe);
    if (SUCCEEDED(entry.status)) {
        entry.probe = useDefCbProbe;
        Graphics copy = desc;
        copy.CachedPSO = {};
        copy.pRootSignature = entry.extended.Get();
        // the two pipelines whose native inputs are known take the game's own ray; the others (and a refused pipeline) keep the rebuilt one
        const bool nativeRayOk = !useDefCbProbe &&
                                 (p.pixelKey == 0x827A3A77CD287E5Bull || p.pixelKey == 0xDEDC7E2F4BF9F163ull);
        copy.PS = useDefCbProbe
            ? D3D12_SHADER_BYTECODE{g_deferredOverlayProbe, sizeof(g_deferredOverlayProbe)}
            : (nativeRayOk ? D3D12_SHADER_BYTECODE{g_deferredOverlayRay, sizeof(g_deferredOverlayRay)}
                           : D3D12_SHADER_BYTECODE{g_deferredOverlay, sizeof(g_deferredOverlay)});
        copy.RasterizerState = {};
        copy.RasterizerState.FillMode = D3D12_FILL_MODE_SOLID;
        copy.RasterizerState.CullMode = D3D12_CULL_MODE_NONE;
        copy.RasterizerState.DepthClipEnable = FALSE;
        copy.SampleMask = UINT_MAX;
        copy.DepthStencilState = {};
        copy.DepthStencilState.DepthEnable = FALSE;
        copy.DepthStencilState.DepthWriteMask = D3D12_DEPTH_WRITE_MASK_ZERO;
        copy.DepthStencilState.StencilEnable = FALSE;
        copy.BlendState = {};
        copy.BlendState.IndependentBlendEnable = TRUE;
        auto& rt0 = copy.BlendState.RenderTarget[0];
        rt0.BlendEnable = FALSE;
        rt0.RenderTargetWriteMask = D3D12_COLOR_WRITE_ENABLE_RED | D3D12_COLOR_WRITE_ENABLE_GREEN |
                                    D3D12_COLOR_WRITE_ENABLE_BLUE;
        entry.status = originalCreate(device, &copy, IID_PPV_ARGS(&entry.replacement));
        entry.nativeRay = SUCCEEDED(entry.status) && nativeRayOk;
        if (FAILED(entry.status) && nativeRayOk) {
            deferredRayRefusedStatus.store(entry.status, std::memory_order_relaxed);
            deferredRayRefused.fetch_add(1, std::memory_order_relaxed);
            copy.PS = {g_deferredOverlay, sizeof(g_deferredOverlay)};  // the native ray variant was refused: the rebuilt ray still works
            entry.status = originalCreate(device, &copy, IID_PPV_ARGS(&entry.replacement));
        }
        if (FAILED(entry.status) && useDefCbProbe) {
            entry.extended.Reset();
            entry.probe = false;
            entry.status = ExtendDeferredFor(device, p.root, &entry.extended, false);
            if (SUCCEEDED(entry.status)) {
                copy.pRootSignature = entry.extended.Get();
                copy.PS = {g_deferredOverlay, sizeof(g_deferredOverlay)};
                entry.status = originalCreate(device, &copy, IID_PPV_ARGS(&entry.replacement));
            }
        }
        if (SUCCEEDED(entry.status)) {
            vtoon_gen9::g_transfer.deferredPipelines.fetch_add(1, std::memory_order_relaxed);
            if (entry.nativeRay) deferredRayPipelines.fetch_add(1, std::memory_order_relaxed);
        }
    }
    entry.source.store(state, std::memory_order_release);
}
inline const DeferredPreview* DeferredPreviewFor(const Stats& info) {
    if (!deferredEnabled || !info.state || info.targets != 1) return nullptr;
    const UINT vpW = info.viewport >> 16;
    const UINT vpH = info.viewport & 65535u;
    if (vpW > 0 && (vpW < 1024u || vpH < 576u)) return nullptr;
    const UINT limit = deferredPreviewCount.load(std::memory_order_acquire);
    for (UINT i = 0; i < limit && i < _countof(deferredPreviews); ++i) {
        const auto& item = deferredPreviews[i];
        if (item.source.load(std::memory_order_acquire) == info.state && item.replacement && item.extended)
            return &item;
    }
    return nullptr;
}
