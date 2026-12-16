#pragma once
/*
 * u2r_radial_overlay.hpp
 * ========================
 * D3D11 screen-space overlay renderer for the VRChat-style 8-sector radial wheel
 * with GTA V Weapon Wheel green styling and WIC-loaded `animator_icons.png` sprites.
 * Drawn in `OnScriptHookVPresent` immediately before `VToonFrameCapture` with full
 * D3D11 pipeline state save/restore and `ScopedDrawHookBypass`.
 */

#include <d3d11.h>
#include <d3dcompiler.h>
#include <dxgi.h>

#include <cmath>
#include <cstdint>
#include <cstring>
#include <string>
#include <vector>

#include "../vtoon_config.hpp"
#include "../vtoon_d3d11_hook.hpp"
#include "u2r_radial_menu.hpp"

namespace gtav_vtoon {

struct RadialOverlayVert {
    float posX = 0.0f;
    float posY = 0.0f;
    float texU = 0.0f;
    float texV = 0.0f;
    float colR = 1.0f;
    float colG = 1.0f;
    float colB = 1.0f;
    float colA = 1.0f;
};

struct RadialOverlayCb {
    float useTex = 0.0f;
    float padOne = 0.0f;
    float padTwo = 0.0f;
    float padThree = 0.0f;
};

inline const char* kRadialOverlayHlsl = R"HLSL(
cbuffer RadialModeCB : register(b0) {
    float4 modeParams;
};
Texture2D iconAtlasTex : register(t0);
SamplerState iconLinearSamp : register(s0);

struct VertIn {
    float2 posNdc : POSITION;
    float2 texUv  : TEXCOORD0;
    float4 color  : COLOR0;
};
struct VertOut {
    float4 svPos  : SV_Position;
    float2 texUv  : TEXCOORD0;
    float4 color  : COLOR0;
};
VertOut VsMain(VertIn vertIn) {
    VertOut vertOut;
    vertOut.svPos = float4(vertIn.posNdc, 0.0, 1.0);
    vertOut.texUv = vertIn.texUv;
    vertOut.color = vertIn.color;
    return vertOut;
}
float4 PsMain(VertOut fragIn) : SV_Target0 {
    float4 outCol = fragIn.color;
    if (modeParams.x > 0.5) {
        outCol *= iconAtlasTex.Sample(iconLinearSamp, fragIn.texUv);
    }
    return outCol;
}
)HLSL";

class VToonRadialOverlay {
public:
    static VToonRadialOverlay& Instance() {
        static VToonRadialOverlay overlayInst;
        return overlayInst;
    }

    void RenderIfVisible(IDXGISwapChain* swapChain) {
        if (!swapChain) return;
        const RadialRenderSnapshot snapData = VToonRadialMenu::Instance().GetRenderSnapshot();
        if (!snapData.isVisible) return;

        ID3D11Device* gameDev = nullptr;
        ID3D11DeviceContext* immCtx = nullptr;
        ID3D11Texture2D* backBuf = nullptr;
        if (FAILED(swapChain->GetDevice(__uuidof(ID3D11Device), reinterpret_cast<void**>(&gameDev))) || !gameDev) return;
        gameDev->GetImmediateContext(&immCtx);
        if (!immCtx || FAILED(swapChain->GetBuffer(0, __uuidof(ID3D11Texture2D), reinterpret_cast<void**>(&backBuf))) || !backBuf) {
            if (backBuf) backBuf->Release();
            if (immCtx) immCtx->Release();
            gameDev->Release();
            return;
        }

        D3D11_TEXTURE2D_DESC backDesc{};
        backBuf->GetDesc(&backDesc);
        const float aspectRatio = (backDesc.Height > 0u)
            ? (static_cast<float>(backDesc.Width) / static_cast<float>(backDesc.Height))
            : 1.7777f;

        if (!EnsureResources(gameDev)) {
            backBuf->Release();
            immCtx->Release();
            gameDev->Release();
            return;
        }
        EnsureIconAtlasLoaded(gameDev, snapData.iconAtlasPath);
        EnsureTextLayerUpdated(gameDev, snapData);

        ID3D11RenderTargetView* backRtv = nullptr;
        if (SUCCEEDED(gameDev->CreateRenderTargetView(backBuf, nullptr, &backRtv)) && backRtv) {
            ScopedDrawHookBypass bypassGuard;
            DrawOverlayPasses(immCtx, backRtv, static_cast<float>(backDesc.Width), static_cast<float>(backDesc.Height), aspectRatio, snapData);
            backRtv->Release();
        }

        backBuf->Release();
        immCtx->Release();
        gameDev->Release();
    }

    void ReleaseResources() {
        if (iconSrv_) { iconSrv_->Release(); iconSrv_ = nullptr; }
        loadedAtlasPath_.clear();
        if (textSrv_) { textSrv_->Release(); textSrv_ = nullptr; }
        lastTextSig_.clear();
        if (vertBuf_) { vertBuf_->Release(); vertBuf_ = nullptr; }
        if (modeCb_) { modeCb_->Release(); modeCb_ = nullptr; }
        if (linearSamp_) { linearSamp_->Release(); linearSamp_ = nullptr; }
        if (alphaBlend_) { alphaBlend_->Release(); alphaBlend_ = nullptr; }
        if (noDepth_) { noDepth_->Release(); noDepth_ = nullptr; }
        if (noCullRast_) { noCullRast_->Release(); noCullRast_ = nullptr; }
        if (inputLayout_) { inputLayout_->Release(); inputLayout_ = nullptr; }
        if (vertShader_) { vertShader_->Release(); vertShader_ = nullptr; }
        if (pixShader_) { pixShader_->Release(); pixShader_ = nullptr; }
        boundDevice_ = nullptr;
    }

private:
    static constexpr size_t kMaxOverlayVerts = 8192u;
    static constexpr float kPiVal = 3.14159265f;

    bool EnsureResources(ID3D11Device* d3dDev) {
        if (boundDevice_ == d3dDev && vertShader_ && pixShader_ && vertBuf_) return true;
        if (boundDevice_ != nullptr && boundDevice_ != d3dDev) ReleaseResources();
        boundDevice_ = d3dDev;

        ID3DBlob* vsBlob = nullptr;
        ID3DBlob* psBlob = nullptr;
        ID3DBlob* errBlob = nullptr;
        const size_t hlslLen = std::strlen(kRadialOverlayHlsl);
        const HRESULT vsHr = D3DCompile(kRadialOverlayHlsl, hlslLen, nullptr, nullptr, nullptr, "VsMain", "vs_4_0", 0, 0, &vsBlob, &errBlob);
        if (errBlob) { errBlob->Release(); errBlob = nullptr; }
        const HRESULT psHr = D3DCompile(kRadialOverlayHlsl, hlslLen, nullptr, nullptr, nullptr, "PsMain", "ps_4_0", 0, 0, &psBlob, &errBlob);
        if (errBlob) { errBlob->Release(); errBlob = nullptr; }
        if (FAILED(vsHr) || FAILED(psHr) || !vsBlob || !psBlob) {
            if (vsBlob) vsBlob->Release();
            if (psBlob) psBlob->Release();
            return false;
        }
        d3dDev->CreateVertexShader(vsBlob->GetBufferPointer(), vsBlob->GetBufferSize(), nullptr, &vertShader_);
        d3dDev->CreatePixelShader(psBlob->GetBufferPointer(), psBlob->GetBufferSize(), nullptr, &pixShader_);

        D3D11_INPUT_ELEMENT_DESC elemDescs[3] = {
            {"POSITION", 0, DXGI_FORMAT_R32G32_FLOAT, 0, 0, D3D11_INPUT_PER_VERTEX_DATA, 0},
            {"TEXCOORD", 0, DXGI_FORMAT_R32G32_FLOAT, 0, 8, D3D11_INPUT_PER_VERTEX_DATA, 0},
            {"COLOR", 0, DXGI_FORMAT_R32G32B32A32_FLOAT, 0, 16, D3D11_INPUT_PER_VERTEX_DATA, 0},
        };
        d3dDev->CreateInputLayout(elemDescs, 3, vsBlob->GetBufferPointer(), vsBlob->GetBufferSize(), &inputLayout_);
        vsBlob->Release();
        psBlob->Release();

        D3D11_BUFFER_DESC vbDesc{};
        vbDesc.ByteWidth = static_cast<UINT>(kMaxOverlayVerts * sizeof(RadialOverlayVert));
        vbDesc.Usage = D3D11_USAGE_DYNAMIC;
        vbDesc.BindFlags = D3D11_BIND_VERTEX_BUFFER;
        vbDesc.CPUAccessFlags = D3D11_CPU_ACCESS_WRITE;
        d3dDev->CreateBuffer(&vbDesc, nullptr, &vertBuf_);

        D3D11_BUFFER_DESC cbDesc{};
        cbDesc.ByteWidth = sizeof(RadialOverlayCb);
        cbDesc.Usage = D3D11_USAGE_DYNAMIC;
        cbDesc.BindFlags = D3D11_BIND_CONSTANT_BUFFER;
        cbDesc.CPUAccessFlags = D3D11_CPU_ACCESS_WRITE;
        d3dDev->CreateBuffer(&cbDesc, nullptr, &modeCb_);

        D3D11_BLEND_DESC blendDesc{};
        blendDesc.RenderTarget[0].BlendEnable = TRUE;
        blendDesc.RenderTarget[0].SrcBlend = D3D11_BLEND_SRC_ALPHA;
        blendDesc.RenderTarget[0].DestBlend = D3D11_BLEND_INV_SRC_ALPHA;
        blendDesc.RenderTarget[0].BlendOp = D3D11_BLEND_OP_ADD;
        blendDesc.RenderTarget[0].SrcBlendAlpha = D3D11_BLEND_ONE;
        blendDesc.RenderTarget[0].DestBlendAlpha = D3D11_BLEND_INV_SRC_ALPHA;
        blendDesc.RenderTarget[0].BlendOpAlpha = D3D11_BLEND_OP_ADD;
        blendDesc.RenderTarget[0].RenderTargetWriteMask = D3D11_COLOR_WRITE_ENABLE_ALL;
        d3dDev->CreateBlendState(&blendDesc, &alphaBlend_);

        D3D11_DEPTH_STENCIL_DESC depthDesc{};
        depthDesc.DepthEnable = FALSE;
        depthDesc.DepthWriteMask = D3D11_DEPTH_WRITE_MASK_ZERO;
        d3dDev->CreateDepthStencilState(&depthDesc, &noDepth_);

        D3D11_RASTERIZER_DESC rastDesc{};
        rastDesc.FillMode = D3D11_FILL_SOLID;
        rastDesc.CullMode = D3D11_CULL_NONE;
        rastDesc.DepthClipEnable = FALSE;
        d3dDev->CreateRasterizerState(&rastDesc, &noCullRast_);

        D3D11_SAMPLER_DESC sampDesc{};
        sampDesc.Filter = D3D11_FILTER_MIN_MAG_MIP_LINEAR;
        sampDesc.AddressU = D3D11_TEXTURE_ADDRESS_CLAMP;
        sampDesc.AddressV = D3D11_TEXTURE_ADDRESS_CLAMP;
        sampDesc.AddressW = D3D11_TEXTURE_ADDRESS_CLAMP;
        d3dDev->CreateSamplerState(&sampDesc, &linearSamp_);

        return vertShader_ && pixShader_ && inputLayout_ && vertBuf_ && modeCb_ && alphaBlend_ && noDepth_ && noCullRast_ && linearSamp_;
    }

    void EnsureIconAtlasLoaded(ID3D11Device* d3dDev, const std::string& atlasPath) {
        if (atlasPath == loadedAtlasPath_) return;
        if (iconSrv_) {
            iconSrv_->Release();
            iconSrv_ = nullptr;
        }
        loadedAtlasPath_ = atlasPath;
        if (!atlasPath.empty()) {
            iconSrv_ = LoadPngFileToSrv(d3dDev, atlasPath, true);
        }
    }

    static std::wstring Utf8ToWide(const std::string& utf8Str) {
        if (utf8Str.empty()) return std::wstring();
        const int needLen = MultiByteToWideChar(CP_UTF8, 0, utf8Str.c_str(), -1, nullptr, 0);
        if (needLen <= 1) return std::wstring();
        std::wstring wideOut(static_cast<size_t>(needLen - 1), wchar_t(0));
        MultiByteToWideChar(CP_UTF8, 0, utf8Str.c_str(), -1, &wideOut[0], needLen);
        return wideOut;
    }

    static std::string BuildTextSignature(const RadialRenderSnapshot& snapData) {
        std::string sigStr = std::to_string(static_cast<int>(snapData.wheelMode)) + "|" +
            std::to_string(snapData.hoveredSector) + "|" + std::to_string(snapData.sectorCount) + "|" +
            snapData.centerTitle + "|" + snapData.centerSubtitle + "|" + snapData.slowMotionHint + "|" +
            std::to_string(static_cast<int>(snapData.accent[0] * 255.0f)) + "," + std::to_string(static_cast<int>(snapData.accent[1] * 255.0f)) + "," +
            std::to_string(static_cast<int>(snapData.accent[2] * 255.0f)) + "|";
        for (int secIdx = 0; secIdx < 8; ++secIdx) {
            sigStr += snapData.sectors[secIdx].labelText;
            sigStr += snapData.sectors[secIdx].isToggleOn ? ":1|" : ":0|";
        }
        return sigStr;
    }

    // Rasterize crisp UTF-8 (Japanese/Portuguese/English) labels into a cached 1024x1024 RGBA texture on change only
    void EnsureTextLayerUpdated(ID3D11Device* d3dDev, const RadialRenderSnapshot& snapData) {
        const std::string nextSig = BuildTextSignature(snapData);
        if (nextSig == lastTextSig_ && textSrv_) return;
        lastTextSig_ = nextSig;
        if (textSrv_) {
            textSrv_->Release();
            textSrv_ = nullptr;
        }

        static constexpr int kTexDim = 1024;
        BITMAPINFO bmpInfo{};
        bmpInfo.bmiHeader.biSize = sizeof(BITMAPINFOHEADER);
        bmpInfo.bmiHeader.biWidth = kTexDim;
        bmpInfo.bmiHeader.biHeight = -kTexDim;  // top-down DIB
        bmpInfo.bmiHeader.biPlanes = 1;
        bmpInfo.bmiHeader.biBitCount = 32;
        bmpInfo.bmiHeader.biCompression = BI_RGB;

        void* dibBits = nullptr;
        HDC memDc = CreateCompatibleDC(nullptr);
        if (!memDc) return;
        HBITMAP dibBmp = CreateDIBSection(memDc, &bmpInfo, DIB_RGB_COLORS, &dibBits, nullptr, 0);
        if (!dibBmp || !dibBits) {
            DeleteDC(memDc);
            return;
        }
        HGDIOBJ oldBmp = SelectObject(memDc, dibBmp);
        std::memset(dibBits, 0, static_cast<size_t>(kTexDim) * kTexDim * 4u);
        SetBkMode(memDc, TRANSPARENT);

        const std::wstring fontFace = Utf8ToWide("Segoe UI");
        HFONT titleFont = CreateFontW(38, 0, 0, 0, FW_BOLD, FALSE, FALSE, FALSE, DEFAULT_CHARSET,
                                      OUT_DEFAULT_PRECIS, CLIP_DEFAULT_PRECIS, ANTIALIASED_QUALITY,
                                      DEFAULT_PITCH | FF_SWISS, fontFace.c_str());
        HFONT subFont = CreateFontW(34, 0, 0, 0, FW_BOLD, FALSE, FALSE, FALSE, DEFAULT_CHARSET,
                                    OUT_DEFAULT_PRECIS, CLIP_DEFAULT_PRECIS, ANTIALIASED_QUALITY,
                                    DEFAULT_PITCH | FF_SWISS, fontFace.c_str());
        HFONT sectorFont = CreateFontW(42, 0, 0, 0, FW_BOLD, FALSE, FALSE, FALSE, DEFAULT_CHARSET,
                                       OUT_DEFAULT_PRECIS, CLIP_DEFAULT_PRECIS, ANTIALIASED_QUALITY,
                                       DEFAULT_PITCH | FF_SWISS, fontFace.c_str());
        HFONT hintFont = CreateFontW(40, 0, 0, 0, FW_SEMIBOLD, FALSE, FALSE, FALSE, DEFAULT_CHARSET,
                                     OUT_DEFAULT_PRECIS, CLIP_DEFAULT_PRECIS, ANTIALIASED_QUALITY,
                                     DEFAULT_PITCH | FF_SWISS, fontFace.c_str());

        auto drawLabelBox = [&](HFONT useFont, const std::string& utf8Text, int ctrX, int ctrY, int boxW, int boxH, COLORREF rgbCol, bool allowWrap) {
            const std::wstring wideTxt = Utf8ToWide(utf8Text);
            if (wideTxt.empty()) return;
            SelectObject(memDc, useFont);
            const UINT drawFlags = DT_CENTER | DT_NOPREFIX | (allowWrap ? DT_WORDBREAK : (DT_VCENTER | DT_SINGLELINE | DT_END_ELLIPSIS));
            for (int offX = -2; offX <= 2; offX += 2) {
                for (int offY = -2; offY <= 2; offY += 2) {
                    if (offX == 0 && offY == 0) continue;
                    RECT outRect{ctrX - boxW / 2 + offX, ctrY - boxH / 2 + offY, ctrX + boxW / 2 + offX, ctrY + boxH / 2 + offY};
                    SetTextColor(memDc, RGB(8, 14, 10));
                    DrawTextW(memDc, wideTxt.c_str(), -1, &outRect, drawFlags);
                }
            }
            RECT mainRect{ctrX - boxW / 2, ctrY - boxH / 2, ctrX + boxW / 2, ctrY + boxH / 2};
            SetTextColor(memDc, rgbCol);
            DrawTextW(memDc, wideTxt.c_str(), -1, &mainRect, drawFlags);
        };

        // Label colours follow the wheel accent (the character's colour): the accent mixed toward white
        auto tone = [&](float whiteMix) {
            auto chan = [&](float accentChan) { return static_cast<int>((accentChan + (1.0f - accentChan) * whiteMix) * 255.0f); };
            return RGB(chan(snapData.accent[0]), chan(snapData.accent[1]), chan(snapData.accent[2]));
        };
        const int halfDim = kTexDim / 2;
        // A centre title wider than the dial breaks onto a second line, like the VRChat menu, instead of ending in "...":
        // the block grows upward so the subtitle below keeps its place; more than two lines still end in "..."
        {
            static constexpr int kTitleWidth = 224;  // the same width measures and draws: text between two widths would be cut
            const std::wstring titleWide = Utf8ToWide(snapData.centerTitle);
            int titleLines = 1;
            int lineHeight = 48;
            if (!titleWide.empty()) {
                SelectObject(memDc, titleFont);
                RECT oneLine{0, 0, kTitleWidth, 0};
                const std::wstring sampleWide = Utf8ToWide("Ag");
                DrawTextW(memDc, sampleWide.c_str(), -1, &oneLine, DT_CALCRECT | DT_SINGLELINE | DT_NOPREFIX);
                RECT wrapped{0, 0, kTitleWidth, 0};
                DrawTextW(memDc, titleWide.c_str(), -1, &wrapped, DT_CALCRECT | DT_WORDBREAK | DT_CENTER | DT_NOPREFIX);
                lineHeight = (std::max)(1, static_cast<int>(oneLine.bottom));
                titleLines = (std::max)(1, static_cast<int>((wrapped.bottom + lineHeight / 2) / lineHeight));
            }
            if (titleLines == 2) {
                const int blockHeight = lineHeight * 2;
                drawLabelBox(titleFont, snapData.centerTitle, halfDim, halfDim - 2 - blockHeight / 2, kTitleWidth, blockHeight, tone(0.45f), true);
            } else {
                drawLabelBox(titleFont, snapData.centerTitle, halfDim, halfDim - 24, kTitleWidth, 48, tone(0.45f), false);
            }
        }
        drawLabelBox(subFont, snapData.centerSubtitle, halfDim, halfDim + 26, 204, 44,
                     snapData.hoveredSector < 0 ? tone(0.0f) : RGB(232, 242, 235), false);

        if (snapData.wheelMode == RadialWheelMode::MenuWheelMode) {
            // Mapped onto [-kTextSpan, +kTextSpan] where outerRad = 0.46 -> ~420px in 1024px texture
            const float labelRingPx = 304.0f;
            const float lblSectorDeg = 360.0f / static_cast<float>((std::max)(1, snapData.sectorCount));
            for (int secIdx = 0; secIdx < 8 && secIdx < snapData.sectorCount; ++secIdx) {
                const RadialSectorSnap& secInfo = snapData.sectors[secIdx];
                if (!secInfo.isPresent) continue;
                const float angRad = (static_cast<float>(secIdx) * lblSectorDeg) * (kPiVal / 180.0f);
                const int lblX = halfDim + static_cast<int>(std::sin(angRad) * labelRingPx);
                const int lblY = halfDim - static_cast<int>(std::cos(angRad) * labelRingPx) + (secInfo.hasIcon ? 62 : -20);
                const bool isHot = (secIdx == snapData.hoveredSector);
                const COLORREF textCol = isHot ? RGB(255, 255, 255) : (secInfo.isToggleOn ? tone(0.2f) : RGB(238, 246, 240));
                drawLabelBox(sectorFont, secInfo.labelText, lblX, lblY, 248, 88, textCol, true);
            }
        }
        // Button hints, two rows: the wheel and confirm/back keys, then the slow-motion switch with its state
        drawLabelBox(hintFont, "F7/M4: Wheel  |  Click/R2: OK  |  RMB/B: Back", halfDim, kTexDim - 84, kTexDim - 16, 54, tone(0.75f), false);
        drawLabelBox(hintFont, snapData.slowMotionHint, halfDim, kTexDim - 32, kTexDim - 16, 54, tone(0.75f), false);

        // Convert GDI premultiplied BGR0 (with black=0 transparent background) -> crisp RGBA8
        std::vector<uint8_t> rgbaBuf(static_cast<size_t>(kTexDim) * kTexDim * 4u, 0u);
        const uint8_t* srcBgra = static_cast<const uint8_t*>(dibBits);
        for (size_t pixIdx = 0u; pixIdx < static_cast<size_t>(kTexDim) * kTexDim; ++pixIdx) {
            const uint8_t bluVal = srcBgra[pixIdx * 4u + 0u];
            const uint8_t grnVal = srcBgra[pixIdx * 4u + 1u];
            const uint8_t redVal = srcBgra[pixIdx * 4u + 2u];
            const uint8_t maxChan = (std::max)(redVal, (std::max)(grnVal, bluVal));
            if (maxChan > 4u) {
                rgbaBuf[pixIdx * 4u + 0u] = redVal;
                rgbaBuf[pixIdx * 4u + 1u] = grnVal;
                rgbaBuf[pixIdx * 4u + 2u] = bluVal;
                rgbaBuf[pixIdx * 4u + 3u] = (maxChan < 48u) ? static_cast<uint8_t>(maxChan * 4u) : 255u;
            }
        }

        if (titleFont) DeleteObject(titleFont);
        if (subFont) DeleteObject(subFont);
        if (sectorFont) DeleteObject(sectorFont);
        if (hintFont) DeleteObject(hintFont);
        SelectObject(memDc, oldBmp);
        DeleteObject(dibBmp);
        DeleteDC(memDc);

        D3D11_TEXTURE2D_DESC texDesc{};
        texDesc.Width = static_cast<UINT>(kTexDim);
        texDesc.Height = static_cast<UINT>(kTexDim);
        texDesc.MipLevels = 1u;
        texDesc.ArraySize = 1u;
        texDesc.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
        texDesc.SampleDesc.Count = 1u;
        texDesc.Usage = D3D11_USAGE_IMMUTABLE;
        texDesc.BindFlags = D3D11_BIND_SHADER_RESOURCE;
        D3D11_SUBRESOURCE_DATA initData{rgbaBuf.data(), static_cast<UINT>(kTexDim * 4), 0u};
        ID3D11Texture2D* tex2d = nullptr;
        if (SUCCEEDED(d3dDev->CreateTexture2D(&texDesc, &initData, &tex2d)) && tex2d) {
            D3D11_SHADER_RESOURCE_VIEW_DESC srvDesc{};
            srvDesc.Format = texDesc.Format;
            srvDesc.ViewDimension = D3D11_SRV_DIMENSION_TEXTURE2D;
            srvDesc.Texture2D.MipLevels = 1u;
            d3dDev->CreateShaderResourceView(tex2d, &srvDesc, &textSrv_);
            tex2d->Release();
        }
    }

    static void PushQuad(
        std::vector<RadialOverlayVert>& outVerts,
        float xMin, float yMin, float xMax, float yMax,
        float uvLeft, float uvTop, float uvRight, float uvBot,
        float colR, float colG, float colB, float colA
    ) {
        if (outVerts.size() + 6u > kMaxOverlayVerts) return;
        RadialOverlayVert topLeft{xMin, yMax, uvLeft, uvTop, colR, colG, colB, colA};
        RadialOverlayVert topRight{xMax, yMax, uvRight, uvTop, colR, colG, colB, colA};
        RadialOverlayVert botLeft{xMin, yMin, uvLeft, uvBot, colR, colG, colB, colA};
        RadialOverlayVert botRight{xMax, yMin, uvRight, uvBot, colR, colG, colB, colA};
        outVerts.push_back(topLeft);
        outVerts.push_back(topRight);
        outVerts.push_back(botLeft);
        outVerts.push_back(topRight);
        outVerts.push_back(botRight);
        outVerts.push_back(botLeft);
    }

    static void PushRingArc(
        std::vector<RadialOverlayVert>& outVerts,
        float centerNdcX,
        float centerNdcY,
        float aspectRatio,
        float innerRad,
        float outerRad,
        float startDeg,
        float endDeg,
        int segCount,
        float colR, float colG, float colB, float colA
    ) {
        const float stepDeg = (endDeg - startDeg) / static_cast<float>(segCount);
        for (int segIdx = 0; segIdx < segCount; ++segIdx) {
            if (outVerts.size() + 6u > kMaxOverlayVerts) return;
            const float angA = (startDeg + stepDeg * static_cast<float>(segIdx)) * (kPiVal / 180.0f);
            const float angB = (startDeg + stepDeg * static_cast<float>(segIdx + 1)) * (kPiVal / 180.0f);
            const float dirAx = std::sin(angA) / aspectRatio;
            const float dirAy = std::cos(angA);
            const float dirBx = std::sin(angB) / aspectRatio;
            const float dirBy = std::cos(angB);

            RadialOverlayVert inA{centerNdcX + dirAx * innerRad, centerNdcY + dirAy * innerRad, 0.0f, 0.0f, colR, colG, colB, colA};
            RadialOverlayVert outA{centerNdcX + dirAx * outerRad, centerNdcY + dirAy * outerRad, 0.0f, 0.0f, colR, colG, colB, colA};
            RadialOverlayVert inB{centerNdcX + dirBx * innerRad, centerNdcY + dirBy * innerRad, 0.0f, 0.0f, colR, colG, colB, colA};
            RadialOverlayVert outB{centerNdcX + dirBx * outerRad, centerNdcY + dirBy * outerRad, 0.0f, 0.0f, colR, colG, colB, colA};
            outVerts.push_back(inA);
            outVerts.push_back(outA);
            outVerts.push_back(inB);
            outVerts.push_back(outA);
            outVerts.push_back(outB);
            outVerts.push_back(inB);
        }
    }

    void FlushBatch(ID3D11DeviceContext* immCtx, const std::vector<RadialOverlayVert>& verts, bool useIconTex) {
        if (verts.empty()) return;
        D3D11_MAPPED_SUBRESOURCE mappedVb{};
        if (SUCCEEDED(immCtx->Map(vertBuf_, 0, D3D11_MAP_WRITE_DISCARD, 0, &mappedVb))) {
            std::memcpy(mappedVb.pData, verts.data(), verts.size() * sizeof(RadialOverlayVert));
            immCtx->Unmap(vertBuf_, 0);
        }
        D3D11_MAPPED_SUBRESOURCE mappedCb{};
        if (SUCCEEDED(immCtx->Map(modeCb_, 0, D3D11_MAP_WRITE_DISCARD, 0, &mappedCb))) {
            RadialOverlayCb cbVal{useIconTex ? 1.0f : 0.0f, 0.0f, 0.0f, 0.0f};
            std::memcpy(mappedCb.pData, &cbVal, sizeof(cbVal));
            immCtx->Unmap(modeCb_, 0);
        }
        immCtx->Draw(static_cast<UINT>(verts.size()), 0u);
    }

    void DrawOverlayPasses(
        ID3D11DeviceContext* immCtx,
        ID3D11RenderTargetView* backRtv,
        float viewW,
        float viewH,
        float aspectRatio,
        const RadialRenderSnapshot& snapData
    ) {
        // Save current D3D11 state cleanly
        ID3D11RenderTargetView* prevRtvs[8] = {};
        ID3D11DepthStencilView* prevDsv = nullptr;
        immCtx->OMGetRenderTargets(8, prevRtvs, &prevDsv);
        ID3D11BlendState* prevBlend = nullptr;
        float prevBlendFactor[4] = {};
        UINT prevSampleMask = 0xFFFFFFFFu;
        immCtx->OMGetBlendState(&prevBlend, prevBlendFactor, &prevSampleMask);
        ID3D11DepthStencilState* prevDepth = nullptr;
        UINT prevStencilRef = 0u;
        immCtx->OMGetDepthStencilState(&prevDepth, &prevStencilRef);
        ID3D11RasterizerState* prevRast = nullptr;
        immCtx->RSGetState(&prevRast);
        UINT prevVpCount = 1u;
        D3D11_VIEWPORT prevVp{};
        immCtx->RSGetViewports(&prevVpCount, &prevVp);
        ID3D11InputLayout* prevLayout = nullptr;
        immCtx->IAGetInputLayout(&prevLayout);
        D3D11_PRIMITIVE_TOPOLOGY prevTopo = D3D11_PRIMITIVE_TOPOLOGY_UNDEFINED;
        immCtx->IAGetPrimitiveTopology(&prevTopo);
        ID3D11Buffer* prevVb = nullptr;
        UINT prevStride = 0u;
        UINT prevOffset = 0u;
        immCtx->IAGetVertexBuffers(0, 1, &prevVb, &prevStride, &prevOffset);
        ID3D11VertexShader* prevVs = nullptr;
        ID3D11PixelShader* prevPs = nullptr;
        immCtx->VSGetShader(&prevVs, nullptr, nullptr);
        immCtx->PSGetShader(&prevPs, nullptr, nullptr);
        ID3D11Buffer* prevPsCb = nullptr;
        immCtx->PSGetConstantBuffers(0, 1, &prevPsCb);
        ID3D11ShaderResourceView* prevSrv = nullptr;
        immCtx->PSGetShaderResources(0, 1, &prevSrv);
        ID3D11SamplerState* prevSamp = nullptr;
        immCtx->PSGetSamplers(0, 1, &prevSamp);

        // Bind radial overlay pipeline
        D3D11_VIEWPORT fullVp{0.0f, 0.0f, viewW, viewH, 0.0f, 1.0f};
        immCtx->RSSetViewports(1, &fullVp);
        immCtx->OMSetRenderTargets(1, &backRtv, nullptr);
        const float zeroFactor[4] = {};
        immCtx->OMSetBlendState(alphaBlend_, zeroFactor, 0xFFFFFFFFu);
        immCtx->OMSetDepthStencilState(noDepth_, 0u);
        immCtx->RSSetState(noCullRast_);
        immCtx->IASetInputLayout(inputLayout_);
        immCtx->IASetPrimitiveTopology(D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
        const UINT vertStride = sizeof(RadialOverlayVert);
        const UINT zeroOff = 0u;
        immCtx->IASetVertexBuffers(0, 1, &vertBuf_, &vertStride, &zeroOff);
        immCtx->VSSetShader(vertShader_, nullptr, 0u);
        immCtx->PSSetShader(pixShader_, nullptr, 0u);
        immCtx->PSSetConstantBuffers(0, 1, &modeCb_);
        immCtx->PSSetShaderResources(0, 1, &iconSrv_);
        immCtx->PSSetSamplers(0, 1, &linearSamp_);

        // Pass 1: Geometry (Weapon Wheel green wash + 8 sectors + center disc + puppet ring + cursor)
        std::vector<RadialOverlayVert> geomVerts;
        geomVerts.reserve(2048u);

        // The wheel colours come from one accent (the character's colour, green by default)
        const float* acc = snapData.accent;
        const float bgR = 0.025f + acc[0] * 0.065f, bgG = 0.025f + acc[1] * 0.065f, bgB = 0.025f + acc[2] * 0.065f;
        // Subtle GTA V Weapon Wheel tint across screen
        const float tintAlp = 0.14f * snapData.greenStrength;
        if (tintAlp > 0.005f) {
            PushQuad(geomVerts, -1.0f, -1.0f, 1.0f, 1.0f, 0.0f, 0.0f, 1.0f, 1.0f, acc[0] * 0.24f, acc[1] * 0.24f, acc[2] * 0.24f, tintAlp);
        }

        // Compact VRChat-style bottom-left placement (leaves center/right 65% clear for the avatar!)
        const float wheelCtrX = -0.58f;
        const float wheelCtrY = -0.34f;
        const float innerRad = 0.155f;
        const float outerRad = 0.46f;
        const float textSpanY = 0.56f;
        const float textSpanX = textSpanY / aspectRatio;

        if (snapData.wheelMode == RadialWheelMode::MenuWheelMode) {
            // Dynamic wheel: only the live sectors exist and they share the full circle (no empty slots)
            const float sectorDeg = 360.0f / static_cast<float>((std::max)(1, snapData.sectorCount));
            const float halfSpanDeg = (std::max)(2.0f, sectorDeg * 0.5f - 1.5f);
            for (int secIdx = 0; secIdx < 8 && secIdx < snapData.sectorCount; ++secIdx) {
                const float startDeg = static_cast<float>(secIdx) * sectorDeg - halfSpanDeg;
                const float endDeg = static_cast<float>(secIdx) * sectorDeg + halfSpanDeg;
                const int arcSegs = (std::max)(10, static_cast<int>(sectorDeg / 4.5f));
                const bool isHot = (secIdx == snapData.hoveredSector);
                const RadialSectorSnap& secInfo = snapData.sectors[secIdx];
                if (isHot) {
                    PushRingArc(geomVerts, wheelCtrX, wheelCtrY, aspectRatio, innerRad, outerRad, startDeg, endDeg, arcSegs, acc[0] * 0.72f, acc[1] * 0.72f, acc[2] * 0.72f, 0.80f);
                    PushRingArc(geomVerts, wheelCtrX, wheelCtrY, aspectRatio, outerRad, outerRad + 0.018f, startDeg, endDeg, arcSegs, acc[0], acc[1], acc[2], 0.96f);
                } else {
                    PushRingArc(geomVerts, wheelCtrX, wheelCtrY, aspectRatio, innerRad, outerRad, startDeg, endDeg, arcSegs, bgR, bgG, bgB, 0.78f);
                }
                if (secInfo.isToggleOn) {
                    PushRingArc(geomVerts, wheelCtrX, wheelCtrY, aspectRatio, innerRad - 0.010f, innerRad + 0.014f, startDeg, endDeg, arcSegs, acc[0] * 0.96f, acc[1] * 0.96f, acc[2] * 0.96f, 0.96f);
                }
            }
            // Center Back/Close hub
            const bool hubHot = (snapData.hoveredSector < 0);
            PushRingArc(geomVerts, wheelCtrX, wheelCtrY, aspectRatio, 0.0f, innerRad - 0.014f, 0.0f, 360.0f, 28,
                        hubHot ? acc[0] * 0.34f : bgR * 0.8f, hubHot ? acc[1] * 0.34f : bgG * 0.8f, hubHot ? acc[2] * 0.34f : bgB * 0.8f, 0.86f);
            PushRingArc(geomVerts, wheelCtrX, wheelCtrY, aspectRatio, innerRad - 0.019f, innerRad - 0.009f, 0.0f, 360.0f, 28,
                        acc[0] * 0.88f, acc[1] * 0.88f, acc[2] * 0.88f, hubHot ? 0.96f : 0.55f);
        } else if (snapData.wheelMode == RadialWheelMode::RadialPuppetMode) {
            PushRingArc(geomVerts, wheelCtrX, wheelCtrY, aspectRatio, innerRad, outerRad, 0.0f, 360.0f, 48, bgR, bgG, bgB, 0.78f);
            const float fillDeg = (std::max)(2.0f, snapData.puppetValue * 360.0f);
            PushRingArc(geomVerts, wheelCtrX, wheelCtrY, aspectRatio, innerRad + 0.014f, outerRad - 0.014f, 0.0f, fillDeg, 48, acc[0] * 0.84f, acc[1] * 0.84f, acc[2] * 0.84f, 0.88f);
            PushRingArc(geomVerts, wheelCtrX, wheelCtrY, aspectRatio, 0.0f, innerRad - 0.008f, 0.0f, 360.0f, 28, bgR * 0.8f, bgG * 0.8f, bgB * 0.8f, 0.88f);
        } else {
            PushRingArc(geomVerts, wheelCtrX, wheelCtrY, aspectRatio, 0.0f, outerRad, 0.0f, 360.0f, 48, bgR, bgG, bgB, 0.80f);
            PushRingArc(geomVerts, wheelCtrX, wheelCtrY, aspectRatio, outerRad - 0.012f, outerRad + 0.008f, 0.0f, 360.0f, 48, acc[0] * 0.9f, acc[1] * 0.9f, acc[2] * 0.9f, 0.90f);
        }

        // Draw a sleek pointer reticle only in puppet modes or when deflected past the center hub
        const float curMag = std::sqrt(snapData.cursorNormX * snapData.cursorNormX + snapData.cursorNormY * snapData.cursorNormY);
        if (snapData.wheelMode != RadialWheelMode::MenuWheelMode || curMag >= 0.24f) {
            const float ptrScale = (snapData.wheelMode == RadialWheelMode::MenuWheelMode) ? 0.17f : 0.36f;
            const float dotX = wheelCtrX + (snapData.cursorNormX * ptrScale) / aspectRatio;
            const float dotY = wheelCtrY - snapData.cursorNormY * ptrScale;
            const float dotRadX = 0.010f / aspectRatio;
            const float dotRadY = 0.010f;
            PushQuad(geomVerts, dotX - dotRadX, dotY - dotRadY, dotX + dotRadX, dotY + dotRadY,
                     0.0f, 0.0f, 1.0f, 1.0f, 0.5f + acc[0] * 0.5f, 0.5f + acc[1] * 0.5f, 0.5f + acc[2] * 0.5f, 0.95f);
        }

        FlushBatch(immCtx, geomVerts, false);

        // Pass 2: Menu Icon Sprites from `animator_icons.png`
        if (iconSrv_ && snapData.wheelMode == RadialWheelMode::MenuWheelMode) {
            std::vector<RadialOverlayVert> iconVerts;
            iconVerts.reserve(48u);
            const float iconRingRad = 0.312f;
            const float halfIconH = 0.044f;
            const float halfIconW = halfIconH / aspectRatio;
            const float iconSectorDeg = 360.0f / static_cast<float>((std::max)(1, snapData.sectorCount));
            for (int secIdx = 0; secIdx < 8 && secIdx < snapData.sectorCount; ++secIdx) {
                const RadialSectorSnap& secInfo = snapData.sectors[secIdx];
                if (!secInfo.isPresent || !secInfo.hasIcon) continue;
                const float angRad = (static_cast<float>(secIdx) * iconSectorDeg) * (kPiVal / 180.0f);
                const float iconCx = wheelCtrX + (std::sin(angRad) * iconRingRad) / aspectRatio;
                const float iconCy = wheelCtrY + std::cos(angRad) * iconRingRad + 0.044f;
                PushQuad(
                    iconVerts,
                    iconCx - halfIconW, iconCy - halfIconH, iconCx + halfIconW, iconCy + halfIconH,
                    secInfo.iconUv[0], secInfo.iconUv[1], secInfo.iconUv[2], secInfo.iconUv[3],
                    1.0f, 1.0f, 1.0f, 0.96f
                );
            }
            FlushBatch(immCtx, iconVerts, true);
        }

        // Pass 3: Crisp Large UTF-8 GDI Label Texture mapped tightly over the bottom-left wheel
        if (textSrv_) {
            immCtx->PSSetShaderResources(0, 1, &textSrv_);
            std::vector<RadialOverlayVert> textVerts;
            PushQuad(textVerts, wheelCtrX - textSpanX, wheelCtrY - textSpanY, wheelCtrX + textSpanX, wheelCtrY + textSpanY,
                     0.0f, 0.0f, 1.0f, 1.0f, 1.0f, 1.0f, 1.0f, 1.0f);
            FlushBatch(immCtx, textVerts, true);
        }

        // Restore D3D11 pipeline state completely
        immCtx->OMSetRenderTargets(8, prevRtvs, prevDsv);
        immCtx->OMSetBlendState(prevBlend, prevBlendFactor, prevSampleMask);
        immCtx->OMSetDepthStencilState(prevDepth, prevStencilRef);
        immCtx->RSSetState(prevRast);
        if (prevVpCount > 0u) immCtx->RSSetViewports(prevVpCount, &prevVp);
        immCtx->IASetInputLayout(prevLayout);
        immCtx->IASetPrimitiveTopology(prevTopo);
        immCtx->IASetVertexBuffers(0, 1, &prevVb, &prevStride, &prevOffset);
        immCtx->VSSetShader(prevVs, nullptr, 0u);
        immCtx->PSSetShader(prevPs, nullptr, 0u);
        immCtx->PSSetConstantBuffers(0, 1, &prevPsCb);
        immCtx->PSSetShaderResources(0, 1, &prevSrv);
        immCtx->PSSetSamplers(0, 1, &prevSamp);

        for (UINT idx = 0u; idx < 8u; ++idx) if (prevRtvs[idx]) prevRtvs[idx]->Release();
        if (prevDsv) prevDsv->Release();
        if (prevBlend) prevBlend->Release();
        if (prevDepth) prevDepth->Release();
        if (prevRast) prevRast->Release();
        if (prevLayout) prevLayout->Release();
        if (prevVb) prevVb->Release();
        if (prevVs) prevVs->Release();
        if (prevPs) prevPs->Release();
        if (prevPsCb) prevPsCb->Release();
        if (prevSrv) prevSrv->Release();
        if (prevSamp) prevSamp->Release();
    }

    ID3D11Device* boundDevice_ = nullptr;
    ID3D11VertexShader* vertShader_ = nullptr;
    ID3D11PixelShader* pixShader_ = nullptr;
    ID3D11InputLayout* inputLayout_ = nullptr;
    ID3D11Buffer* vertBuf_ = nullptr;
    ID3D11Buffer* modeCb_ = nullptr;
    ID3D11BlendState* alphaBlend_ = nullptr;
    ID3D11DepthStencilState* noDepth_ = nullptr;
    ID3D11RasterizerState* noCullRast_ = nullptr;
    ID3D11SamplerState* linearSamp_ = nullptr;
    ID3D11ShaderResourceView* iconSrv_ = nullptr;
    std::string loadedAtlasPath_;
    ID3D11ShaderResourceView* textSrv_ = nullptr;
    std::string lastTextSig_;
};

}  // namespace gtav_vtoon
