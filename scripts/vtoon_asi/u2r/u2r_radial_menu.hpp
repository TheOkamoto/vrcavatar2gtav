#pragma once
/*
 * u2r_radial_menu.hpp
 * =====================
 * VRChat Expressions Menu radial wheel with GTA V Weapon Wheel look & feel
 * (slow motion, green Weapon Wheel timecycle, 8 sectors, submenus, toggles,
 * buttons, radial/2D/4D puppets) and JSON-remappable controls (`GTAVAnimatorControls.json`).
 * Default controls: F7 / Mouse4 (keyboard+mouse), Square/B + R2/RT (gamepad),
 * navigate via mouse or analog stick, confirm via Mouse1 or R2/RT.
 */

#include <windows.h>

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <fstream>
#include <mutex>
#include <string>
#include <vector>

#include "u2r_animator_json.hpp"
#include "u2r_animator_runtime.hpp"
#include "u2r_radial_settings.hpp"
#include "../vtoon_native_call.hpp"

namespace gtav_vtoon {

enum class RadialWheelMode : int {
    ClosedMode = 0,
    MenuWheelMode = 1,
    RadialPuppetMode = 2,
    TwoAxisPuppetMode = 3,
    FourAxisPuppetMode = 4
};

struct RadialSectorSnap {
    bool isPresent = false;
    bool isToggleOn = false;
    bool isSubMenu = false;
    bool isPuppet = false;
    bool hasIcon = false;
    float iconUv[4] = {};
    std::string labelText;
};

struct RadialRenderSnapshot {
    bool isVisible = false;
    RadialWheelMode wheelMode = RadialWheelMode::ClosedMode;
    int hoveredSector = -1;  // -1 = center (Back/Close), 0..sectorCount-1 = sector index
    int sectorCount = 0;     // live sectors of the page (0..8): the wheel splits 360 deg between them, no empty slots
    bool inSubMenu = false;
    float cursorNormX = 0.0f;  // -1..+1 relative to wheel center
    float cursorNormY = 0.0f;  // -1..+1 relative to wheel center (down positive)
    float puppetValue = 0.0f;  // 0..1 for RadialPuppet
    float greenStrength = 0.55f;
    std::string iconAtlasPath;
    std::string centerTitle;
    std::string centerSubtitle;
    std::string footerHint;
    float accent[3] = {0.35f, 1.0f, 0.55f};  // wheel colour: follows the character, like the Weapon Wheel
    std::string slowMotionHint;  // e.g. "F8: Slow motion ON": shown with the other button hints
    RadialSectorSnap sectors[8]{};
};

struct AnimatorControlBindings {
    std::vector<int> toggleKeys = {VK_F7};
    std::vector<int> holdKeys = {VK_XBUTTON1};
    std::vector<int> confirmKeys = {VK_LBUTTON, VK_RETURN};
    std::vector<int> backKeys = {VK_RBUTTON, VK_BACK};
    std::vector<int> closeKeys = {VK_ESCAPE};
    bool gamepadEnabled = true;
    // GTA V control indices: 37=SELECT_WEAPON (PS L1 / Xbox LB) held, then 19=CHARACTER_WHEEL (D-pad down) pressed
    std::vector<int> padComboButtons = {37};
    int padComboTrigger = 19;
    int padConfirmButton = 24;
    int padBackButton = 202;  // INPUT_FRONTEND_CANCEL (PS Circle / Xbox B)
    float slowMotionScale = 0.18f;
    float greenTintStrength = 0.55f;
    bool soundEnabled = true;
    bool enableBaseLayer = false;
    float mouseSensitivity = 0.50f;
    float stickSensitivity = 0.075f;
    // Slow motion while the wheel is open: on by default; the toggle key flips it while the wheel is open
    bool slowMotionEnabled = true;
    bool colorFollowsCharacter = true;  // Michael blue, Franklin green, Trevor orange (false: always green)
    std::vector<int> slowMotionToggleKeys = {VK_F8};
    // Mouse feel like VRChat's radial menu: the pointer glides (time constant, ms; 0 = raw) and keeps its sector until
    // it is clearly inside the next one (extra degrees past the sector edge)
    float mouseSmoothingMs = 70.0f;
    float hoverHysteresisDeg = 6.0f;
};

class VToonRadialMenu {
public:
    static VToonRadialMenu& Instance() {
        static VToonRadialMenu menuInst;
        return menuInst;
    }

    void Initialize(HMODULE ownModule) {
        if (!ownModule) return;
        char modPath[MAX_PATH] = {};
        if (!GetModuleFileNameA(ownModule, modPath, MAX_PATH)) return;
        std::string fullStr(modPath);
        const size_t slashPos = fullStr.find_last_of("\\/");
        gameRootDir_ = (slashPos != std::string::npos) ? fullStr.substr(0, slashPos + 1) : "";
        LoadOrCreateControlsJson();
    }

    void ReloadControls() {
        LoadOrCreateControlsJson();
    }

    bool IsOpen() const { return wheelMode_ != RadialWheelMode::ClosedMode; }

    // Game clock scale the wheel applies while open (the animator and PhysBones follow the same scale)
    float CurrentTimeScale() const { return IsOpen() && slowMotionLive_ ? bindings_.slowMotionScale : 1.0f; }

    RadialRenderSnapshot GetRenderSnapshot() const {
        std::lock_guard<std::mutex> lockGuard(snapMutex_);
        return renderSnap_;
    }

    // Programmatic helpers for automated in-game tests (vtoon_autotest.hpp)
    void AutotestOpenWheel(VToonNativeInvoker& natives) {
        pageStack_.clear();
        lastMenuKey_.clear();
        OpenWheel(natives, false);
        autotestOverride_ = true;
    }

    void AutotestSelectSector(VToonNativeInvoker& natives, int sectorIdx) {
        if (!IsOpen()) OpenWheel(natives, false);
        autotestOverride_ = true;
        const int liveCount = SectorCount();
        if (sectorIdx >= 0 && sectorIdx < liveCount) {
            hoveredSector_ = sectorIdx;
            const float angleRad = (static_cast<float>(sectorIdx) * (360.0f / static_cast<float>(liveCount)) - 90.0f) * 0.0174533f;
            cursorX_ = std::cos(angleRad) * 0.72f;
            cursorY_ = std::sin(angleRad) * 0.72f;
            ActivateHoveredSector(natives);
        } else if (sectorIdx == -1) {
            hoveredSector_ = -1;
            cursorX_ = 0.0f;
            cursorY_ = 0.0f;
            StepBackOrClose(natives);
        }
        PublishSnapshot();
    }

    // Turns the radial puppet that is open to `puppetValue` (0..1) as the pointer would, for tests without a mouse
    void AutotestSetPuppetValue(float puppetValue) {
        if (wheelMode_ != RadialWheelMode::RadialPuppetMode) return;
        puppetVal_ = (std::max)(0.0f, (std::min)(1.0f, puppetValue));
        ApplyRadialPuppetValue();
        PublishSnapshot();
    }

    void AutotestCloseWheel(VToonNativeInvoker& natives) {
        CloseWheel(natives);  // while still in test mode: a scripted test never rewrites the user's controls file
        autotestOverride_ = false;
        pageStack_.clear();
        lastMenuKey_.clear();
    }

    std::string DescribeWheelState() const {
        if (!IsOpen()) return "wheel=closed";
        return "wheel=open mode=" + std::to_string(static_cast<int>(wheelMode_)) +
            " page=" + currentPage_.pageTitle +
            " sector=" + std::to_string(hoveredSector_) +
            " depth=" + std::to_string(pageStack_.size()) +
            " slow=" + (slowMotionLive_ ? "ON" : "OFF") + " scaleApplied=" + (appliedTimeScale_ ? "1" : "0");
    }

    // Main per-frame ScriptHookV tick: polls controls, drives wheel & slow-mo, renders labels
    void Tick(VToonNativeInvoker& natives, bool allowUserInputRequested) {
        if (!natives.IsBound()) return;
        // GetAsyncKeyState sees the whole desktop: ignore the keyboard and mouse while another window has the
        // focus (alt-tabbed with the mouse side button or Enter pressed in a browser must not drive the wheel)
        const bool allowUserInput = allowUserInputRequested && IsGameWindowForeground();
        const bool toggleDown = allowUserInput && AnyVkPressed(bindings_.toggleKeys);
        const bool holdDown = allowUserInput && AnyVkPressed(bindings_.holdKeys);
        const bool confirmDown = allowUserInput && AnyVkPressed(bindings_.confirmKeys);
        const bool backDown = allowUserInput && AnyVkPressed(bindings_.backKeys);
        const bool closeDown = allowUserInput && AnyVkPressed(bindings_.closeKeys);
        const bool slowToggleDown = allowUserInput && AnyVkPressed(bindings_.slowMotionToggleKeys);

        bool padComboDown = false;
        bool padComboHeld = false;
        bool padConfirmDown = false;
        bool padBackDown = false;
        if (allowUserInput && bindings_.gamepadEnabled) {
            bool anyComboBtn = false;
            for (int ctrlCode : bindings_.padComboButtons) {
                if (IsPadPressed(natives, ctrlCode)) {
                    anyComboBtn = true;
                    break;
                }
            }
            const bool trigDown = IsPadPressed(natives, bindings_.padComboTrigger);
            padComboDown = anyComboBtn && trigDown;
            padComboHeld = anyComboBtn;
            padConfirmDown = IsPadPressed(natives, bindings_.padConfirmButton);
            padBackDown = IsPadPressed(natives, bindings_.padBackButton);
        }

        const bool toggleJust = toggleDown && !prevToggleDown_;
        const bool holdJustPressed = holdDown && !prevHoldDown_;
        const bool holdJustReleased = !holdDown && prevHoldDown_;
        const bool confirmJust = confirmDown && !prevConfirmDown_;
        const bool backJust = backDown && !prevBackDown_;
        const bool closeJust = closeDown && !prevCloseDown_;
        const bool padComboJust = padComboDown && !prevPadComboDown_;
        const bool padConfirmJust = padConfirmDown && !prevPadConfirmDown_;
        const bool padBackJust = padBackDown && !prevPadBackDown_;

        prevToggleDown_ = toggleDown;
        prevHoldDown_ = holdDown;
        prevConfirmDown_ = confirmDown;
        prevBackDown_ = backDown;
        prevCloseDown_ = closeDown;
        if (slowToggleDown && !prevSlowToggleDown_ && IsOpen()) {
            slowMotionLive_ = !slowMotionLive_;
            PublishSnapshot();
        }
        prevSlowToggleDown_ = slowToggleDown;
        prevPadComboDown_ = padComboDown;
        prevPadConfirmDown_ = padConfirmDown;
        prevPadBackDown_ = padBackDown;

        if (!padConfirmDown) waitPadConfirmRelease_ = false;

        if (!IsOpen()) {
            if (padComboHeld && bindings_.padComboTrigger >= 0) {
                natives.Call(kNativeDisableControl, 0, bindings_.padComboTrigger, true);
            }
            if (toggleJust) {
                OpenWheel(natives, false);
            } else if (holdJustPressed) {
                OpenWheel(natives, true);
            } else if (padComboJust) {
                waitPadConfirmRelease_ = true;
                OpenWheel(natives, false);
            }
            PublishSnapshot();
            return;
        }

        // Maintain Weapon Wheel slow-motion, green tint, and control locks every frame while open
        ApplyWeaponWheelEnvironment(natives);

        if (allowUserInput && !autotestOverride_) {
            if (closeJust || toggleJust || (padComboJust && !waitPadConfirmRelease_)) {
                CloseWheel(natives);
                PublishSnapshot();
                return;
            }
            UpdateCursorFromInput(natives);

            const bool padConfirmReady = padConfirmJust && !waitPadConfirmRelease_;
            if (wheelMode_ == RadialWheelMode::MenuWheelMode) {
                if (confirmJust || padConfirmReady) {
                    if (hoveredSector_ < 0) StepBackOrClose(natives);
                    else ActivateHoveredSector(natives);
                } else if (backJust || (padBackJust && !padComboDown)) {
                    StepBackOrClose(natives);
                } else if (openedViaHold_ && holdJustReleased) {
                    if (hoveredSector_ >= 0) ActivateHoveredSector(natives);
                    if (wheelMode_ == RadialWheelMode::MenuWheelMode && pageStack_.size() <= 1u) {
                        CloseWheel(natives);
                    } else {
                        openedViaHold_ = false;
                    }
                }
            } else {
                UpdateActivePuppetParameter();
                if (confirmJust || padConfirmReady || backJust || padBackJust) {
                    ExitPuppetMode(natives);
                }
            }
        }

        PublishSnapshot();
    }

    void ForceShutdownCleanup(VToonNativeInvoker& natives) {
        if (IsOpen() && natives.IsBound()) CloseWheel(natives);
    }

private:
    static constexpr uint64_t kNativeSetTimeScale = 0x1D408577D440E81Eull;
    static constexpr uint64_t kNativeDisableControl = 0xFE99B66D079CF6BCull;
    static constexpr uint64_t kNativeGetDisabledNormal = 0x11E65974A982637Cull;
    static constexpr uint64_t kNativeIsUsingKeyboardMouse = 0xA571D46727E2B718ull;  // IS_USING_KEYBOARD_AND_MOUSE(padIndex)
    static constexpr uint64_t kNativeIsControlPressed = 0xF3A21BCD95725A4Aull;
    static constexpr uint64_t kNativeSetTimecycle = 0x2C933ABF17A1DF41ull;
    static constexpr uint64_t kNativeSetTimecycleStr = 0x82E7FFCD5B2326B3ull;
    static constexpr uint64_t kNativeClearTimecycle = 0x0F07E7745A236711ull;
    static constexpr uint64_t kNativePlaySound = 0x67C540AA08E4A6F5ull;
    static constexpr uint64_t kNativeSetTextFont = 0x66E0276CC5F6B9DAull;
    static constexpr uint64_t kNativeSetTextScale = 0x07C837F9A01C34C9ull;
    static constexpr uint64_t kNativeSetTextColour = 0xBE6B23FFA53FB442ull;
    static constexpr uint64_t kNativeSetTextCentre = 0xC02F4DBFB51D988Bull;
    static constexpr uint64_t kNativeSetTextOutline = 0x2513DFB0FB8400FEull;
    static constexpr uint64_t kNativeBeginTextDisplay = 0x25FBB336DF1804CBull;
    static constexpr uint64_t kNativeAddTextString = 0x6C188BE134E074AAull;
    static constexpr uint64_t kNativeEndTextDisplay = 0xCD015E5BB0D96A57ull;

    static std::string ToUpperAscii(std::string rawStr) {
        for (char& chrRef : rawStr) {
            if (chrRef >= 'a' && chrRef <= 'z') chrRef = static_cast<char>(chrRef - 32);
        }
        return rawStr;
    }

    static int ResolveVkName(const std::string& rawToken) {
        const std::string tok = ToUpperAscii(rawToken);
        if (tok.empty()) return 0;
        if (tok.size() == 1u && tok[0] >= 'A' && tok[0] <= 'Z') return static_cast<int>(tok[0]);
        if (tok.size() == 1u && tok[0] >= '0' && tok[0] <= '9') return static_cast<int>(tok[0]);
        if (tok == "MOUSE1" || tok == "LMB" || tok == "LBUTTON") return VK_LBUTTON;
        if (tok == "MOUSE2" || tok == "RMB" || tok == "RBUTTON") return VK_RBUTTON;
        if (tok == "MOUSE3" || tok == "MMB" || tok == "MBUTTON") return VK_MBUTTON;
        if (tok == "MOUSE4" || tok == "XBUTTON1" || tok == "SIDE1") return VK_XBUTTON1;
        if (tok == "MOUSE5" || tok == "XBUTTON2" || tok == "SIDE2") return VK_XBUTTON2;
        if (tok == "ESC" || tok == "ESCAPE") return VK_ESCAPE;
        if (tok == "ENTER" || tok == "RETURN") return VK_RETURN;
        if (tok == "BACKSPACE" || tok == "BACK") return VK_BACK;
        if (tok == "TAB") return VK_TAB;
        if (tok == "SPACE") return VK_SPACE;
        if (tok == "SHIFT") return VK_SHIFT;
        if (tok == "CTRL" || tok == "CONTROL") return VK_CONTROL;
        if (tok == "ALT") return VK_MENU;
        if (tok.size() >= 2u && tok[0] == 'F') {
            const int fnNum = std::atoi(tok.c_str() + 1);
            if (fnNum >= 1 && fnNum <= 12) return VK_F1 + (fnNum - 1);
        }
        const int numericVk = std::atoi(tok.c_str());
        return (numericVk > 0 && numericVk < 256) ? numericVk : 0;
    }

    static int ResolveGamepadControlId(const std::string& rawToken) {
        const std::string tok = ToUpperAscii(rawToken);
        if (tok == "SQUARE" || tok == "X") return 22;
        if (tok == "CIRCLE" || tok == "B") return 45;
        if (tok == "CROSS" || tok == "A") return 201;
        if (tok == "TRIANGLE" || tok == "Y") return 23;
        if (tok == "R2" || tok == "RT") return 24;
        if (tok == "L2" || tok == "LT") return 25;
        if (tok == "R1" || tok == "RB") return 44;
        if (tok == "L1" || tok == "LB") return 37;
        if (tok == "DPAD_UP") return 27;
        if (tok == "DPAD_DOWN") return 19;
        if (tok == "DPAD_LEFT") return 15;
        if (tok == "DPAD_RIGHT") return 14;
        if (tok == "CANCEL") return 202;
        // Only a plain number is a control code: an empty or misspelled name must not turn into control 0
        if (tok.empty() || tok.size() > 3u || tok.find_first_not_of("0123456789") != std::string::npos) return -1;
        const int numCode = std::atoi(tok.c_str());
        return (numCode <= 360) ? numCode : -1;
    }

    void WriteDefaultControlsJson(const std::string& jsonPath) const {
        std::ofstream outFile(jsonPath, std::ios::binary);
        if (!outFile.is_open()) return;
        outFile << "{\n"
                << "  \"toggle_keys\": [\"F7\"],\n"
                << "  \"hold_keys\": [\"MOUSE4\"],\n"
                << "  \"confirm_keys\": [\"MOUSE1\", \"ENTER\"],\n"
                << "  \"back_keys\": [\"MOUSE2\", \"BACKSPACE\"],\n"
                << "  \"close_keys\": [\"ESC\"],\n"
                << "  \"gamepad_enabled\": true,\n"
                << "  \"gamepad_combo_buttons\": [\"L1\"],\n"
                << "  \"gamepad_combo_trigger\": \"DPAD_DOWN\",\n"
                << "  \"gamepad_confirm_button\": \"R2\",\n"
                << "  \"gamepad_back_button\": \"CANCEL\",\n"
                << "  \"wheel_color_follows_character\": true,\n"
                << "  \"wheel_slow_motion_enabled\": true,\n"
                << "  \"wheel_slow_motion_toggle_keys\": [\"F8\"],\n"
                << "  \"wheel_slow_motion_scale\": 0.18,\n"
                << "  \"wheel_green_tint_strength\": 0.55,\n"
                << "  \"wheel_sound_enabled\": true,\n"
                << "  \"enable_base_layer\": false,\n"
                << "  \"mouse_sensitivity\": 0.50,\n"
                << "  \"mouse_smoothing_ms\": 70,\n"
                << "  \"hover_hysteresis_deg\": 6,\n"
                << "  \"stick_sensitivity\": 0.075\n"
                << "}\n";
    }

    static void ParseVkArray(const JsonValue* arrPtr, std::vector<int>& outKeys) {
        if (!arrPtr || arrPtr->kind != JsonKind::ArrayVal) return;
        std::vector<int> parsedList;
        for (const JsonValue& itemVal : arrPtr->arrVal) {
            const int vkCode = (itemVal.kind == JsonKind::StringVal)
                ? ResolveVkName(itemVal.strVal)
                : static_cast<int>(itemVal.numVal);
            if (vkCode > 0) parsedList.push_back(vkCode);
        }
        if (!parsedList.empty()) outKeys = std::move(parsedList);
    }

    void LoadOrCreateControlsJson() {
        bindings_ = AnimatorControlBindings{};
        if (gameRootDir_.empty()) return;
        const std::string jsonPath = gameRootDir_ + "GTAVAnimatorControls.json";
        if (GetFileAttributesA(jsonPath.c_str()) == INVALID_FILE_ATTRIBUTES) {
            WriteDefaultControlsJson(jsonPath);
        }
        JsonValue cfgRoot;
        if (!ParseJsonFile(jsonPath, cfgRoot) || cfgRoot.kind != JsonKind::ObjectVal) return;

        ParseVkArray(cfgRoot.Find("toggle_keys"), bindings_.toggleKeys);
        ParseVkArray(cfgRoot.Find("hold_keys"), bindings_.holdKeys);
        ParseVkArray(cfgRoot.Find("confirm_keys"), bindings_.confirmKeys);
        ParseVkArray(cfgRoot.Find("back_keys"), bindings_.backKeys);
        ParseVkArray(cfgRoot.Find("close_keys"), bindings_.closeKeys);

        bindings_.gamepadEnabled = cfgRoot.Bool("gamepad_enabled", bindings_.gamepadEnabled);
        const JsonValue* padComboArr = cfgRoot.Find("gamepad_combo_buttons");
        if (padComboArr && padComboArr->kind == JsonKind::ArrayVal) {
            std::vector<int> parsedPad;
            for (const JsonValue& itemVal : padComboArr->arrVal) {
                const int padCode = (itemVal.kind == JsonKind::StringVal)
                    ? ResolveGamepadControlId(itemVal.strVal)
                    : static_cast<int>(itemVal.numVal);
                if (padCode >= 0) parsedPad.push_back(padCode);
            }
            if (!parsedPad.empty()) bindings_.padComboButtons = std::move(parsedPad);
        }
        const int trigCode = ResolveGamepadControlId(cfgRoot.Str("gamepad_combo_trigger"));
        if (trigCode >= 0) bindings_.padComboTrigger = trigCode;
        const int confCode = ResolveGamepadControlId(cfgRoot.Str("gamepad_confirm_button"));
        if (confCode >= 0) bindings_.padConfirmButton = confCode;
        const int backCode = ResolveGamepadControlId(cfgRoot.Str("gamepad_back_button"));
        if (backCode >= 0) bindings_.padBackButton = backCode;

        bindings_.slowMotionEnabled = cfgRoot.Bool("wheel_slow_motion_enabled", true);
        bindings_.colorFollowsCharacter = cfgRoot.Bool("wheel_color_follows_character", true);
        ParseVkArray(cfgRoot.Find("wheel_slow_motion_toggle_keys"), bindings_.slowMotionToggleKeys);
        bindings_.mouseSmoothingMs = (std::max)(0.0f, (std::min)(300.0f, cfgRoot.Flt("mouse_smoothing_ms", 70.0f)));
        bindings_.hoverHysteresisDeg = (std::max)(0.0f, (std::min)(20.0f, cfgRoot.Flt("hover_hysteresis_deg", 6.0f)));
        bindings_.slowMotionScale = (std::max)(0.05f, (std::min)(1.0f, cfgRoot.Flt("wheel_slow_motion_scale", 0.18f)));
        bindings_.greenTintStrength = (std::max)(0.0f, (std::min)(1.0f, cfgRoot.Flt("wheel_green_tint_strength", 0.55f)));
        bindings_.soundEnabled = cfgRoot.Bool("wheel_sound_enabled", true);
        bindings_.enableBaseLayer = cfgRoot.Bool("enable_base_layer", false);
        bindings_.mouseSensitivity = (std::max)(0.03f, (std::min)(1.0f, cfgRoot.Flt("mouse_sensitivity", 0.50f)));
        bindings_.stickSensitivity = (std::max)(0.02f, (std::min)(0.5f, cfgRoot.Flt("stick_sensitivity", 0.075f)));

        VToonAnimatorRuntime::Instance().SetBaseLayerEnabled(bindings_.enableBaseLayer);
    }

    static bool IsGameWindowForeground() {
        const HWND frontWindow = GetForegroundWindow();
        if (!frontWindow) return false;
        DWORD frontPid = 0u;
        GetWindowThreadProcessId(frontWindow, &frontPid);
        return frontPid == GetCurrentProcessId();
    }

    static bool AnyVkPressed(const std::vector<int>& keyList) {
        for (int vkCode : keyList) {
            if (vkCode > 0 && (GetAsyncKeyState(vkCode) & 0x8000) != 0) return true;
        }
        return false;
    }

    static bool IsPadPressed(VToonNativeInvoker& natives, int controlId) {
        if (controlId < 0) return false;
        return natives.CallInt(kNativeIsControlPressed, 2, controlId) != 0;
    }

    void PlayUiSound(VToonNativeInvoker& natives, const char* soundName) const {
        if (!bindings_.soundEnabled) return;
        natives.Call(kNativePlaySound, -1, soundName, "HUD_FRONTEND_DEFAULT_SOUNDSET", true);
    }

    // Live sectors of the open page: the wheel divides 360 deg between them (never empty slots), max 8 per page
    int SectorCount() const {
        return static_cast<int>((std::min)(static_cast<size_t>(8), currentPage_.controls.size()));
    }

    // Internal asset names such as `ExMenu_<avatar>` / `ExpressionsMenu` mean nothing to the user: show the avatar name
    static bool IsInternalMenuName(const std::string& rawName) {
        std::string lowerName = rawName;
        for (char& chrRef : lowerName) {
            if (chrRef >= 'A' && chrRef <= 'Z') chrRef = static_cast<char>(chrRef + 32);
        }
        return lowerName.rfind("exmenu", 0) == 0 || lowerName.rfind("ex_menu", 0) == 0 ||
               lowerName.rfind("expressionsmenu", 0) == 0 || lowerName.rfind("expressionmenu", 0) == 0 ||
               lowerName.rfind("vrcexpressions", 0) == 0;
    }

    void LoadCurrentPageFromRuntime() {
        VToonAnimatorRuntime& animInst = VToonAnimatorRuntime::Instance();
        currentPage_ = AnimMenuPage{};
        if (pageStack_.empty() || !animInst.CopyMenuPage(pageStack_.back(), currentPage_)) {
            currentPage_.pageId = "fallback_root";
            currentPage_.pageTitle = animInst.IsLoaded() ? animInst.GetAvatarName() : "Expressions Menu";
        }
        if (IsInternalMenuName(currentPage_.pageTitle)) {
            const bool isMorePage = currentPage_.pageTitle.find("(More)") != std::string::npos;
            std::string shownName = animInst.IsLoaded() ? animInst.GetAvatarName() : std::string("Expressions");
            if (shownName.empty()) shownName = "Expressions";
            currentPage_.pageTitle = isMorePage ? shownName + " (More)" : shownName;
        }
        // Built-in setting after the avatar's own controls, root page only and only when a sector is free
        if (pageStack_.size() <= 1u && !currentPage_.controls.empty() && currentPage_.controls.size() < 8u) {
            currentPage_.controls.push_back(MakeMouseSensitivityControl());
        }
    }

    void OpenWheel(VToonNativeInvoker& natives, bool viaHold) {
        VToonAnimatorRuntime& animInst = VToonAnimatorRuntime::Instance();
        const std::string rootId = animInst.GetRootMenuId();
        const std::string menuKey = animInst.GetActivePedName() + "|" + animInst.GetAvatarName() + "|" + rootId;
        AnimMenuPage cachedPage;
        const bool keepSubfolder = (menuKey == lastMenuKey_) && !pageStack_.empty() &&
            animInst.CopyMenuPage(pageStack_.back(), cachedPage);
        if (!keepSubfolder) {
            pageStack_.clear();
            if (!rootId.empty()) pageStack_.push_back(rootId);
            lastMenuKey_ = menuKey;
        }
        LoadCurrentPageFromRuntime();
        wheelMode_ = RadialWheelMode::MenuWheelMode;
        openedViaHold_ = viaHold;
        hoveredSector_ = -1;
        cursorX_ = 0.0f;
        cursorY_ = 0.0f;
        smoothDx_ = smoothDy_ = 0.0f;
        lastLookMs_ = 0;
        slowMotionLive_ = bindings_.slowMotionEnabled;
        ApplyWeaponWheelEnvironment(natives);
        PlayUiSound(natives, "NAV_UP_DOWN");
        PublishSnapshot();
    }

    void CloseWheel(VToonNativeInvoker& natives) {
        if (wheelMode_ != RadialWheelMode::MenuWheelMode && wheelMode_ != RadialWheelMode::ClosedMode &&
            !activePuppet_.paramName.empty()) {
            VToonAnimatorRuntime::Instance().SetParameter(activePuppet_.paramName, 0.0f);
        }
        if (wheelMode_ == RadialWheelMode::RadialPuppetMode) SaveMouseSensitivityIfActive();
        wheelMode_ = RadialWheelMode::ClosedMode;
        openedViaHold_ = false;
        hoveredSector_ = -1;
        VToonAnimatorRuntime::Instance().FlushPersistenceNow();
        if (appliedTimeScale_) {
            natives.Call(kNativeSetTimeScale, 1.0f);
            appliedTimeScale_ = false;
        }
        if (appliedTint_) {
            natives.Call(kNativeClearTimecycle);
            appliedTint_ = false;
        }
        PlayUiSound(natives, "BACK");
        PublishSnapshot();
    }

    void ApplyWeaponWheelEnvironment(VToonNativeInvoker& natives) const {
        if (slowMotionLive_) {
            natives.Call(kNativeSetTimeScale, bindings_.slowMotionScale);
            appliedTimeScale_ = true;
        } else if (appliedTimeScale_) {
            natives.Call(kNativeSetTimeScale, 1.0f);
            appliedTimeScale_ = false;
        }
        if (bindings_.greenTintStrength > 0.01f) {
            natives.Call(kNativeSetTimecycle, PaletteForActivePed().timecycle);
            natives.Call(kNativeSetTimecycleStr, bindings_.greenTintStrength);
            appliedTint_ = true;
        }
        // Block camera look, weapon wheel, attack, aim, and melee while radial menu is active
        static constexpr int kBlockedControls[13] = {1, 2, 16, 17, 19, 24, 25, 37, 68, 69, 140, 141, 257};
        for (int ctrlIdx : kBlockedControls) {
            natives.Call(kNativeDisableControl, 0, ctrlIdx, true);
        }
        // Buttons bound in the config (combo, trigger, confirm, back) must not also act in the game (jump, reload...)
        for (int ctrlCode : bindings_.padComboButtons) natives.Call(kNativeDisableControl, 0, ctrlCode, true);
        natives.Call(kNativeDisableControl, 0, bindings_.padComboTrigger, true);
        natives.Call(kNativeDisableControl, 0, bindings_.padConfirmButton, true);
        natives.Call(kNativeDisableControl, 0, bindings_.padBackButton, true);
    }

    void UpdateCursorFromInput(VToonNativeInvoker& natives) {
        const float lookDx = natives.CallFloat(kNativeGetDisabledNormal, 0, 1);
        const float lookDy = natives.CallFloat(kNativeGetDisabledNormal, 0, 2);
        // Low-pass the mouse movement (real time, not game time: the world is slowed down) so the pointer glides
        const int64_t nowMs = std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now().time_since_epoch()).count();
        int64_t elapsedMs = nowMs - lastLookMs_;
        if (elapsedMs > 100) elapsedMs = 100;
        const float dtMs = lastLookMs_ == 0 ? 16.0f : static_cast<float>(elapsedMs);
        lastLookMs_ = nowMs;
        const float blend = bindings_.mouseSmoothingMs <= 0.0f ? 1.0f : 1.0f - std::exp(-dtMs / bindings_.mouseSmoothingMs);
        smoothDx_ += (lookDx - smoothDx_) * blend;
        smoothDy_ += (lookDy - smoothDy_) * blend;
        cursorX_ += smoothDx_ * bindings_.mouseSensitivity;
        cursorY_ += smoothDy_ * bindings_.mouseSensitivity;

        // The script stick axes also follow the mouse on keyboard and mouse: taking them as the pointer position sent
        // it back to the middle while the mouse was dragged. Only a gamepad in use may set the pointer that way.
        const bool usingKeyboardMouse = natives.CallInt(kNativeIsUsingKeyboardMouse, 2) != 0 || natives.CallInt(kNativeIsUsingKeyboardMouse, 0) != 0;
        if (bindings_.gamepadEnabled && !usingKeyboardMouse) {
            const float stickX = natives.CallFloat(kNativeGetDisabledNormal, 2, 220);
            const float stickY = natives.CallFloat(kNativeGetDisabledNormal, 2, 221);
            if (std::fabs(stickX) > 0.14f || std::fabs(stickY) > 0.14f) {
                cursorX_ = stickX;
                cursorY_ = stickY;
            }
        }

        const float radLen = std::sqrt(cursorX_ * cursorX_ + cursorY_ * cursorY_);
        if (radLen > 1.0f) {
            cursorX_ /= radLen;
            cursorY_ /= radLen;
        }
        if (wheelMode_ == RadialWheelMode::MenuWheelMode) {
            int nextSector = -1;
            const int liveCount = SectorCount();
            // Leaving the dead centre needs a little less than entering it: no flicker at the rim of it
            const float innerRadius = hoveredSector_ >= 0 ? 0.20f : 0.24f;
            if (radLen >= innerRadius && liveCount > 0) {
                // Sector 0 centered at the top (-90 deg), clockwise, 360/N deg per live sector
                const float sectorDeg = 360.0f / static_cast<float>(liveCount);
                float degVal = std::atan2(cursorY_, cursorX_) * 57.29578f + 90.0f + sectorDeg * 0.5f;
                while (degVal < 0.0f) degVal += 360.0f;
                while (degVal >= 360.0f) degVal -= 360.0f;
                nextSector = static_cast<int>(degVal / sectorDeg) % liveCount;
                if (hoveredSector_ >= 0 && hoveredSector_ < liveCount && nextSector != hoveredSector_) {
                    // Stay on the current sector until the pointer is clearly past its edge
                    float fromCenter = std::fabs(degVal - (static_cast<float>(hoveredSector_) + 0.5f) * sectorDeg);
                    if (fromCenter > 180.0f) fromCenter = 360.0f - fromCenter;
                    if (fromCenter < sectorDeg * 0.5f + bindings_.hoverHysteresisDeg) nextSector = hoveredSector_;
                }
            }
            if (nextSector != hoveredSector_) {
                hoveredSector_ = nextSector;
                PlayUiSound(natives, "NAV_UP_DOWN");
            }
        }
    }

    void StepBackOrClose(VToonNativeInvoker& natives) {
        if (pageStack_.size() > 1u) {
            pageStack_.pop_back();
            LoadCurrentPageFromRuntime();
            hoveredSector_ = -1;
            cursorX_ = 0.0f;
            cursorY_ = 0.0f;
            PlayUiSound(natives, "BACK");
        } else {
            CloseWheel(natives);
        }
    }

    void ActivateHoveredSector(VToonNativeInvoker& natives) {
        if (hoveredSector_ < 0 || static_cast<size_t>(hoveredSector_) >= currentPage_.controls.size()) {
            return;
        }
        const AnimMenuControl& ctrlRef = currentPage_.controls[hoveredSector_];
        VToonAnimatorRuntime& animInst = VToonAnimatorRuntime::Instance();

        if (ctrlRef.typeId == 103 && !ctrlRef.subMenuId.empty()) {
            if (!ctrlRef.paramName.empty()) animInst.SetParameter(ctrlRef.paramName, ctrlRef.paramValue);
            pageStack_.push_back(ctrlRef.subMenuId);
            LoadCurrentPageFromRuntime();
            hoveredSector_ = -1;
            cursorX_ = 0.0f;
            cursorY_ = 0.0f;
            PlayUiSound(natives, "SELECT");
            return;
        }
        if (ctrlRef.typeId == 102) {
            animInst.ToggleParameter(ctrlRef.paramName, ctrlRef.paramValue);
            PlayUiSound(natives, "SELECT");
            return;
        }
        if (ctrlRef.typeId == 101) {
            animInst.PulseButtonParameter(ctrlRef.paramName, ctrlRef.paramValue, 250ull);
            PlayUiSound(natives, "SELECT");
            return;
        }
        if (ctrlRef.typeId == 203) {
            activePuppet_ = ctrlRef;
            if (!ctrlRef.paramName.empty()) animInst.SetParameter(ctrlRef.paramName, ctrlRef.paramValue);
            puppetVal_ = IsMouseSensitivityControl(ctrlRef) ? bindings_.mouseSensitivity
                : (!ctrlRef.subParams.empty() ? animInst.GetParamFloat(ctrlRef.subParams[0], 0.0f) : 0.0f);
            if (IsMouseSensitivityControl(ctrlRef)) MouseSensitivityDialPointer(puppetVal_, cursorX_, cursorY_);
            wheelMode_ = RadialWheelMode::RadialPuppetMode;
            PlayUiSound(natives, "SELECT");
            return;
        }
        if (ctrlRef.typeId == 201 || ctrlRef.typeId == 202) {
            activePuppet_ = ctrlRef;
            if (!ctrlRef.paramName.empty()) animInst.SetParameter(ctrlRef.paramName, ctrlRef.paramValue);
            wheelMode_ = (ctrlRef.typeId == 201) ? RadialWheelMode::TwoAxisPuppetMode : RadialWheelMode::FourAxisPuppetMode;
            cursorX_ = 0.0f;
            cursorY_ = 0.0f;
            PlayUiSound(natives, "SELECT");
        }
    }

    void UpdateActivePuppetParameter() {
        VToonAnimatorRuntime& animInst = VToonAnimatorRuntime::Instance();
        if (wheelMode_ == RadialWheelMode::RadialPuppetMode) {
            const float radLen = std::sqrt(cursorX_ * cursorX_ + cursorY_ * cursorY_);
            if (radLen >= 0.18f) {
                float degVal = std::atan2(cursorY_, cursorX_) * 57.29578f + 90.0f;
                while (degVal < 0.0f) degVal += 360.0f;
                while (degVal >= 360.0f) degVal -= 360.0f;
                puppetVal_ = (std::max)(0.0f, (std::min)(1.0f, degVal / 360.0f));
                ApplyRadialPuppetValue();
            }
        } else if (wheelMode_ == RadialWheelMode::TwoAxisPuppetMode) {
            if (activePuppet_.subParams.size() >= 1u) animInst.SetParameter(activePuppet_.subParams[0], cursorX_);
            if (activePuppet_.subParams.size() >= 2u) animInst.SetParameter(activePuppet_.subParams[1], -cursorY_);
        } else if (wheelMode_ == RadialWheelMode::FourAxisPuppetMode) {
            if (activePuppet_.subParams.size() >= 1u) animInst.SetParameter(activePuppet_.subParams[0], (std::max)(0.0f, -cursorY_));
            if (activePuppet_.subParams.size() >= 2u) animInst.SetParameter(activePuppet_.subParams[1], (std::max)(0.0f, cursorX_));
            if (activePuppet_.subParams.size() >= 3u) animInst.SetParameter(activePuppet_.subParams[2], (std::max)(0.0f, cursorY_));
            if (activePuppet_.subParams.size() >= 4u) animInst.SetParameter(activePuppet_.subParams[3], (std::max)(0.0f, -cursorX_));
        }
    }

    // The dial value goes to the avatar parameter, or to the wheel's own setting for the built-in mouse sensitivity
    void ApplyRadialPuppetValue() {
        if (IsMouseSensitivityControl(activePuppet_)) {
            puppetVal_ = ClampMouseSensitivity(puppetVal_);
            bindings_.mouseSensitivity = puppetVal_;
        } else if (!activePuppet_.subParams.empty()) {
            VToonAnimatorRuntime::Instance().SetParameter(activePuppet_.subParams[0], puppetVal_);
        }
    }

    void SaveMouseSensitivityIfActive() const {
        // A scripted test turns the dial without a person: it must not rewrite the user's file
        if (IsMouseSensitivityControl(activePuppet_) && !gameRootDir_.empty() && !autotestOverride_) {
            SaveMouseSensitivityToJson(gameRootDir_ + "GTAVAnimatorControls.json", bindings_.mouseSensitivity);
        }
    }

    void ExitPuppetMode(VToonNativeInvoker& natives) {
        SaveMouseSensitivityIfActive();
        if (!activePuppet_.paramName.empty()) {
            VToonAnimatorRuntime::Instance().SetParameter(activePuppet_.paramName, 0.0f);
        }
        VToonAnimatorRuntime::Instance().FlushPersistenceNow();
        wheelMode_ = RadialWheelMode::MenuWheelMode;
        PlayUiSound(natives, "BACK");
    }

    static std::string TruncateLabel(const std::string& rawText, size_t maxBytes) {
        if (rawText.size() <= maxBytes) return rawText;
        return rawText.substr(0, maxBytes - 2u) + "..";
    }

    void DrawCenteredText(
        VToonNativeInvoker& natives,
        const std::string& textStr,
        float posX,
        float posY,
        float scaleVal,
        int redVal,
        int grnVal,
        int bluVal,
        int alpVal
    ) const {
        natives.Call(kNativeSetTextFont, 0);
        natives.Call(kNativeSetTextScale, 0.0f, scaleVal);
        natives.Call(kNativeSetTextColour, redVal, grnVal, bluVal, alpVal);
        natives.Call(kNativeSetTextCentre, true);
        natives.Call(kNativeSetTextOutline);
        natives.Call(kNativeBeginTextDisplay, "STRING");
        natives.Call(kNativeAddTextString, textStr.c_str());
        natives.Call(kNativeEndTextDisplay, posX, posY, 0);
    }

    void DrawWheelLabels(VToonNativeInvoker& natives) const {
        VToonAnimatorRuntime& animInst = VToonAnimatorRuntime::Instance();
        const float centerX = 0.5f;
        const float centerY = 0.5f;
        const float radiusX = 0.155f;
        const float radiusY = 0.275f;

        if (wheelMode_ == RadialWheelMode::MenuWheelMode) {
            const std::string centerTitle = TruncateLabel(
                currentPage_.pageTitle.empty() ? "Expressions" : currentPage_.pageTitle, 24u);
            DrawCenteredText(natives, centerTitle, centerX, centerY - 0.024f, 0.34f, 160, 255, 185, 255);
            const char* centerHint = (pageStack_.size() > 1u) ? "[BACK]" : "[CLOSE]";
            const bool centerHot = (hoveredSector_ < 0);
            DrawCenteredText(natives, centerHint, centerX, centerY + 0.004f, 0.28f,
                             centerHot ? 90 : 210, centerHot ? 255 : 220, centerHot ? 140 : 210, 240);

            const float labelSectorDeg = 360.0f / static_cast<float>((std::max)(1, SectorCount()));
            for (size_t secIdx = 0u; secIdx < 8u && secIdx < currentPage_.controls.size(); ++secIdx) {
                const AnimMenuControl& ctrlRef = currentPage_.controls[secIdx];
                const float angleRad = (static_cast<float>(secIdx) * labelSectorDeg - 90.0f) * 0.0174533f;
                const float textX = centerX + std::cos(angleRad) * radiusX;
                const float textY = centerY + std::sin(angleRad) * radiusY + (ctrlRef.hasIconUv ? 0.020f : -0.012f);
                const bool isHot = (static_cast<int>(secIdx) == hoveredSector_);
                bool isOn = false;
                if (ctrlRef.typeId == 102 && !ctrlRef.paramName.empty()) {
                    const float targetVal = (std::fabs(ctrlRef.paramValue) > 1e-4f) ? ctrlRef.paramValue : 1.0f;
                    isOn = std::fabs(animInst.GetParamFloat(ctrlRef.paramName, 0.0f) - targetVal) < 0.05f;
                }
                std::string labelTxt = TruncateLabel(ctrlRef.ctrlName, 16u);
                if (ctrlRef.typeId == 103) labelTxt += " >";
                else if (isOn) labelTxt += " [ON]";
                else if (ctrlRef.typeId == 203) labelTxt += " (%)";
                DrawCenteredText(
                    natives,
                    labelTxt,
                    textX,
                    textY,
                    isHot ? 0.31f : 0.27f,
                    isHot ? 255 : (isOn ? 110 : 230),
                    isHot ? 255 : (isOn ? 255 : 238),
                    isHot ? 255 : (isOn ? 155 : 230),
                    255
                );
            }
        } else {
            DrawCenteredText(natives, TruncateLabel(activePuppet_.ctrlName, 24u), centerX, centerY - 0.032f, 0.36f, 160, 255, 185, 255);
            char valBuf[48] = {};
            if (wheelMode_ == RadialWheelMode::RadialPuppetMode) {
                std::snprintf(valBuf, sizeof(valBuf), "%.0f%%", puppetVal_ * 100.0f);
            } else {
                std::snprintf(valBuf, sizeof(valBuf), "X %.2f  Y %.2f", cursorX_, -cursorY_);
            }
            DrawCenteredText(natives, valBuf, centerX, centerY + 0.002f, 0.42f, 255, 255, 255, 255);
        }

        DrawCenteredText(
            natives,
            "Mouse/Stick: Select   Click/R2: Confirm   RMB/Back: Return   F7/Mouse4/ESC: Close",
            centerX,
            0.915f,
            0.27f,
            195,
            235,
            205,
            225
        );
    }

    struct WheelPalette {
        const char* timecycle;  // the screen tint the Weapon Wheel uses for this character
        float accent[3];
    };

    // Michael blue, Franklin green, Trevor orange (any other ped keeps the Franklin green)
    WheelPalette PaletteForActivePed() const {
        static constexpr WheelPalette kMichael = {"hud_def_desat_Michael", {0.35f, 0.68f, 1.0f}};
        static constexpr WheelPalette kFranklin = {"hud_def_desat_Franklin", {0.35f, 1.0f, 0.55f}};
        static constexpr WheelPalette kTrevor = {"hud_def_desat_Trevor", {1.0f, 0.62f, 0.22f}};
        if (!bindings_.colorFollowsCharacter) return kFranklin;
        const std::string pedName = VToonAnimatorRuntime::Instance().GetActivePedName();
        if (pedName == "player_zero") return kMichael;
        if (pedName == "player_two") return kTrevor;
        return kFranklin;
    }

    // Short key name for the on-screen hints (F-keys, letters, digits, the common mouse buttons)
    static std::string VkLabel(int vkCode) {
        if (vkCode >= VK_F1 && vkCode <= VK_F12) return "F" + std::to_string(vkCode - VK_F1 + 1);
        if ((vkCode >= 'A' && vkCode <= 'Z') || (vkCode >= '0' && vkCode <= '9')) return std::string(1, static_cast<char>(vkCode));
        if (vkCode == VK_XBUTTON1) return "M4";
        if (vkCode == VK_XBUTTON2) return "M5";
        if (vkCode == VK_MBUTTON) return "M3";
        if (vkCode == VK_TAB) return "Tab";
        if (vkCode == VK_SPACE) return "Space";
        return "Key";
    }

    void PublishSnapshot() {
        VToonAnimatorRuntime& animInst = VToonAnimatorRuntime::Instance();
        RadialRenderSnapshot nextSnap;
        nextSnap.isVisible = IsOpen();
        nextSnap.wheelMode = wheelMode_;
        nextSnap.hoveredSector = hoveredSector_;
        nextSnap.sectorCount = (wheelMode_ == RadialWheelMode::MenuWheelMode) ? SectorCount() : 0;
        nextSnap.inSubMenu = (pageStack_.size() > 1u);
        nextSnap.cursorNormX = cursorX_;
        nextSnap.cursorNormY = cursorY_;
        nextSnap.puppetValue = puppetVal_;
        nextSnap.greenStrength = bindings_.greenTintStrength;
        nextSnap.iconAtlasPath = animInst.GetIconAtlasPath();
        const WheelPalette palette = PaletteForActivePed();
        for (int chan = 0; chan < 3; ++chan) nextSnap.accent[chan] = palette.accent[chan];
        nextSnap.slowMotionHint = VkLabel(bindings_.slowMotionToggleKeys.empty() ? 0 : bindings_.slowMotionToggleKeys[0]) +
                                  ": Slow motion " + (slowMotionLive_ ? "ON" : "OFF");
        nextSnap.footerHint = "Mouse/Stick: Select  |  Click/R2: Confirm  |  RMB/Back: Return  |  F7/Mouse4/ESC: Close";

        if (nextSnap.isVisible && wheelMode_ == RadialWheelMode::MenuWheelMode) {
            nextSnap.centerTitle = currentPage_.pageTitle.empty() ? "Expressions" : currentPage_.pageTitle;
            nextSnap.centerSubtitle = (pageStack_.size() > 1u) ? "BACK" : "CLOSE";
            for (size_t secIdx = 0u; secIdx < 8u && secIdx < currentPage_.controls.size(); ++secIdx) {
                const AnimMenuControl& ctrlRef = currentPage_.controls[secIdx];
                RadialSectorSnap& secOut = nextSnap.sectors[secIdx];
                secOut.isPresent = true;
                secOut.isSubMenu = (ctrlRef.typeId == 103);
                secOut.isPuppet = (ctrlRef.typeId >= 201 && ctrlRef.typeId <= 203);
                if (ctrlRef.typeId == 102 && !ctrlRef.paramName.empty()) {
                    const float targetVal = (std::fabs(ctrlRef.paramValue) > 1e-4f) ? ctrlRef.paramValue : 1.0f;
                    secOut.isToggleOn = std::fabs(animInst.GetParamFloat(ctrlRef.paramName, 0.0f) - targetVal) < 0.05f;
                }
                secOut.labelText = ctrlRef.ctrlName;
                if (secOut.isSubMenu) secOut.labelText += " >";
                else if (secOut.isToggleOn) secOut.labelText += " [ON]";
                else if (ctrlRef.typeId == 203) secOut.labelText += " (%)";
                secOut.hasIcon = ctrlRef.hasIconUv;
                for (int uvIdx = 0; uvIdx < 4; ++uvIdx) secOut.iconUv[uvIdx] = ctrlRef.iconUv[uvIdx];
            }
        } else if (nextSnap.isVisible) {
            nextSnap.centerTitle = activePuppet_.ctrlName;
            char valBuf[48] = {};
            if (wheelMode_ == RadialWheelMode::RadialPuppetMode) {
                std::snprintf(valBuf, sizeof(valBuf), "%.0f%%", puppetVal_ * 100.0f);
            } else {
                std::snprintf(valBuf, sizeof(valBuf), "X %.2f  Y %.2f", cursorX_, -cursorY_);
            }
            nextSnap.centerSubtitle = valBuf;
        }
        std::lock_guard<std::mutex> lockGuard(snapMutex_);
        renderSnap_ = std::move(nextSnap);
    }

    std::string gameRootDir_;
    AnimatorControlBindings bindings_;
    RadialWheelMode wheelMode_ = RadialWheelMode::ClosedMode;
    bool openedViaHold_ = false;
    bool autotestOverride_ = false;
    bool waitPadConfirmRelease_ = false;
    int hoveredSector_ = -1;
    float cursorX_ = 0.0f;
    float smoothDx_ = 0.0f;
    float smoothDy_ = 0.0f;
    int64_t lastLookMs_ = 0;
    bool slowMotionLive_ = true;
    // What the wheel changed in the game, so closing it undoes only that (never another mod's slow motion or tint)
    mutable bool appliedTimeScale_ = false;
    mutable bool appliedTint_ = false;
    bool prevSlowToggleDown_ = false;
    float cursorY_ = 0.0f;
    float puppetVal_ = 0.0f;
    std::vector<std::string> pageStack_;
    std::string lastMenuKey_;
    AnimMenuPage currentPage_;
    AnimMenuControl activePuppet_;

    bool prevToggleDown_ = false;
    bool prevHoldDown_ = false;
    bool prevConfirmDown_ = false;
    bool prevBackDown_ = false;
    bool prevCloseDown_ = false;
    bool prevPadComboDown_ = false;
    bool prevPadConfirmDown_ = false;
    bool prevPadBackDown_ = false;

    mutable std::mutex snapMutex_;
    RadialRenderSnapshot renderSnap_;
};

}  // namespace gtav_vtoon
