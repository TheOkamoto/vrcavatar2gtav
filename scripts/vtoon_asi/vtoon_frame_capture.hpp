#pragma once
/*
 * vtoon_frame_capture.hpp
 * =======================
 * Saves the finished game frame as a PNG for the automated in-game test (vtoon_autotest.hpp).
 * The test script asks for a file with Request(); the next ScriptHookV present callback copies the
 * back buffer to a CPU staging texture, and a worker thread encodes it with WIC, so the render
 * thread only pays for the GPU copy and the row conversion.
 * Supported back buffer formats: RGBA8 / BGRA8 (UNORM or SRGB) and R10G10B10A2.
 */

#include <d3d11.h>
#include <dxgi.h>
#include <wincodec.h>
#include <windows.h>

#include <atomic>
#include <cstdint>
#include <cstring>
#include <mutex>
#include <string>
#include <thread>
#include <utility>
#include <vector>

namespace gtav_vtoon {

class VToonFrameCapture {
public:
    enum CaptureState : int { kCaptureIdle = 0, kCapturePending = 1, kCaptureWriting = 2, kCaptureDone = 3, kCaptureFailed = 4 };

    static VToonFrameCapture& Instance() {
        static VToonFrameCapture captureInst;
        return captureInst;
    }

    // Asks for the next presented frame to be written to `pngPath`
    void Request(const std::wstring& pngPath) {
        std::lock_guard<std::mutex> lockGuard(pathMutex_);
        pendingPath_ = pngPath;
        captureState_.store(kCapturePending, std::memory_order_release);
    }

    int State() const { return captureState_.load(std::memory_order_acquire); }

    void Reset() { captureState_.store(kCaptureIdle, std::memory_order_release); }

    // Called from the ScriptHookV present callback (render thread)
    void OnPresent(IDXGISwapChain* swapChain) {
        if (!swapChain || captureState_.load(std::memory_order_acquire) != kCapturePending) return;
        std::wstring targetPath;
        {
            std::lock_guard<std::mutex> lockGuard(pathMutex_);
            targetPath = pendingPath_;
        }
        captureState_.store(kCaptureWriting, std::memory_order_release);
        std::vector<uint8_t> bgraPixels;
        UINT frameWidth = 0;
        UINT frameHeight = 0;
        if (!GrabBackBuffer(swapChain, bgraPixels, frameWidth, frameHeight)) {
            captureState_.store(kCaptureFailed, std::memory_order_release);
            return;
        }
        std::thread([this, targetPath, pixelData = std::move(bgraPixels), frameWidth, frameHeight]() {
            const bool wroteOk = WritePng(targetPath, pixelData, frameWidth, frameHeight);
            captureState_.store(wroteOk ? kCaptureDone : kCaptureFailed, std::memory_order_release);
        }).detach();
    }

private:
    static bool GrabBackBuffer(IDXGISwapChain* swapChain, std::vector<uint8_t>& bgraOut, UINT& widthOut, UINT& heightOut) {
        ID3D11Texture2D* backTex = nullptr;
        if (FAILED(swapChain->GetBuffer(0, __uuidof(ID3D11Texture2D), reinterpret_cast<void**>(&backTex))) || !backTex) return false;
        D3D11_TEXTURE2D_DESC backDesc{};
        backTex->GetDesc(&backDesc);
        ID3D11Device* d3dDev = nullptr;
        backTex->GetDevice(&d3dDev);
        ID3D11DeviceContext* immCtx = nullptr;
        if (d3dDev) d3dDev->GetImmediateContext(&immCtx);
        bool grabbedOk = false;
        if (d3dDev && immCtx) grabbedOk = CopyToCpu(d3dDev, immCtx, backTex, backDesc, bgraOut);
        if (grabbedOk) {
            widthOut = backDesc.Width;
            heightOut = backDesc.Height;
        }
        if (immCtx) immCtx->Release();
        if (d3dDev) d3dDev->Release();
        backTex->Release();
        return grabbedOk;
    }

    static bool CopyToCpu(ID3D11Device* d3dDev, ID3D11DeviceContext* immCtx, ID3D11Texture2D* srcTex,
                          const D3D11_TEXTURE2D_DESC& srcDesc, std::vector<uint8_t>& bgraOut) {
        ID3D11Texture2D* singleTex = srcTex;
        ID3D11Texture2D* resolveTex = nullptr;
        if (srcDesc.SampleDesc.Count > 1) {
            D3D11_TEXTURE2D_DESC resolveDesc = srcDesc;
            resolveDesc.SampleDesc = {1, 0};
            resolveDesc.BindFlags = 0;
            resolveDesc.MiscFlags = 0;
            if (FAILED(d3dDev->CreateTexture2D(&resolveDesc, nullptr, &resolveTex)) || !resolveTex) return false;
            immCtx->ResolveSubresource(resolveTex, 0, srcTex, 0, srcDesc.Format);
            singleTex = resolveTex;
        }
        D3D11_TEXTURE2D_DESC stageDesc = srcDesc;
        stageDesc.SampleDesc = {1, 0};
        stageDesc.Usage = D3D11_USAGE_STAGING;
        stageDesc.BindFlags = 0;
        stageDesc.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
        stageDesc.MiscFlags = 0;
        stageDesc.MipLevels = 1;
        stageDesc.ArraySize = 1;
        ID3D11Texture2D* stageTex = nullptr;
        bool copiedOk = false;
        if (SUCCEEDED(d3dDev->CreateTexture2D(&stageDesc, nullptr, &stageTex)) && stageTex) {
            immCtx->CopyResource(stageTex, singleTex);
            D3D11_MAPPED_SUBRESOURCE mapInfo{};
            if (SUCCEEDED(immCtx->Map(stageTex, 0, D3D11_MAP_READ, 0, &mapInfo))) {
                copiedOk = ConvertRows(static_cast<const uint8_t*>(mapInfo.pData), mapInfo.RowPitch, srcDesc.Width,
                                       srcDesc.Height, srcDesc.Format, bgraOut);
                immCtx->Unmap(stageTex, 0);
            }
            stageTex->Release();
        }
        if (resolveTex) resolveTex->Release();
        return copiedOk;
    }

    // Converts mapped rows to tightly packed BGRA8 with opaque alpha
    static bool ConvertRows(const uint8_t* srcBase, UINT rowPitch, UINT pixWidth, UINT pixHeight, DXGI_FORMAT pixFormat,
                            std::vector<uint8_t>& bgraOut) {
        const bool isRgba = (pixFormat == DXGI_FORMAT_R8G8B8A8_UNORM || pixFormat == DXGI_FORMAT_R8G8B8A8_UNORM_SRGB);
        const bool isBgra = (pixFormat == DXGI_FORMAT_B8G8R8A8_UNORM || pixFormat == DXGI_FORMAT_B8G8R8A8_UNORM_SRGB ||
                             pixFormat == DXGI_FORMAT_B8G8R8X8_UNORM || pixFormat == DXGI_FORMAT_B8G8R8X8_UNORM_SRGB);
        const bool isTenBit = (pixFormat == DXGI_FORMAT_R10G10B10A2_UNORM);
        if (!isRgba && !isBgra && !isTenBit) return false;
        bgraOut.assign(static_cast<size_t>(pixWidth) * pixHeight * 4u, 255u);
        for (UINT rowIdx = 0; rowIdx < pixHeight; ++rowIdx) {
            const uint8_t* srcRow = srcBase + static_cast<size_t>(rowIdx) * rowPitch;
            uint8_t* dstRow = bgraOut.data() + static_cast<size_t>(rowIdx) * pixWidth * 4u;
            for (UINT colIdx = 0; colIdx < pixWidth; ++colIdx) {
                const uint8_t* srcPix = srcRow + colIdx * 4u;
                uint8_t* dstPix = dstRow + colIdx * 4u;
                if (isRgba) {
                    dstPix[0] = srcPix[2];
                    dstPix[1] = srcPix[1];
                    dstPix[2] = srcPix[0];
                } else if (isBgra) {
                    dstPix[0] = srcPix[0];
                    dstPix[1] = srcPix[1];
                    dstPix[2] = srcPix[2];
                } else {
                    uint32_t packedVal = 0;
                    std::memcpy(&packedVal, srcPix, sizeof(packedVal));
                    dstPix[2] = static_cast<uint8_t>((packedVal & 0x3FFu) >> 2);
                    dstPix[1] = static_cast<uint8_t>(((packedVal >> 10) & 0x3FFu) >> 2);
                    dstPix[0] = static_cast<uint8_t>(((packedVal >> 20) & 0x3FFu) >> 2);
                }
            }
        }
        return true;
    }

    static bool WritePng(const std::wstring& pngPath, const std::vector<uint8_t>& bgraPixels, UINT pixWidth, UINT pixHeight) {
        const HRESULT comInit = CoInitializeEx(nullptr, COINIT_MULTITHREADED);
        IWICImagingFactory* wicFactory = nullptr;
        IWICStream* wicStream = nullptr;
        IWICBitmapEncoder* pngEncoder = nullptr;
        IWICBitmapFrameEncode* frameEncode = nullptr;
        bool wroteOk = SUCCEEDED(CoCreateInstance(CLSID_WICImagingFactory, nullptr, CLSCTX_INPROC_SERVER,
                                                  IID_PPV_ARGS(&wicFactory)));
        wroteOk = wroteOk && SUCCEEDED(wicFactory->CreateStream(&wicStream));
        wroteOk = wroteOk && SUCCEEDED(wicStream->InitializeFromFilename(pngPath.c_str(), GENERIC_WRITE));
        wroteOk = wroteOk && SUCCEEDED(wicFactory->CreateEncoder(GUID_ContainerFormatPng, nullptr, &pngEncoder));
        wroteOk = wroteOk && SUCCEEDED(pngEncoder->Initialize(wicStream, WICBitmapEncoderNoCache));
        wroteOk = wroteOk && SUCCEEDED(pngEncoder->CreateNewFrame(&frameEncode, nullptr));
        wroteOk = wroteOk && SUCCEEDED(frameEncode->Initialize(nullptr));
        wroteOk = wroteOk && SUCCEEDED(frameEncode->SetSize(pixWidth, pixHeight));
        WICPixelFormatGUID pixFormat = GUID_WICPixelFormat32bppBGRA;
        wroteOk = wroteOk && SUCCEEDED(frameEncode->SetPixelFormat(&pixFormat));
        wroteOk = wroteOk && IsEqualGUID(pixFormat, GUID_WICPixelFormat32bppBGRA);
        const UINT rowStride = pixWidth * 4u;
        wroteOk = wroteOk && SUCCEEDED(frameEncode->WritePixels(pixHeight, rowStride, static_cast<UINT>(bgraPixels.size()),
                                                                 const_cast<BYTE*>(bgraPixels.data())));
        wroteOk = wroteOk && SUCCEEDED(frameEncode->Commit());
        wroteOk = wroteOk && SUCCEEDED(pngEncoder->Commit());
        if (frameEncode) frameEncode->Release();
        if (pngEncoder) pngEncoder->Release();
        if (wicStream) wicStream->Release();
        if (wicFactory) wicFactory->Release();
        if (SUCCEEDED(comInit)) CoUninitialize();
        return wroteOk;
    }

    std::mutex pathMutex_;
    std::wstring pendingPath_;
    std::atomic<int> captureState_{kCaptureIdle};
};

}  // namespace gtav_vtoon
