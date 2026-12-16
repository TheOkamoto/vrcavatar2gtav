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
 * The same script thread also runs the automated screenshot test (vtoon_autotest.hpp) when its INI exists,
 * and stores the rendered camera FOV / near clip every frame for the distance-scaled outline.
 */

#include <windows.h>

#include <cstdint>
#include <cstdio>

#include "u2r/u2r_animator_autotest.hpp"
#include "u2r/u2r_animator_driver.hpp"
#include "u2r/u2r_animator_runtime.hpp"
#include "u2r/u2r_particle_runtime.hpp"
#include "vtoon_autotest.hpp"
#include "vtoon_debug_hud_info.hpp"
#include "vtoon_native_call.hpp"
#include "u2r/u2r_radial_menu.hpp"
#include "u2r/u2r_perf_meter.hpp"

namespace gtav_vtoon {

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
        if (!scriptRegister_ || !scriptWait_ || !natives_.Bind(shvModule)) return false;
        infoSource_ = infoSource;
        ownModule_ = ownModule;
        VToonAnimatorRuntime::Instance().Initialize(ownModule);
        VToonRadialMenu::Instance().Initialize(ownModule);
        VToonAutoTest::Instance().Load(ownModule);
        VToonAnimatorAutoTest::Instance().Load(ownModule);
        scriptRegister_(ownModule, &ScriptMain);
        registered_ = true;
        return true;
    }

    void Unregister() {
        VToonAnimatorRuntime::Instance().FlushPersistenceNow();
        VToonRadialMenu::Instance().ForceShutdownCleanup(natives_);
        if (registered_ && scriptUnregister_) scriptUnregister_(ownModule_);
        registered_ = false;
    }

private:
    using FnScriptRegister = void (*)(HMODULE, void (*)());
    using FnScriptUnregister = void (*)(HMODULE);
    using FnScriptWait = void (*)(DWORD);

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
    // Camera natives (LCPDFR native DB): GET_FINAL_RENDERED_CAM_FOV / GET_FINAL_RENDERED_CAM_NEAR_CLIP
    static constexpr uint64_t kFinalCamFov = 0x80EC114669DAEFF4ull;
    static constexpr uint64_t kFinalCamNearClip = 0xD0082607100D7193ull;
    static constexpr int kToggleKey = VK_F11;
    static constexpr int kLineCount = 5;
    static constexpr int kLineLen = 96;

    static void ScriptMain() { Instance().RunLoop(); }

    void RunLoop() {
        bool iniShow = false;
        bool hudVisible = false;
        bool prevKeyDown = false;
        LARGE_INTEGER qpcFreq{};
        LARGE_INTEGER lastQpc{};
        QueryPerformanceFrequency(&qpcFreq);
        QueryPerformanceCounter(&lastQpc);
        const double invQpcFreq = (qpcFreq.QuadPart > 0) ? (1.0 / static_cast<double>(qpcFreq.QuadPart)) : (1.0 / 1000.0);
        VToonAutoTest& autoTest = VToonAutoTest::Instance();
        VToonAnimatorAutoTest& animAutoTest = VToonAnimatorAutoTest::Instance();
        VToonAnimatorRuntime& animRuntime = VToonAnimatorRuntime::Instance();
        VToonAnimatorDriver& animDriver = VToonAnimatorDriver::Instance();
        VToonRadialMenu& radialMenu = VToonRadialMenu::Instance();
        U2RPerfMeter perfMeter;
        for (;;) {
            LARGE_INTEGER nowQpc{};
            QueryPerformanceCounter(&nowQpc);
            const float deltaSec = static_cast<float>(static_cast<double>(nowQpc.QuadPart - lastQpc.QuadPart) * invQpcFreq);
            lastQpc = nowQpc;
            const VToonDebugHudInfo hudInfo = infoSource_();
            VToonCameraLens::FovDeg().store(natives_.CallFloat(kFinalCamFov), std::memory_order_relaxed);
            VToonCameraLens::NearClip().store(natives_.CallFloat(kFinalCamNearClip), std::memory_order_relaxed);
            if (hudInfo.showHud != iniShow) { // a changed debug_hud in the INI (F10) wins over the hotkey
                iniShow = hudInfo.showHud;
                hudVisible = iniShow;
            }
            const bool keyDown = (GetAsyncKeyState(kToggleKey) & 0x8000) != 0;
            if (keyDown && !prevKeyDown) hudVisible = !hudVisible;
            prevKeyDown = keyDown;
            const bool animTestActive = animAutoTest.Tick(natives_);
            animRuntime.SetPersistenceEnabled(!animTestActive);
            const float wheelTimeScale = radialMenu.CurrentTimeScale();
            perfMeter.Begin();
            // VRChat's Expression Menu does not slow the avatar: only GTA's own world follows the wheel's slow motion
            animRuntime.Tick(natives_, deltaSec);
            animDriver.Tick(natives_, deltaSec, wheelTimeScale);
            radialMenu.Tick(natives_, !animTestActive || animAutoTest.WantsUserInput());
            U2RParticleRuntime::Instance().Tick(natives_, deltaSec);
            perfMeter.End(deltaSec);
            if (autoTest.Tick(natives_, hudInfo) && !autoTest.ShowHud()) { // automated shots without the panel
                scriptWait_(0);
                continue;
            }
            if (animTestActive) {
                scriptWait_(0);
                continue;
            }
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
            case 5: return "(oclusao: R ssao, G natural, B artificial)";
            case 6: return "(sem as luzes locais com sombra)";
            case 7: return "(sem as luzes locais sem sombra)";
            case 8: return "(sem os volumes de luz aditivos)";
            case 9: return "(sem o passe de pele dos peds)";
            case 12: return "(sem as luzes aditivas so de peds)";
            case 13: return "(stencil do G-Buffer: bits 0/1/2 em r/g/b)";
            case 14: return "(so as luzes aditivas de peds, overlay preto)";
            case 15: return "(normal do G-Buffer em cor)";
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
        natives_.Call(kDrawRect, panelLeft + panelWidth * 0.5f, panelTop + panelHeight * 0.5f, panelWidth, panelHeight,
                      0, 0, 0, 160, 0);
        for (int lineIdx = 0; lineIdx < kLineCount; ++lineIdx) {
            const bool isTitle = (lineIdx == 0);
            natives_.Call(kSetTextFont, 0);
            natives_.Call(kSetTextScale, 0.0f, 0.32f);
            if (isTitle) natives_.Call(kSetTextColour, 140, 210, 255, 255);
            else if (lineChanged[lineIdx]) natives_.Call(kSetTextColour, 255, 215, 0, 255);
            else natives_.Call(kSetTextColour, 235, 235, 235, 255);
            natives_.Call(kSetTextOutline);
            natives_.Call(kBeginTextDisplay, "STRING");
            natives_.Call(kAddTextString, static_cast<const char*>(lineText[lineIdx]));
            natives_.Call(kEndTextDisplay, panelLeft + 0.008f, panelTop + 0.006f + lineStep * lineIdx, 0);
        }
    }

    FnInfoSource infoSource_ = nullptr;
    HMODULE ownModule_ = nullptr;
    bool registered_ = false;
    FnScriptRegister scriptRegister_ = nullptr;
    FnScriptUnregister scriptUnregister_ = nullptr;
    FnScriptWait scriptWait_ = nullptr;
    VToonNativeInvoker natives_;
};

}  // namespace gtav_vtoon
