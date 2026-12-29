// Offline test of the particle sprites in D3D12 (u2r_particle_overlay_gen9.hpp): the real renderer, the real shader, on WARP with the debug layer, drawing on the back buffer of a
// swap chain exactly as the hook of Present does. The sprites come from the Legacy's own simulation code (U2RAppendQuad): a camera, a few emitters (alpha, additive, a picture with a
// mip chain), the pixels are read back and checked, and the frame is saved as a PNG to look at.
// Build with the shaders made by dxc (vtoon_particle_vs.inc, vtoon_particle_ps.inc) in the include path: see build_trace.bat.
#include <d3d12.h>
#include <dxgi1_4.h>
#include <wincodec.h>
#include <wrl/client.h>

#include <chrono>
#include <cmath>
#include <cstdio>
#include <string>
#include <thread>
#include <vector>

#include "u2r_particle_overlay_gen9.hpp"

using Microsoft::WRL::ComPtr;
using namespace u2r_particle12;

namespace {
int failureCount = 0;
int checkCount = 0;
void Expect(bool condition, const char* what) {
    ++checkCount;
    if (!condition) {
        std::printf("FAIL %s\n", what);
        ++failureCount;
    }
}

constexpr UINT kWidth = 1280, kHeight = 720;

struct Pixel {
    float red = 0, green = 0, blue = 0;
};

struct Rig {
    ComPtr<ID3D12Device> device;
    ComPtr<ID3D12CommandQueue> queue;
    ComPtr<IDXGISwapChain3> chain;
    ComPtr<ID3D12CommandAllocator> allocator;
    ComPtr<ID3D12GraphicsCommandList> list;
    ComPtr<ID3D12Fence> fence;
    HANDLE event = nullptr;
    UINT64 fenceValue = 0;
    HWND window = nullptr;
    ComPtr<ID3D12InfoQueue> infoQueue;
};

bool Make(Rig& rig) {
    ComPtr<ID3D12Debug> debug;
    if (SUCCEEDED(D3D12GetDebugInterface(IID_PPV_ARGS(&debug)))) debug->EnableDebugLayer();
    ComPtr<IDXGIFactory4> factory;
    if (FAILED(CreateDXGIFactory1(IID_PPV_ARGS(&factory)))) return false;
    ComPtr<IDXGIAdapter> warp;
    if (FAILED(factory->EnumWarpAdapter(IID_PPV_ARGS(&warp)))) return false;
    if (FAILED(D3D12CreateDevice(warp.Get(), D3D_FEATURE_LEVEL_11_0, IID_PPV_ARGS(&rig.device)))) return false;
    rig.device.As(&rig.infoQueue);
    D3D12_COMMAND_QUEUE_DESC queueDesc{};
    queueDesc.Type = D3D12_COMMAND_LIST_TYPE_DIRECT;
    if (FAILED(rig.device->CreateCommandQueue(&queueDesc, IID_PPV_ARGS(&rig.queue)))) return false;
    rig.window = CreateWindowExW(0, L"STATIC", L"radial test", WS_OVERLAPPED, 0, 0, kWidth, kHeight, nullptr, nullptr, nullptr, nullptr);
    if (!rig.window) return false;
    DXGI_SWAP_CHAIN_DESC1 desc{};
    desc.Width = kWidth;
    desc.Height = kHeight;
    desc.Format = DXGI_FORMAT_B8G8R8A8_UNORM;
    desc.SampleDesc.Count = 1;
    desc.BufferUsage = DXGI_USAGE_RENDER_TARGET_OUTPUT;
    desc.BufferCount = 2;
    desc.SwapEffect = DXGI_SWAP_EFFECT_FLIP_DISCARD;
    ComPtr<IDXGISwapChain1> chain1;
    if (FAILED(factory->CreateSwapChainForHwnd(rig.queue.Get(), rig.window, &desc, nullptr, nullptr, &chain1)) || FAILED(chain1.As(&rig.chain))) return false;
    if (FAILED(rig.device->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT, IID_PPV_ARGS(&rig.allocator)))) return false;
    if (FAILED(rig.device->CreateCommandList(0, D3D12_COMMAND_LIST_TYPE_DIRECT, rig.allocator.Get(), nullptr, IID_PPV_ARGS(&rig.list)))) return false;
    rig.list->Close();
    if (FAILED(rig.device->CreateFence(0, D3D12_FENCE_FLAG_NONE, IID_PPV_ARGS(&rig.fence)))) return false;
    rig.event = CreateEventW(nullptr, FALSE, FALSE, nullptr);
    return rig.event != nullptr;
}

void Wait(Rig& rig) {
    rig.queue->Signal(rig.fence.Get(), ++rig.fenceValue);
    if (rig.fence->GetCompletedValue() < rig.fenceValue) {
        rig.fence->SetEventOnCompletion(rig.fenceValue, rig.event);
        WaitForSingleObject(rig.event, 10000);
    }
}

// Clears the current back buffer to one grey (the game's picture, in this test) and leaves it in PRESENT.
void ClearBackBuffer(Rig& rig, float grey) {
    ComPtr<ID3D12Resource> buffer;
    rig.chain->GetBuffer(rig.chain->GetCurrentBackBufferIndex(), IID_PPV_ARGS(&buffer));
    D3D12_DESCRIPTOR_HEAP_DESC heapDesc{};
    heapDesc.Type = D3D12_DESCRIPTOR_HEAP_TYPE_RTV;
    heapDesc.NumDescriptors = 1;
    ComPtr<ID3D12DescriptorHeap> heap;
    rig.device->CreateDescriptorHeap(&heapDesc, IID_PPV_ARGS(&heap));
    rig.device->CreateRenderTargetView(buffer.Get(), nullptr, heap->GetCPUDescriptorHandleForHeapStart());
    rig.allocator->Reset();
    rig.list->Reset(rig.allocator.Get(), nullptr);
    D3D12_RESOURCE_BARRIER toTarget{};
    toTarget.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    toTarget.Transition = {buffer.Get(), D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES, D3D12_RESOURCE_STATE_PRESENT, D3D12_RESOURCE_STATE_RENDER_TARGET};
    rig.list->ResourceBarrier(1, &toTarget);
    const float colour[4] = {grey, grey, grey, 1.0f};
    rig.list->ClearRenderTargetView(heap->GetCPUDescriptorHandleForHeapStart(), colour, 0, nullptr);
    D3D12_RESOURCE_BARRIER back = toTarget;
    back.Transition.StateBefore = D3D12_RESOURCE_STATE_RENDER_TARGET;
    back.Transition.StateAfter = D3D12_RESOURCE_STATE_PRESENT;
    rig.list->ResourceBarrier(1, &back);
    rig.list->Close();
    ID3D12CommandList* lists[] = {rig.list.Get()};
    rig.queue->ExecuteCommandLists(1, lists);
    Wait(rig);
}

// The current back buffer as BGRA bytes, rows top to bottom.
std::vector<uint8_t> ReadBack(Rig& rig) {
    ComPtr<ID3D12Resource> buffer;
    rig.chain->GetBuffer(rig.chain->GetCurrentBackBufferIndex(), IID_PPV_ARGS(&buffer));
    const D3D12_RESOURCE_DESC desc = buffer->GetDesc();
    D3D12_PLACED_SUBRESOURCE_FOOTPRINT footprint{};
    UINT64 total = 0;
    rig.device->GetCopyableFootprints(&desc, 0, 1, 0, &footprint, nullptr, nullptr, &total);
    D3D12_HEAP_PROPERTIES heap{};
    heap.Type = D3D12_HEAP_TYPE_READBACK;
    D3D12_RESOURCE_DESC bufferDesc{};
    bufferDesc.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
    bufferDesc.Width = total;
    bufferDesc.Height = bufferDesc.DepthOrArraySize = bufferDesc.MipLevels = 1;
    bufferDesc.SampleDesc.Count = 1;
    bufferDesc.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
    ComPtr<ID3D12Resource> readback;
    rig.device->CreateCommittedResource(&heap, D3D12_HEAP_FLAG_NONE, &bufferDesc, D3D12_RESOURCE_STATE_COPY_DEST, nullptr, IID_PPV_ARGS(&readback));
    rig.allocator->Reset();
    rig.list->Reset(rig.allocator.Get(), nullptr);
    D3D12_RESOURCE_BARRIER toCopy{};
    toCopy.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    toCopy.Transition = {buffer.Get(), D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES, D3D12_RESOURCE_STATE_PRESENT, D3D12_RESOURCE_STATE_COPY_SOURCE};
    rig.list->ResourceBarrier(1, &toCopy);
    D3D12_TEXTURE_COPY_LOCATION destination{};
    destination.pResource = readback.Get();
    destination.Type = D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;
    destination.PlacedFootprint = footprint;
    D3D12_TEXTURE_COPY_LOCATION source{};
    source.pResource = buffer.Get();
    source.Type = D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;
    rig.list->CopyTextureRegion(&destination, 0, 0, 0, &source, nullptr);
    D3D12_RESOURCE_BARRIER back = toCopy;
    back.Transition.StateBefore = D3D12_RESOURCE_STATE_COPY_SOURCE;
    back.Transition.StateAfter = D3D12_RESOURCE_STATE_PRESENT;
    rig.list->ResourceBarrier(1, &back);
    rig.list->Close();
    ID3D12CommandList* lists[] = {rig.list.Get()};
    rig.queue->ExecuteCommandLists(1, lists);
    Wait(rig);
    std::vector<uint8_t> bytes(static_cast<size_t>(kWidth) * kHeight * 4u);
    uint8_t* mapped = nullptr;
    readback->Map(0, nullptr, reinterpret_cast<void**>(&mapped));
    for (UINT row = 0; row < kHeight; ++row) std::memcpy(bytes.data() + static_cast<size_t>(row) * kWidth * 4u, mapped + footprint.Offset + static_cast<size_t>(row) * footprint.Footprint.RowPitch, kWidth * 4u);
    readback->Unmap(0, nullptr);
    return bytes;
}

Pixel At(const std::vector<uint8_t>& bytes, int pixelX, int pixelY) {
    const size_t index = (static_cast<size_t>(pixelY) * kWidth + static_cast<size_t>(pixelX)) * 4u;
    return Pixel{bytes[index + 2] / 255.0f, bytes[index + 1] / 255.0f, bytes[index + 0] / 255.0f};
}

bool SavePng(const std::vector<uint8_t>& bgra, const wchar_t* path) {
    IWICImagingFactory* factory = nullptr;
    if (FAILED(CoCreateInstance(CLSID_WICImagingFactory, nullptr, CLSCTX_INPROC_SERVER, IID_PPV_ARGS(&factory)))) return false;
    IWICBitmapEncoder* encoder = nullptr;
    IWICStream* stream = nullptr;
    IWICBitmapFrameEncode* frame = nullptr;
    IPropertyBag2* bag = nullptr;
    bool saved = false;
    if (SUCCEEDED(factory->CreateStream(&stream)) && SUCCEEDED(stream->InitializeFromFilename(path, GENERIC_WRITE)) && SUCCEEDED(factory->CreateEncoder(GUID_ContainerFormatPng, nullptr, &encoder)) &&
        SUCCEEDED(encoder->Initialize(stream, WICBitmapEncoderNoCache)) && SUCCEEDED(encoder->CreateNewFrame(&frame, &bag)) && SUCCEEDED(frame->Initialize(bag)) &&
        SUCCEEDED(frame->SetSize(kWidth, kHeight))) {
        WICPixelFormatGUID format = GUID_WICPixelFormat32bppBGRA;
        frame->SetPixelFormat(&format);
        saved = SUCCEEDED(frame->WritePixels(kHeight, kWidth * 4u, static_cast<UINT>(bgra.size()), const_cast<BYTE*>(bgra.data()))) && SUCCEEDED(frame->Commit()) && SUCCEEDED(encoder->Commit());
    }
    if (bag) bag->Release();
    if (frame) frame->Release();
    if (encoder) encoder->Release();
    if (stream) stream->Release();
    factory->Release();
    return saved;
}

// -1 when the machine has no debug layer: the check is then skipped and says so, it must not pass for nothing
int ErrorCount(Rig& rig) {
    if (!rig.infoQueue) return -1;
    int errors = 0;
    const UINT64 stored = rig.infoQueue->GetNumStoredMessages();
    for (UINT64 index = 0; index < stored; ++index) {
        SIZE_T length = 0;
        rig.infoQueue->GetMessage(index, nullptr, &length);
        std::vector<uint8_t> raw(length);
        auto* message = reinterpret_cast<D3D12_MESSAGE*>(raw.data());
        if (SUCCEEDED(rig.infoQueue->GetMessage(index, message, &length)) && (message->Severity == D3D12_MESSAGE_SEVERITY_ERROR || message->Severity == D3D12_MESSAGE_SEVERITY_CORRUPTION)) {
            std::printf("debug layer: %s\n", message->pDescription);
            ++errors;
        }
    }
    return errors;
}


// A solid picture (with its mip chain) of one colour.
Picture Solid(int side, uint8_t red, uint8_t green, uint8_t blue, uint8_t alpha) {
    u2r_radial12::Image image;
    image.width = image.height = side;
    image.rgba.resize(static_cast<size_t>(side) * side * 4u);
    for (size_t pixel = 0; pixel < static_cast<size_t>(side) * side; ++pixel) {
        image.rgba[pixel * 4u + 0u] = red;
        image.rgba[pixel * 4u + 1u] = green;
        image.rgba[pixel * 4u + 2u] = blue;
        image.rgba[pixel * 4u + 3u] = alpha;
    }
    return MakePicture(image);
}

// Black and white squares of one pixel: only its mip chain gives the middle grey when the sprite is small.
Picture Checker(int side) {
    u2r_radial12::Image image;
    image.width = image.height = side;
    image.rgba.resize(static_cast<size_t>(side) * side * 4u);
    for (int row = 0; row < side; ++row)
        for (int col = 0; col < side; ++col) {
            const uint8_t value = ((row + col) & 1) ? 255u : 0u;
            uint8_t* pixel = image.rgba.data() + (static_cast<size_t>(row) * side + static_cast<size_t>(col)) * 4u;
            pixel[0] = pixel[1] = pixel[2] = value;
            pixel[3] = 255u;
        }
    return MakePicture(image);
}

U2RSprite MakeSprite(float across, float depth, float size, int emitter, std::array<float, 4> color = {1.0f, 1.0f, 1.0f, 1.0f}) {
    U2RSprite sprite;
    sprite.head = {across, depth, 0.0f};
    sprite.tail = sprite.head;
    sprite.size = size;
    sprite.color = color;
    sprite.emitter = emitter;
    return sprite;
}

// Where the head of a sprite lands on the screen of the camera of the test (eye at the origin, looking along +Y, 60 degrees).
void ScreenOf(float across, float depth, int& pixelX, int& pixelY) {
    const float tanHalf = std::tan(30.0f * 0.01745329f);
    const float aspect = static_cast<float>(kWidth) / static_cast<float>(kHeight);
    const float ndcX = across / (depth * tanHalf) / aspect;
    pixelX = static_cast<int>((ndcX + 1.0f) * 0.5f * kWidth);
    pixelY = static_cast<int>(0.5f * kHeight);
}

Assets g_testAssets;  // static: its worker thread outlives the function that asked
}  // namespace

int main(int argc, char** argv) {
    CoInitializeEx(nullptr, COINIT_MULTITHREADED);
    Rig rig;
    if (!Make(rig)) {
        std::printf("FAIL the WARP device and its swap chain could not be made\n");
        return 2;
    }
    const std::wstring pngPath = argc > 1 ? u2r_radial12::Utf8ToWide(argv[1]) : L"u2r_particle_overlay_gen9_test.png";
    Renderer renderer;

    // the emitters: 0 alpha (green), 1 additive (blue), 2 alpha (the checker, drawn small), 3 stretched (green, lying between a tail and a head)
    auto defs = std::make_shared<std::vector<U2REmitterDef>>(4);
    (*defs)[1].additive = true;
    (*defs)[3].renderMode = 1;
    auto pictures = std::make_shared<PictureSet>();
    pictures->pictures = {Solid(16, 0, 255, 0, 255), Solid(16, 0, 0, 255, 255), Checker(64)};
    pictures->pictureOfEmitter = {0, 1, 2, 0};
    Frame frame;
    frame.defs = defs;
    frame.view = U2RCameraView::From({0.0f, 0.0f, 0.0f}, {0.0f, 0.0f, 0.0f}, 60.0f);

    // 1. the geometry the Legacy's code makes: a sprite in front of the camera has two triangles, one behind it none
    {
        std::vector<U2RParticleVert> verts;
        Expect(gtav_vtoon::U2RAppendQuad((*defs)[0], MakeSprite(0.0f, 5.0f, 1.0f, 0), frame.view, 16.0f / 9.0f, verts) && verts.size() == 6u, "a sprite in front of the camera is two triangles");
        Expect(!gtav_vtoon::U2RAppendQuad((*defs)[0], MakeSprite(0.0f, -5.0f, 1.0f, 0), frame.view, 16.0f / 9.0f, verts) && verts.size() == 6u, "a sprite behind the camera is nothing");
        Expect(kMaxVertices == 4096u * 6u, "the ring holds the 4096 sprites of the simulation");
    }

    // 2. alpha, additive and a faded alpha sprite on the back buffer of a swap chain, over a grey picture
    int greenX, greenY, blueX, blueY, fadeX, fadeY;
    ScreenOf(-1.2f, 5.0f, greenX, greenY);
    ScreenOf(0.0f, 5.0f, blueX, blueY);
    ScreenOf(1.2f, 5.0f, fadeX, fadeY);
    frame.sprites = {MakeSprite(-1.2f, 5.0f, 1.0f, 0), MakeSprite(0.0f, 5.0f, 1.0f, 1), MakeSprite(1.2f, 5.0f, 1.0f, 0, {1.0f, 1.0f, 1.0f, 0.5f})};
    ClearBackBuffer(rig, 0.5f);
    Expect(DrawOnChain(renderer, rig.chain.Get(), rig.queue.Get(), frame, pictures), "the first frame is drawn");
    Wait(rig);
    Expect(renderer.Error()[0] == 0, "the renderer reports no error");
    Expect(renderer.LastSpriteVertices() == 18u, "three sprites, eighteen vertices");
    const std::vector<uint8_t> drawn = ReadBack(rig);
    const Pixel green = At(drawn, greenX, greenY), blue = At(drawn, blueX, blueY), fade = At(drawn, fadeX, fadeY), distant = At(drawn, 20, 20);
    Expect(green.green > 0.95f && green.red < 0.05f && green.blue < 0.05f, "the alpha sprite is the green of its picture");
    Expect(blue.blue > 0.95f && std::fabs(blue.red - 0.5f) < 0.03f && std::fabs(blue.green - 0.5f) < 0.03f, "the additive sprite adds its blue to the grey and leaves the rest");
    Expect(std::fabs(fade.green - 0.75f) < 0.04f && std::fabs(fade.red - 0.25f) < 0.04f, "a half transparent sprite is half way between the picture and the sprite");
    Expect(std::fabs(distant.green - 0.5f) < 0.01f && std::fabs(distant.red - 0.5f) < 0.01f, "far from the sprites the picture is untouched");

    // 3. a small sprite of a checker: the mip chain gives the middle grey (without it the one pixel squares would flicker black and white)
    {
        int tinyX, tinyY;
        ScreenOf(0.0f, 5.0f, tinyX, tinyY);
        frame.sprites = {MakeSprite(0.0f, 5.0f, 0.18f, 2)};  // about 11 pixels wide for a 64 pixel picture
        ClearBackBuffer(rig, 0.0f);
        Expect(DrawOnChain(renderer, rig.chain.Get(), rig.queue.Get(), frame, pictures), "the small checker is drawn");
        Wait(rig);
        const std::vector<uint8_t> tiny = ReadBack(rig);
        float lowest = 1.0f, highest = 0.0f;
        for (int pixelY = tinyY - 3; pixelY <= tinyY + 3; ++pixelY)
            for (int pixelX = tinyX - 3; pixelX <= tinyX + 3; ++pixelX) {
                const Pixel pixel = At(tiny, pixelX, pixelY);
                lowest = (std::min)(lowest, pixel.green);
                highest = (std::max)(highest, pixel.green);
            }
        Expect(lowest > 0.3f && highest < 0.7f, "the middle of the small checker is grey, not black and white");
    }

    // 4. the stretched sprite (a trail between its tail and its head) covers the pixels between them
    {
        frame.sprites = {MakeSprite(0.5f, 5.0f, 0.3f, 3)};
        frame.sprites[0].tail = {-1.5f, 5.0f, 0.0f};
        int midX, midY;
        ScreenOf(-0.5f, 5.0f, midX, midY);
        ClearBackBuffer(rig, 0.0f);
        Expect(DrawOnChain(renderer, rig.chain.Get(), rig.queue.Get(), frame, pictures), "the stretched sprite is drawn");
        Wait(rig);
        Expect(At(ReadBack(rig), midX, midY).green > 0.9f, "the stretched sprite fills the way from its tail to its head");
    }

    // 5. many frames in a row cycle the slots of the ring without a fence stall or a state error; the surface is back in PRESENT each time
    {
        frame.sprites = {MakeSprite(-1.2f, 5.0f, 1.0f, 0), MakeSprite(0.0f, 5.0f, 1.0f, 1)};
        unsigned count = 0;
        for (int index = 0; index < 12; ++index) {
            ClearBackBuffer(rig, 0.25f);
            if (DrawOnChain(renderer, rig.chain.Get(), rig.queue.Get(), frame, pictures)) ++count;
            Wait(rig);
        }
        Expect(count == 12u, "twelve frames in a row are all drawn");
    }

    // 6. nothing to draw changes nothing: no sprites, all behind the camera, no pictures yet
    {
        ClearBackBuffer(rig, 0.5f);
        Frame empty = frame;
        empty.sprites.clear();
        Expect(!DrawOnChain(renderer, rig.chain.Get(), rig.queue.Get(), empty, pictures), "a frame without sprites is not drawn");
        Frame behind = frame;
        behind.sprites = {MakeSprite(0.0f, -5.0f, 1.0f, 0)};
        Expect(!DrawOnChain(renderer, rig.chain.Get(), rig.queue.Get(), behind, pictures), "sprites behind the camera are not drawn");
        Expect(!DrawOnChain(renderer, rig.chain.Get(), rig.queue.Get(), frame, nullptr), "no pictures yet: nothing is drawn");
        Frame strange = frame;
        strange.sprites = {MakeSprite(0.0f, 5.0f, 1.0f, 99), MakeSprite(0.0f, 5.0f, 1.0f, -1)};
        Expect(!DrawOnChain(renderer, rig.chain.Get(), rig.queue.Get(), strange, pictures), "a sprite of an emitter that does not exist is skipped");
        Wait(rig);
        Expect(std::fabs(At(ReadBack(rig), blueX, blueY).green - 0.5f) < 0.01f, "the picture is as it was after the frames that drew nothing");
    }

    // 7. another avatar (new pictures) in the same renderer: the first ones go to the hold of the slot and the new ones are drawn
    {
        auto second = std::make_shared<PictureSet>();
        second->pictures = {Solid(8, 255, 0, 0, 255)};
        second->pictureOfEmitter = {0, 0, 0, 0};
        frame.sprites = {MakeSprite(0.0f, 5.0f, 1.0f, 0)};
        ClearBackBuffer(rig, 0.5f);
        Expect(DrawOnChain(renderer, rig.chain.Get(), rig.queue.Get(), frame, second), "the pictures of another avatar are drawn");
        Wait(rig);
        const Pixel red = At(ReadBack(rig), blueX, blueY);
        Expect(red.red > 0.95f && red.green < 0.05f, "the sprite shows the new picture");
    }

    // 8. the worker that makes the pictures: a missing file or no texture gives the soft dot, the same path twice is one picture, and a new avatar makes a new set
    {
        auto strangeDefs = std::make_shared<std::vector<U2REmitterDef>>(3);
        (*strangeDefs)[0].texture = "";
        (*strangeDefs)[1].texture = "does_not_exist_anywhere.png";
        (*strangeDefs)[2].texture = "does_not_exist_anywhere.png";
        Frame request;
        request.defs = strangeDefs;
        request.bundleDir = "C:\\no_such_folder\\";
        std::shared_ptr<const PictureSet> ready;
        for (int wait = 0; wait < 300 && !ready; ++wait) {
            ready = g_testAssets.Get(request);
            if (!ready) std::this_thread::sleep_for(std::chrono::milliseconds(10));
        }
        Expect(ready && ready->pictures.size() == 1u && ready->pictureOfEmitter == std::vector<int>({0, 0, 0}), "no texture or a missing file is the soft dot, one picture for all");
        Expect(ready && !ready->pictures[0].Empty() && ready->pictures[0].levels.size() == 6u, "the soft dot has its mip chain (32 down to 1)");
        Expect(g_testAssets.Get(request) == ready, "the same emitters ask the worker only once");
        auto otherDefs = std::make_shared<std::vector<U2REmitterDef>>(2);
        Frame again = request;
        again.defs = otherDefs;
        std::shared_ptr<const PictureSet> next;
        for (int wait = 0; wait < 300 && (!next || next == ready); ++wait) {
            next = g_testAssets.Get(again);
            if (!next || next == ready) std::this_thread::sleep_for(std::chrono::milliseconds(10));
        }
        Expect(next && next != ready && next->pictureOfEmitter.size() == 2u, "the emitters of another avatar make another set of pictures");
    }

    const int debugErrors = ErrorCount(rig);
    if (debugErrors < 0) std::printf("NOTE the debug layer of D3D12 is not installed on this machine: the check of its messages was skipped\n");
    else Expect(debugErrors == 0, "the debug layer found no error in any frame");
    // the frame to look at: the three sprites over a mid-grey
    {
        frame.sprites = {MakeSprite(-1.2f, 5.0f, 1.0f, 0), MakeSprite(0.0f, 5.0f, 1.0f, 1), MakeSprite(1.2f, 5.0f, 1.0f, 0, {1.0f, 1.0f, 1.0f, 0.5f})};
        ClearBackBuffer(rig, 0.5f);
        DrawOnChain(renderer, rig.chain.Get(), rig.queue.Get(), frame, pictures);
        Wait(rig);
        const std::vector<uint8_t> look = ReadBack(rig);
        std::printf("%s %ls\n", SavePng(look, pngPath.c_str()) ? "saved" : "could not save", pngPath.c_str());
    }
    renderer.Release();
    std::printf("%s: %d checks, %d failed\n", failureCount == 0 ? "OK" : "FAILED", checkCount, failureCount);
    return failureCount == 0 ? 0 : 1;
}
