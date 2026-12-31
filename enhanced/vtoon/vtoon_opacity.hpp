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
    bool alphaLightTransfer{true};   // like the Legacy and docs/VTOON.md; every parity measurement was made with it on
    bool xferDebug{false};
    bool deferredOverlay{true};
    float deferredGain{1.f};         // scales the sun of the overlay; all the parity tuning was done at 1.00
    bool outline{true};
    float outlinePx{1.5f};
    float outlineDepth{0.04f};
    UINT deferredPass{1u};
    bool defCbProbe{false};
    bool dumpNative{false};
    bool tagDebug{false};
    bool outlineDistance{true}; // lilToon width in metres, thinner with distance; outline_px is then the cap (x2)
    float outlineScale{1.f};    // multiplies the lilToon width in distance mode
    float rainWetness{1.f};     // 0 = nothing gets wet, 1 = as wet as the game says, up to 1.5
    float flatLight{1.f};       // 1 = ambient and occlusion from one direction per view (lilToon), 0 = from each pixel's normal like the game
    UINT furMode{1u};           // lilToon Fur: 0 off, 1 on; 2..7 are probes (2: the geometry shader emits nothing, 3: the fins are drawn with a pixel shader that discards at once, 4: every read of the cut runs, then the pixel is discarded, 5: no cut, a constant G-buffer write, 6: like 1 without the fins' share of the mask, 7: like 1 without the ped fade in the fins, 8: like 1 but the fins' mask shader does not run the fur function)
    UINT alphaProbe{0u};        // translucent pass probe (F10): 0 off, 1 unlit albedo, 2 alpha forced to 1, 3 raw texel alpha as grey, 4 no opacity compensation, 5 the sun shadow as grey
    bool translucentSunShadow{true};  // the sun shadow of the game's cascades on the translucent pass, as in the Legacy (vtoon_sunshadow_gen9.hlsli); 0 lights it with the sun, the old behaviour
    UINT overlayProbe{0u};      // overlay probe (F10): 0 off, 1 unlit albedo, 2 the LUT mask panel, 3 the shadow panel, 4 the feature panel, 5 no MatCap, 6 no rim light, 7 neither, 8 no main MatCap only, 9 no 2nd MatCap only, 10 LUT mask blue zero, 11 bits 0..2 of the material slot as red, green, blue, 12 bit 3 of the slot as white, 13 the angle between the normal and the camera as grey (1.0 = 45 degrees), 14 angle between the native ray and the rebuilt one (1.0 = 5 degrees), 15 no sun shadow, 16 no natural occlusion
    float skinHueRestore{0.5f}; // how much of the colour ratios of the shading the skin and the face get back (vtoon_deferred.hlsl), multiplied by the setting of each avatar (Karin: 0); 1 = as calibrated against the Unity, lower = paler; bits 16..23 of unityHair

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
        GetPrivateProfileStringW(L"Global",L"alpha_boost",L"1",buffer,256,ini.c_str());
        wchar_t gainBuf[256]{};
        GetPrivateProfileStringW(L"Global",L"deferred_gain",L"1",gainBuf,256,ini.c_str());
        wchar_t outPxBuf[256]{};
        GetPrivateProfileStringW(L"Global",L"outline_px",L"1.5",outPxBuf,256,ini.c_str());
        wchar_t outDepthBuf[256]{};
        GetPrivateProfileStringW(L"Global",L"outline_depth",L"0.04",outDepthBuf,256,ini.c_str());
        wchar_t outScaleBuf[256]{};
        GetPrivateProfileStringW(L"Global",L"outline_scale",L"1",outScaleBuf,256,ini.c_str());
        wchar_t rainBuf[256]{};
        GetPrivateProfileStringW(L"Global",L"rain_wetness",L"1",rainBuf,256,ini.c_str());
        wchar_t flatBuf[256]{};
        GetPrivateProfileStringW(L"Global",L"flat_light",L"1",flatBuf,256,ini.c_str());
        wchar_t skinBuf[256]{};
        GetPrivateProfileStringW(L"Global",L"skin_hue_restore",L"0.5",skinBuf,256,ini.c_str());
        const int rawBump = GetPrivateProfileIntW(L"Global",L"bump_mode",3,ini.c_str());
        const UINT clampedBump = (rawBump >= 0 && rawBump <= 3) ? static_cast<UINT>(rawBump) : 3u;
        const int rawDefPass = GetPrivateProfileIntW(L"Global", L"deferred_pass", 1, ini.c_str());
        const UINT clampedDefPass = (rawDefPass >= 0 && rawDefPass <= 2) ? static_cast<UINT>(rawDefPass) : 1u;
        return {ParseBoost(buffer),
                GetPrivateProfileIntW(L"Global",L"hair_unity_alpha",1,ini.c_str()) != 0,
                GetPrivateProfileIntW(L"Global",L"hair_zwrite",1,ini.c_str()) != 0,
                clampedBump,
                GetPrivateProfileIntW(L"Global",L"alpha_light_transfer",1,ini.c_str()) != 0,
                GetPrivateProfileIntW(L"Global",L"xfer_debug",0,ini.c_str()) != 0,
                GetPrivateProfileIntW(L"Global",L"deferred_overlay",1,ini.c_str()) != 0,
                ParseFloat(gainBuf, 1.f, 0.05f, 4.0f),
                GetPrivateProfileIntW(L"Global",L"outline",1,ini.c_str()) != 0,
                ParseFloat(outPxBuf, 1.5f, 0.5f, 6.0f),
                ParseFloat(outDepthBuf, 0.04f, 0.005f, 0.5f),
                clampedDefPass,
                GetPrivateProfileIntW(L"Global", L"def_cb_probe", 0, ini.c_str()) != 0,
                GetPrivateProfileIntW(L"Global", L"dump_native", 0, ini.c_str()) != 0,
                GetPrivateProfileIntW(L"Global", L"view_debug", 0, ini.c_str()) != 0,
                GetPrivateProfileIntW(L"Global", L"outline_distance", 1, ini.c_str()) != 0,
                ParseClamped(outScaleBuf, 1.f, 0.1f, 10.f),
                ParseClamped(rainBuf, 1.f, 0.f, 1.5f),
                ParseClamped(flatBuf, 1.f, 0.f, 1.f),
                UINT(std::clamp(static_cast<int>(GetPrivateProfileIntW(L"Global", L"fur", 1, ini.c_str())), 0, 8)),
                UINT(std::clamp(static_cast<int>(GetPrivateProfileIntW(L"Global", L"alpha_probe", 0, ini.c_str())), 0, 5)),
                GetPrivateProfileIntW(L"Global", L"translucent_sun_shadow", 1, ini.c_str()) != 0,
                UINT(std::clamp(static_cast<int>(GetPrivateProfileIntW(L"Global", L"overlay_probe", 0, ini.c_str())), 0, 31)),  // 5 bits (bits 24..28 of unityHair): 17 is the grey ramp
                ParseClamped(skinBuf, 0.5f, 0.f, 1.f)};  // the last field of the struct: it is initialised by position
    }
};
} // namespace vtoon_gen9
