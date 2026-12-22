#pragma once
#include <windows.h>
#include <cmath>
#include <cwchar>
#include <cwctype>
#include <string>

namespace vtoon_gen9 {
// Read once on the worker thread. Neither the render thread nor the ASI
// ever opens a file in another GTA installation.
struct Opacity {
    float boost{1.f};
    bool unityHair{true};
    bool writeHair{true};
    UINT bumpMode{3u};
    bool alphaLightTransfer{false};
    bool xferDebug{false};
    bool deferredOverlay{true};
    float deferredGain{0.55f};
    bool outline{true};
    float outlinePx{1.5f};
    float outlineDepth{0.04f};
    UINT deferredPass{2u};
    bool defCbProbe{false};
    bool dumpNative{false};
    bool tagDebug{false};
    bool outlineDistance{true}; // lilToon width in metres, thinner with distance; outline_px is then the cap (x2)
    float outlineScale{1.f};    // multiplies the lilToon width in distance mode
    float rainWetness{1.f};     // 0 = nothing gets wet, 1 = as wet as the game says, up to 1.5

    static float ParseBoost(const wchar_t* text) {
        wchar_t* end{};
        const float value = std::wcstof(text,&end);
        if (end == text) return 1.f;
        while (std::iswspace(*end)) ++end;
        return (!*end || *end == L';' || *end == L'#') &&
               std::isfinite(value) && value >= 0.f ? value : 1.f;
    }
    static float ParseFloat(const wchar_t* text, float fallback, float minVal, float maxVal) {
        wchar_t* end{};
        const float value = std::wcstof(text, &end);
        if (end == text) return fallback;
        while (std::iswspace(*end)) ++end;
        if (*end && *end != L';' && *end != L'#') return fallback;
        if (!std::isfinite(value) || value < minVal || value > maxVal) return fallback;
        return value;
    }
    // An out-of-range value is brought to the nearest limit instead of silently becoming the default (the Legacy takes any value).
    static float ParseClamped(const wchar_t* text, float fallback, float minVal, float maxVal) {
        wchar_t* end{};
        const float value = std::wcstof(text, &end);
        if (end == text) return fallback;
        while (std::iswspace(*end)) ++end;
        if (*end && *end != L';' && *end != L'#') return fallback;
        if (!std::isfinite(value)) return fallback;
        return value < minVal ? minVal : (value > maxVal ? maxVal : value);
    }
    static Opacity Load(const std::wstring& ini) {
        wchar_t buffer[256]{};
        const DWORD len = GetPrivateProfileStringW(L"Global",L"alpha_boost",L"1",buffer,256,ini.c_str());
        wchar_t gainBuf[256]{};
        const DWORD gainLen = GetPrivateProfileStringW(L"Global",L"deferred_gain",L"0.55",gainBuf,256,ini.c_str());
        wchar_t outPxBuf[256]{};
        const DWORD outPxLen = GetPrivateProfileStringW(L"Global",L"outline_px",L"1.5",outPxBuf,256,ini.c_str());
        wchar_t outDepthBuf[256]{};
        const DWORD outDepthLen = GetPrivateProfileStringW(L"Global",L"outline_depth",L"0.04",outDepthBuf,256,ini.c_str());
        wchar_t outScaleBuf[256]{};
        const DWORD outScaleLen = GetPrivateProfileStringW(L"Global",L"outline_scale",L"1",outScaleBuf,256,ini.c_str());
        wchar_t rainBuf[256]{};
        const DWORD rainLen = GetPrivateProfileStringW(L"Global",L"rain_wetness",L"1",rainBuf,256,ini.c_str());
        const int rawBump = GetPrivateProfileIntW(L"Global",L"bump_mode",3,ini.c_str());
        const UINT clampedBump = (rawBump >= 0 && rawBump <= 3) ? static_cast<UINT>(rawBump) : 3u;
        const int rawDefPass = GetPrivateProfileIntW(L"Global", L"deferred_pass", 1, ini.c_str());
        const UINT clampedDefPass = (rawDefPass >= 0 && rawDefPass <= 2) ? static_cast<UINT>(rawDefPass) : 1u;
        return {len < 255 ? ParseBoost(buffer) : 1.f,
                GetPrivateProfileIntW(L"Global",L"hair_unity_alpha",1,ini.c_str()) != 0,
                GetPrivateProfileIntW(L"Global",L"hair_zwrite",1,ini.c_str()) != 0,
                clampedBump,
                GetPrivateProfileIntW(L"Global",L"alpha_light_transfer",0,ini.c_str()) != 0,
                GetPrivateProfileIntW(L"Global",L"xfer_debug",0,ini.c_str()) != 0,
                GetPrivateProfileIntW(L"Global",L"deferred_overlay",1,ini.c_str()) != 0,
                gainLen < 255 ? ParseFloat(gainBuf, 0.55f, 0.05f, 4.0f) : 0.55f,
                GetPrivateProfileIntW(L"Global",L"outline",1,ini.c_str()) != 0,
                outPxLen < 255 ? ParseFloat(outPxBuf, 1.5f, 0.5f, 6.0f) : 1.5f,
                outDepthLen < 255 ? ParseFloat(outDepthBuf, 0.04f, 0.005f, 0.5f) : 0.04f,
                clampedDefPass,
                GetPrivateProfileIntW(L"Global", L"def_cb_probe", 0, ini.c_str()) != 0,
                GetPrivateProfileIntW(L"Global", L"dump_native", 0, ini.c_str()) != 0,
                GetPrivateProfileIntW(L"Global", L"view_debug", 0, ini.c_str()) != 0,
                GetPrivateProfileIntW(L"Global", L"outline_distance", 1, ini.c_str()) != 0,
                outScaleLen < 255 ? ParseClamped(outScaleBuf, 1.f, 0.1f, 10.f) : 1.f,
                rainLen < 255 ? ParseClamped(rainBuf, 1.f, 0.f, 1.5f) : 1.f};
    }
};
} // namespace vtoon_gen9
