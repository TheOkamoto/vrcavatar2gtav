#pragma once
// M1 of research/paridade_legacy_enhanced_rc3.md: the Legacy's common runtime hosted in the Enhanced plugin.
// The animator (parameters, layers, state machines, blend trees, the VRChat state behaviours, the VANI curves) is code with no graphics API: it
// compiled headless for the conversion already (vtoon_animator.cpp), and here it runs in the game, as a ScriptHookV script that ticks it once
// per frame. This first slice is "headless": it evaluates the layers of the avatar bundle in animator_profiles/<ped>/ and logs what they do;
// nothing is applied to the ped yet (the vertices are M2, the pose and the menu come after).
// Off unless VToonTrace.ini says `u2r_host = 1`: a script thread that calls natives can end the game on a hash the Enhanced build lacks, so the
// natives of the runtime are checked one slice at a time.
#include <windows.h>

#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <string>

#include "../../scripts/vtoon_asi/u2r/u2r_animator_runtime.hpp"

namespace vtoon_u2r_host {

using ScriptRegisterFn = void (*)(HMODULE, void (*)());
using ScriptWaitFn = void (*)(DWORD);

inline HMODULE g_self{};
inline ScriptWaitFn g_wait{};
inline std::wstring g_logPath;
inline gtav_vtoon::VToonNativeInvoker g_natives;

inline void Log(const char* format, ...) {
    FILE* file = nullptr;
    if (_wfopen_s(&file, g_logPath.c_str(), L"a") != 0 || !file) return;
    SYSTEMTIME now;
    GetLocalTime(&now);
    std::fprintf(file, "[%02d:%02d:%02d.%03d] ", now.wHour, now.wMinute, now.wSecond, now.wMilliseconds);
    va_list args;
    va_start(args, format);
    std::vfprintf(file, format, args);
    va_end(args);
    std::fputc('\n', file);
    std::fclose(file);
}

// One line that says what the evaluated blendshapes are doing: how many there are, how many are off their default, and the strongest few.
inline std::string DescribeShapes(const gtav_vtoon::U2RShapeValues& values) {
    size_t moved = 0;
    std::string strongest;
    float bestOne = 0.0f, bestTwo = 0.0f;
    std::string nameOne, nameTwo;
    for (const auto& entry : values) {
        const float weight = entry.second.sum;
        if (weight == 0.0f) continue;
        ++moved;
        const float magnitude = weight < 0.0f ? -weight : weight;
        if (magnitude > bestOne) { bestTwo = bestOne; nameTwo = nameOne; bestOne = magnitude; nameOne = entry.first; }
        else if (magnitude > bestTwo) { bestTwo = magnitude; nameTwo = entry.first; }
    }
    char text[256];
    std::snprintf(text, sizeof(text), "shapes=%zu moved=%zu top=%s(%.1f) %s(%.1f)", values.size(), moved,
                  nameOne.c_str(), bestOne, nameTwo.c_str(), bestTwo);
    return text;
}

inline void ScriptMain() {
    auto& runtime = gtav_vtoon::VToonAnimatorRuntime::Instance();
    runtime.Initialize(g_self);
    Log("u2r host: animator runtime started, profiles scanned");
    ULONGLONG last = GetTickCount64(), lastLog = 0;
    std::string lastSummary, lastShapes;
    for (;;) {
        const ULONGLONG now = GetTickCount64();
        float seconds = static_cast<float>(now - last) * 0.001f;
        last = now;
        if (seconds > 0.25f) seconds = 1.0f / 60.0f;
        runtime.Tick(g_natives, seconds);
        if (now - lastLog >= 1000) {  // at most once a second, and only when it changed
            lastLog = now;
            const std::string summary = runtime.DescribeStateSummary();
            if (summary != lastSummary) { Log("%s", summary.c_str()); lastSummary = summary; }
            if (runtime.IsLoaded()) {
                std::string pedName;
                gtav_vtoon::U2RShapeValues values;
                runtime.CopyShapeValues(pedName, values);
                const std::string shapes = DescribeShapes(values);
                if (shapes != lastShapes) { Log("%s %s", pedName.c_str(), shapes.c_str()); lastShapes = shapes; }
            }
        }
        g_wait(0);
    }
}

// Called from the plugin's thread once ScriptHookV is loaded. False when the script API is not there.
inline bool Register(HMODULE shv, HMODULE self, const std::wstring& logPath) {
    if (!shv) return false;
    auto registerScript = reinterpret_cast<ScriptRegisterFn>(GetProcAddress(shv, "?scriptRegister@@YAXPEAUHINSTANCE__@@P6AXXZ@Z"));
    g_wait = reinterpret_cast<ScriptWaitFn>(GetProcAddress(shv, "?scriptWait@@YAXK@Z"));
    if (!registerScript || !g_wait || !g_natives.Bind(shv)) return false;
    g_self = self;
    g_logPath = logPath;
    Sleep(1000);  // let ScriptHookV finish its own start-up before registering, as the test ASI does
    registerScript(self, ScriptMain);
    return true;
}

}  // namespace vtoon_u2r_host
