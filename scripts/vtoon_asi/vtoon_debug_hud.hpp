#pragma once
/*
 * vtoon_debug_hud.hpp
 * ===================
 * On-screen panel listing the VToon test switches of GTAVVToon.ini, so every in-game screenshot shows
 * which settings it was taken with. Values that differ from the defaults are drawn in yellow.
 * Drawn with the game's own text natives from a ScriptHookV script; without ScriptHookV (or one of its
 * exports) nothing is registered and nothing is drawn.
 * INI: [Global] debug_hud=1 shows the panel at start (default 0). F11 shows or hides it in game;
 * F10 reloads the INI, and a changed debug_hud value there takes over again.
 */

#include <windows.h>

#include <cstdint>
#include <cstdio>
#include <cstring>

namespace gtav_vtoon {

struct VToonDebugHudInfo {
    bool showHud = false;
    int debugMode = 0;
    bool hairZWrite = true;
    bool hairUnityAlpha = true;
    bool alphaLightTransfer = true;
};

class VToonDebugHud {
public:
    using FnInfoSource = VToonDebugHudInfo (*)();

    static VToonDebugHud& Instance() {
        static VToonDebugHud hudInst;
        return hudInst;
    }

    // Registers the drawing script with ScriptHookV; false when any export is missing (panel stays off)
    bool Register(HMODULE ownModule, HMODULE shvModule, FnInfoSource infoSource) {
        if (registered_ || !ownModule || !shvModule || !infoSource) return registered_;
        scriptRegister_ = reinterpret_cast<FnScriptRegister>(GetProcAddress(shvModule, "?scriptRegister@@YAXPEAUHINSTANCE__@@P6AXXZ@Z"));
        scriptUnregister_ = reinterpret_cast<FnScriptUnregister>(GetProcAddress(shvModule, "?scriptUnregister@@YAXPEAUHINSTANCE__@@@Z"));
        scriptWait_ = reinterpret_cast<FnScriptWait>(GetProcAddress(shvModule, "?scriptWait@@YAXK@Z"));
        nativeInit_ = reinterpret_cast<FnNativeInit>(GetProcAddress(shvModule, "?nativeInit@@YAX_K@Z"));
        nativePush_ = reinterpret_cast<FnNativePush>(GetProcAddress(shvModule, "?nativePush64@@YAX_K@Z"));
        nativeCall_ = reinterpret_cast<FnNativeCall>(GetProcAddress(shvModule, "?nativeCall@@YAPEA_KXZ"));
        if (!scriptRegister_ || !scriptWait_ || !nativeInit_ || !nativePush_ || !nativeCall_) return false;
        infoSource_ = infoSource;
        ownModule_ = ownModule;
        scriptRegister_(ownModule, &ScriptMain);
        registered_ = true;
        return true;
    }

    void Unregister() {
        if (registered_ && scriptUnregister_) scriptUnregister_(ownModule_);
        registered_ = false;
    }

private:
    using FnScriptRegister = void (*)(HMODULE, void (*)());
    using FnScriptUnregister = void (*)(HMODULE);
    using FnScriptWait = void (*)(DWORD);
    using FnNativeInit = void (*)(uint64_t);
    using FnNativePush = void (*)(uint64_t);
    using FnNativeCall = uint64_t* (*)();

    // Text natives. ScriptHookV ends the game on an unknown hash, so every hash here must match its natives.h
    // (checked against the hashes Enhanced Native Trainer calls on the same game build)
    static constexpr uint64_t kSetTextFont = 0x66E0276CC5F6B9DAull;
    static constexpr uint64_t kSetTextScale = 0x07C837F9A01C34C9ull;
    static constexpr uint64_t kSetTextColour = 0xBE6B23FFA53FB442ull;
    static constexpr uint64_t kSetTextOutline = 0x2513DFB0FB8400FEull;
    static constexpr uint64_t kBeginTextDisplay = 0x25FBB336DF1804CBull;
    static constexpr uint64_t kAddTextString = 0x6C188BE134E074AAull;
    static constexpr uint64_t kEndTextDisplay = 0xCD015E5BB0D96A57ull;
    static constexpr uint64_t kDrawRect = 0x3A618A217E5154F0ull;
    static constexpr int kToggleKey = VK_F11;
    static constexpr int kLineCount = 5;
    static constexpr int kLineLen = 96;

    static void ScriptMain() { Instance().RunLoop(); }

    void RunLoop() {
        bool iniShow = false;
        bool hudVisible = false;
        bool prevKeyDown = false;
        for (;;) {
            const VToonDebugHudInfo hudInfo = infoSource_();
            if (hudInfo.showHud != iniShow) { // a changed debug_hud in the INI (F10) wins over the hotkey
                iniShow = hudInfo.showHud;
                hudVisible = iniShow;
            }
            const bool keyDown = (GetAsyncKeyState(kToggleKey) & 0x8000) != 0;
            if (keyDown && !prevKeyDown) hudVisible = !hudVisible;
            prevKeyDown = keyDown;
            if (hudVisible) DrawPanel(hudInfo);
            scriptWait_(0);
        }
    }

    static const char* DebugModeLabel(int debugMode) {
        switch (debugMode) {
            case 0: return "(normal)";
            case 1: return "(cor do slot)";
            case 2: return "(ped_alpha em magenta)";
            case 3: return "(transferencia: verde ok, vermelho falhou)";
            case 4: return "(cor forward com alpha 1)";
            default: return "(desconhecido)";
        }
    }

    void DrawPanel(const VToonDebugHudInfo& hudInfo) {
        char lineText[kLineCount][kLineLen] = {};
        bool lineChanged[kLineCount] = {false, hudInfo.debugMode != 0, !hudInfo.hairZWrite, !hudInfo.hairUnityAlpha,
                                        !hudInfo.alphaLightTransfer};
        std::snprintf(lineText[0], kLineLen, "VToon debug  (F10 recarrega o INI, F11 esconde)");
        std::snprintf(lineText[1], kLineLen, "debug_mode = %d  %s", hudInfo.debugMode, DebugModeLabel(hudInfo.debugMode));
        std::snprintf(lineText[2], kLineLen, "hair_zwrite = %d", hudInfo.hairZWrite ? 1 : 0);
        std::snprintf(lineText[3], kLineLen, "hair_unity_alpha = %d", hudInfo.hairUnityAlpha ? 1 : 0);
        std::snprintf(lineText[4], kLineLen, "alpha_light_transfer = %d", hudInfo.alphaLightTransfer ? 1 : 0);

        const float panelLeft = 0.665f;
        const float panelTop = 0.055f;
        const float panelWidth = 0.325f;
        const float lineStep = 0.027f;
        const float panelHeight = lineStep * kLineCount + 0.014f;
        CallNative(kDrawRect, panelLeft + panelWidth * 0.5f, panelTop + panelHeight * 0.5f, panelWidth, panelHeight,
                   0, 0, 0, 160, 0);
        for (int lineIdx = 0; lineIdx < kLineCount; ++lineIdx) {
            const bool isTitle = (lineIdx == 0);
            CallNative(kSetTextFont, 0);
            CallNative(kSetTextScale, 0.0f, 0.32f);
            if (isTitle) CallNative(kSetTextColour, 140, 210, 255, 255);
            else if (lineChanged[lineIdx]) CallNative(kSetTextColour, 255, 215, 0, 255);
            else CallNative(kSetTextColour, 235, 235, 235, 255);
            CallNative(kSetTextOutline);
            CallNative(kBeginTextDisplay, "STRING");
            CallNative(kAddTextString, static_cast<const char*>(lineText[lineIdx]));
            CallNative(kEndTextDisplay, panelLeft + 0.008f, panelTop + 0.006f + lineStep * lineIdx, 0);
        }
    }

    template <typename... ArgTypes>
    void CallNative(uint64_t nativeHash, ArgTypes... nativeArgs) {
        nativeInit_(nativeHash);
        (PushArg(nativeArgs), ...);
        nativeCall_();
    }

    void PushArg(int argVal) { PushRaw(&argVal, sizeof(argVal)); }
    void PushArg(float argVal) { PushRaw(&argVal, sizeof(argVal)); }
    void PushArg(const char* argVal) { nativePush_(reinterpret_cast<uint64_t>(argVal)); }

    void PushRaw(const void* srcPtr, size_t byteLen) {
        uint64_t rawVal = 0;
        std::memcpy(&rawVal, srcPtr, byteLen);
        nativePush_(rawVal);
    }

    FnInfoSource infoSource_ = nullptr;
    HMODULE ownModule_ = nullptr;
    bool registered_ = false;
    FnScriptRegister scriptRegister_ = nullptr;
    FnScriptUnregister scriptUnregister_ = nullptr;
    FnScriptWait scriptWait_ = nullptr;
    FnNativeInit nativeInit_ = nullptr;
    FnNativePush nativePush_ = nullptr;
    FnNativeCall nativeCall_ = nullptr;
};

}  // namespace gtav_vtoon
