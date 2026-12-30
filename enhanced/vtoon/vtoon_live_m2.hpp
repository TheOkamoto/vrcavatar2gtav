#pragma once
// The hooks of the M2 (u2r_morph_gen9_runtime.hpp) inside the live hooks of the plugin: CreateCommittedResource (the vertex pool of the game), the main direct queue
// (the GPU copies are executed on it before the game's own lists) and the present of the game (the cloth steps once per presented frame). Included by vtoon_live.hpp
// inside its namespace, after the Method helper and `g_m2`; every hook is inert while g_m2 is null.
// ---- M2 hooks: where the avatar meshes live in the game's vertex pool, and the queue to write them on -------------------------------------------------
using M2CommittedFn = HRESULT(STDMETHODCALLTYPE*)(ID3D12Device*, const D3D12_HEAP_PROPERTIES*, D3D12_HEAP_FLAGS, const D3D12_RESOURCE_DESC*, D3D12_RESOURCE_STATES,
                                                  const D3D12_CLEAR_VALUE*, REFIID, void**);
using M2ExecuteFn = void(STDMETHODCALLTYPE*)(ID3D12CommandQueue*, UINT, ID3D12CommandList* const*);
inline M2CommittedFn originalM2Committed{};
inline M2ExecuteFn originalM2Execute{};
// The hooks of D3D12 go in BEFORE the plugin reads its files (RunBody): on a cold 5400 rpm disk that read takes tens of seconds, and the game creates its vertex pools in the first ones. The buffers
// that can be a pool are kept here, with a reference, until the M2 is loaded and wired; HandOverEarlyPools then gives them to the runtime, as if the runtime had seen them being created.
inline std::atomic<bool> m2EarlyWanted{false};  // set before Start: the M2 will be wired later, keep the candidate pools meanwhile
inline std::atomic<ID3D12Device*> m2EarlyDevice{};
inline std::mutex m2EarlyMutex;
inline bool m2EarlyOpen = false;  // under m2EarlyMutex: the pools are still being kept (the runtime is not there yet)
inline std::vector<std::pair<Microsoft::WRL::ComPtr<ID3D12Resource>, uint64_t>> m2EarlyPools;
inline constexpr size_t kM2EarlyMax = 32;
inline std::atomic<unsigned> m2EarlyKept{0}, m2EarlyDropped{0};  // for the log: how many pools were kept, and how many were let go before the hand-over
// True when only the list holds the buffer: the game let go of it, keeping it would keep the video memory (the same test the runtime uses to prune its own pools)
inline bool EarlyPoolOnlyOurs(ID3D12Resource* resource) {
    resource->AddRef();
    return resource->Release() == 1;
}
inline void RecordEarlyPool(ID3D12Device* device, void* created, uint64_t width) {
    if (width < (4ull << 20) || width > (512ull << 20)) return;  // the same window the runtime keeps (OnResource)
    // The collection is closed (m2EarlyDevice is null) after g_m2 was published, so whoever read a null g_m2 before and arrives here late still reaches the runtime (audit 68 round 2: Opus 3)
    ID3D12Device* const early = m2EarlyDevice.load(std::memory_order_acquire);
    if (early && device != early) return;
    if (!early && !(g_m2 && g_m2->MatchesDevice(device))) return;
    ID3D12Resource* resource{};
    if (FAILED(static_cast<IUnknown*>(created)->QueryInterface(IID_PPV_ARGS(&resource))) || !resource) return;
    Microsoft::WRL::ComPtr<ID3D12Resource> hold;
    hold.Attach(resource);  // the reference QueryInterface gave is the one kept
    std::vector<Microsoft::WRL::ComPtr<ID3D12Resource>> released;  // declared before the lock: let go after it (a Release can run the game's destructor)
    bool forward = false;
    {
        std::lock_guard<std::mutex> lock(m2EarlyMutex);
        forward = !m2EarlyOpen;
        if (!forward) {
            for (size_t index = 0; index < m2EarlyPools.size();) {
                if (EarlyPoolOnlyOurs(m2EarlyPools[index].first.Get())) {  // the buffers the game already released go first: the oldest LIVE one is never the victim of the limit (audit 68: Opus 4)
                    released.push_back(std::move(m2EarlyPools[index].first));
                    m2EarlyPools.erase(m2EarlyPools.begin() + static_cast<ptrdiff_t>(index));
                    m2EarlyDropped.fetch_add(1u, std::memory_order_relaxed);
                } else {
                    ++index;
                }
            }
            if (m2EarlyPools.size() >= kM2EarlyMax) {
                released.push_back(std::move(m2EarlyPools.front().first));
                m2EarlyPools.erase(m2EarlyPools.begin());
                m2EarlyDropped.fetch_add(1u, std::memory_order_relaxed);
            }
            m2EarlyPools.emplace_back(std::move(hold), width);
            m2EarlyKept.fetch_add(1u, std::memory_order_relaxed);
        }
    }
    // handed over in the meantime: straight to the runtime, outside the lock (OnResource takes locks of its own)
    if (forward && g_m2 && g_m2->MatchesDevice(device)) g_m2->OnResource(resource, width, static_cast<UINT>(D3D12_HEAP_TYPE_CUSTOM));
}
struct EarlyPoolReport {
    unsigned kept = 0, handed = 0, dropped = 0;
};
// Closes the collection. hand = true gives the buffers that are still alive to the runtime (g_m2 set, oldest first); otherwise they are only let go. Our reference of each one is dropped as soon as
// the runtime has its own, so the pruning of OnResource still sees which pools the game released.
inline EarlyPoolReport TakeEarlyPools(bool hand) {
    std::vector<std::pair<Microsoft::WRL::ComPtr<ID3D12Resource>, uint64_t>> moved;
    EarlyPoolReport report;
    {
        std::lock_guard<std::mutex> lock(m2EarlyMutex);
        m2EarlyOpen = false;
        moved.swap(m2EarlyPools);
    }
    m2EarlyDevice.store(nullptr, std::memory_order_release);  // the hook leaves at its first test from now on (no QueryInterface, no lock); the runtime takes what the game creates
    report.kept = m2EarlyKept.exchange(0u, std::memory_order_relaxed);
    report.dropped = m2EarlyDropped.exchange(0u, std::memory_order_relaxed);
    for (auto& entry : moved) {
        if (hand && g_m2 && !EarlyPoolOnlyOurs(entry.first.Get())) {
            g_m2->OnResource(entry.first.Get(), entry.second, static_cast<UINT>(D3D12_HEAP_TYPE_CUSTOM));
            ++report.handed;
        } else {
            ++report.dropped;
        }
        entry.first.Reset();
    }
    return report;
}
// After g_m2 is set: what the game created while the M2 loaded goes to the runtime.
inline EarlyPoolReport HandOverEarlyPools() { return TakeEarlyPools(true); }
// Every way out that leaves the M2 unwired (no avatar, a refused file, an exception) must call this: the pool hook would keep up to 32 buffers of the game for the whole session otherwise.
inline void CloseEarlyPools() { (void)TakeEarlyPools(false); }
inline HRESULT STDMETHODCALLTYPE M2Committed(ID3D12Device* device, const D3D12_HEAP_PROPERTIES* props, D3D12_HEAP_FLAGS flags, const D3D12_RESOURCE_DESC* desc,
                                             D3D12_RESOURCE_STATES state, const D3D12_CLEAR_VALUE* clear, REFIID riid, void** result) {
    const HRESULT hr = originalM2Committed(device, props, flags, desc, state, clear, riid, result);
    u2r_morph_rt::Runtime* const m2 = g_m2;  // read once: the M2 is wired while the game runs
    const bool candidate = SUCCEEDED(hr) && result && *result && props && desc && props->Type == D3D12_HEAP_TYPE_CUSTOM &&
                           props->CPUPageProperty == D3D12_CPU_PAGE_PROPERTY_NOT_AVAILABLE && desc->Dimension == D3D12_RESOURCE_DIMENSION_BUFFER;
    if (!candidate) return hr;
    if (!m2) {
        try {
            RecordEarlyPool(device, *result, desc->Width);
        } catch (...) {  // an allocation that fails here must not cross into the game's call: the pool is only not kept (audit 68 round 3: Codex 5)
        }
        return hr;
    }
    if (m2->MatchesDevice(device)) {  // SetDevice ran before this hook was attached: no other global is read
        ID3D12Resource* resource{};
        if (SUCCEEDED(static_cast<IUnknown*>(*result)->QueryInterface(IID_PPV_ARGS(&resource))) && resource) {
            try {
                m2->OnResource(resource, desc->Width, static_cast<UINT>(props->Type));
            } catch (...) {  // same rule as the collection above: nothing crosses into the call of the game (audit 68 round 3: agy 2)
            }
            resource->Release();
        }
    }
    return hr;
}
// The present of the game: the vtable of IDXGISwapChain is shared by every swap chain of the DXGI implementation, so a hidden swap chain of our own gives the entries to
// patch (Present 8, Present1 22). The ScriptHookV present callback registers on the Enhanced and is never called; the work that must follow the PRESENTED frames (the
// cloth step) is driven from here, with the ScriptHookV callback and the script thread as fallbacks (the runtime watches them).
using M2PresentFn = HRESULT(STDMETHODCALLTYPE*)(IDXGISwapChain*, UINT, UINT);
using M2Present1Fn = HRESULT(STDMETHODCALLTYPE*)(IDXGISwapChain1*, UINT, UINT, const DXGI_PRESENT_PARAMETERS*);
inline M2PresentFn originalM2Present{};
inline M2Present1Fn originalM2Present1{};
inline std::atomic<bool> m2PresentHooked{false};      // the hook of Present is attached
inline std::atomic<bool> m2PresentAttachDone{false};  // the attempt to attach it ended: the count of executed lists never starts before (it would race the attach)
// Which swap chain is the game's: the one of its own window. The Social Club overlay has a thread and a queue of its own and presents and executes lists through the same
// vtables; on 26/12/2026 it was that thread that ran the injection (stack of the crash: SocialClubD3D12Renderer -> M2Execute -> Inject -> free) after the count of
// executed lists had picked ITS queue as the main one, and the game died while it loaded in about one start of ten (heap corruption, or ERR_GFX_STATE).
inline std::mutex m2ChainMutex;
// Audit 66 (agy 2, Codex 4/5, Opus 11): every global below that two threads touch is atomic or lives under m2ChainMutex; the DXGI calls and the log run outside the mutex.
constexpr unsigned kM2Chains = 8;
struct M2ChainEntry {
    IDXGISwapChain* chain{};  // an address, never dereferenced from the table
    HWND window{};
    bool isGame{};
    unsigned hits{};
};
inline M2ChainEntry m2Chains[kM2Chains]{};
inline unsigned m2ChainNext{};  // the entry that goes when the table is full (the oldest first)
inline unsigned m2ChainLogs{};  // lines said about swap chains: at most sixteen
inline std::atomic<ID3D12CommandQueue*> m2GameQueue{nullptr};  // the queue the game's swap chain presents on: the main queue, WHEN the swap chain tells it (on the machines measured it does not: GetDevice answers no queue and the rule of the thread decides; known limit, audit 66 final: Opus 4)
inline std::atomic<DWORD> m2GameThread{0};                     // the thread that presents the game's window: the queue that executes lists on it is the main queue when the swap chain does not tell
inline std::atomic<ID3D12CommandQueue*> m2Main{nullptr};  // published once (release); the hot path of every executed list only reads it and compares
// The wheel of the expression menu (M3, u2r_radial_overlay_gen9.hpp) draws on the back buffer of the game right before the present: the plugin sets this when the ini asks for the menu.
// It gets the swap chain of the game window and the main direct queue, and only runs once that queue is known.
inline std::atomic<void (*)(IDXGISwapChain*, ID3D12CommandQueue*)> g_overlayPresent{nullptr};
// An access violation inside the drawing of the wheel (a queue or a device that went away) turns the wheel off for good; the game goes on.
inline void DrawOverlayGuarded(void (*draw)(IDXGISwapChain*, ID3D12CommandQueue*), IDXGISwapChain* chain, ID3D12CommandQueue* queue) {
    __try {
        draw(chain, queue);
    } __except (EXCEPTION_EXECUTE_HANDLER) {
        g_overlayPresent.store(nullptr, std::memory_order_release);
    }
}
inline void DrawOverlayBeforePresent(IDXGISwapChain* chain) {
    const auto draw = g_overlayPresent.load(std::memory_order_acquire);
    ID3D12CommandQueue* const queue = m2Main.load(std::memory_order_acquire);
    if (draw && queue) DrawOverlayGuarded(draw, chain, queue);
}
inline bool IsGameWindow(HWND window) {
    wchar_t text[96]{};
    if (!window) return false;
    if (GetClassNameW(window, text, 96) && (!wcscmp(text, L"grcWindow") || !wcscmp(text, L"sgaWindow"))) return true;
    // InternalGetWindowText never sends a message to the thread of the window (GetWindowTextW does, and this runs inside the present of the game: audit 66 round 2, Opus 1)
    return InternalGetWindowText(window, text, 96) > 0 && !wcsncmp(text, L"Grand Theft Auto", 16);
}
// A known swap chain answers from the table; every 64th time (or when its window is gone) it is asked again, so an address the game reuses for another swap chain never keeps the verdict of the old one.
inline bool IsGameSwapChain(IDXGISwapChain* chain) {
    {
        std::lock_guard<std::mutex> hold(m2ChainMutex);
        for (M2ChainEntry& entry : m2Chains) {
            if (entry.chain != chain) continue;
            if ((++entry.hits & 63u) != 0u && entry.window && IsWindow(entry.window)) return entry.isGame;
            break;
        }
    }
    DXGI_SWAP_CHAIN_DESC desc{};
    const bool game = SUCCEEDED(chain->GetDesc(&desc)) && IsGameWindow(desc.OutputWindow);
    ComPtr<ID3D12CommandQueue> queue;
    if (game && !m2GameQueue.load(std::memory_order_acquire) && SUCCEEDED(chain->GetDevice(IID_PPV_ARGS(&queue))) && queue) {
        ID3D12CommandQueue* none = nullptr;
        m2GameQueue.compare_exchange_strong(none, queue.Get(), std::memory_order_acq_rel);
    }
    bool announce = false;
    {
        std::lock_guard<std::mutex> hold(m2ChainMutex);
        M2ChainEntry* slot = nullptr;
        for (M2ChainEntry& entry : m2Chains)
            if (entry.chain == chain) { slot = &entry; break; }
        if (!slot)
            for (M2ChainEntry& entry : m2Chains)
                if (!entry.chain) { slot = &entry; break; }
        if (!slot) slot = &m2Chains[m2ChainNext++ % kM2Chains];
        announce = (slot->chain != chain || slot->isGame != game) && m2ChainLogs < 16u;
        if (announce) ++m2ChainLogs;
        *slot = M2ChainEntry{chain, desc.OutputWindow, game, 1u};
    }
    if (announce && g_m2) g_m2->NoteSwapChain(game, game ? m2GameQueue.load(std::memory_order_acquire) : nullptr);
    return game;
}
// A present that fails is what the game answers with ERR_GFX_STATE (seen on 26/12/2026 while it loaded): the log says which result and why the device went away.
inline void NotePresentResult(IDXGISwapChain* chain, HRESULT result) {
    if (SUCCEEDED(result) || !g_m2) return;
    HRESULT removed = S_OK;
    ComPtr<ID3D12CommandQueue> queue;
    ComPtr<ID3D12Device> device;
    if (FAILED(chain->GetDevice(IID_PPV_ARGS(&device))) && SUCCEEDED(chain->GetDevice(IID_PPV_ARGS(&queue)))) queue->GetDevice(IID_PPV_ARGS(&device));  // the device itself, or the one of the queue
    if (device) removed = device->GetDeviceRemovedReason();
    g_m2->OnPresentFailed(result, removed);
    // a removed or reset device is gone for good: nothing more is written to it (the copies would go to a dead queue)
    if (removed != S_OK || result == DXGI_ERROR_DEVICE_REMOVED || result == DXGI_ERROR_DEVICE_RESET) {
        g_m2->DisableInjection("m2: the device was removed or reset: injection stopped");
        g_overlayPresent.store(nullptr, std::memory_order_release);  // the wheel is drawn on the same queue: it stops too
    }
}
// A Present that calls another Present (Present into Present1, frame generation): the wheel is drawn by the outermost one only, or the back buffer would get it twice.
inline thread_local int m2PresentDepth = 0;
struct M2PresentLevel {
    bool outermost;
    M2PresentLevel() : outermost(m2PresentDepth++ == 0) {}
    ~M2PresentLevel() { --m2PresentDepth; }
};
inline HRESULT STDMETHODCALLTYPE M2Present(IDXGISwapChain* chain, UINT sync, UINT flags) {
    const M2PresentLevel level;
    const bool counted = g_m2 && !(flags & DXGI_PRESENT_TEST) && IsGameSwapChain(chain);
    if (counted) m2GameThread.store(GetCurrentThreadId(), std::memory_order_relaxed);
    if (counted) g_m2->OnPresentHook();
    if (counted && level.outermost) DrawOverlayBeforePresent(chain);
    const HRESULT result = originalM2Present(chain, sync, flags);
    if (counted) NotePresentResult(chain, result);
    return result;
}
inline HRESULT STDMETHODCALLTYPE M2Present1(IDXGISwapChain1* chain, UINT sync, UINT flags, const DXGI_PRESENT_PARAMETERS* parameters) {
    const M2PresentLevel level;
    const bool counted = g_m2 && !(flags & DXGI_PRESENT_TEST) && IsGameSwapChain(chain);
    if (counted) m2GameThread.store(GetCurrentThreadId(), std::memory_order_relaxed);
    if (counted) g_m2->OnPresentHook();
    if (counted && level.outermost) DrawOverlayBeforePresent(chain);
    const HRESULT result = originalM2Present1(chain, sync, flags, parameters);
    if (counted) NotePresentResult(chain, result);
    return result;
}
inline bool AttachM2Present(ID3D12CommandQueue* queue, Method& presentSlot, Method& present1Slot) {
    ComPtr<IDXGIFactory4> factory;
    if (FAILED(CreateDXGIFactory2(0, IID_PPV_ARGS(&factory)))) return false;
    const HWND window = CreateWindowExW(0, L"STATIC", L"vtoon_m2_present", WS_POPUP, 0, 0, 64, 64, nullptr, nullptr, GetModuleHandleW(nullptr), nullptr);
    if (!window) return false;
    DXGI_SWAP_CHAIN_DESC1 desc{};
    desc.Width = desc.Height = 64;
    desc.Format = DXGI_FORMAT_B8G8R8A8_UNORM;
    desc.SampleDesc.Count = 1;
    desc.BufferUsage = DXGI_USAGE_RENDER_TARGET_OUTPUT;
    desc.BufferCount = 2;
    desc.SwapEffect = DXGI_SWAP_EFFECT_FLIP_DISCARD;
    ComPtr<IDXGISwapChain1> chain;
    bool attached = false;
    if (SUCCEEDED(factory->CreateSwapChainForHwnd(queue, window, &desc, nullptr, nullptr, &chain))) {
        const bool present = presentSlot.Attach(chain.Get(), 8, M2Present, originalM2Present);
        const bool present1 = present1Slot.Attach(chain.Get(), 22, M2Present1, originalM2Present1);
        attached = present || present1;  // either one is enough to know the frames the game presents
    }
    chain.Reset();
    DestroyWindow(window);
    return attached;
}
// The hidden swap chain of AttachM2Present must not be created while Streamline starts its plugins (vtoon_sl_gate.hpp): with Streamline loaded the attach is deferred to a
// thread (DeferredPresentAttach in vtoon_live.hpp) and M2Execute only counts the lists executed on a DIRECT queue, for the builds of the interposer whose state cannot be read.
inline std::atomic<bool> m2SlGateActive{false};    // the attach of the present waits for Streamline
inline std::atomic<bool> m2SlOnDiskAtStart{false}; // Start() found sl.interposer.dll in the folder of the game: the thread keeps that evidence (Codex R4)
inline std::atomic<bool> m2SlGateCancel{false};    // Stop(): the waiting thread leaves
inline std::atomic<uint32_t> m2DirectLists{0};     // lists executed on direct queues while the attach waited
inline std::atomic<uint64_t> m2ListsTick{0};       // GetTickCount64 of the moment they reached vtoon_sl::kListsBeforeAttach (0 = not yet)
// The queue the hidden swap chain is created on: a raw pointer with its own reference (a ComPtr global would Release at the detach of the process, on a queue whose D3D12 may be gone);
// only the waiting thread releases it.
inline std::atomic<ID3D12CommandQueue*> m2GateQueue{nullptr};
// Only a direct queue counts: a copy queue, or the overlay of the Social Club, may execute lists long before the game finished starting Streamline.
inline void NoteDirectLists(ID3D12CommandQueue* queue, UINT count) {
    if (m2ListsTick.load(std::memory_order_relaxed) != 0 || queue->GetDesc().Type != D3D12_COMMAND_LIST_TYPE_DIRECT) return;
    if (m2DirectLists.fetch_add(count, std::memory_order_relaxed) + count < vtoon_sl::kListsBeforeAttach) return;
    uint64_t none = 0;
    m2ListsTick.compare_exchange_strong(none, GetTickCount64(), std::memory_order_acq_rel);
}
inline bool StreamlineLoaded() { return GetModuleHandleW(L"sl.interposer.dll") != nullptr; }
// sl.interposer.dll is in the folder of the game: a module that is not loaded YET may still be loaded by the game, and our hidden swap chain must not race that (audit round 3:
// Opus 1, Codex N1). When the path cannot be read it says yes: waiting is the safe side.
inline bool StreamlineOnDisk() {
    wchar_t path[MAX_PATH]{};
    const DWORD length = GetModuleFileNameW(nullptr, path, MAX_PATH);
    if (!length || length >= MAX_PATH) return true;
    wchar_t* slash = path + length;
    while (slash > path && slash[-1] != L'\\' && slash[-1] != L'/') --slash;
    constexpr wchar_t kName[] = L"sl.interposer.dll";
    if (static_cast<size_t>(slash - path) + sizeof(kName) / sizeof(wchar_t) > MAX_PATH) return true;
    for (size_t index = 0; index < sizeof(kName) / sizeof(wchar_t); ++index) slash[index] = kName[index];
    if (GetFileAttributesW(path) != INVALID_FILE_ATTRIBUTES) return true;
    const DWORD error = GetLastError();  // only "there is no such file or folder" says the interposer is not there: any other error (access, a transient one) is not an answer
    return error != ERROR_FILE_NOT_FOUND && error != ERROR_PATH_NOT_FOUND;
}
// The main direct queue is the queue of the game's own swap chain (IsGameSwapChain); until it is known nothing is injected. Only when the present hook could not be attached
// is it the direct queue that executes the most lists in the first stretch of calls (the old rule, which could pick the queue of the Social Club overlay).
inline std::atomic<bool> m2MainRefused{false};            // the queue found belongs to another device: said once, nothing is injected
inline std::mutex m2ChooseMutex;                          // one thread at a time chooses the main queue; the counters below belong to it
inline ID3D12CommandQueue* m2Seen[4]{};
inline unsigned m2Counts[4]{};
inline unsigned m2Calls{};
inline unsigned m2SwapWaits{};  // lists executed while the queue the swap chain gave had not executed one yet
// Who executes lists on which queue, said once per pair (thread, queue), the first sixteen: the log that shows which queue is the game's and which is the overlay's.
// The pairs below `known` never change again, so they are read without the mutex.
inline void NoteExecuteSeen(ID3D12CommandQueue* queue, DWORD thread) {
    static std::pair<ID3D12CommandQueue*, DWORD> seen[16];
    static std::atomic<unsigned> known{0};
    unsigned count = known.load(std::memory_order_acquire);
    for (unsigned index = 0; index < count; ++index)
        if (seen[index].first == queue && seen[index].second == thread) return;
    if (count >= 16) return;
    {
        std::lock_guard<std::mutex> hold(m2ChainMutex);
        count = known.load(std::memory_order_relaxed);
        for (unsigned index = 0; index < count; ++index)
            if (seen[index].first == queue && seen[index].second == thread) return;
        if (count >= 16) return;
        seen[count] = {queue, thread};
        known.store(count + 1, std::memory_order_release);
    }
    g_m2->NoteExecute(queue, thread, thread == m2GameThread.load(std::memory_order_relaxed), queue->GetDesc().Type);
}
inline void ChooseMainQueue(ID3D12CommandQueue* queue, DWORD thread) {
    std::lock_guard<std::mutex> hold(m2ChooseMutex);
    if (m2Main.load(std::memory_order_acquire) || m2MainRefused.load(std::memory_order_acquire)) return;  // another thread chose while this one waited
    const auto settle = [](ID3D12CommandQueue* candidate, const char* how) {
        if (g_m2->NoteMainQueue(candidate, how)) {
            candidate->AddRef();  // the wheel draws on this queue for the whole session (it is executing a list right now, so it is alive): one reference is kept
            m2Main.store(candidate, std::memory_order_release);
        }
        else m2MainRefused.store(true, std::memory_order_release);
    };
    ID3D12CommandQueue* const gameQueue = m2GameQueue.load(std::memory_order_acquire);
    const DWORD gameThread = m2GameThread.load(std::memory_order_relaxed);
    // A candidate is only ever dereferenced when it is the queue that is executing a list RIGHT NOW (a queue the game destroyed cannot be): the one the swap chain gave, or the
    // one the thread of the game window runs on, or the leader of the count (audit 66 final: Codex 5).
    if (gameQueue && queue == gameQueue) {
        settle(gameQueue, "the swap chain of the game window");
    } else if (gameQueue && m2SwapWaits++ < 600u) {
        // the swap chain told which queue is the game's: it gets time to execute a list before the thread rule may elect another direct queue (audit 66 final: Codex 6, Opus 3)
    } else if (gameThread && thread == gameThread && queue->GetDesc().Type == D3D12_COMMAND_LIST_TYPE_DIRECT) {
        settle(queue, "the queue that executes lists on the thread that presents the game window");
    } else if (m2PresentHooked.load(std::memory_order_acquire) || !m2PresentAttachDone.load(std::memory_order_acquire)) {
        // wait for the present of the game window to tell (or for the attempt to hook it to end: the count below is only for when it could not be attached)
    } else if (m2Calls++ < 900) {
        for (unsigned slot = 0; slot < 4; ++slot) {
            if (!m2Seen[slot] && queue->GetDesc().Type == D3D12_COMMAND_LIST_TYPE_DIRECT) m2Seen[slot] = queue;
            if (m2Seen[slot] == queue) { ++m2Counts[slot]; break; }
        }
    } else {
        // The count of executed lists has NO authority any more (audit round 3b: Codex #4): on 26/12 it elected the queue of the Social Club overlay, and nothing says that the busiest
        // direct queue is the game's. Without the present of the game window nothing identifies the queue, so nothing is injected; the count only names its leader in the log.
        unsigned best = 0;
        for (unsigned slot = 1; slot < 4; ++slot) if (m2Counts[slot] > m2Counts[best]) best = slot;
        char text[220]{};
        std::snprintf(text, sizeof(text), "the present hook of the game window is not attached and nothing identified the queue of the game: no main queue, nothing is injected (the busiest direct queue, %p with %u lists, is not trusted)",
                      static_cast<void*>(m2Seen[best]), m2Counts[best]);
        g_m2->NoteQueueNote(text);
        m2MainRefused.store(true, std::memory_order_release);
    }
}
inline void STDMETHODCALLTYPE M2Execute(ID3D12CommandQueue* queue, UINT count, ID3D12CommandList* const* lists) {
    if (g_m2 && count) {
        if (m2SlGateActive.load(std::memory_order_relaxed)) NoteDirectLists(queue, count);  // only while the hidden swap chain waits for Streamline: one relaxed load
        NoteExecuteSeen(queue, GetCurrentThreadId());
        ID3D12CommandQueue* const main = m2Main.load(std::memory_order_acquire);
        if (queue == main) {  // the hot path of every list the game executes: one atomic read and one comparison
            if (ID3D12CommandList* ours = g_m2->Inject()) {
                if (g_m2->ClaimSubmission()) {
                    originalM2Execute(queue, 1, &ours);  // before the game's lists of this call: they draw with what we just wrote
                    g_m2->Submitted(queue);
                } else {
                    g_m2->Cancelled();  // a bind took the range of one of its meshes while this thread was stopped: the list is not executed
                }
            }
        } else if (!main && !m2MainRefused.load(std::memory_order_acquire) && !m2SlGateActive.load(std::memory_order_relaxed)) {  // not while the present attach waits: nothing can be chosen yet
            ChooseMainQueue(queue, GetCurrentThreadId());
        }
    }
    originalM2Execute(queue, count, lists);
}
