#pragma once
/*
 * vtoon_debug_hud_info.hpp
 * ========================
 * Snapshot of the GTAVVToon.ini test switches, read by the debug HUD (vtoon_debug_hud.hpp) and
 * written into the automated test report (vtoon_autotest.hpp).
 */

namespace gtav_vtoon {

struct VToonDebugHudInfo {
    bool showHud = false;
    int debugMode = 0;
    bool hairZWrite = true;
    bool hairUnityAlpha = true;
    bool alphaLightTransfer = true;
};

}  // namespace gtav_vtoon
