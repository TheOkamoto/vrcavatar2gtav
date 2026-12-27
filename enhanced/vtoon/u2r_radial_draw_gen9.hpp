#pragma once
// The radial wheel of the expression menu, what is drawn (M3 of the parity plan). The logic of the menu is the Legacy's (VToonRadialMenu, u2r_radial_menu.hpp) and gives a
// RadialRenderSnapshot; the Legacy draws it with D3D11 (u2r_radial_overlay.hpp), the Enhanced with D3D12 (u2r_radial_overlay_gen9.hpp). This file is the part of the drawing
// that needs no GPU: the triangles of the three passes (the wheel, the icons, the text quad), the text as a picture (GDI, the same layout as the Legacy) and the icon atlas
// as a picture (WIC). Copied from the Legacy file, not shared with it: the Enhanced does not depend on the Legacy code to draw.
#include <windows.h>
#include <wincodec.h>

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <string>
#include <vector>

#include "../../scripts/vtoon_asi/u2r/u2r_radial_menu.hpp"

namespace u2r_radial12 {

using gtav_vtoon::RadialRenderSnapshot;
using gtav_vtoon::RadialSectorSnap;
using gtav_vtoon::RadialWheelMode;

struct Vertex {
    float posX = 0.0f, posY = 0.0f;  // normalised device coordinates
    float texU = 0.0f, texV = 0.0f;
    float colR = 1.0f, colG = 1.0f, colB = 1.0f, colA = 1.0f;
};
static_assert(sizeof(Vertex) == 32, "the input layout of the shader is 2 + 2 + 4 floats");

constexpr size_t kMaxVertices = 8192;  // per frame, all passes together (as the Legacy: a wheel is about 1500)
constexpr int kTextureSize = 1024;     // the text picture is square: the wheel and its labels live inside it
constexpr float kPi = 3.14159265f;

// The three passes of one frame. `geometry` is plain colour, `icons` samples the atlas, `text` samples the text picture.
struct Batches {
    std::vector<Vertex> geometry, icons, text;
    size_t Total() const { return geometry.size() + icons.size() + text.size(); }
};

struct Image {
    int width = 0, height = 0;
    std::vector<uint8_t> rgba;  // straight alpha, rows top to bottom
    bool Empty() const { return width <= 0 || height <= 0 || rgba.size() < static_cast<size_t>(width) * static_cast<size_t>(height) * 4u; }
};

// The place of the wheel on the screen, in the units of the shader (the Legacy's: bottom left, leaves the right two thirds to the avatar).
struct Layout {
    float centerX = -0.58f, centerY = -0.34f;
    float innerRadius = 0.155f, outerRadius = 0.46f;
    float textSpanY = 0.56f;
};

inline void PushQuad(std::vector<Vertex>& out, float xMin, float yMin, float xMax, float yMax, float uvLeft, float uvTop, float uvRight, float uvBottom, float red, float green,
                     float blue, float alpha) {
    if (out.size() + 6u > kMaxVertices) return;
    const Vertex topLeft{xMin, yMax, uvLeft, uvTop, red, green, blue, alpha};
    const Vertex topRight{xMax, yMax, uvRight, uvTop, red, green, blue, alpha};
    const Vertex bottomLeft{xMin, yMin, uvLeft, uvBottom, red, green, blue, alpha};
    const Vertex bottomRight{xMax, yMin, uvRight, uvBottom, red, green, blue, alpha};
    out.insert(out.end(), {topLeft, topRight, bottomLeft, topRight, bottomRight, bottomLeft});
}

// A ring segment between two radii and two angles (degrees clockwise from the top), split into `segments` quads; `aspect` keeps the wheel round on a wide screen.
inline void PushRingArc(std::vector<Vertex>& out, float centerX, float centerY, float aspect, float innerRadius, float outerRadius, float startDegrees, float endDegrees,
                        int segments, float red, float green, float blue, float alpha) {
    const float step = (endDegrees - startDegrees) / static_cast<float>(segments);
    for (int segment = 0; segment < segments; ++segment) {
        if (out.size() + 6u > kMaxVertices) return;
        const float angleA = (startDegrees + step * static_cast<float>(segment)) * (kPi / 180.0f);
        const float angleB = (startDegrees + step * static_cast<float>(segment + 1)) * (kPi / 180.0f);
        const float dirAx = std::sin(angleA) / aspect, dirAy = std::cos(angleA);
        const float dirBx = std::sin(angleB) / aspect, dirBy = std::cos(angleB);
        const Vertex innerA{centerX + dirAx * innerRadius, centerY + dirAy * innerRadius, 0.0f, 0.0f, red, green, blue, alpha};
        const Vertex outerA{centerX + dirAx * outerRadius, centerY + dirAy * outerRadius, 0.0f, 0.0f, red, green, blue, alpha};
        const Vertex innerB{centerX + dirBx * innerRadius, centerY + dirBy * innerRadius, 0.0f, 0.0f, red, green, blue, alpha};
        const Vertex outerB{centerX + dirBx * outerRadius, centerY + dirBy * outerRadius, 0.0f, 0.0f, red, green, blue, alpha};
        out.insert(out.end(), {innerA, outerA, innerB, outerA, outerB, innerB});
    }
}

// The triangles of a frame, as the Legacy overlay builds them (the same numbers: this is the wheel the users know). Nothing is drawn when the wheel is not visible.
inline void BuildBatches(const RadialRenderSnapshot& snapshot, float aspect, Batches& out, const Layout& layout = Layout{}) {
    out.geometry.clear();
    out.icons.clear();
    out.text.clear();
    if (!snapshot.isVisible || aspect <= 0.0f) return;
    out.geometry.reserve(2048u);
    const float* accent = snapshot.accent;
    const float backR = 0.025f + accent[0] * 0.065f, backG = 0.025f + accent[1] * 0.065f, backB = 0.025f + accent[2] * 0.065f;
    const float tintAlpha = 0.14f * snapshot.greenStrength;  // a faint wash over the whole screen, like the weapon wheel of the game
    if (tintAlpha > 0.005f) PushQuad(out.geometry, -1.0f, -1.0f, 1.0f, 1.0f, 0.0f, 0.0f, 1.0f, 1.0f, accent[0] * 0.24f, accent[1] * 0.24f, accent[2] * 0.24f, tintAlpha);
    const float centerX = layout.centerX, centerY = layout.centerY, innerRadius = layout.innerRadius, outerRadius = layout.outerRadius;
    const float textSpanY = layout.textSpanY, textSpanX = textSpanY / aspect;
    std::vector<Vertex>& geometry = out.geometry;
    if (snapshot.wheelMode == RadialWheelMode::MenuWheelMode) {
        // only the live sectors exist and they share the whole circle: no empty slots
        const float sectorDegrees = 360.0f / static_cast<float>((std::max)(1, snapshot.sectorCount));
        const float halfSpan = (std::max)(2.0f, sectorDegrees * 0.5f - 1.5f);
        for (int sector = 0; sector < 8 && sector < snapshot.sectorCount; ++sector) {
            const float start = static_cast<float>(sector) * sectorDegrees - halfSpan, end = static_cast<float>(sector) * sectorDegrees + halfSpan;
            const int arcSegments = (std::max)(10, static_cast<int>(sectorDegrees / 4.5f));
            const bool hot = sector == snapshot.hoveredSector;
            const RadialSectorSnap& info = snapshot.sectors[sector];
            if (hot) {
                PushRingArc(geometry, centerX, centerY, aspect, innerRadius, outerRadius, start, end, arcSegments, accent[0] * 0.72f, accent[1] * 0.72f, accent[2] * 0.72f, 0.80f);
                PushRingArc(geometry, centerX, centerY, aspect, outerRadius, outerRadius + 0.018f, start, end, arcSegments, accent[0], accent[1], accent[2], 0.96f);
            } else {
                PushRingArc(geometry, centerX, centerY, aspect, innerRadius, outerRadius, start, end, arcSegments, backR, backG, backB, 0.78f);
            }
            if (info.isToggleOn)
                PushRingArc(geometry, centerX, centerY, aspect, innerRadius - 0.010f, innerRadius + 0.014f, start, end, arcSegments, accent[0] * 0.96f, accent[1] * 0.96f, accent[2] * 0.96f, 0.96f);
        }
        // the hub in the middle is Back / Close
        const bool hubHot = snapshot.hoveredSector < 0;
        PushRingArc(geometry, centerX, centerY, aspect, 0.0f, innerRadius - 0.014f, 0.0f, 360.0f, 28, hubHot ? accent[0] * 0.34f : backR * 0.8f, hubHot ? accent[1] * 0.34f : backG * 0.8f,
                    hubHot ? accent[2] * 0.34f : backB * 0.8f, 0.86f);
        PushRingArc(geometry, centerX, centerY, aspect, innerRadius - 0.019f, innerRadius - 0.009f, 0.0f, 360.0f, 28, accent[0] * 0.88f, accent[1] * 0.88f, accent[2] * 0.88f, hubHot ? 0.96f : 0.55f);
    } else if (snapshot.wheelMode == RadialWheelMode::RadialPuppetMode) {
        PushRingArc(geometry, centerX, centerY, aspect, innerRadius, outerRadius, 0.0f, 360.0f, 48, backR, backG, backB, 0.78f);
        const float fillDegrees = (std::max)(2.0f, snapshot.puppetValue * 360.0f);
        PushRingArc(geometry, centerX, centerY, aspect, innerRadius + 0.014f, outerRadius - 0.014f, 0.0f, fillDegrees, 48, accent[0] * 0.84f, accent[1] * 0.84f, accent[2] * 0.84f, 0.88f);
        PushRingArc(geometry, centerX, centerY, aspect, 0.0f, innerRadius - 0.008f, 0.0f, 360.0f, 28, backR * 0.8f, backG * 0.8f, backB * 0.8f, 0.88f);
    } else {
        PushRingArc(geometry, centerX, centerY, aspect, 0.0f, outerRadius, 0.0f, 360.0f, 48, backR, backG, backB, 0.80f);
        PushRingArc(geometry, centerX, centerY, aspect, outerRadius - 0.012f, outerRadius + 0.008f, 0.0f, 360.0f, 48, accent[0] * 0.9f, accent[1] * 0.9f, accent[2] * 0.9f, 0.90f);
    }
    // the pointer: only in the puppets, or when the cursor leaves the hub of the menu
    const float magnitude = std::sqrt(snapshot.cursorNormX * snapshot.cursorNormX + snapshot.cursorNormY * snapshot.cursorNormY);
    if (snapshot.wheelMode != RadialWheelMode::MenuWheelMode || magnitude >= 0.24f) {
        const float pointerScale = snapshot.wheelMode == RadialWheelMode::MenuWheelMode ? 0.17f : 0.36f;
        const float dotX = centerX + (snapshot.cursorNormX * pointerScale) / aspect, dotY = centerY - snapshot.cursorNormY * pointerScale;
        const float radiusX = 0.010f / aspect, radiusY = 0.010f;
        PushQuad(geometry, dotX - radiusX, dotY - radiusY, dotX + radiusX, dotY + radiusY, 0.0f, 0.0f, 1.0f, 1.0f, 0.5f + accent[0] * 0.5f, 0.5f + accent[1] * 0.5f, 0.5f + accent[2] * 0.5f, 0.95f);
    }
    // the icons of the sectors, from the atlas
    if (snapshot.wheelMode == RadialWheelMode::MenuWheelMode) {
        const float ringRadius = 0.312f, halfHeight = 0.044f, halfWidth = halfHeight / aspect;
        const float sectorDegrees = 360.0f / static_cast<float>((std::max)(1, snapshot.sectorCount));
        for (int sector = 0; sector < 8 && sector < snapshot.sectorCount; ++sector) {
            const RadialSectorSnap& info = snapshot.sectors[sector];
            if (!info.isPresent || !info.hasIcon) continue;
            const float angle = (static_cast<float>(sector) * sectorDegrees) * (kPi / 180.0f);
            const float iconX = centerX + (std::sin(angle) * ringRadius) / aspect, iconY = centerY + std::cos(angle) * ringRadius + 0.044f;
            PushQuad(out.icons, iconX - halfWidth, iconY - halfHeight, iconX + halfWidth, iconY + halfHeight, info.iconUv[0], info.iconUv[1], info.iconUv[2], info.iconUv[3], 1.0f, 1.0f, 1.0f, 0.96f);
        }
    }
    // the text picture, laid over the wheel
    PushQuad(out.text, centerX - textSpanX, centerY - textSpanY, centerX + textSpanX, centerY + textSpanY, 0.0f, 0.0f, 1.0f, 1.0f, 1.0f, 1.0f, 1.0f, 1.0f);
}

// A text that changes only when this changes: the picture is drawn again then, not every frame.
inline std::string TextSignature(const RadialRenderSnapshot& snapshot) {
    std::string signature = std::to_string(static_cast<int>(snapshot.wheelMode)) + "|" + std::to_string(snapshot.hoveredSector) + "|" + std::to_string(snapshot.sectorCount) + "|" +
                            snapshot.centerTitle + "|" + snapshot.centerSubtitle + "|" + snapshot.slowMotionHint + "|" + std::to_string(static_cast<int>(snapshot.accent[0] * 255.0f)) + "," +
                            std::to_string(static_cast<int>(snapshot.accent[1] * 255.0f)) + "," + std::to_string(static_cast<int>(snapshot.accent[2] * 255.0f)) + "|";
    for (int sector = 0; sector < 8; ++sector) {
        signature += snapshot.sectors[sector].labelText;
        signature += snapshot.sectors[sector].isToggleOn ? ":1|" : ":0|";
    }
    return signature;
}

inline std::wstring Utf8ToWide(const std::string& text) {
    if (text.empty()) return std::wstring();
    const int needed = MultiByteToWideChar(CP_UTF8, 0, text.c_str(), -1, nullptr, 0);
    if (needed <= 1) return std::wstring();
    std::wstring wide(static_cast<size_t>(needed - 1), wchar_t(0));
    MultiByteToWideChar(CP_UTF8, 0, text.c_str(), -1, &wide[0], needed);
    return wide;
}

// The labels, the title and the button hints as a square RGBA picture with a dark outline, in the layout of the Legacy (Japanese, Portuguese and English text through GDI).
// Runs on a worker thread, never on the thread that presents.
inline Image RasterizeLabels(const RadialRenderSnapshot& snapshot) {
    Image image;
    BITMAPINFO bitmapInfo{};
    bitmapInfo.bmiHeader.biSize = sizeof(BITMAPINFOHEADER);
    bitmapInfo.bmiHeader.biWidth = kTextureSize;
    bitmapInfo.bmiHeader.biHeight = -kTextureSize;  // top-down
    bitmapInfo.bmiHeader.biPlanes = 1;
    bitmapInfo.bmiHeader.biBitCount = 32;
    bitmapInfo.bmiHeader.biCompression = BI_RGB;
    void* bits = nullptr;
    HDC memoryDc = CreateCompatibleDC(nullptr);
    if (!memoryDc) return image;
    HBITMAP bitmap = CreateDIBSection(memoryDc, &bitmapInfo, DIB_RGB_COLORS, &bits, nullptr, 0);
    if (!bitmap || !bits) {
        DeleteDC(memoryDc);
        return image;
    }
    HGDIOBJ oldBitmap = SelectObject(memoryDc, bitmap);
    std::memset(bits, 0, static_cast<size_t>(kTextureSize) * kTextureSize * 4u);
    SetBkMode(memoryDc, TRANSPARENT);
    const std::wstring face = Utf8ToWide("Segoe UI");
    const auto makeFont = [&](int height, int weight) {
        return CreateFontW(height, 0, 0, 0, weight, FALSE, FALSE, FALSE, DEFAULT_CHARSET, OUT_DEFAULT_PRECIS, CLIP_DEFAULT_PRECIS, ANTIALIASED_QUALITY, DEFAULT_PITCH | FF_SWISS, face.c_str());
    };
    HFONT titleFont = makeFont(38, FW_BOLD), subtitleFont = makeFont(34, FW_BOLD), sectorFont = makeFont(42, FW_BOLD), hintFont = makeFont(40, FW_SEMIBOLD);
    const auto drawLabel = [&](HFONT font, const std::string& utf8, int centerX, int centerY, int boxWidth, int boxHeight, COLORREF color, bool wrap) {
        const std::wstring wide = Utf8ToWide(utf8);
        if (wide.empty()) return;
        SelectObject(memoryDc, font);
        const UINT flags = DT_CENTER | DT_NOPREFIX | (wrap ? DT_WORDBREAK : (DT_VCENTER | DT_SINGLELINE | DT_END_ELLIPSIS));
        for (int offsetX = -2; offsetX <= 2; offsetX += 2) {
            for (int offsetY = -2; offsetY <= 2; offsetY += 2) {
                if (offsetX == 0 && offsetY == 0) continue;
                RECT outline{centerX - boxWidth / 2 + offsetX, centerY - boxHeight / 2 + offsetY, centerX + boxWidth / 2 + offsetX, centerY + boxHeight / 2 + offsetY};
                SetTextColor(memoryDc, RGB(8, 14, 10));
                DrawTextW(memoryDc, wide.c_str(), -1, &outline, flags);
            }
        }
        RECT main{centerX - boxWidth / 2, centerY - boxHeight / 2, centerX + boxWidth / 2, centerY + boxHeight / 2};
        SetTextColor(memoryDc, color);
        DrawTextW(memoryDc, wide.c_str(), -1, &main, flags);
    };
    // the colours follow the accent of the wheel (the colour of the character), mixed toward white
    const auto tone = [&](float whiteMix) {
        const auto channel = [&](float accent) { return static_cast<int>((accent + (1.0f - accent) * whiteMix) * 255.0f); };
        return RGB(channel(snapshot.accent[0]), channel(snapshot.accent[1]), channel(snapshot.accent[2]));
    };
    const int half = kTextureSize / 2;
    {
        // a title wider than the dial breaks onto a second line instead of ending in "...": the block grows upward and the subtitle keeps its place
        constexpr int kTitleWidth = 224;
        const std::wstring titleWide = Utf8ToWide(snapshot.centerTitle);
        int titleLines = 1, lineHeight = 48;
        if (!titleWide.empty()) {
            SelectObject(memoryDc, titleFont);
            RECT oneLine{0, 0, kTitleWidth, 0};
            const std::wstring sample = Utf8ToWide("Ag");
            DrawTextW(memoryDc, sample.c_str(), -1, &oneLine, DT_CALCRECT | DT_SINGLELINE | DT_NOPREFIX);
            RECT wrapped{0, 0, kTitleWidth, 0};
            DrawTextW(memoryDc, titleWide.c_str(), -1, &wrapped, DT_CALCRECT | DT_WORDBREAK | DT_CENTER | DT_NOPREFIX);
            lineHeight = (std::max)(1, static_cast<int>(oneLine.bottom));
            titleLines = (std::max)(1, static_cast<int>((wrapped.bottom + lineHeight / 2) / lineHeight));
        }
        if (titleLines == 2) {
            const int blockHeight = lineHeight * 2;
            drawLabel(titleFont, snapshot.centerTitle, half, half - 2 - blockHeight / 2, kTitleWidth, blockHeight, tone(0.45f), true);
        } else {
            drawLabel(titleFont, snapshot.centerTitle, half, half - 24, kTitleWidth, 48, tone(0.45f), false);
        }
    }
    drawLabel(subtitleFont, snapshot.centerSubtitle, half, half + 26, 204, 44, snapshot.hoveredSector < 0 ? tone(0.0f) : RGB(232, 242, 235), false);
    if (snapshot.wheelMode == RadialWheelMode::MenuWheelMode) {
        const float labelRing = 304.0f;
        const float sectorDegrees = 360.0f / static_cast<float>((std::max)(1, snapshot.sectorCount));
        for (int sector = 0; sector < 8 && sector < snapshot.sectorCount; ++sector) {
            const RadialSectorSnap& info = snapshot.sectors[sector];
            if (!info.isPresent) continue;
            const float angle = (static_cast<float>(sector) * sectorDegrees) * (kPi / 180.0f);
            const int labelX = half + static_cast<int>(std::sin(angle) * labelRing);
            const int labelY = half - static_cast<int>(std::cos(angle) * labelRing) + (info.hasIcon ? 62 : -20);
            const bool hot = sector == snapshot.hoveredSector;
            drawLabel(sectorFont, info.labelText, labelX, labelY, 248, 88, hot ? RGB(255, 255, 255) : (info.isToggleOn ? tone(0.2f) : RGB(238, 246, 240)), true);
        }
    }
    drawLabel(hintFont, "F7/M4: Wheel  |  Click/R2: OK  |  RMB/B: Back", half, kTextureSize - 84, kTextureSize - 16, 54, tone(0.75f), false);
    drawLabel(hintFont, snapshot.slowMotionHint, half, kTextureSize - 32, kTextureSize - 16, 54, tone(0.75f), false);
    GdiFlush();  // the bitmap was written by GDI: its pixels are read only after the batch is done
    // GDI draws on black: the brightest channel is the alpha, as the Legacy does it
    image.width = image.height = kTextureSize;
    image.rgba.assign(static_cast<size_t>(kTextureSize) * kTextureSize * 4u, 0u);
    const uint8_t* source = static_cast<const uint8_t*>(bits);
    for (size_t pixel = 0; pixel < static_cast<size_t>(kTextureSize) * kTextureSize; ++pixel) {
        const uint8_t blue = source[pixel * 4u + 0u], green = source[pixel * 4u + 1u], red = source[pixel * 4u + 2u];
        const uint8_t strongest = (std::max)(red, (std::max)(green, blue));
        if (strongest > 4u) {
            image.rgba[pixel * 4u + 0u] = red;
            image.rgba[pixel * 4u + 1u] = green;
            image.rgba[pixel * 4u + 2u] = blue;
            image.rgba[pixel * 4u + 3u] = strongest < 48u ? static_cast<uint8_t>(strongest * 4u) : 255u;
        }
    }
    SelectObject(memoryDc, GetStockObject(DEFAULT_GUI_FONT));  // a font that is still selected cannot be deleted
    for (HFONT font : {titleFont, subtitleFont, sectorFont, hintFont})
        if (font) DeleteObject(font);
    SelectObject(memoryDc, oldBitmap);
    DeleteObject(bitmap);
    DeleteDC(memoryDc);
    return image;
}

// A PNG file as straight RGBA (the icon atlas of the pack, `animator_icons.png`). Needs COM on the calling thread; never called on the game's threads.
inline Image LoadPng(const std::string& utf8Path) {
    Image image;
    const std::wstring path = Utf8ToWide(utf8Path);
    if (path.empty()) return image;
    IWICImagingFactory* factory = nullptr;
    if (FAILED(CoCreateInstance(CLSID_WICImagingFactory, nullptr, CLSCTX_INPROC_SERVER, IID_PPV_ARGS(&factory))) || !factory) return image;
    IWICBitmapDecoder* decoder = nullptr;
    IWICBitmapFrameDecode* frame = nullptr;
    IWICFormatConverter* converter = nullptr;
    if (SUCCEEDED(factory->CreateDecoderFromFilename(path.c_str(), nullptr, GENERIC_READ, WICDecodeMetadataCacheOnDemand, &decoder)) && decoder && SUCCEEDED(decoder->GetFrame(0, &frame)) && frame &&
        SUCCEEDED(factory->CreateFormatConverter(&converter)) && converter &&
        SUCCEEDED(converter->Initialize(frame, GUID_WICPixelFormat32bppRGBA, WICBitmapDitherTypeNone, nullptr, 0.0, WICBitmapPaletteTypeCustom))) {
        UINT width = 0, height = 0;
        converter->GetSize(&width, &height);
        if (width > 0 && height > 0 && width <= 8192 && height <= 8192) {
            image.rgba.resize(static_cast<size_t>(width) * height * 4u);
            if (SUCCEEDED(converter->CopyPixels(nullptr, width * 4u, static_cast<UINT>(image.rgba.size()), image.rgba.data()))) {
                image.width = static_cast<int>(width);
                image.height = static_cast<int>(height);
            } else {
                image.rgba.clear();
            }
        }
    }
    if (converter) converter->Release();
    if (frame) frame->Release();
    if (decoder) decoder->Release();
    factory->Release();
    return image;
}

}  // namespace u2r_radial12
