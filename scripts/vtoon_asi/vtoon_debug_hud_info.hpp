#pragma once
/*
 * vtoon_debug_hud_info.hpp
 * ========================
 * Snapshot of the GTAVVToon.ini test switches, read by the debug HUD (vtoon_debug_hud.hpp) and
 * written into the automated test report (vtoon_autotest.hpp).
 */

#include <atomic>
#include <cmath>

namespace gtav_vtoon {

// Lens of the camera the game rendered last, written by the ScriptHookV thread every frame (vtoon_debug_hud.hpp)
// and read by the render hook for the distance-scaled outline width
struct VToonCameraLens {
    static std::atomic<float>& FovDeg() { static std::atomic<float> fovVal{0.0f}; return fovVal; }
    static std::atomic<float>& NearClip() { static std::atomic<float> nearVal{0.0f}; return nearVal; }

    // Screen heights per metre of view depth per unit reversed-Z depth: with depth = near / viewDepth, a width of
    // widthMetres covers widthMetres * factor * screenHeight * depth pixels. 0 while the lens is unknown or odd.
    static float OutlineLensFactor() {
        const float fovVal = FovDeg().load(std::memory_order_relaxed);
        const float nearVal = NearClip().load(std::memory_order_relaxed);
        if (!(fovVal > 1.0f && fovVal < 170.0f && nearVal > 0.001f && nearVal < 10.0f)) return 0.0f;
        return 0.5f / (std::tan(fovVal * 0.5f * 0.01745329f) * nearVal);
    }
};

struct VToonDebugHudInfo {
    bool showHud = false;
    int debugMode = 0;
    bool hairZWrite = true;
    bool hairUnityAlpha = true;
    bool alphaLightTransfer = true;
};

}  // namespace gtav_vtoon
