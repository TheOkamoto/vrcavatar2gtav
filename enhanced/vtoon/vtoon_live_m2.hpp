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
inline HRESULT STDMETHODCALLTYPE M2Committed(ID3D12Device* device, const D3D12_HEAP_PROPERTIES* props, D3D12_HEAP_FLAGS flags, const D3D12_RESOURCE_DESC* desc,
                                             D3D12_RESOURCE_STATES state, const D3D12_CLEAR_VALUE* clear, REFIID riid, void** result) {
    const HRESULT hr = originalM2Committed(device, props, flags, desc, state, clear, riid, result);
    if (SUCCEEDED(hr) && g_m2 && result && *result && props && desc && props->Type == D3D12_HEAP_TYPE_CUSTOM &&
        props->CPUPageProperty == D3D12_CPU_PAGE_PROPERTY_NOT_AVAILABLE && desc->Dimension == D3D12_RESOURCE_DIMENSION_BUFFER) {
        ID3D12Resource* resource{};
        if (SUCCEEDED(static_cast<IUnknown*>(*result)->QueryInterface(IID_PPV_ARGS(&resource))) && resource) {
            g_m2->OnResource(resource, desc->Width, static_cast<UINT>(props->Type));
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
inline bool m2PresentHooked{};
// Which swap chain is the game's: the one of its own window. The Social Club overlay has a thread and a queue of its own and presents and executes lists through the same
// vtables; on 26/12/2026 it was that thread that ran the injection (stack of the crash: SocialClubD3D12Renderer -> M2Execute -> Inject -> free) after the count of
// executed lists had picked ITS queue as the main one, and the game died while it loaded in about one start of ten (heap corruption, or ERR_GFX_STATE).
inline std::mutex m2ChainMutex;
inline IDXGISwapChain* m2Chains[4]{};
inline bool m2ChainIsGame[4]{};
inline ID3D12CommandQueue* m2GameQueue{};  // the queue the game's swap chain presents on: the main queue (when the swap chain tells it)
inline volatile DWORD m2GameThread{};      // the thread that presents the game's window: the queue that executes lists on it is the main queue when the swap chain does not tell
inline bool IsGameWindow(HWND window) {
    wchar_t text[96]{};
    return window && ((GetClassNameW(window, text, 96) && !wcscmp(text, L"grcWindow")) || (GetWindowTextW(window, text, 96) && !wcsncmp(text, L"Grand Theft Auto", 16)));
}
inline bool IsGameSwapChain(IDXGISwapChain* chain) {
    std::lock_guard<std::mutex> hold(m2ChainMutex);
    for (unsigned index = 0; index < 4; ++index)
        if (m2Chains[index] == chain) return m2ChainIsGame[index];
    DXGI_SWAP_CHAIN_DESC desc{};
    const bool game = SUCCEEDED(chain->GetDesc(&desc)) && IsGameWindow(desc.OutputWindow);
    ComPtr<ID3D12CommandQueue> queue;
    if (game && !m2GameQueue && SUCCEEDED(chain->GetDevice(IID_PPV_ARGS(&queue)))) m2GameQueue = queue.Get();
    for (unsigned index = 0; index < 4; ++index) {
        if (m2Chains[index]) continue;
        m2ChainIsGame[index] = game;
        m2Chains[index] = chain;
        break;
    }
    if (g_m2) g_m2->NoteSwapChain(game, game ? m2GameQueue : nullptr);
    return game;
}
// A present that fails is what the game answers with ERR_GFX_STATE (seen on 26/12/2026 while it loaded): the log says which result and why the device went away.
inline void NotePresentResult(IDXGISwapChain* chain, HRESULT result) {
    if (SUCCEEDED(result) || !g_m2) return;
    HRESULT removed = S_OK;
    ComPtr<ID3D12CommandQueue> queue;
    ComPtr<ID3D12Device> device;
    if (SUCCEEDED(chain->GetDevice(IID_PPV_ARGS(&queue))) && SUCCEEDED(queue->GetDevice(IID_PPV_ARGS(&device)))) removed = device->GetDeviceRemovedReason();
    g_m2->OnPresentFailed(result, removed);
}
inline HRESULT STDMETHODCALLTYPE M2Present(IDXGISwapChain* chain, UINT sync, UINT flags) {
    const bool counted = g_m2 && !(flags & DXGI_PRESENT_TEST) && IsGameSwapChain(chain);
    if (counted) m2GameThread = GetCurrentThreadId();
    if (counted) g_m2->OnPresentHook();
    const HRESULT result = originalM2Present(chain, sync, flags);
    if (counted) NotePresentResult(chain, result);
    return result;
}
inline HRESULT STDMETHODCALLTYPE M2Present1(IDXGISwapChain1* chain, UINT sync, UINT flags, const DXGI_PRESENT_PARAMETERS* parameters) {
    const bool counted = g_m2 && !(flags & DXGI_PRESENT_TEST) && IsGameSwapChain(chain);
    if (counted) m2GameThread = GetCurrentThreadId();
    if (counted) g_m2->OnPresentHook();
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
        attached = presentSlot.Attach(chain.Get(), 8, M2Present, originalM2Present);
        present1Slot.Attach(chain.Get(), 22, M2Present1, originalM2Present1);
    }
    chain.Reset();
    DestroyWindow(window);
    return attached;
}
// The main direct queue is the queue of the game's own swap chain (IsGameSwapChain); until it is known nothing is injected. Only when the present hook could not be attached
// is it the direct queue that executes the most lists in the first stretch of calls (the old rule, which could pick the queue of the Social Club overlay).
inline ID3D12CommandQueue* m2Main{};
inline bool m2MainRefused{};  // the queue found belongs to another device: said once, nothing is injected
inline ID3D12CommandQueue* m2Seen[4]{};
inline unsigned m2Counts[4]{};
inline unsigned m2Calls{};
// Who executes lists on which queue, said once per pair (thread, queue), the first sixteen: the log that shows which queue is the game's and which is the overlay's.
inline void NoteExecuteSeen(ID3D12CommandQueue* queue, DWORD thread) {
    static std::pair<ID3D12CommandQueue*, DWORD> seen[16];
    static unsigned known = 0;
    for (unsigned index = 0; index < known && index < 16; ++index)
        if (seen[index].first == queue && seen[index].second == thread) return;
    std::lock_guard<std::mutex> hold(m2ChainMutex);
    for (unsigned index = 0; index < known && index < 16; ++index)
        if (seen[index].first == queue && seen[index].second == thread) return;
    if (known >= 16) return;
    seen[known] = {queue, thread};
    ++known;
    g_m2->NoteExecute(queue, thread, thread == m2GameThread, queue->GetDesc().Type);
}
inline void STDMETHODCALLTYPE M2Execute(ID3D12CommandQueue* queue, UINT count, ID3D12CommandList* const* lists) {
    if (g_m2 && count) {
        const DWORD thread = GetCurrentThreadId();
        NoteExecuteSeen(queue, thread);
        if (!m2Main && !m2MainRefused && m2GameQueue) {
            if (g_m2->NoteMainQueue(m2GameQueue, "the swap chain of the game window")) m2Main = m2GameQueue;
            else m2MainRefused = true;
        } else if (!m2Main && !m2MainRefused && m2GameThread && thread == m2GameThread && queue->GetDesc().Type == D3D12_COMMAND_LIST_TYPE_DIRECT) {
            if (g_m2->NoteMainQueue(queue, "the queue that executes lists on the thread that presents the game window")) m2Main = queue;
            else m2MainRefused = true;
        }
        if (!m2Main && !m2MainRefused) {
            if (m2PresentHooked) {
                // wait for the present of the game window to tell
            } else if (m2Calls++ < 900) {
                for (unsigned slot = 0; slot < 4; ++slot) {
                    if (!m2Seen[slot] && queue->GetDesc().Type == D3D12_COMMAND_LIST_TYPE_DIRECT) m2Seen[slot] = queue;
                    if (m2Seen[slot] == queue) { ++m2Counts[slot]; break; }
                }
            } else {
                unsigned best = 0;
                for (unsigned slot = 1; slot < 4; ++slot) if (m2Counts[slot] > m2Counts[best]) best = slot;
                if (g_m2->NoteMainQueue(m2Seen[best], "the count of executed lists")) m2Main = m2Seen[best];
                else m2MainRefused = true;
            }
        } else if (queue == m2Main) {
            if (ID3D12CommandList* ours = g_m2->Inject()) {
                originalM2Execute(queue, 1, &ours);  // before the game's lists of this call: they draw with what we just wrote
                g_m2->Submitted(queue);
            }
        }
    }
    originalM2Execute(queue, count, lists);
}
