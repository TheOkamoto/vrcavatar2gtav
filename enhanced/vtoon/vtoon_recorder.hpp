// What each command list has bound, keyed by the list. Included inside vtoon_live after Stats.
// D3D12 lets one thread at a time record a list but not always the same thread, so state kept per thread
// loses the pipeline and render target half way through and the deferred overlay is silently skipped for a frame.
struct Recorder {
    std::atomic<List*> list{};
    std::atomic<DWORD> thread{};
    Stats data{};
};
inline Recorder recorders[8192]{};
inline std::atomic<UINT> overflow{};    // table full: that list is not tracked
inline std::atomic<UINT> migrations{};  // lists that changed thread while recording
// restart: the list was just created or reset, so a new thread is not a migration.
inline Stats* Current(List* list, bool restart = false) {
    const auto key = reinterpret_cast<uintptr_t>(list) >> 5;
    const UINT home = UINT((key ^ (key >> 13) ^ (key >> 26)) % _countof(recorders));
    for (UINT probe = 0; probe < 64; ++probe) {
        auto& rec = recorders[(home + probe) % _countof(recorders)];
        List* owner = rec.list.load(std::memory_order_acquire);
        if (!owner && rec.list.compare_exchange_strong(owner, list)) {
            rec.data = Stats{list};
            owner = list;
        }
        if (owner != list) continue;
        const DWORD tid = GetCurrentThreadId();
        const DWORD previous = rec.thread.exchange(tid, std::memory_order_relaxed);
        if (!restart && previous && previous != tid) migrations.fetch_add(1, std::memory_order_relaxed);
        return &rec.data;
    }
    overflow.fetch_add(1, std::memory_order_relaxed);
    return nullptr;
}
