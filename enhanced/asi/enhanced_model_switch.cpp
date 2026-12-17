// EnhancedModelSwitch.asi - one automatic ped switch per ASI load.
// GTA V Enhanced, x64. Resolve ScriptHookV dynamically, with no SDK or game files.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cwchar>
#include <type_traits>

namespace {
// Unknown native hashes can terminate the game. Keep this list closed.
enum class Native : uint64_t {
    PlayerId          = 0x4F8644AF03D0E0D6ull,
    PlayerPedId       = 0xD80958FC74E988A6ull,
    SetPlayerModel    = 0x00A1CADD00108836ull,
    RequestModel      = 0x963D27A58DF860ACull,
    HasModelLoaded    = 0x98A4EB5D89A0C952ull,
    ReleaseModel      = 0xE532F5D78798DAABull,
    DefaultComponents = 0x45EEE61580806D63ull,
};

struct ShvApi {
    void (*scriptRegister)(HMODULE, void (*)());
    void (*scriptUnregister)(HMODULE);
    void (*scriptWait)(DWORD);
    void (*nativeInit)(uint64_t);
    void (*nativePush64)(uint64_t);
    uint64_t* (*nativeCall)();

    bool Bind() {
        HMODULE dll = GetModuleHandleW(L"ScriptHookV.dll");
        if (!dll) return false;
        auto bind = [dll](auto& fn, const char* decorated, const char* plain) {
            auto proc = GetProcAddress(dll, decorated);
            if (!proc) proc = GetProcAddress(dll, plain);
            fn = reinterpret_cast<std::remove_reference_t<decltype(fn)>>(proc);
        };
        bind(scriptRegister, "?scriptRegister@@YAXPEAUHINSTANCE__@@P6AXXZ@Z", "scriptRegister");
        bind(scriptUnregister, "?scriptUnregister@@YAXPEAUHINSTANCE__@@@Z", "scriptUnregister");
        bind(scriptWait, "?scriptWait@@YAXK@Z", "scriptWait");
        bind(nativeInit, "?nativeInit@@YAX_K@Z", "nativeInit");
        bind(nativePush64, "?nativePush64@@YAX_K@Z", "nativePush64");
        bind(nativeCall, "?nativeCall@@YAPEA_KXZ", "nativeCall");
        return scriptRegister && scriptWait && nativeInit && nativePush64 && nativeCall;
    }
};

ShvApi shv{};
bool registered = false;
bool started = false;
wchar_t iniPath[MAX_PATH], logPath[MAX_PATH];

bool SetPaths(HMODULE self) {
    DWORD len = GetModuleFileNameW(self, iniPath, MAX_PATH);
    if (!len || len >= MAX_PATH) return false;
    wchar_t* slash = wcsrchr(iniPath, L'\\');
    if (!slash) return false;
    slash[1] = 0;
    if (wcslen(iniPath) + _countof(L"EnhancedModelSwitch.ini") > MAX_PATH) return false;
    wcscpy_s(logPath, iniPath);
    wcscat_s(logPath, L"EnhancedModelSwitch.log");
    wcscat_s(iniPath, L"EnhancedModelSwitch.ini");
    return true;
}

template<class... Args>
void Log(const char* format, Args... args) {
    FILE* file = nullptr;
    if (_wfopen_s(&file, logPath, L"a") != 0) return;
    SYSTEMTIME t;
    GetLocalTime(&t);
    fprintf(file, "[%04d-%02d-%02d %02d:%02d:%02d.%03d] ",
            t.wYear, t.wMonth, t.wDay, t.wHour, t.wMinute, t.wSecond, t.wMilliseconds);
    fprintf(file, format, args...);
    fputc('\n', file);
    fclose(file);
}

constexpr uint32_t JoaatLower(const wchar_t* name) {
    uint32_t h = 0;
    for (; *name; ++name) {
        wchar_t c = *name;
        if (c > 127) return 0;
        h += (c >= 'A' && c <= 'Z') ? c + ('a' - 'A') : c;
        h += h << 10;
        h ^= h >> 6;
    }
    h += h << 3;
    h ^= h >> 11;
    return h + (h << 15);
}
static_assert(JoaatLower(L"PLAYER_TWO") == 0x9B810FA2u);

// Trim inline INI comments as well as whitespace. Reject truncated values.
template<size_t N>
bool ReadValue(const wchar_t* key, wchar_t (&value)[N]) {
    if (GetPrivateProfileStringW(L"switch", key, L"", value, N, iniPath) == N - 1)
        return false;
    value[wcscspn(value, L";")] = 0;
    const wchar_t* first = value + wcsspn(value, L" \t");
    size_t n = wcslen(first);
    while (n && (first[n - 1] == L' ' || first[n - 1] == L'\t')) --n;
    wmemmove(value, first, n);
    value[n] = 0;
    return true;
}

bool ParseNumber(const wchar_t* s, int base, uint32_t& result) {
    if (!*s || *s == L'-' || *s == L'+') return false;
    wchar_t* end;
    auto number = wcstoull(s, &end, base);
    if (*end || number > UINT32_MAX) return false;
    result = static_cast<uint32_t>(number);
    return true;
}

template<class... Args>
uint64_t* Call(Native id, Args... args) {
    shv.nativeInit(static_cast<uint64_t>(id));
    (shv.nativePush64(args), ...);
    return shv.nativeCall();
}

bool WaitForModel(uint32_t hash) {
    const ULONGLONG start = GetTickCount64();
    Log("HAS_MODEL_LOADED polling (10000 ms timeout)");
    while (GetTickCount64() - start < 10000) {
        auto result = Call(Native::HasModelLoaded, hash);
        if (!result) {
            Log("Failed: no HAS_MODEL_LOADED result");
            return false;
        }
        if (static_cast<uint32_t>(*result)) {
            Log("HAS_MODEL_LOADED true");
            return true;
        }
        shv.scriptWait(0);
    }
    Log("Timeout: model 0x%08X did not load in 10000 ms", hash);
    return false;
}

void SwitchOnce() {
    wchar_t model[256], delay[256];
    uint32_t hash = 0, ms = 20000;
    if (!ReadValue(L"model", model) || !model[0]) {
        Log("Skipped: missing INI or missing, empty or oversized model");
        return;
    }
    if (model[0] == L'0' && (model[1] == L'x' || model[1] == L'X'))
        ParseNumber(model, 16, hash);
    else
        hash = JoaatLower(model);
    if (!hash || !ReadValue(L"delay_ms", delay) || (*delay && !ParseNumber(delay, 10, ms))) {
        Log("Skipped: invalid model or delay_ms");
        return;
    }

    Log("model=%ls hash=0x%08X delay_ms=%u", model, hash, ms);
    if (ms) shv.scriptWait(ms);
    Log("PLAYER_ID");
    auto result = Call(Native::PlayerId);
    if (!result) {
        Log("Failed: no PLAYER_ID result");
        return;
    }
    // Player index zero is valid. Copy it before the next native call.
    const uint32_t player = static_cast<uint32_t>(*result);
    Log("REQUEST_MODEL 0x%08X (player=%u)", hash, player);
    Call(Native::RequestModel, hash);
    bool success = false;
    if (WaitForModel(hash)) {
        Log("SET_PLAYER_MODEL %u 0x%08X", player, hash);
        Call(Native::SetPlayerModel, player, hash);
        Log("PLAYER_PED_ID");
        result = Call(Native::PlayerPedId);
        const uint32_t ped = result ? static_cast<uint32_t>(*result) : 0;
        if (ped) {
            Log("SET_PED_DEFAULT_COMPONENT_VARIATION %u", ped);
            Call(Native::DefaultComponents, ped);
            success = true;
        } else {
            Log("Failed: no ped after SET_PLAYER_MODEL");
        }
    }
    Log("SET_MODEL_AS_NO_LONGER_NEEDED 0x%08X", hash);
    Call(Native::ReleaseModel, hash);
    if (success) Log("Success: switch sequence completed");
}

void ScriptMain() {
    if (!started) {
        started = true;
        Log("ScriptMain started");
        SwitchOnce();
        Log("Idle");
    }
    for (;;) shv.scriptWait(1000);
}
} // namespace

BOOL APIENTRY DllMain(HMODULE self, DWORD reason, LPVOID) {
    if (reason == DLL_PROCESS_ATTACH) {
        if (!SetPaths(self)) return FALSE;
        if (!shv.Bind()) {
            Log("Skipped: missing ScriptHookV.dll or incomplete script/native table");
            return TRUE;
        }
        shv.scriptRegister(self, ScriptMain);
        registered = true;
        Log("ScriptMain registered");
    } else if (reason == DLL_PROCESS_DETACH && registered && shv.scriptUnregister) {
        shv.scriptUnregister(self);
    }
    return TRUE;
}
