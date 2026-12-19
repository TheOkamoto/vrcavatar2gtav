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

    static float ParseBoost(const wchar_t* text) {
        wchar_t* end{};
        const float value = std::wcstof(text,&end);
        if (end == text) return 1.f;
        while (std::iswspace(*end)) ++end;
        return (!*end || *end == L';' || *end == L'#') &&
               std::isfinite(value) && value >= 0.f ? value : 1.f;
    }
    static Opacity Load(const std::wstring& ini) {
        wchar_t buffer[64]{};
        const DWORD len = GetPrivateProfileStringW(L"Global",L"alpha_boost",L"1",buffer,64,ini.c_str());
        return {len < 63 ? ParseBoost(buffer) : 1.f,
                GetPrivateProfileIntW(L"Global",L"hair_unity_alpha",1,ini.c_str()) != 0,
                GetPrivateProfileIntW(L"Global",L"hair_zwrite",1,ini.c_str()) != 0};
    }
};
} // namespace vtoon_gen9
