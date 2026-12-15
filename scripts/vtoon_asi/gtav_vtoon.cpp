/*
 * gtav_vtoon.cpp
 * ==============
 * Layer 4b (ASI Entrypoint, Factory/Present Interception & D3D11 Dispatcher):
 * Uses `vtoon_detour.hpp` to hook `D3D11CreateDevice*`, COM VTables across
 * `ID3D11Device`, Immediate/Deferred `ID3D11DeviceContext`s, and `IDXGISwapChain`,
 * plus `ScriptHookV`'s present callback for overlay-safe frame resets and F10 reload.
 */

#include "vtoon_detour.hpp"
#include "u2r/u2r_burst_capture.hpp"
#include "u2r/u2r_particle_overlay.hpp"
#include "u2r/u2r_radial_overlay.hpp"

#include <atomic>
#include <unordered_map>

namespace {

struct ContextDrawState {
    gtav_vtoon::ShaderClassification shaderClass{};
    ID3D11Buffer* cbGlobal = nullptr;
    ID3D11Buffer* cbDraw = nullptr;
};

static constexpr size_t kFastContextSlotCount = 64;
std::atomic<ID3D11DeviceContext*> gFastContextOwners[kFastContextSlotCount]{};
ContextDrawState gFastContextStates[kFastContextSlotCount]{};

struct CapturedPedDrawState {
    ID3D11RenderTargetView* rtvs[8] = {};
    UINT numRtvs = 0;
    ID3D11DepthStencilView* dsv = nullptr;
    ID3D11PixelShader* psShader = nullptr;
    ID3D11ClassInstance* psInst[8] = {};
    UINT psInstCount = 8;
    ID3D11Buffer* psCb7 = nullptr;
    ID3D11Buffer* psCb9 = nullptr;
    ID3D11ShaderResourceView* psSrvs[6] = {}; // t17 LUT, t18 MatCap, t19/t20 light transfer, t21 shadow map, t22 Normal Map 2nd
    ID3D11SamplerState* psSamps[2] = {};      // s13 linear clamp, s14 Normal Map 2nd wrap
    ID3D11RasterizerState* rastState = nullptr;
    ID3D11DepthStencilState* depthState = nullptr;
    UINT stencilRef = 0u;
    ID3D11BlendState* blendState = nullptr;
    float blendFactor[4] = {};
    UINT sampleMask = 0xFFFFFFFFu;
};

std::atomic<bool> gHooksInstalled{false};
std::atomic<bool> gShuttingDown{false};
std::atomic<bool> gShadersBootstrapped{false};
std::atomic<bool> gPrevF10Down{false};
std::atomic<bool> gLoggedLiveDevice{false};
std::atomic<bool> gLoggedScriptHookPresent{false};
std::atomic<bool> gLoggedFirstCreatePs{false};
std::atomic<bool> gLoggedFirstFrameBoundary{false};
std::atomic<bool> gPrimaryDeviceBound{false};
std::atomic<bool> gHookPresentSawFrame{false};
std::atomic<bool> gScriptHookCallbackRegistered{false};
HMODULE gOwnModule = nullptr;

gtav_vtoon::VToonDebugHudInfo ReadDebugHudInfo() { return gtav_vtoon::VToonHookEngine::Instance().GetDebugHudInfo(); }
std::atomic<uint32_t> gFrameCount{0u};
std::atomic<uint64_t> gPssCalls{0u};
std::atomic<uint64_t> gDrawCalls{0u};
std::atomic<uint64_t> gTrackedDrawCalls{0u};
std::atomic<uint32_t> gPssKindMask{0u};
std::atomic<uint32_t> gDrawKindMask{0u};
std::atomic<ID3D11Device*> gPrimaryGameDevice{nullptr};
HANDLE gBootstrapThread = nullptr;

std::mutex gContextStateMutex;
std::unordered_map<ID3D11DeviceContext*, ContextDrawState*> gOverflowContextMap;
gtav_vtoon::VTableRegistry gVTableRegistry;

gtav_vtoon::D3D11DetourRecord gCreateDeviceDetour{};
gtav_vtoon::D3D11DetourRecord gCreateDeviceSwapDetour{};
gtav_vtoon::FnD3D11CreateDevice gOrigD3D11CreateDevice = nullptr;
gtav_vtoon::FnD3D11CreateDeviceAndSwapChain gOrigD3D11CreateDeviceAndSwapChain = nullptr;

ContextDrawState* AcquireContextState(ID3D11DeviceContext* d3dCtx) {
    const size_t startIdx = (reinterpret_cast<uintptr_t>(d3dCtx) >> 5) & (kFastContextSlotCount - 1);
    for (size_t stepIdx = 0; stepIdx < kFastContextSlotCount; ++stepIdx) {
        const size_t slotIdx = (startIdx + stepIdx) & (kFastContextSlotCount - 1);
        ID3D11DeviceContext* curOwner = gFastContextOwners[slotIdx].load(std::memory_order_acquire);
        if (curOwner == d3dCtx) {
            return &gFastContextStates[slotIdx];
        }
        if (curOwner == nullptr) {
            ID3D11DeviceContext* expectedNull = nullptr;
            if (gFastContextOwners[slotIdx].compare_exchange_strong(
                    expectedNull, d3dCtx, std::memory_order_acq_rel, std::memory_order_acquire)) {
                return &gFastContextStates[slotIdx];
            }
            if (gFastContextOwners[slotIdx].load(std::memory_order_acquire) == d3dCtx) {
                return &gFastContextStates[slotIdx];
            }
        }
    }

    std::lock_guard<std::mutex> lockGuard(gContextStateMutex);
    auto foundIter = gOverflowContextMap.find(d3dCtx);
    if (foundIter != gOverflowContextMap.end()) {
        return foundIter->second;
    }
    ContextDrawState* freshState = new ContextDrawState{};
    gOverflowContextMap[d3dCtx] = freshState;
    return freshState;
}

void ReleaseAllContextStates() {
    for (size_t slotIdx = 0; slotIdx < kFastContextSlotCount; ++slotIdx) {
        if (gFastContextStates[slotIdx].cbGlobal) {
            gFastContextStates[slotIdx].cbGlobal->Release();
            gFastContextStates[slotIdx].cbGlobal = nullptr;
        }
        if (gFastContextStates[slotIdx].cbDraw) {
            gFastContextStates[slotIdx].cbDraw->Release();
            gFastContextStates[slotIdx].cbDraw = nullptr;
        }
        gFastContextStates[slotIdx].shaderClass = {};
        gFastContextOwners[slotIdx].store(nullptr, std::memory_order_release);
    }
    std::lock_guard<std::mutex> lockGuard(gContextStateMutex);
    for (auto& pairItem : gOverflowContextMap) {
        ContextDrawState* statePtr = pairItem.second;
        if (!statePtr) continue;
        if (statePtr->cbGlobal) statePtr->cbGlobal->Release();
        if (statePtr->cbDraw) statePtr->cbDraw->Release();
        delete statePtr;
    }
    gOverflowContextMap.clear();
}

void CaptureBeforePedOverride(ID3D11DeviceContext* d3dCtx, CapturedPedDrawState& capState) {
    d3dCtx->OMGetRenderTargets(8, capState.rtvs, &capState.dsv);
    capState.numRtvs = 0;
    for (UINT idx = 0; idx < 8; ++idx) if (capState.rtvs[idx] != nullptr) capState.numRtvs = idx + 1;
    d3dCtx->PSGetShader(&capState.psShader, capState.psInst, &capState.psInstCount);
    d3dCtx->PSGetConstantBuffers(7, 1, &capState.psCb7);
    d3dCtx->PSGetConstantBuffers(9, 1, &capState.psCb9);
    d3dCtx->PSGetShaderResources(17, 6, capState.psSrvs);
    d3dCtx->PSGetSamplers(13, 2, capState.psSamps);
    d3dCtx->RSGetState(&capState.rastState);
    d3dCtx->OMGetDepthStencilState(&capState.depthState, &capState.stencilRef);
    d3dCtx->OMGetBlendState(&capState.blendState, capState.blendFactor, &capState.sampleMask);
}

void RestoreAfterPedOverride(ID3D11DeviceContext* d3dCtx, gtav_vtoon::GtaShaderKind shaderKind, CapturedPedDrawState& capState, bool didOverride) {
    if (didOverride) {
        if (shaderKind != gtav_vtoon::GtaShaderKind::PedForwardAlpha) {
            d3dCtx->OMSetRenderTargets(capState.numRtvs, capState.rtvs, capState.dsv);
        } else {
            d3dCtx->OMSetDepthStencilState(capState.depthState, capState.stencilRef);
        }
        d3dCtx->OMSetBlendState(capState.blendState, capState.blendFactor, capState.sampleMask);
        d3dCtx->PSSetShader(capState.psShader, capState.psInst, capState.psInstCount);
        d3dCtx->PSSetConstantBuffers(7, 1, &capState.psCb7);
        d3dCtx->PSSetConstantBuffers(9, 1, &capState.psCb9);
        d3dCtx->PSSetShaderResources(17, 6, capState.psSrvs);
        d3dCtx->PSSetSamplers(13, 2, capState.psSamps);
        d3dCtx->RSSetState(capState.rastState);
    }
    gtav_vtoon::VToonFur::End(d3dCtx); // GS stage and t23 of the lilToon Fur fins
    for (UINT idx = 0; idx < 8; ++idx) {
        if (capState.rtvs[idx]) capState.rtvs[idx]->Release();
        if (idx < capState.psInstCount && capState.psInst[idx]) capState.psInst[idx]->Release();
    }
    if (capState.dsv) capState.dsv->Release();
    if (capState.psShader) capState.psShader->Release();
    if (capState.psCb7) capState.psCb7->Release();
    if (capState.psCb9) capState.psCb9->Release();
    for (ID3D11ShaderResourceView* srvItem : capState.psSrvs) if (srvItem) srvItem->Release();
    for (ID3D11SamplerState* sampItem : capState.psSamps) if (sampItem) sampItem->Release();
    if (capState.rastState) capState.rastState->Release();
    if (capState.depthState) capState.depthState->Release();
    if (capState.blendState) capState.blendState->Release();
}

void SyncContextHooksAfterCall(ID3D11DeviceContext* d3dCtx);
uint32_t InlineCoveredDrawSlots(void** ctxVtbl);

void EnsureShadersCompiledFromDevice(ID3D11Device* gameDev) {
    if (gShadersBootstrapped.load(std::memory_order_acquire) || !gameDev) return;
    if (gtav_vtoon::VToonHookEngine::Instance().CompileAllVToonShaders(gameDev)) {
        gShadersBootstrapped.store(true, std::memory_order_release);
    }
}

void EnsureShadersCompiledFromContext(ID3D11DeviceContext* d3dCtx) {
    if (gShadersBootstrapped.load(std::memory_order_acquire) || !d3dCtx || d3dCtx->GetType() != D3D11_DEVICE_CONTEXT_IMMEDIATE) return;
    ID3D11Device* gameDev = nullptr;
    d3dCtx->GetDevice(&gameDev);
    if (!gameDev) return;
    EnsureShadersCompiledFromDevice(gameDev);
    gameDev->Release();
}

template <typename FnInvokeOrig>
void DispatchTrackedDraw(ID3D11DeviceContext* d3dCtx, FnInvokeOrig&& invokeOrig) {
    if (!gHooksInstalled.load(std::memory_order_acquire) || gtav_vtoon::gVToonBypassDrawHook ||
        gtav_vtoon::gInVToonDrawDispatch) {
        invokeOrig();
        return;
    }
    gtav_vtoon::ScopedDrawDispatchGuard rootDispatchGuard;

    gtav_vtoon::VToonHookEngine& engine = gtav_vtoon::VToonHookEngine::Instance();
    if (!engine.IsEnabled()) {
        invokeOrig();
        SyncContextHooksAfterCall(d3dCtx);
        return;
    }

    EnsureShadersCompiledFromContext(d3dCtx);
    ContextDrawState* ctxState = AcquireContextState(d3dCtx);
    const gtav_vtoon::ShaderClassification shaderClass = ctxState->shaderClass;
    const gtav_vtoon::GtaShaderKind kind = shaderClass.kind;
    gDrawCalls.fetch_add(1u, std::memory_order_relaxed);
    gDrawKindMask.fetch_or(1u << static_cast<uint32_t>(kind), std::memory_order_relaxed);
    if (kind != gtav_vtoon::GtaShaderKind::None) gTrackedDrawCalls.fetch_add(1u, std::memory_order_relaxed);

    const bool isImmediate = (d3dCtx->GetType() == D3D11_DEVICE_CONTEXT_IMMEDIATE);
    engine.LogMilestoneOnce(1u << 12, std::string("Entered first DispatchTrackedDraw (") + (isImmediate ? "imm" : "def") + ", kind=" + std::to_string(static_cast<int>(kind)) + ")");
    if (kind == gtav_vtoon::GtaShaderKind::None) {
        invokeOrig();
        SyncContextHooksAfterCall(d3dCtx);
        return;
    }
    if (kind == gtav_vtoon::GtaShaderKind::LocalLight) {
        gtav_vtoon::VToonLocalLightProbe& lightProbe = gtav_vtoon::VToonLocalLightProbe::Instance();
        bool skipDraw = false;
        {
            gtav_vtoon::ScopedDrawHookBypass probeGuard;
            lightProbe.LogDraw(d3dCtx, shaderClass.localLightIdx);
            if (isImmediate) skipDraw = lightProbe.SkipDrawForDebug(d3dCtx);
        }
        if (!skipDraw && !isImmediate) {
            invokeOrig();
        } else if (!skipDraw) {
            if (!ctxState->cbGlobal || !ctxState->cbDraw) engine.CreateContextConstantBuffers(&ctxState->cbGlobal, &ctxState->cbDraw);
            gtav_vtoon::ScopedDrawHookBypass bypassGuard;
            engine.ExecuteLocalLight(d3dCtx, shaderClass, ctxState->cbGlobal, invokeOrig);
        }
        SyncContextHooksAfterCall(d3dCtx);
        return;
    }
    if (kind == gtav_vtoon::GtaShaderKind::DirectionalLighting || kind == gtav_vtoon::GtaShaderKind::DirectionalLightingMsaa) {
        engine.LogMilestoneOnce(1u << 8, "Intercepted first DirectionalLighting draw call");
        if (!isImmediate) {
            invokeOrig();
            SyncContextHooksAfterCall(d3dCtx);
            return;
        }
        if (!ctxState->cbGlobal || !ctxState->cbDraw) engine.CreateContextConstantBuffers(&ctxState->cbGlobal, &ctxState->cbDraw);
        {
            gtav_vtoon::ScopedDrawHookBypass bypassGuard;
            engine.ExecuteDirectionalWithOverlay(d3dCtx, shaderClass, ctxState->cbGlobal, gDrawCalls.load(std::memory_order_relaxed), invokeOrig);
        }
        SyncContextHooksAfterCall(d3dCtx);
        return;
    }

    engine.LogFirstTrackedPedDraw();
    ID3D11ShaderResourceView* curSrv0 = nullptr;
    { gtav_vtoon::ScopedDrawHookBypass srvQueryGuard; d3dCtx->PSGetShaderResources(0, 1, &curSrv0); }
    int resolvedCharId = 0;
    if (curSrv0) {
        bool isProbePending = false;
        resolvedCharId = engine.IdentifyTextureCharId(d3dCtx, curSrv0, isProbePending);
        curSrv0->Release();
    }
    if (resolvedCharId <= 0) {
        gtav_vtoon::gGamePedDrawIndices.fetch_add(gtav_vtoon::gPendingDrawIndexCount, std::memory_order_relaxed);
        { gtav_vtoon::ScopedDrawHookBypass bypassGuard; engine.LogGamePedLiveIfRequested(d3dCtx, kind); }
        invokeOrig();
        SyncContextHooksAfterCall(d3dCtx);
        return;
    }
    engine.LogMilestoneOnce(1u << 10, "Resolved tracked Ped char_id=" + std::to_string(resolvedCharId) + (isImmediate ? " (imm)" : " (def)"));
    gtav_vtoon::gPedDrawIndices.fetch_add(gtav_vtoon::gPendingDrawIndexCount, std::memory_order_relaxed);
    gtav_vtoon::gPedDrawCalls.fetch_add(1u, std::memory_order_relaxed);
    if (!ctxState->cbGlobal || !ctxState->cbDraw) engine.CreateContextConstantBuffers(&ctxState->cbGlobal, &ctxState->cbDraw);

    CapturedPedDrawState capState{};
    CaptureBeforePedOverride(d3dCtx, capState);
    bool needsRestore = false;
    {
        gtav_vtoon::ScopedDrawHookBypass bypassGuard;
        engine.PreparePedDrawOverride(d3dCtx, kind, resolvedCharId, capState.rtvs, capState.numRtvs, capState.dsv, ctxState->cbGlobal, ctxState->cbDraw, shaderClass.fwdSvPosAtV7, needsRestore);
        if (needsRestore && kind == gtav_vtoon::GtaShaderKind::PedForwardAlpha) {
            engine.DrawForwardAlphaPasses(d3dCtx, capState.depthState, invokeOrig);
        } else {
            invokeOrig();
        }
        RestoreAfterPedOverride(d3dCtx, kind, capState, needsRestore);
    }
    SyncContextHooksAfterCall(d3dCtx);
}

void InstallDeviceVTableHooks(ID3D11Device* d3dDevice);
uint32_t InstallContextVTableHooks(ID3D11DeviceContext* d3dCtx);
void InstallSwapChainVTableHooks(IDXGISwapChain* swapChain);
void STDMETHODCALLTYPE HookDrawIndexed(ID3D11DeviceContext*, UINT, UINT, INT);
void STDMETHODCALLTYPE HookDraw(ID3D11DeviceContext*, UINT, UINT);
void STDMETHODCALLTYPE HookDrawInstanced(ID3D11DeviceContext*, UINT, UINT, UINT, UINT);
void STDMETHODCALLTYPE HookDrawIndexedInstanced(ID3D11DeviceContext*, UINT, UINT, UINT, INT, UINT);

HRESULT STDMETHODCALLTYPE HookCreatePixelShader(
    ID3D11Device* d3dDevice,
    const void* bytecodePtr,
    SIZE_T bytecodeLen,
    ID3D11ClassLinkage* classLinkage,
    ID3D11PixelShader** outPixelShader
) {
    gtav_vtoon::OrigDeviceVTable origTable = gVTableRegistry.FindDevice(*reinterpret_cast<void***>(d3dDevice));
    if (!origTable.origCreatePixelShader) {
        return E_FAIL;
    }
    HRESULT createRes = origTable.origCreatePixelShader(
        d3dDevice, bytecodePtr, bytecodeLen, classLinkage, outPixelShader);
    if (!gShuttingDown.load(std::memory_order_acquire) && SUCCEEDED(createRes) &&
        outPixelShader && *outPixelShader) {
        if (!gLoggedFirstCreatePs.exchange(true)) {
            gtav_vtoon::LogVToonMessage("Intercepted first live CreatePixelShader call");
        }
        gtav_vtoon::VToonHookEngine::Instance().RegisterPixelShader(
            *outPixelShader, bytecodePtr, bytecodeLen);
    }
    return createRes;
}

HRESULT STDMETHODCALLTYPE HookCreateBuffer(ID3D11Device* d3dDevice, const D3D11_BUFFER_DESC* bufferDesc, const D3D11_SUBRESOURCE_DATA* initialData, ID3D11Buffer** outBuffer) {
    gtav_vtoon::OrigDeviceVTable origTable = gVTableRegistry.FindDevice(*reinterpret_cast<void***>(d3dDevice));
    if (!origTable.origCreateBuffer) return E_FAIL;
    if (gShuttingDown.load(std::memory_order_acquire)) return origTable.origCreateBuffer(d3dDevice, bufferDesc, initialData, outBuffer);
    return gtav_vtoon::U2RMorphRuntime::Instance().CreateBuffer(origTable.origCreateBuffer, d3dDevice, bufferDesc, initialData, outBuffer);
}

HRESULT STDMETHODCALLTYPE HookCreateDeferredContext(ID3D11Device* d3dDevice, UINT contextFlags, ID3D11DeviceContext** outDeferredCtx) {
    gtav_vtoon::OrigDeviceVTable origTable = gVTableRegistry.FindDevice(*reinterpret_cast<void***>(d3dDevice));
    if (!origTable.origCreateDeferredContext) return E_FAIL;
    HRESULT createRes = origTable.origCreateDeferredContext(d3dDevice, contextFlags, outDeferredCtx);
    if (!gShuttingDown.load(std::memory_order_acquire) && SUCCEEDED(createRes) && outDeferredCtx && *outDeferredCtx) {
        static std::atomic<bool> loggedDeferredHook{false};
        if (!loggedDeferredHook.exchange(true)) gtav_vtoon::LogVToonMessage("Hooked live ID3D11DeviceContext deferred context");
        AcquireContextState(*outDeferredCtx)->shaderClass = {};
        InstallContextVTableHooks(*outDeferredCtx);
    }
    return createRes;
}

void STDMETHODCALLTYPE HookGetImmediateContext(ID3D11Device* d3dDevice, ID3D11DeviceContext** outImmCtx) {
    gtav_vtoon::OrigDeviceVTable origTable = gVTableRegistry.FindDevice(*reinterpret_cast<void***>(d3dDevice));
    if (!origTable.origGetImmediateContext) return;
    origTable.origGetImmediateContext(d3dDevice, outImmCtx);
    if (!gShuttingDown.load(std::memory_order_acquire) && outImmCtx && *outImmCtx) InstallContextVTableHooks(*outImmCtx);
}

void STDMETHODCALLTYPE HookGetImmediateContext1(ID3D11Device1* d3dDevice1, ID3D11DeviceContext1** outImmCtx1) {
    gtav_vtoon::OrigDeviceVTable origTable = gVTableRegistry.FindDevice(*reinterpret_cast<void***>(d3dDevice1));
    if (!origTable.origGetImmediateContext1) return;
    origTable.origGetImmediateContext1(d3dDevice1, outImmCtx1);
    if (!gShuttingDown.load(std::memory_order_acquire) && outImmCtx1 && *outImmCtx1) InstallContextVTableHooks(*outImmCtx1);
}

HRESULT STDMETHODCALLTYPE HookCreateDeferredContext1(ID3D11Device1* d3dDevice1, UINT contextFlags, ID3D11DeviceContext1** outDeferredCtx1) {
    gtav_vtoon::OrigDeviceVTable origTable = gVTableRegistry.FindDevice(*reinterpret_cast<void***>(d3dDevice1));
    if (!origTable.origCreateDeferredContext1) return E_FAIL;
    HRESULT createRes = origTable.origCreateDeferredContext1(d3dDevice1, contextFlags, outDeferredCtx1);
    if (!gShuttingDown.load(std::memory_order_acquire) && SUCCEEDED(createRes) && outDeferredCtx1 && *outDeferredCtx1) {
        gtav_vtoon::VToonHookEngine::Instance().LogMilestoneOnce(1u << 9, "Hooked live ID3D11Device1::CreateDeferredContext1");
        AcquireContextState(*outDeferredCtx1)->shaderClass = {};
        InstallContextVTableHooks(*outDeferredCtx1);
    }
    return createRes;
}

void STDMETHODCALLTYPE HookPSSetShader(ID3D11DeviceContext* d3dCtx, ID3D11PixelShader* pixelShader, ID3D11ClassInstance* const* classInstances, UINT numClassInstances) {
    gtav_vtoon::OrigContextVTable origTable = gVTableRegistry.FindContext(*reinterpret_cast<void***>(d3dCtx));
    if (!origTable.origPSSetShader) return;
    origTable.origPSSetShader(d3dCtx, pixelShader, classInstances, numClassInstances);
    if (!gHooksInstalled.load(std::memory_order_acquire) || gtav_vtoon::gVToonBypassDrawHook) return;
    gtav_vtoon::VToonHookEngine& engine = gtav_vtoon::VToonHookEngine::Instance();
    const bool isImmCtx = (d3dCtx->GetType() == D3D11_DEVICE_CONTEXT_IMMEDIATE);
    engine.LogMilestoneOnce(1u << 6, std::string("Entered first live PSSetShader call (") + (isImmCtx ? "imm" : "def") + ")");
    ContextDrawState* ctxState = AcquireContextState(d3dCtx);
    ctxState->shaderClass = pixelShader ? engine.LookupShader(pixelShader) : gtav_vtoon::ShaderClassification{};
    gPssCalls.fetch_add(1u, std::memory_order_relaxed);
    gPssKindMask.fetch_or(1u << static_cast<uint32_t>(ctxState->shaderClass.kind), std::memory_order_relaxed);
    SyncContextHooksAfterCall(d3dCtx);
    if (ctxState->shaderClass.kind != gtav_vtoon::GtaShaderKind::None) {
        engine.LogMilestoneOnce(1u << 7, "Bound first tracked GTA shader in PSSetShader (kind=" +
            std::to_string(static_cast<int>(ctxState->shaderClass.kind)) + (isImmCtx ? ", imm)" : ", def)"));
    }
}

void STDMETHODCALLTYPE HookClearState(ID3D11DeviceContext* d3dCtx) {
    gtav_vtoon::OrigContextVTable origTable = gVTableRegistry.FindContext(*reinterpret_cast<void***>(d3dCtx));
    if (!origTable.origClearState) return;
    origTable.origClearState(d3dCtx);
    if (!gHooksInstalled.load(std::memory_order_acquire)) return;
    InstallContextVTableHooks(d3dCtx);
    AcquireContextState(d3dCtx)->shaderClass = {};
}

void STDMETHODCALLTYPE HookExecuteCommandList(ID3D11DeviceContext* d3dCtx, ID3D11CommandList* cmdList, BOOL restoreState) {
    gtav_vtoon::OrigContextVTable origTable = gVTableRegistry.FindContext(*reinterpret_cast<void***>(d3dCtx));
    if (!origTable.origExecuteCommandList) return;
    origTable.origExecuteCommandList(d3dCtx, cmdList, restoreState);
    if (!gHooksInstalled.load(std::memory_order_acquire)) return;
    SyncContextHooksAfterCall(d3dCtx);
    if (!restoreState) AcquireContextState(d3dCtx)->shaderClass = {};
}

void STDMETHODCALLTYPE HookFlush(ID3D11DeviceContext* d3dCtx) {
    gtav_vtoon::OrigContextVTable origTable = gVTableRegistry.FindContext(*reinterpret_cast<void***>(d3dCtx));
    if (!origTable.origFlush) return;
    origTable.origFlush(d3dCtx);
    if (!gHooksInstalled.load(std::memory_order_acquire)) return;
    SyncContextHooksAfterCall(d3dCtx);
}

std::mutex gPostFlushMutex;
// d3d11.dll swaps each immediate-context draw slot between a few implementations; every one seen gets its own inline
// detour (up to kPostFlushVariants per slot) so those slots never have to be rewritten in the vtable again
constexpr size_t kPostFlushVariants = 3;
gtav_vtoon::D3D11DetourRecord gPostFlushDetours[6][kPostFlushVariants]{};
gtav_vtoon::FnDrawIndexed gOrigPostFlushDrawIndexed[kPostFlushVariants] = {};
gtav_vtoon::FnDraw gOrigPostFlushDraw[kPostFlushVariants] = {};
gtav_vtoon::FnDrawIndexedInstanced gOrigPostFlushDrawIndexedInstanced[kPostFlushVariants] = {};
gtav_vtoon::FnDrawInstanced gOrigPostFlushDrawInstanced[kPostFlushVariants] = {};
gtav_vtoon::FnDrawIndexedInstancedIndirect gOrigPostFlushDrawIndexedInstancedIndirect[kPostFlushVariants] = {};
gtav_vtoon::FnDrawInstancedIndirect gOrigPostFlushDrawInstancedIndirect[kPostFlushVariants] = {};

template <typename FnOrig, typename FnCall> void RunPostFlushDraw(ID3D11DeviceContext* d3dCtx, FnOrig origFn, FnCall&& callOrig) {
    if (!origFn) return;
    if (!gHooksInstalled.load(std::memory_order_acquire) || gtav_vtoon::gInVToonDrawDispatch || gtav_vtoon::gVToonBypassDrawHook) {
        callOrig();
        return;
    }
    gtav_vtoon::VToonHookEngine::Instance().RecordPostFlushCatch();
    DispatchTrackedDraw(d3dCtx, callOrig);
}

template <size_t VariantIdx> void STDMETHODCALLTYPE DetourPostFlushDrawIndexed(ID3D11DeviceContext* d3dCtx, UINT indexCount, UINT startIndexLocation, INT baseVertexLocation) {
    auto origFn = gOrigPostFlushDrawIndexed[VariantIdx];
    gtav_vtoon::gPendingDrawIndexCount = indexCount;
    RunPostFlushDraw(d3dCtx, origFn, [&]() { origFn(d3dCtx, indexCount, startIndexLocation, baseVertexLocation); });
}

template <size_t VariantIdx> void STDMETHODCALLTYPE DetourPostFlushDraw(ID3D11DeviceContext* d3dCtx, UINT vertexCount, UINT startVertexLocation) {
    auto origFn = gOrigPostFlushDraw[VariantIdx];
    gtav_vtoon::gPendingDrawIndexCount = vertexCount;
    RunPostFlushDraw(d3dCtx, origFn, [&]() { origFn(d3dCtx, vertexCount, startVertexLocation); });
}

template <size_t VariantIdx> void STDMETHODCALLTYPE DetourPostFlushDrawIndexedInstanced(ID3D11DeviceContext* d3dCtx, UINT indexCountPerInstance, UINT instanceCount, UINT startIndexLocation, INT baseVertexLocation, UINT startInstanceLocation) {
    auto origFn = gOrigPostFlushDrawIndexedInstanced[VariantIdx];
    gtav_vtoon::gPendingDrawIndexCount = indexCountPerInstance * instanceCount;
    RunPostFlushDraw(d3dCtx, origFn, [&]() { origFn(d3dCtx, indexCountPerInstance, instanceCount, startIndexLocation, baseVertexLocation, startInstanceLocation); });
}

template <size_t VariantIdx> void STDMETHODCALLTYPE DetourPostFlushDrawInstanced(ID3D11DeviceContext* d3dCtx, UINT vertexCountPerInstance, UINT instanceCount, UINT startVertexLocation, UINT startInstanceLocation) {
    auto origFn = gOrigPostFlushDrawInstanced[VariantIdx];
    gtav_vtoon::gPendingDrawIndexCount = vertexCountPerInstance * instanceCount;
    RunPostFlushDraw(d3dCtx, origFn, [&]() { origFn(d3dCtx, vertexCountPerInstance, instanceCount, startVertexLocation, startInstanceLocation); });
}

template <size_t VariantIdx> void STDMETHODCALLTYPE DetourPostFlushDrawIndexedInstancedIndirect(ID3D11DeviceContext* d3dCtx, ID3D11Buffer* argsBuffer, UINT alignedByteOffset) {
    auto origFn = gOrigPostFlushDrawIndexedInstancedIndirect[VariantIdx];
    gtav_vtoon::gPendingDrawIndexCount = 0u;
    RunPostFlushDraw(d3dCtx, origFn, [&]() { origFn(d3dCtx, argsBuffer, alignedByteOffset); });
}

template <size_t VariantIdx> void STDMETHODCALLTYPE DetourPostFlushDrawInstancedIndirect(ID3D11DeviceContext* d3dCtx, ID3D11Buffer* argsBuffer, UINT alignedByteOffset) {
    auto origFn = gOrigPostFlushDrawInstancedIndirect[VariantIdx];
    gtav_vtoon::gPendingDrawIndexCount = 0u;
    RunPostFlushDraw(d3dCtx, origFn, [&]() { origFn(d3dCtx, argsBuffer, alignedByteOffset); });
}

constexpr size_t kPostFlushDrawSlots[6] = {12, 13, 20, 21, 39, 40};

bool IsPostFlushCovered(size_t detIdx, const void* codePtr) {
    for (const gtav_vtoon::D3D11DetourRecord& recItem : gPostFlushDetours[detIdx]) {
        if (recItem.installed && recItem.targetPtr == codePtr) return true;
    }
    return false;
}

void TryInstallPostFlushDetoursFromVTable(ID3D11DeviceContext* d3dCtx) {
    if (!d3dCtx || d3dCtx->GetType() != D3D11_DEVICE_CONTEXT_IMMEDIATE) return;
    void** ctxVtbl = *reinterpret_cast<void***>(d3dCtx);
    if (!ctxVtbl) return;
    bool needAny = false;
    for (size_t idx = 0; idx < 6 && !needAny; ++idx) {
        void* codePtr = ctxVtbl[kPostFlushDrawSlots[idx]];
        needAny = gVTableRegistry.IsRawD3D11CodePtr(codePtr) && !IsPostFlushCovered(idx, codePtr) && !gPostFlushDetours[idx][kPostFlushVariants - 1].installed;
    }
    if (!needAny) return;
    std::lock_guard<std::mutex> lockGuard(gPostFlushMutex);
    auto tryHookSlot = [&](size_t detIdx, const auto& detourFns, auto& origFns) -> bool {
        void* codePtr = ctxVtbl[kPostFlushDrawSlots[detIdx]];
        if (!gVTableRegistry.IsRawD3D11CodePtr(codePtr) || IsPostFlushCovered(detIdx, codePtr)) return false;
        for (size_t varIdx = 0; varIdx < kPostFlushVariants; ++varIdx) {
            if (gPostFlushDetours[detIdx][varIdx].installed) continue;
            return gtav_vtoon::InstallSafePrologueDetour(codePtr, detourFns[varIdx], gPostFlushDetours[detIdx][varIdx], origFns[varIdx]);
        }
        return false;
    };
    static constexpr gtav_vtoon::FnDrawIndexed kDetDrawIndexed[kPostFlushVariants] = {DetourPostFlushDrawIndexed<0>, DetourPostFlushDrawIndexed<1>, DetourPostFlushDrawIndexed<2>};
    static constexpr gtav_vtoon::FnDraw kDetDraw[kPostFlushVariants] = {DetourPostFlushDraw<0>, DetourPostFlushDraw<1>, DetourPostFlushDraw<2>};
    static constexpr gtav_vtoon::FnDrawIndexedInstanced kDetDrawIdxInst[kPostFlushVariants] = {DetourPostFlushDrawIndexedInstanced<0>, DetourPostFlushDrawIndexedInstanced<1>, DetourPostFlushDrawIndexedInstanced<2>};
    static constexpr gtav_vtoon::FnDrawInstanced kDetDrawInst[kPostFlushVariants] = {DetourPostFlushDrawInstanced<0>, DetourPostFlushDrawInstanced<1>, DetourPostFlushDrawInstanced<2>};
    static constexpr gtav_vtoon::FnDrawIndexedInstancedIndirect kDetDrawIdxInd[kPostFlushVariants] = {DetourPostFlushDrawIndexedInstancedIndirect<0>, DetourPostFlushDrawIndexedInstancedIndirect<1>, DetourPostFlushDrawIndexedInstancedIndirect<2>};
    static constexpr gtav_vtoon::FnDrawInstancedIndirect kDetDrawInd[kPostFlushVariants] = {DetourPostFlushDrawInstancedIndirect<0>, DetourPostFlushDrawInstancedIndirect<1>, DetourPostFlushDrawInstancedIndirect<2>};
    bool installedAny = false;
    installedAny |= tryHookSlot(0, kDetDrawIndexed, gOrigPostFlushDrawIndexed);
    installedAny |= tryHookSlot(1, kDetDraw, gOrigPostFlushDraw);
    installedAny |= tryHookSlot(2, kDetDrawIdxInst, gOrigPostFlushDrawIndexedInstanced);
    installedAny |= tryHookSlot(3, kDetDrawInst, gOrigPostFlushDrawInstanced);
    installedAny |= tryHookSlot(4, kDetDrawIdxInd, gOrigPostFlushDrawIndexedInstancedIndirect);
    installedAny |= tryHookSlot(5, kDetDrawInd, gOrigPostFlushDrawInstancedIndirect);
    if (installedAny) {
        gtav_vtoon::VToonHookEngine::Instance().LogMilestoneOnce(
            1u << 19, "Installed dynamic Post-Flush inline draw detours on d3d11.dll");
    }
}

void STDMETHODCALLTYPE HookDrawIndexed(ID3D11DeviceContext* d3dCtx, UINT indexCount, UINT startIndexLocation, INT baseVertexLocation) {
    gtav_vtoon::gPendingDrawIndexCount = indexCount;
    gtav_vtoon::OrigContextVTable origTable = gVTableRegistry.FindContext(*reinterpret_cast<void***>(d3dCtx));
    if (origTable.origDrawIndexed) DispatchTrackedDraw(d3dCtx, [&]() { origTable.origDrawIndexed(d3dCtx, indexCount, startIndexLocation, baseVertexLocation); });
}

void STDMETHODCALLTYPE HookDraw(ID3D11DeviceContext* d3dCtx, UINT vertexCount, UINT startVertexLocation) {
    gtav_vtoon::gPendingDrawIndexCount = vertexCount;
    gtav_vtoon::OrigContextVTable origTable = gVTableRegistry.FindContext(*reinterpret_cast<void***>(d3dCtx));
    if (origTable.origDraw) DispatchTrackedDraw(d3dCtx, [&]() { origTable.origDraw(d3dCtx, vertexCount, startVertexLocation); });
}

void STDMETHODCALLTYPE HookDrawInstanced(ID3D11DeviceContext* d3dCtx, UINT vertexCountPerInstance, UINT instanceCount, UINT startVertexLocation, UINT startInstanceLocation) {
    gtav_vtoon::gPendingDrawIndexCount = vertexCountPerInstance * instanceCount;
    gtav_vtoon::OrigContextVTable origTable = gVTableRegistry.FindContext(*reinterpret_cast<void***>(d3dCtx));
    if (origTable.origDrawInstanced) DispatchTrackedDraw(d3dCtx, [&]() { origTable.origDrawInstanced(d3dCtx, vertexCountPerInstance, instanceCount, startVertexLocation, startInstanceLocation); });
}

void STDMETHODCALLTYPE HookDrawIndexedInstanced(ID3D11DeviceContext* d3dCtx, UINT indexCountPerInstance, UINT instanceCount, UINT startIndexLocation, INT baseVertexLocation, UINT startInstanceLocation) {
    gtav_vtoon::gPendingDrawIndexCount = indexCountPerInstance * instanceCount;
    gtav_vtoon::OrigContextVTable origTable = gVTableRegistry.FindContext(*reinterpret_cast<void***>(d3dCtx));
    if (origTable.origDrawIndexedInstanced) DispatchTrackedDraw(d3dCtx, [&]() { origTable.origDrawIndexedInstanced(d3dCtx, indexCountPerInstance, instanceCount, startIndexLocation, baseVertexLocation, startInstanceLocation); });
}

void STDMETHODCALLTYPE HookDrawIndexedInstancedIndirect(ID3D11DeviceContext* d3dCtx, ID3D11Buffer* argsBuffer, UINT alignedByteOffset) {
    gtav_vtoon::gPendingDrawIndexCount = 0u;  // the count lives in a GPU buffer: do not reuse the previous draw's
    gtav_vtoon::OrigContextVTable origTable = gVTableRegistry.FindContext(*reinterpret_cast<void***>(d3dCtx));
    if (origTable.origDrawIndexedInstancedIndirect) DispatchTrackedDraw(d3dCtx, [&]() { origTable.origDrawIndexedInstancedIndirect(d3dCtx, argsBuffer, alignedByteOffset); });
}

void STDMETHODCALLTYPE HookDrawInstancedIndirect(ID3D11DeviceContext* d3dCtx, ID3D11Buffer* argsBuffer, UINT alignedByteOffset) {
    gtav_vtoon::gPendingDrawIndexCount = 0u;  // the count lives in a GPU buffer: do not reuse the previous draw's
    gtav_vtoon::OrigContextVTable origTable = gVTableRegistry.FindContext(*reinterpret_cast<void***>(d3dCtx));
    if (origTable.origDrawInstancedIndirect) DispatchTrackedDraw(d3dCtx, [&]() { origTable.origDrawInstancedIndirect(d3dCtx, argsBuffer, alignedByteOffset); });
}

void ProcessFrameBoundary(IDXGISwapChain* swapChain) {
    if (!swapChain || !gHooksInstalled.load(std::memory_order_acquire)) {
        return;
    }
    if (!gLoggedFirstFrameBoundary.exchange(true)) {
        gtav_vtoon::LogVToonMessage("Entered first VToon frame boundary");
    }
    gtav_vtoon::VToonHookEngine& engine = gtav_vtoon::VToonHookEngine::Instance();
    DXGI_SWAP_CHAIN_DESC swapDesc{};
    if (SUCCEEDED(swapChain->GetDesc(&swapDesc)) && swapDesc.BufferDesc.Width >= 512 && swapDesc.BufferDesc.Height >= 512) {
        engine.SetSwapChainSize(swapDesc.BufferDesc.Width, swapDesc.BufferDesc.Height);
    }
    const bool needPrimaryBind = !gPrimaryDeviceBound.load(std::memory_order_acquire);
    const bool needFrameReset = engine.NeedsEndFrameReset();

    ID3D11Device* gameDev = nullptr;
    ID3D11DeviceContext* immCtx = nullptr;
    if (SUCCEEDED(swapChain->GetDevice(__uuidof(ID3D11Device), reinterpret_cast<void**>(&gameDev))) && gameDev) {
        if (needPrimaryBind && !gPrimaryDeviceBound.exchange(true, std::memory_order_acq_rel)) {
            gPrimaryGameDevice.store(gameDev, std::memory_order_release);
            InstallDeviceVTableHooks(gameDev);
            EnsureShadersCompiledFromDevice(gameDev);
            gtav_vtoon::LogVToonMessage("Bound primary GTA V D3D11 device via swap chain");
        } else {
            InstallDeviceVTableHooks(gameDev);
        }
        gameDev->GetImmediateContext(&immCtx);
        if (immCtx) {
            InstallContextVTableHooks(immCtx);
        }
        gameDev->Release();
    }
    if (immCtx) {
        if (needFrameReset) {
            gtav_vtoon::ScopedDrawHookBypass bypassGuard;
            engine.EndFrameResetWithContext(immCtx);
        } else {
            engine.EndFrameResetWithContext(nullptr);
        }
        std::string morphPed;  // avatar BlendShapes: rewrite its vertices when the animator's weights change
        gtav_vtoon::U2RShapeValues shapeValues;
        gtav_vtoon::VToonAnimatorRuntime::Instance().CopyShapeValues(morphPed, shapeValues);
        gtav_vtoon::U2RMorphRuntime::Instance().Apply(immCtx, morphPed, shapeValues);
        const std::string morphStatus = gtav_vtoon::U2RMorphRuntime::Instance().TakeStatus(morphPed, shapeValues);
        if (!morphStatus.empty()) gtav_vtoon::LogVToonMessage(morphStatus);
        immCtx->Release();
    } else {
        engine.EndFrameResetWithContext(nullptr);
    }

    bool f10Down = (GetAsyncKeyState(VK_F10) & 0x8000) != 0;
    bool prevDown = gPrevF10Down.exchange(f10Down, std::memory_order_acq_rel);
    if (f10Down && !prevDown) {
        engine.ReloadConfigIfRequested(true);
        gtav_vtoon::VToonRadialMenu::Instance().ReloadControls();
        gtav_vtoon::VToonAnimatorRuntime::Instance().ReloadActiveProfile();
    }

    const uint32_t frameNum = gFrameCount.fetch_add(1u, std::memory_order_relaxed) + 1u;
    const uint64_t pssTotal = gPssCalls.load(std::memory_order_relaxed);
    const uint64_t drawTotal = gDrawCalls.load(std::memory_order_relaxed);
    const uint64_t trackedTotal = gTrackedDrawCalls.load(std::memory_order_relaxed);
    if ((frameNum == 30u || frameNum == 120u ||
         (frameNum > 120u && frameNum <= 1800u && (frameNum % 300u) == 0u)) &&
        trackedTotal == 0u) {
        gVTableRegistry.ResyncKnownContexts(
            HookPSSetShader, HookDrawIndexed, HookDraw, HookDrawIndexedInstanced,
            HookDrawInstanced, HookDrawIndexedInstancedIndirect, HookDrawInstancedIndirect,
            HookClearState, true, HookExecuteCommandList, HookFlush, InlineCoveredDrawSlots);
        if (frameNum == 30u || frameNum == 120u) {
            gtav_vtoon::LogVToonMessage("Synced known Context VTables: " + gVTableRegistry.DescribeTrackedContexts());
        }
    }
    if (frameNum == 120u || frameNum == 600u) {
        gtav_vtoon::LogVToonMessage("Frame" + std::to_string(frameNum) + " diag: pss=" + std::to_string(pssTotal) +
            " draw=" + std::to_string(drawTotal) + " tracked=" + std::to_string(trackedTotal) +
            " pssMask=" + std::to_string(gPssKindMask.load(std::memory_order_relaxed)) +
            " drawMask=" + std::to_string(gDrawKindMask.load(std::memory_order_relaxed)) +
            " " + gVTableRegistry.DescribeTrackedContexts());
    }
}

HRESULT STDMETHODCALLTYPE HookPresent(IDXGISwapChain* swapChain, UINT syncInterval, UINT flags) {
    const bool hooksReady = gHooksInstalled.load(std::memory_order_acquire);
    if (hooksReady) {
        gHookPresentSawFrame.store(true, std::memory_order_release);
        ProcessFrameBoundary(swapChain);
    }
    gtav_vtoon::OrigSwapVTable origTable = gVTableRegistry.FindSwap(*reinterpret_cast<void***>(swapChain));
    HRESULT presHr = origTable.origPresent ? origTable.origPresent(swapChain, syncInterval, flags) : DXGI_ERROR_INVALID_CALL;
    if (hooksReady && swapChain) {
        ID3D11Device* gameDev = nullptr;
        ID3D11DeviceContext* immCtx = nullptr;
        if (SUCCEEDED(swapChain->GetDevice(__uuidof(ID3D11Device), reinterpret_cast<void**>(&gameDev))) && gameDev) {
            gameDev->GetImmediateContext(&immCtx);
            if (immCtx) {
                SyncContextHooksAfterCall(immCtx);
                immCtx->Release();
            }
            gameDev->Release();
        }
    }
    return presHr;
}

void OnScriptHookVPresent(void* swapPtr) {
    if (!gHooksInstalled.load(std::memory_order_acquire) || !swapPtr) return;
    IDXGISwapChain* swapChain = static_cast<IDXGISwapChain*>(swapPtr);
    if (!gLoggedScriptHookPresent.exchange(true)) gtav_vtoon::LogVToonMessage("Captured live IDXGISwapChain via ScriptHookV present callback");
    if (!gHookPresentSawFrame.exchange(false, std::memory_order_acq_rel)) ProcessFrameBoundary(swapChain);
    gtav_vtoon::U2RBurstCapture::Instance().OnPresent(swapChain); // diagnostics, off without its flag file
    gtav_vtoon::U2RParticleOverlay::Instance().Render(swapChain); // the avatar's effects, under the wheel
    gtav_vtoon::VToonRadialOverlay::Instance().RenderIfVisible(swapChain);
    gtav_vtoon::VToonFrameCapture::Instance().OnPresent(swapChain); // automated test screenshots (vtoon_autotest.hpp)
}

void InstallDeviceVTableHooks(ID3D11Device* d3dDevice) {
    if (!d3dDevice) return;
    void** devVtbl = *reinterpret_cast<void***>(d3dDevice);
    if (gVTableRegistry.ShouldSyncDeviceVTable(devVtbl, HookCreatePixelShader, HookCreateDeferredContext, HookGetImmediateContext)) {
        gVTableRegistry.InstallOrUpdateDevice(devVtbl, HookCreatePixelShader, HookCreateDeferredContext, HookGetImmediateContext);
    }
    gVTableRegistry.InstallDeviceBufferHook(devVtbl, HookCreateBuffer);
    ID3D11Device1* devOne = nullptr;
    if (SUCCEEDED(d3dDevice->QueryInterface(__uuidof(ID3D11Device1), reinterpret_cast<void**>(&devOne))) && devOne) {
        void** devOneVtbl = *reinterpret_cast<void***>(devOne);
        if (gVTableRegistry.ShouldSyncDeviceVTable(devOneVtbl, HookCreatePixelShader, HookCreateDeferredContext, HookGetImmediateContext, true, HookGetImmediateContext1, HookCreateDeferredContext1)) {
            gVTableRegistry.InstallOrUpdateDevice(devOneVtbl, HookCreatePixelShader, HookCreateDeferredContext, HookGetImmediateContext, true, HookGetImmediateContext1, HookCreateDeferredContext1);
        }
        gVTableRegistry.InstallDeviceBufferHook(devOneVtbl, HookCreateBuffer);
        devOne->Release();
    }
}

// Draw slots (registry mask bits 1..6) whose d3d11.dll function already carries our inline detour: the draw is
// caught there, so the slot is not rewritten again. d3d11/the driver keep restoring these slots and re-patching
// them every call raced the NVIDIA driver threads (crashes in nvwgf2umx.dll with HookDrawInstanced on the stack).
uint32_t InlineCoveredDrawSlots(void** ctxVtbl) {
    uint32_t coveredMask = 0u;
    for (size_t idx = 0; ctxVtbl && idx < 6; ++idx) {
        if (IsPostFlushCovered(idx, ctxVtbl[kPostFlushDrawSlots[idx]])) coveredMask |= (1u << (idx + 1));
    }
    return coveredMask;
}

uint32_t InstallContextVTableHooks(ID3D11DeviceContext* d3dCtx) {
    if (!d3dCtx) return 0u;
    TryInstallPostFlushDetoursFromVTable(d3dCtx);
    void** ctxVtbl = *reinterpret_cast<void***>(d3dCtx);
    if (!gVTableRegistry.ShouldSyncContextVTable(ctxVtbl, HookPSSetShader, HookDrawIndexed, HookDraw, HookDrawIndexedInstanced, HookDrawInstanced, HookDrawIndexedInstancedIndirect, HookDrawInstancedIndirect, HookClearState, HookExecuteCommandList, HookFlush)) {
        return 0u;
    }
    return gVTableRegistry.InstallOrUpdateContext(ctxVtbl, HookPSSetShader, HookDrawIndexed, HookDraw, HookDrawIndexedInstanced, HookDrawInstanced, HookDrawIndexedInstancedIndirect, HookDrawInstancedIndirect, HookClearState, false, HookExecuteCommandList, HookFlush, InlineCoveredDrawSlots(ctxVtbl));
}

void SyncContextHooksAfterCall(ID3D11DeviceContext* d3dCtx) {
    if (!d3dCtx || !gHooksInstalled.load(std::memory_order_acquire)) return;
    void** ctxVtbl = *reinterpret_cast<void***>(d3dCtx);
    if ((gVTableRegistry.NeedsFastContextResync(ctxVtbl, HookPSSetShader, HookDrawIndexed, HookDraw, HookDrawIndexedInstanced, HookDrawInstanced, HookDrawIndexedInstancedIndirect, HookDrawInstancedIndirect, HookClearState, HookExecuteCommandList, HookFlush) & ~InlineCoveredDrawSlots(ctxVtbl)) != 0u) {
        const uint32_t patchedMask = InstallContextVTableHooks(d3dCtx);
        gtav_vtoon::VToonHookEngine::Instance().RecordVTableRehook(patchedMask);
    }
}

void InstallSwapChainVTableHooks(IDXGISwapChain* swapChain) {
    if (!swapChain || gScriptHookCallbackRegistered.load(std::memory_order_acquire)) {
        return;
    }
    gVTableRegistry.InstallOrUpdateSwap(*reinterpret_cast<void***>(swapChain), HookPresent);
}

void HookLiveD3D11Handles(ID3D11Device* d3dDev, ID3D11DeviceContext* immCtx, IDXGISwapChain* swapChain) {
    ID3D11Device* primaryDev = gPrimaryGameDevice.load(std::memory_order_acquire);
    if (primaryDev && d3dDev && d3dDev != primaryDev) {
        return;
    }
    if (d3dDev) InstallDeviceVTableHooks(d3dDev);
    if (immCtx) {
        InstallContextVTableHooks(immCtx);
    } else if (d3dDev) {
        ID3D11DeviceContext* queriedCtx = nullptr;
        d3dDev->GetImmediateContext(&queriedCtx);
        if (queriedCtx) {
            InstallContextVTableHooks(queriedCtx);
            queriedCtx->Release();
        }
    }
    if (swapChain) InstallSwapChainVTableHooks(swapChain);
    if (d3dDev && !gLoggedLiveDevice.exchange(true)) {
        gtav_vtoon::LogVToonMessage("Hooked live D3D11 device/context via factory detour");
    }
}

HRESULT WINAPI HookD3D11CreateDevice(
    IDXGIAdapter* adapterPtr,
    D3D_DRIVER_TYPE driverType,
    HMODULE softwareMod,
    UINT createFlags,
    const D3D_FEATURE_LEVEL* featureLevels,
    UINT numLevels,
    UINT sdkVersion,
    ID3D11Device** outDevice,
    D3D_FEATURE_LEVEL* outLevel,
    ID3D11DeviceContext** outImmCtx
) {
    HRESULT callHr = gOrigD3D11CreateDevice(
        adapterPtr, driverType, softwareMod, createFlags, featureLevels, numLevels,
        sdkVersion, outDevice, outLevel, outImmCtx);
    if (!gShuttingDown.load(std::memory_order_acquire) && SUCCEEDED(callHr) &&
        driverType != D3D_DRIVER_TYPE_REFERENCE && driverType != D3D_DRIVER_TYPE_NULL) {
        HookLiveD3D11Handles(
            outDevice ? *outDevice : nullptr,
            outImmCtx ? *outImmCtx : nullptr,
            nullptr);
    }
    return callHr;
}

HRESULT WINAPI HookD3D11CreateDeviceAndSwapChain(
    IDXGIAdapter* adapterPtr,
    D3D_DRIVER_TYPE driverType,
    HMODULE softwareMod,
    UINT createFlags,
    const D3D_FEATURE_LEVEL* featureLevels,
    UINT numLevels,
    UINT sdkVersion,
    const DXGI_SWAP_CHAIN_DESC* swapDesc,
    IDXGISwapChain** outSwapChain,
    ID3D11Device** outDevice,
    D3D_FEATURE_LEVEL* outLevel,
    ID3D11DeviceContext** outImmCtx
) {
    HRESULT callHr = gOrigD3D11CreateDeviceAndSwapChain(
        adapterPtr, driverType, softwareMod, createFlags, featureLevels, numLevels,
        sdkVersion, swapDesc, outSwapChain, outDevice, outLevel, outImmCtx);
    if (!gShuttingDown.load(std::memory_order_acquire) && SUCCEEDED(callHr) &&
        driverType != D3D_DRIVER_TYPE_REFERENCE && driverType != D3D_DRIVER_TYPE_NULL) {
        HookLiveD3D11Handles(
            outDevice ? *outDevice : nullptr,
            outImmCtx ? *outImmCtx : nullptr,
            outSwapChain ? *outSwapChain : nullptr);
    }
    return callHr;
}

DWORD WINAPI BootstrapVToonHooksThread(LPVOID) {
    for (int waitIdx = 0; waitIdx < 300; ++waitIdx) {
        if (GetModuleHandleA("d3d11.dll") && GetModuleHandleA("dxgi.dll")) {
            break;
        }
        Sleep(25);
    }

    HMODULE shvMod = GetModuleHandleA("ScriptHookV.dll");
    if (shvMod) {
        FARPROC regProc = GetProcAddress(shvMod, "?presentCallbackRegister@@YAXP6AXPEAX@Z@Z");
        if (regProc) {
            reinterpret_cast<gtav_vtoon::FnPresentCallbackRegister>(regProc)(OnScriptHookVPresent);
            gScriptHookCallbackRegistered.store(true, std::memory_order_release);
        }
        const bool hudReady = gtav_vtoon::VToonDebugHud::Instance().Register(gOwnModule, shvMod, &ReadDebugHudInfo);
        gtav_vtoon::LogVToonMessage(hudReady ? "Registered debug HUD script (INI debug_hud=1 shows it)"
                                             : "Debug HUD unavailable (ScriptHookV script exports not found)");
    }

    HMODULE d3d11Mod = GetModuleHandleA("d3d11.dll");
    bool devDetourOk = false;
    bool swapDetourOk = false;
    if (d3d11Mod) {
        FARPROC procDev = GetProcAddress(d3d11Mod, "D3D11CreateDevice");
        FARPROC procSwap = GetProcAddress(d3d11Mod, "D3D11CreateDeviceAndSwapChain");
        devDetourOk = gtav_vtoon::InstallFixed15Detour(
            procDev, HookD3D11CreateDevice, gCreateDeviceDetour, gOrigD3D11CreateDevice);
        swapDetourOk = gtav_vtoon::InstallFixed15Detour(
            procSwap, HookD3D11CreateDeviceAndSwapChain, gCreateDeviceSwapDetour, gOrigD3D11CreateDeviceAndSwapChain);
    }

    gHooksInstalled.store(true, std::memory_order_release);
    std::string statusMsg = "Installed D3D11 VToon hooks (detour=";
    statusMsg += (devDetourOk && swapDetourOk) ? "1" : "0";
    statusMsg += ", shv=";
    statusMsg += gScriptHookCallbackRegistered.load() ? "1)" : "0)";
    gtav_vtoon::LogVToonMessage(statusMsg);
    return 0;
}

}  // namespace

BOOL APIENTRY DllMain(HMODULE moduleHandle, DWORD callReason, LPVOID) {
    if (callReason == DLL_PROCESS_ATTACH) {
        DisableThreadLibraryCalls(moduleHandle);
        gOwnModule = moduleHandle;
        gtav_vtoon::ResetVToonLogFile();
        gtav_vtoon::VToonHookEngine::Instance().InitializeConfig();
        gBootstrapThread = CreateThread(nullptr, 0, BootstrapVToonHooksThread, nullptr, 0, nullptr);
    } else if (callReason == DLL_PROCESS_DETACH) {
        gShuttingDown.store(true, std::memory_order_release);
        gHooksInstalled.store(false, std::memory_order_release);
        if (gBootstrapThread) {
            WaitForSingleObject(gBootstrapThread, 500);
            CloseHandle(gBootstrapThread);
            gBootstrapThread = nullptr;
        }
        gtav_vtoon::VToonDebugHud::Instance().Unregister();
        gtav_vtoon::VToonRadialOverlay::Instance().ReleaseResources();
        if (gScriptHookCallbackRegistered.exchange(false)) {
            HMODULE shvMod = GetModuleHandleA("ScriptHookV.dll");
            if (shvMod) {
                FARPROC unregProc = GetProcAddress(shvMod, "?presentCallbackUnregister@@YAXP6AXPEAX@Z@Z");
                if (unregProc) {
                    reinterpret_cast<gtav_vtoon::FnPresentCallbackUnregister>(unregProc)(OnScriptHookVPresent);
                }
            }
        }
        for (auto& slotRecords : gPostFlushDetours) {
            for (gtav_vtoon::D3D11DetourRecord& recItem : slotRecords) gtav_vtoon::RemoveSafePrologueDetour(recItem);
        }
        gtav_vtoon::RemoveFixed15Detour(gCreateDeviceDetour);
        gtav_vtoon::RemoveFixed15Detour(gCreateDeviceSwapDetour);
        ReleaseAllContextStates();
    }
    return TRUE;
}
