#pragma once
// Read-only GPU constant-buffer & shading-value capture inside MainDeferredOverlay (`def_cb_probe = 1`).
// Zero side effects when disabled (default).
#include <atomic>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <d3d12.h>
#include <wrl/client.h>

namespace vtoon_gen9 {
using Microsoft::WRL::ComPtr;

constexpr UINT kDefCbSlotCount = 7u;
constexpr UINT kDefCbSlotBytes = 4096u;
constexpr UINT kDefCbTotalBytes = kDefCbSlotCount * kDefCbSlotBytes;

struct DefCbProbeState {
    ComPtr<ID3D12Resource> gpuBuffer{};
    ComPtr<ID3D12Resource> readbackBuffer{};
    std::atomic<bool> enabled{false};
    std::atomic<bool> copyIssued{false};
    std::atomic<ULONGLONG> lastCopyMs{0};
    bool dumped[kDefCbSlotCount]{};
};

inline DefCbProbeState g_defCbProbe{};

inline HRESULT InitDefCbProbe(ID3D12Device* device) {
    if (!device) return E_INVALIDARG;
    D3D12_RESOURCE_DESC desc{};
    desc.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
    desc.Width = kDefCbTotalBytes;
    desc.Height = desc.SampleDesc.Count = 1u;
    desc.DepthOrArraySize = desc.MipLevels = 1u;
    desc.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;

    D3D12_HEAP_PROPERTIES defaultHeap{};
    defaultHeap.Type = D3D12_HEAP_TYPE_DEFAULT;
    defaultHeap.CreationNodeMask = defaultHeap.VisibleNodeMask = 1u;
    desc.Flags = D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS;
    HRESULT hr = device->CreateCommittedResource(
        &defaultHeap, D3D12_HEAP_FLAG_NONE, &desc,
        D3D12_RESOURCE_STATE_COMMON, nullptr, IID_PPV_ARGS(&g_defCbProbe.gpuBuffer));
    if (FAILED(hr)) return hr;

    D3D12_HEAP_PROPERTIES readbackHeap{};
    readbackHeap.Type = D3D12_HEAP_TYPE_READBACK;
    readbackHeap.CreationNodeMask = readbackHeap.VisibleNodeMask = 1u;
    desc.Flags = D3D12_RESOURCE_FLAG_NONE;
    hr = device->CreateCommittedResource(
        &readbackHeap, D3D12_HEAP_FLAG_NONE, &desc,
        D3D12_RESOURCE_STATE_COPY_DEST, nullptr, IID_PPV_ARGS(&g_defCbProbe.readbackBuffer));
    if (SUCCEEDED(hr)) g_defCbProbe.enabled.store(true, std::memory_order_release);
    return hr;
}

inline void RecordDefCbProbeCopy(ID3D12GraphicsCommandList* list) {
    if (!g_defCbProbe.enabled.load(std::memory_order_relaxed) ||
        !g_defCbProbe.gpuBuffer || !g_defCbProbe.readbackBuffer) return;
    bool allDone = true;
    for (UINT i = 0; i < 6u; ++i) {
        if (!g_defCbProbe.dumped[i]) { allDone = false; break; }
    }
    if (allDone && g_defCbProbe.dumped[6]) return;
    const ULONGLONG nowMs = GetTickCount64();
    ULONGLONG prevMs = g_defCbProbe.lastCopyMs.load(std::memory_order_relaxed);
    if (nowMs - prevMs < 400ull) return;
    if (!g_defCbProbe.lastCopyMs.compare_exchange_strong(prevMs, nowMs)) return;
    g_defCbProbe.copyIssued.store(true, std::memory_order_release);
    D3D12_RESOURCE_BARRIER toCopy{};
    toCopy.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    toCopy.Transition = {g_defCbProbe.gpuBuffer.Get(), D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES,
                         D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_STATE_COPY_SOURCE};
    list->ResourceBarrier(1u, &toCopy);
    list->CopyBufferRegion(g_defCbProbe.readbackBuffer.Get(), 0u, g_defCbProbe.gpuBuffer.Get(), 0u, kDefCbTotalBytes);
    D3D12_RESOURCE_BARRIER toUav = toCopy;
    toUav.Transition.StateBefore = D3D12_RESOURCE_STATE_COPY_SOURCE;
    toUav.Transition.StateAfter = D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
    list->ResourceBarrier(1u, &toUav);
}

inline void DumpDefCbSlot(FILE* log, const uint8_t* raw, UINT slot) {
    const char* names[kDefCbSlotCount] = {"09h_out", "13h_out", "18h_60", "18h_240", "22h_out", "interior"};
    const uint32_t* u = reinterpret_cast<const uint32_t*>(raw);
    const float* f = reinterpret_cast<const float*>(raw);
    std::fprintf(log, "DEFCB[%s] hour=%.2f outdoor=%.1f px=(%u,%u) slot=%u flags=%X\n",
        names[slot], f[1], f[2], u[4], u[5], u[6], u[7]);
    auto pr = [&](UINT v, const char* lbl) {
        std::fprintf(log, "  %s = (%.5f, %.5f, %.5f, %.5f)\n", lbl, f[v*4+0], f[v*4+1], f[v*4+2], f[v*4+3]);
    };
    pr(2,  "viewBack_hasG9");
    pr(3,  "viewRight_nat");
    pr(4,  "normal_portal");
    pr(5,  "key_dotNK");
    pr(6,  "view_isIn");
    pr(7,  "base_direct");
    pr(8,  "ambRgb_sunGate");
    pr(9,  "sunRgb_sunGain");
    pr(10, "shaded_defGain");
    pr(11, "charLight0");
    pr(12, "charLight1");
    pr(13, "mask");
    pr(14, "shadow");
    pr(15, "colorTint");
    pr(16, "tuningC");
    pr(17, "b6_dirLight");
    pr(18, "b6_dirCol");
    pr(19, "b6_natAmb0");
    pr(20, "b6_natAmb1");
    pr(21, "b6_intAmb0");
    pr(22, "b6_intAmb1");
    pr(23, "b6_extAmb0");
    pr(24, "b6_extAmb1");
    pr(25, "b6_dirAmbCol");
    for (UINT i = 0; i < 16; ++i) {
        const UINT v = 26u + i;
        if (f[v*4+0] != 0.f || f[v*4+1] != 0.f || f[v*4+2] != 0.f || f[v*4+3] != 0.f) {
            std::fprintf(log, "  b5[%02u] = (%.5f, %.5f, %.5f, %.5f)\n", i, f[v*4+0], f[v*4+1], f[v*4+2], f[v*4+3]);
        }
    }
    for (UINT i = 0; i < 16; ++i) {
        const UINT v = 42u + i;
        if (f[v*4+0] != 0.f || f[v*4+1] != 0.f || f[v*4+2] != 0.f || f[v*4+3] != 0.f) {
            std::fprintf(log, "  b4[%02u] = (%.5f, %.5f, %.5f, %.5f)\n", i, f[v*4+0], f[v*4+1], f[v*4+2], f[v*4+3]);
        }
    }
    std::fflush(log);
}

inline void DumpMaskDiagSlot(FILE* log, const uint8_t* raw) {
    const uint32_t* u = reinterpret_cast<const uint32_t*>(raw);
    const float* f = reinterpret_cast<const float*>(raw);
    if (u[0] == 0u && u[16] == 0u && u[17] == 0u) return;
    std::fprintf(log, "MASKDIAG2 centerZero=%u centerHit=%u centerMiss=%u badDepth=%u badNaN=%u firstMiss=(act:%u exp:%u px:%u,%u hr:%.2f m0x:%08X z:%.5f expScale:%.5f) miss10=(act:%u exp:%u px:%u,%u hr:%.2f)\n",
        u[16], u[17], u[18], u[19], u[20],
        u[2], u[3], u[4], u[5], f[6], u[7], f[8], f[9],
        u[10], u[11], u[12], u[13], f[14]);
    std::fflush(log);
}

inline void PollDefCbProbeReadback(FILE* log) {
    if (!log || !g_defCbProbe.enabled.load(std::memory_order_relaxed) ||
        !g_defCbProbe.readbackBuffer || !g_defCbProbe.copyIssued.load(std::memory_order_acquire)) return;
    D3D12_RANGE range{0u, kDefCbTotalBytes};
    void* mapped{};
    if (FAILED(g_defCbProbe.readbackBuffer->Map(0u, &range, &mapped)) || !mapped) return;
    const uint8_t* bytes = static_cast<const uint8_t*>(mapped);
    for (UINT slot = 0; slot < 6u; ++slot) {
        if (g_defCbProbe.dumped[slot]) continue;
        uint32_t st = 0u;
        std::memcpy(&st, bytes + slot * kDefCbSlotBytes, 4u);
        if (st == 2u) {
            DumpDefCbSlot(log, bytes + slot * kDefCbSlotBytes, slot);
            g_defCbProbe.dumped[slot] = true;
        }
    }
    static ULONGLONG lastDiagMs = 0ull;
    const ULONGLONG nowMs = GetTickCount64();
    if (nowMs - lastDiagMs >= 2000ull) {
        lastDiagMs = nowMs;
        DumpMaskDiagSlot(log, bytes + 6u * kDefCbSlotBytes);
    }
    D3D12_RANGE empty{0u, 0u};
    g_defCbProbe.readbackBuffer->Unmap(0u, &empty);
}

} // namespace vtoon_gen9
