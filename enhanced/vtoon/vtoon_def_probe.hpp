#pragma once
// Read-only DX12 deferred lighting pass discovery helper (`probe-deferred`).
// Zero side effects unless VToonTrace.txt specifies `probe-deferred`.
#include <atomic>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <d3d12.h>

namespace vtoon_gen9 {

struct DefProbeSample {
    std::atomic<UINT> ready{};
    ID3D12PipelineState* state{};
    UINT count{};
    UINT instances{};
    UINT targets{};
    UINT viewport{};
    bool depth{};
    bool indexed{};
};

inline DefProbeSample g_defProbeSamples[64]{};
inline bool g_defProbeEnabled{};
inline std::atomic<UINT> g_defProbeObserved{};

inline void ObserveDeferredCandidate(
    ID3D12PipelineState* state, UINT count, UINT instances,
    UINT targets, bool depth, UINT viewport, bool indexed) {
    if (!g_defProbeEnabled || !state) return;
    if (targets != 1u || count == 0u || count > 6u || instances != 1u) return;
    const UINT vpW = viewport >> 16;
    const UINT vpH = viewport & 65535u;
    if (vpW > 0u && (vpW < 1024u || vpH < 576u)) return;
    const UINT key = static_cast<UINT>((reinterpret_cast<uintptr_t>(state) >> 5) ^ (count * 37u) ^ (indexed ? 0x101u : 0u));
    for (UINT probe = 0u; probe < 16u; ++probe) {
        auto& slot = g_defProbeSamples[(key + probe) % 64u];
        UINT cur = slot.ready.load(std::memory_order_acquire);
        if (cur == 0u && slot.ready.compare_exchange_strong(cur, 1u)) {
            slot.state = state;
            slot.count = count;
            slot.instances = instances;
            slot.targets = targets;
            slot.viewport = viewport;
            slot.depth = depth;
            slot.indexed = indexed;
            slot.ready.store(2u, std::memory_order_release);
            g_defProbeObserved.fetch_add(1u, std::memory_order_relaxed);
            return;
        }
        if (cur >= 2u && slot.state == state && slot.count == count && slot.indexed == indexed) return;
    }
}

} // namespace vtoon_gen9
