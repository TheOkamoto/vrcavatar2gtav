// Offline test of the radial wheel in D3D12 (u2r_radial_draw_gen9.hpp + u2r_radial_overlay_gen9.hpp): the real renderer, the real shader, on WARP with the debug layer, drawing on
// the back buffer of a swap chain exactly as the hook of Present does. The pixels are read back and checked (the hot sector is greener than the others, the hub is dark, the text and
// an icon are there, nothing outside the wheel but a faint tint, nothing at all when the wheel is closed), and the frame is saved as a PNG to look at.
// Build with the shaders made by dxc (vtoon_radial_vs.inc, vtoon_radial_ps.inc) in the include path: see the batch of the test in tools\handoff\enhanced.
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

#include "u2r_radial_overlay_gen9.hpp"

using Microsoft::WRL::ComPtr;
using namespace u2r_radial12;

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

// Where a point of the wheel (angle in degrees from the top, clockwise, and the radius of the shader) lands on the screen.
void WheelPixel(float degrees, float radius, int& pixelX, int& pixelY) {
    const float aspect = static_cast<float>(kWidth) / static_cast<float>(kHeight);
    const Layout layout;
    const float angle = degrees * (kPi / 180.0f);
    const float ndcX = layout.centerX + std::sin(angle) * radius / aspect, ndcY = layout.centerY + std::cos(angle) * radius;
    pixelX = static_cast<int>((ndcX + 1.0f) * 0.5f * kWidth);
    pixelY = static_cast<int>((1.0f - ndcY) * 0.5f * kHeight);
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

RadialRenderSnapshot MakeWheel() {
    RadialRenderSnapshot snapshot;
    snapshot.isVisible = true;
    snapshot.wheelMode = RadialWheelMode::MenuWheelMode;
    snapshot.hoveredSector = 2;
    snapshot.sectorCount = 6;
    snapshot.centerTitle = "Expressions";
    snapshot.centerSubtitle = "Back";
    snapshot.slowMotionHint = "Slow motion";
    for (int sector = 0; sector < 6; ++sector) {
        snapshot.sectors[sector].isPresent = true;
        snapshot.sectors[sector].labelText = std::string("Item ") + std::to_string(sector);
    }
    snapshot.sectors[1].isToggleOn = true;
    snapshot.sectors[3].hasIcon = true;  // the icon is the whole of a red 64x64 atlas
    snapshot.sectors[3].iconUv[0] = 0.0f;
    snapshot.sectors[3].iconUv[1] = 0.0f;
    snapshot.sectors[3].iconUv[2] = 1.0f;
    snapshot.sectors[3].iconUv[3] = 1.0f;
    return snapshot;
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
    const std::wstring pngPath = argc > 1 ? Utf8ToWide(argv[1]) : L"u2r_radial_overlay_gen9_test.png";
    Renderer renderer;
    const RadialRenderSnapshot wheel = MakeWheel();

    // 1. the geometry alone: counts, a closed wheel makes nothing, the vertex limit is respected
    {
        Batches batches;
        BuildBatches(wheel, 16.0f / 9.0f, batches);
        Expect(!batches.geometry.empty() && batches.geometry.size() % 3 == 0, "the geometry of an open wheel is whole triangles");
        Expect(batches.icons.size() == 6, "one icon quad for the one sector with an icon");
        Expect(batches.text.size() == 6, "one quad for the text picture");
        Expect(batches.Total() < kMaxVertices, "the wheel fits in the vertex ring");
        RadialRenderSnapshot closed = wheel;
        closed.isVisible = false;
        BuildBatches(closed, 16.0f / 9.0f, batches);
        Expect(batches.Total() == 0, "a closed wheel has no triangles");
        RadialRenderSnapshot crowded = wheel;
        crowded.sectorCount = 8;
        for (int sector = 0; sector < 8; ++sector) {
            crowded.sectors[sector].isPresent = crowded.sectors[sector].hasIcon = crowded.sectors[sector].isToggleOn = true;
            for (int part = 0; part < 4; ++part) crowded.sectors[sector].iconUv[part] = part < 2 ? 0.0f : 1.0f;
        }
        BuildBatches(crowded, 16.0f / 9.0f, batches);
        Expect(batches.Total() <= kMaxVertices, "even eight sectors with icons stay under the limit");
        Expect(TextSignature(wheel) == TextSignature(MakeWheel()), "the text signature of the same wheel is the same");
        RadialRenderSnapshot moved = wheel;
        moved.hoveredSector = 4;
        Expect(TextSignature(wheel) != TextSignature(moved), "a new hovered sector changes the text (the colour of the label)");
    }

    // 2. the text as a picture: there is text, and it is made from the snapshot alone
    const auto text = std::make_shared<const Image>(RasterizeLabels(wheel));
    {
        Expect(!text->Empty() && text->width == kTextureSize && text->height == kTextureSize, "the label picture is 1024 square");
        size_t visible = 0;
        for (size_t pixel = 0; pixel < static_cast<size_t>(text->width) * text->height; ++pixel) visible += text->rgba[pixel * 4u + 3u] > 128u ? 1u : 0u;
        Expect(visible > 3000u, "the label picture has text in it");
    }
    auto icon = std::make_shared<Image>();
    icon->width = icon->height = 64;
    icon->rgba.assign(64u * 64u * 4u, 0u);
    for (size_t pixel = 0; pixel < 64u * 64u; ++pixel) {
        icon->rgba[pixel * 4u + 0u] = 255u;
        icon->rgba[pixel * 4u + 3u] = 255u;
    }

    // 3. the wheel on the back buffer of a swap chain, over a grey picture
    ClearBackBuffer(rig, 0.5f);
    const std::shared_ptr<const Image> iconView = icon;
    Expect(DrawOnChain(renderer, rig.chain.Get(), rig.queue.Get(), wheel, iconView, text), "the first frame is drawn");
    Wait(rig);
    Expect(renderer.Error()[0] == 0, "the renderer reports no error");
    const std::vector<uint8_t> frame = ReadBack(rig);
    int hotX, hotY, coldX, coldY, hubX, hubY, iconX, iconY;
    WheelPixel(120.0f, 0.19f, hotX, hotY);    // sector 2, hovered
    WheelPixel(240.0f, 0.19f, coldX, coldY);  // sector 4, not hovered
    WheelPixel(0.0f, 0.0f, hubX, hubY);
    {
        const Layout layout;
        const float aspect = static_cast<float>(kWidth) / static_cast<float>(kHeight);
        const float iconNdcX = layout.centerX, iconNdcY = layout.centerY + std::cos(180.0f * kPi / 180.0f) * 0.312f + 0.044f;
        (void)aspect;
        iconX = static_cast<int>((iconNdcX + 1.0f) * 0.5f * kWidth);
        iconY = static_cast<int>((1.0f - iconNdcY) * 0.5f * kHeight);
    }
    const Pixel farPixel = At(frame, 1200, 60), hot = At(frame, hotX, hotY), cold = At(frame, coldX, coldY), hub = At(frame, hubX, hubY + 38), icoPixel = At(frame, iconX, iconY);
    Expect(farPixel.green > 0.47f && farPixel.green < 0.52f && std::fabs(farPixel.red - 0.468f) < 0.02f, "far from the wheel the picture is only washed by the faint green tint");
    Expect(hot.green > cold.green + 0.25f, "the hovered sector is much greener than a sector that is not");
    Expect(hot.green > hot.red + 0.2f && hot.green > hot.blue + 0.15f, "the hovered sector is the green of the accent");
    Expect(cold.green < 0.3f, "a sector that is not hovered is dark");
    Expect(hub.green < 0.3f && hub.red < 0.3f, "the hub in the middle is dark");
    Expect(icoPixel.red > 0.6f && icoPixel.red > icoPixel.green + 0.3f, "the icon of sector 3 is drawn from the atlas (red)");
    int brightInHub = 0;
    for (int pixelY = hubY - 40; pixelY < hubY + 50; ++pixelY)
        for (int pixelX = hubX - 80; pixelX < hubX + 80; ++pixelX) {
            const Pixel pixel = At(frame, pixelX, pixelY);
            brightInHub += (pixel.red + pixel.green + pixel.blue) / 3.0f > 0.7f ? 1 : 0;
        }
    Expect(brightInHub > 60, "the title in the middle of the wheel is drawn (bright pixels on the dark hub)");
    bool anyGreenDot = false;
    int differentFromGrey = 0;
    for (int pixelY = 0; pixelY < static_cast<int>(kHeight); ++pixelY)
        for (int pixelX = 0; pixelX < static_cast<int>(kWidth); ++pixelX) {
            const Pixel pixel = At(frame, pixelX, pixelY);
            if (std::fabs(pixel.green - 0.5f) > 0.02f || std::fabs(pixel.red - 0.5f) > 0.05f) ++differentFromGrey;
            if (pixel.green > 0.9f) anyGreenDot = true;
        }
    Expect(differentFromGrey > 30000, "the wheel covers a real part of the picture");
    Expect(anyGreenDot, "the hot rim and the rings of the accent are drawn");

    // 4. many frames in a row cycle the slots of the ring without a fence stall or a state error; the surface is back in PRESENT each time
    {
        unsigned drawn = 0;
        for (int index = 0; index < 12; ++index) {
            ClearBackBuffer(rig, 0.25f);
            if (DrawOnChain(renderer, rig.chain.Get(), rig.queue.Get(), wheel, iconView, text)) ++drawn;
            Wait(rig);
        }
        Expect(drawn == 12u, "twelve frames in a row are all drawn");
    }

    // 5. a closed wheel changes nothing on the screen
    {
        ClearBackBuffer(rig, 0.5f);
        RadialRenderSnapshot closed = wheel;
        closed.isVisible = false;
        Expect(!DrawOnChain(renderer, rig.chain.Get(), rig.queue.Get(), closed, iconView, text), "a closed wheel is not drawn");
        const std::vector<uint8_t> untouched = ReadBack(rig);
        const Pixel centre = At(untouched, hubX, hubY);
        Expect(std::fabs(centre.green - 0.5f) < 0.01f, "a closed wheel leaves the picture as it was");
    }

    // 6. the wheel without the pictures (the atlas or the labels are not ready yet) is still the wheel: no crash, the geometry only
    {
        Renderer bare;
        ClearBackBuffer(rig, 0.5f);
        Expect(DrawOnChain(bare, rig.chain.Get(), rig.queue.Get(), wheel, nullptr, nullptr), "the wheel is drawn before its pictures are ready");
        Wait(rig);
        const std::vector<uint8_t> shapesOnly = ReadBack(rig);
        Expect(At(shapesOnly, hotX, hotY).green > At(shapesOnly, coldX, coldY).green + 0.25f, "the shapes of the wheel are there without pictures");
    }

    // 7. a puppet wheel (radial) and the pointer
    {
        RadialRenderSnapshot puppet = wheel;
        puppet.wheelMode = RadialWheelMode::RadialPuppetMode;
        puppet.puppetValue = 0.5f;
        puppet.cursorNormX = 0.6f;
        puppet.cursorNormY = -0.3f;
        Renderer second;
        ClearBackBuffer(rig, 0.5f);
        Expect(DrawOnChain(second, rig.chain.Get(), rig.queue.Get(), puppet, nullptr, text), "the radial puppet is drawn");
        Wait(rig);
    }

    // 8. the worker that makes the pictures: the labels come, and a new text makes a new picture
    {
        g_testAssets.Request(wheel);
        for (int wait = 0; wait < 300 && !g_testAssets.Text(); ++wait) std::this_thread::sleep_for(std::chrono::milliseconds(10));
        const std::shared_ptr<const Image> first = g_testAssets.Text();
        Expect(first && !first->Empty(), "the worker makes the label picture");
        RadialRenderSnapshot changed = wheel;
        changed.centerTitle = "Outra pagina";
        g_testAssets.Request(changed);
        for (int wait = 0; wait < 300 && g_testAssets.Text() == first; ++wait) std::this_thread::sleep_for(std::chrono::milliseconds(10));
        Expect(g_testAssets.Text() != first, "a new text makes a new picture");
    }

    const int debugErrors = ErrorCount(rig);
    if (debugErrors < 0) std::printf("NOTE the debug layer of D3D12 is not installed on this machine: the check of its messages was skipped\n");
    else Expect(debugErrors == 0, "the debug layer found no error in any frame");
    // the frame to look at: the wheel, the label picture, the icon, over a mid-grey
    {
        ClearBackBuffer(rig, 0.5f);
        DrawOnChain(renderer, rig.chain.Get(), rig.queue.Get(), wheel, iconView, text);
        Wait(rig);
        const std::vector<uint8_t> look = ReadBack(rig);
        std::printf("%s %ls\n", SavePng(look, pngPath.c_str()) ? "saved" : "could not save", pngPath.c_str());
    }
    renderer.Release();
    std::printf("%s: %d checks, %d failed\n", failureCount == 0 ? "OK" : "FAILED", checkCount, failureCount);
    return failureCount == 0 ? 0 : 1;
}
