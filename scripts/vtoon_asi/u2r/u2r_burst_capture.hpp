#pragma once
/*
 * u2r_burst_capture.hpp
 * =====================
 * Optional diagnostics for one-frame rendering glitches that bone dumps cannot show: while the file
 * `U2RBurstCapture.flag` exists next to the game, every presented frame of a played pose is kept (central
 * crop, 1/3 resolution) and, once the burst is full, written to `U2RBurstCapture.bin`:
 * "U2RB", int32 width, int32 height, int32 count, then per frame uint32 tick_ms + width*height BGR bytes.
 */

#include <d3d11.h>
#include <dxgi.h>
#include <windows.h>

#include <atomic>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>
#include <thread>
#include <utility>
#include <vector>

namespace gtav_vtoon {

class U2RBurstCapture {
public:
    static U2RBurstCapture& Instance() {
        static U2RBurstCapture burstInst;
        return burstInst;
    }

    // Script thread: a humanoid pose was applied now
    void NotePoseApplied() { lastPoseMs_.store(GetTickCount64(), std::memory_order_release); }

    // Render thread, from the ScriptHookV present callback
    void OnPresent(IDXGISwapChain* swapChain) {
        if (finished_ || !swapChain) return;
        const ULONGLONG nowMs = GetTickCount64();
        if (nowMs - lastPoseMs_.load(std::memory_order_acquire) > 200u) return;
        if (!flagChecked_) {  // once per session: a file open on the render thread can take over 100 ms
            flagChecked_ = true;
            std::FILE* flag = nullptr;
            armed_ = fopen_s(&flag, GamePath("U2RBurstCapture.flag").c_str(), "r") == 0 && flag;
            if (flag) {
                if (fscanf_s(flag, "%d", &skipFrames_) != 1) skipFrames_ = kSkipFrames;
                std::fclose(flag);
            }
        }
        if (!armed_) return;
        if (skipped_ < skipFrames_) {
            ++skipped_;
            return;
        }
        GrabCrop(swapChain, static_cast<uint32_t>(nowMs));
        if (frameCount_ >= kMaxFrames) {
            finished_ = true;
            ReleaseStaging();
            std::thread([data = std::move(frames_), wide = cropWidth_, tall = cropHeight_, count = frameCount_,
                         outPath = GamePath("U2RBurstCapture.bin")]() {
                std::FILE* file = nullptr;
                if (fopen_s(&file, outPath.c_str(), "wb") != 0 || !file) return;
                std::fwrite("U2RB", 1, 4, file);
                std::fwrite(&wide, sizeof(wide), 1, file);
                std::fwrite(&tall, sizeof(tall), 1, file);
                std::fwrite(&count, sizeof(count), 1, file);
                std::fwrite(data.data(), 1, data.size(), file);
                std::fclose(file);
            }).detach();
        }
    }

private:
    // next to GTA5.exe, whatever the current directory is
    static std::string GamePath(const char* fileName) {
        char exePath[MAX_PATH] = {};
        const DWORD length = GetModuleFileNameA(nullptr, exePath, MAX_PATH);
        std::string dir(exePath, length);
        dir.erase(dir.find_last_of("\\/") + 1u);
        return dir + fileName;
    }

    static constexpr int kSkipFrames = 150;
    static constexpr int kMaxFrames = 600;
    static constexpr UINT kStep = 3u;

    void GrabCrop(IDXGISwapChain* swapChain, uint32_t tickMs) {
        ID3D11Texture2D* backTex = nullptr;
        if (FAILED(swapChain->GetBuffer(0, __uuidof(ID3D11Texture2D), reinterpret_cast<void**>(&backTex))) || !backTex) return;
        D3D11_TEXTURE2D_DESC backDesc{};
        backTex->GetDesc(&backDesc);
        ID3D11Device* d3dDev = nullptr;
        ID3D11DeviceContext* immCtx = nullptr;
        backTex->GetDevice(&d3dDev);
        if (d3dDev) d3dDev->GetImmediateContext(&immCtx);
        const UINT boxWidth = (backDesc.Height * 2u / 3u < backDesc.Width) ? backDesc.Height * 2u / 3u : backDesc.Width;
        if (d3dDev && immCtx && backDesc.SampleDesc.Count == 1u && EnsureStaging(d3dDev, backDesc, boxWidth)) {
            const UINT left = (backDesc.Width - boxWidth) / 2u;
            const D3D11_BOX srcBox{left, 0u, 0u, left + boxWidth, backDesc.Height, 1u};
            immCtx->CopySubresourceRegion(staging_, 0u, 0u, 0u, 0u, backTex, 0u, &srcBox);
            D3D11_MAPPED_SUBRESOURCE mapInfo{};
            if (SUCCEEDED(immCtx->Map(staging_, 0u, D3D11_MAP_READ, 0u, &mapInfo))) {
                AppendFrame(static_cast<const uint8_t*>(mapInfo.pData), mapInfo.RowPitch, backDesc.Format, tickMs);
                immCtx->Unmap(staging_, 0u);
            }
        }
        if (immCtx) immCtx->Release();
        if (d3dDev) d3dDev->Release();
        backTex->Release();
    }

    bool EnsureStaging(ID3D11Device* d3dDev, const D3D11_TEXTURE2D_DESC& backDesc, UINT boxWidth) {
        if (staging_) return true;
        D3D11_TEXTURE2D_DESC stageDesc = backDesc;
        stageDesc.Width = boxWidth;
        stageDesc.Usage = D3D11_USAGE_STAGING;
        stageDesc.BindFlags = 0u;
        stageDesc.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
        stageDesc.MiscFlags = 0u;
        stageDesc.MipLevels = 1u;
        stageDesc.ArraySize = 1u;
        if (FAILED(d3dDev->CreateTexture2D(&stageDesc, nullptr, &staging_)) || !staging_) return false;
        cropWidth_ = static_cast<int32_t>(boxWidth / kStep);
        cropHeight_ = static_cast<int32_t>(backDesc.Height / kStep);
        frames_.reserve(static_cast<size_t>(kMaxFrames) * (4u + static_cast<size_t>(cropWidth_) * cropHeight_ * 3u));
        return true;
    }

    void AppendFrame(const uint8_t* srcBase, UINT rowPitch, DXGI_FORMAT pixFormat, uint32_t tickMs) {
        const bool tenBit = pixFormat == DXGI_FORMAT_R10G10B10A2_UNORM;
        const bool rgba = pixFormat == DXGI_FORMAT_R8G8B8A8_UNORM || pixFormat == DXGI_FORMAT_R8G8B8A8_UNORM_SRGB;
        size_t offset = frames_.size();
        frames_.resize(offset + 4u + static_cast<size_t>(cropWidth_) * cropHeight_ * 3u);
        std::memcpy(frames_.data() + offset, &tickMs, 4u);
        offset += 4u;
        for (int32_t row = 0; row < cropHeight_; ++row) {
            const uint8_t* srcRow = srcBase + static_cast<size_t>(row) * kStep * rowPitch;
            for (int32_t col = 0; col < cropWidth_; ++col) {
                const uint8_t* pix = srcRow + static_cast<size_t>(col) * kStep * 4u;
                if (tenBit) {
                    uint32_t packed = 0u;
                    std::memcpy(&packed, pix, 4u);
                    frames_[offset++] = static_cast<uint8_t>(((packed >> 20) & 0x3FFu) >> 2);
                    frames_[offset++] = static_cast<uint8_t>(((packed >> 10) & 0x3FFu) >> 2);
                    frames_[offset++] = static_cast<uint8_t>((packed & 0x3FFu) >> 2);
                } else {
                    frames_[offset++] = pix[rgba ? 2 : 0];
                    frames_[offset++] = pix[1];
                    frames_[offset++] = pix[rgba ? 0 : 2];
                }
            }
        }
        ++frameCount_;
    }

    void ReleaseStaging() {
        if (staging_) staging_->Release();
        staging_ = nullptr;
    }

    std::atomic<ULONGLONG> lastPoseMs_{0u};
    bool flagChecked_ = false;
    bool armed_ = false;
    bool finished_ = false;
    int skipped_ = 0;
    int skipFrames_ = kSkipFrames;
    int32_t frameCount_ = 0;
    int32_t cropWidth_ = 0;
    int32_t cropHeight_ = 0;
    ID3D11Texture2D* staging_ = nullptr;
    std::vector<uint8_t> frames_;
};

}  // namespace gtav_vtoon
