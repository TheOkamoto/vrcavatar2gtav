#pragma once
/*
 * vtoon_autotest.hpp
 * ==================
 * Automated in-game screenshots for testing VToon changes without a person at the keyboard.
 * Off unless GTAVVToon_autotest.ini sits next to the ASI (the runner script vtoon_autotest_run.ps1
 * writes it before starting the game and deletes it afterwards).
 *
 * Once story mode is loaded it, for every [ShotN] section: switches the player model, freezes the
 * ped, sets the hour, places a scripted camera around the head ("face") or the whole body ("body")
 * at the given azimuth, waits for the frame to settle and saves it through vtoon_frame_capture.hpp.
 * When all shots are written it restores the gameplay camera and writes done.txt, which tells the
 * runner it can close the game.
 *
 * [Run]   output_dir (folder under the game dir), settle_ms, hour, weather, show_debug_hud,
 *         teleport = x, y, z, heading (optional), shot_count
 * [ShotN] name, model (ped model name, empty keeps the current one), frame (face | body),
 *         azimuth (degrees around the ped, 0 = in front, 90 = its right side), hour (optional),
 *         distance and fov (optional overrides), teleport = x, y, z, heading (optional: moves the
 *         player there before this shot, e.g. outdoors in the sun; later shots stay at that spot)
 */

#include <windows.h>

#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <string>
#include <vector>

#include "vtoon_animator_runtime.hpp"
#include "vtoon_debug_hud_info.hpp"
#include "vtoon_frame_capture.hpp"
#include "vtoon_native_call.hpp"
#include "vtoon_radial_menu.hpp"

namespace gtav_vtoon {

class VToonAutoTest {
public:
    static VToonAutoTest& Instance() {
        static VToonAutoTest testInst;
        return testInst;
    }

    // Reads GTAVVToon_autotest.ini from the game folder; the test stays off when it is missing
    void Load(HMODULE ownModule) {
        wchar_t modPath[MAX_PATH] = {};
        if (!ownModule || !GetModuleFileNameW(ownModule, modPath, MAX_PATH)) return;
        std::wstring gameDir(modPath);
        gameDir = gameDir.substr(0, gameDir.find_last_of(Wide("\\/")) + 1);
        const std::wstring iniPath = gameDir + Wide("GTAVVToon_autotest.ini");
        if (GetFileAttributesW(iniPath.c_str()) == INVALID_FILE_ATTRIBUTES) return;
        outDir_ = gameDir + ReadText(iniPath, Wide("Run"), Wide("output_dir"), Wide("vtoon_autotest"));
        CreateDirectoryW(outDir_.c_str(), nullptr);
        settleMs_ = static_cast<uint64_t>(IniInt(iniPath, Wide("Run"), Wide("settle_ms"), 2500));
        runHour_ = static_cast<int>(IniInt(iniPath, Wide("Run"), Wide("hour"), 13));
        weatherName_ = Narrow(ReadText(iniPath, Wide("Run"), Wide("weather"), Wide("EXTRASUNNY")));
        showHud_ = IniInt(iniPath, Wide("Run"), Wide("show_debug_hud"), 0) != 0;
        hasTeleport_ = ParseTeleport(ReadText(iniPath, Wide("Run"), Wide("teleport"), Wide("")), teleportPos_);
        const int shotCount = static_cast<int>(IniInt(iniPath, Wide("Run"), Wide("shot_count"), 0));
        for (int shotIdx = 1; shotIdx <= shotCount; ++shotIdx) shotList_.push_back(ReadShot(iniPath, shotIdx));
        testStage_ = shotList_.empty() ? kStageIdle : kStageWaitWorld;
        AppendStatus("autotest loaded, shots=" + std::to_string(shotList_.size()));
    }

    bool ShowHud() const { return showHud_; }
    bool IsActive() const { return testStage_ != kStageIdle && testStage_ != kStageDone; }

    // Advances the test by one script frame; true while the test owns the camera
    bool Tick(VToonNativeInvoker& natives, const VToonDebugHudInfo& hudInfo) {
        if (testStage_ == kStageIdle || testStage_ == kStageDone || !natives.IsBound()) return false;
        const uint64_t nowMs = GetTickCount64();
        if (testStage_ >= kStageSetup && testStage_ < kStageFinish) { // story scripts turn the HUD back on after a model switch
            natives.Call(kDisplayHud, false);
            natives.Call(kDisplayRadar, false);
            natives.Call(kHideHudComponent, kHelpTextComponent);
        }
        switch (testStage_) {
            case kStageWaitWorld: TickWaitWorld(natives, nowMs); break;
            case kStageSetup: TickSetup(natives, nowMs, hudInfo); break;
            case kStageModel: TickModel(natives, nowMs); break;
            case kStagePose: TickPose(natives, nowMs); break;
            case kStageFrame: TickFrame(natives, nowMs); break;
            case kStageSettle: TickSettle(natives, nowMs); break;
            case kStageCapture: TickCapture(nowMs); break;
            case kStageFinish: TickFinish(natives); break;
            default: break;
        }
        return testStage_ != kStageDone;
    }

private:
    enum TestStage { kStageIdle, kStageWaitWorld, kStageSetup, kStageModel, kStagePose, kStageFrame, kStageSettle, kStageCapture, kStageFinish, kStageDone };

    struct ShotSpec {
        std::string shotName;
        std::string modelName;
        bool bodyFrame = false;
        float azimuthDeg = 0.0f;
        int shotHour = -1;
        float camDistance = 0.0f;
        float camFov = 0.0f;
        float teleportPos[4] = {};
        bool hasTeleport = false;
        std::string setParamExpr;
        bool openWheel = false;
        bool closeWheel = false;
        int selectSector = -2;
    };

    // Native hashes, all checked against the table another ScriptHookV mod calls on this game build
    static constexpr uint64_t kPlayerId = 0x4F8644AF03D0E0D6ull;
    static constexpr uint64_t kPlayerPedId = 0xD80958FC74E988A6ull;
    static constexpr uint64_t kSetPlayerModel = 0x00A1CADD00108836ull;
    static constexpr uint64_t kRequestModel = 0x963D27A58DF860ACull;
    static constexpr uint64_t kHasModelLoaded = 0x98A4EB5D89A0C952ull;
    static constexpr uint64_t kModelNoLongerNeeded = 0xE532F5D78798DAABull;
    static constexpr uint64_t kDefaultComponents = 0x45EEE61580806D63ull;
    static constexpr uint64_t kGetEntityHeading = 0xE83D4F9BA2A38914ull;
    static constexpr uint64_t kSetEntityHeading = 0x8E2530AA8ADA980Eull;
    static constexpr uint64_t kGetEntityCoords = 0x3FEF770D40960D5Aull;
    static constexpr uint64_t kSetEntityCoords = 0x06843DA7060A026Bull;
    static constexpr uint64_t kGetPedBoneCoords = 0x17C07FC640E86B4Eull;
    static constexpr uint64_t kClearTasksNow = 0xAAA34F8A7CB32098ull;
    static constexpr uint64_t kTaskStandStill = 0x919BE13EED931959ull;
    static constexpr uint64_t kFreezePosition = 0x428CA6DBD1094446ull;
    static constexpr uint64_t kSetInvincible = 0x3882114BDE571AD4ull;
    static constexpr uint64_t kSetClockTime = 0x47C3B5848C3E45D8ull;
    static constexpr uint64_t kPauseClock = 0x4055E40BD2DBEC1Dull;
    static constexpr uint64_t kWeatherPersist = 0xED712CA327900C8Aull;
    static constexpr uint64_t kCreateCamParams = 0xB51194800B257161ull;
    static constexpr uint64_t kSetCamActive = 0x026FB97D0A425F84ull;
    static constexpr uint64_t kRenderScriptCams = 0x07E5B515DB0636FCull;
    static constexpr uint64_t kPointCamAtCoord = 0xF75497BB865F0803ull;
    static constexpr uint64_t kDestroyCam = 0x865908C81A2C22E9ull;
    static constexpr uint64_t kLoadingScreenActive = 0x10D0A8F259E93EC9ull;
    static constexpr uint64_t kSwitchInProgress = 0xD9D2CFFF49FAB35Full;
    static constexpr uint64_t kEntityExists = 0x7239B21A38F536BAull;
    static constexpr uint64_t kScreenFadeIn = 0xD4E8E24955024033ull;
    static constexpr uint64_t kCollisionAtCoord = 0x07503F7948F491A7ull;
    static constexpr uint64_t kSetWantedLevel = 0x39FF19C64EF7DA5Bull;
    static constexpr uint64_t kSetMaxWanted = 0xAA5F02DB48D704B9ull;
    static constexpr uint64_t kDisplayHud = 0xA6294919E56FF02Aull;
    static constexpr uint64_t kDisplayRadar = 0xA0EBB943C300E693ull;
    static constexpr uint64_t kHideHudComponent = 0x6806C51AD12B83B8ull;
    static constexpr int kHelpTextComponent = 10;
    static constexpr uint64_t kLookAtCoord = 0x6FA46612594F7973ull;
    static constexpr uint64_t kAmbientAnims = 0x6373D1349925A70Eull;
    static constexpr uint64_t kGestureAnims = 0xBAF20C5432058024ull;
    static constexpr int kHeadBoneId = 31086;  // SKEL_Head

    // ASCII literal to wide string (keeps wide literals out of the source)
    static std::wstring Wide(const char* asciiText) {
        std::wstring wideText;
        for (const char* charPtr = asciiText; *charPtr; ++charPtr) wideText.push_back(static_cast<wchar_t>(*charPtr));
        return wideText;
    }

    static int IniInt(const std::wstring& iniPath, const std::wstring& secName, const std::wstring& keyName, int fallbackVal) {
        return static_cast<int>(GetPrivateProfileIntW(secName.c_str(), keyName.c_str(), fallbackVal, iniPath.c_str()));
    }

    static std::wstring ReadText(const std::wstring& iniPath, const std::wstring& secName, const std::wstring& keyName,
                                 const std::wstring& fallbackVal) {
        wchar_t textBuf[512] = {};
        GetPrivateProfileStringW(secName.c_str(), keyName.c_str(), fallbackVal.c_str(), textBuf, 512, iniPath.c_str());
        std::wstring textVal(textBuf);
        const size_t cutPos = textVal.find(static_cast<wchar_t>(';'));
        if (cutPos != std::wstring::npos) textVal = textVal.substr(0, cutPos);
        while (!textVal.empty() && (textVal.back() == ' ' || textVal.back() == '\t')) textVal.pop_back();
        return textVal;
    }

    static std::string Narrow(const std::wstring& wideText) {
        std::string narrowText;
        for (wchar_t wideChar : wideText) narrowText.push_back(static_cast<char>(wideChar < 128 ? wideChar : static_cast<wchar_t>('_')));
        return narrowText;
    }

    static ShotSpec ReadShot(const std::wstring& iniPath, int shotIdx) {
        const std::wstring secName = Wide("Shot") + std::to_wstring(shotIdx);
        ShotSpec shotSpec;
        shotSpec.shotName = Narrow(ReadText(iniPath, secName.c_str(), Wide("name"), Wide("shot") + std::to_wstring(shotIdx)));
        shotSpec.modelName = Narrow(ReadText(iniPath, secName.c_str(), Wide("model"), Wide("")));
        shotSpec.bodyFrame = ReadText(iniPath, secName.c_str(), Wide("frame"), Wide("face")) == Wide("body");
        shotSpec.azimuthDeg = std::wcstof(ReadText(iniPath, secName.c_str(), Wide("azimuth"), Wide("0")).c_str(), nullptr);
        shotSpec.shotHour = static_cast<int>(IniInt(iniPath, secName.c_str(), Wide("hour"), -1));
        shotSpec.camDistance = std::wcstof(ReadText(iniPath, secName.c_str(), Wide("distance"), Wide("0")).c_str(), nullptr);
        shotSpec.camFov = std::wcstof(ReadText(iniPath, secName.c_str(), Wide("fov"), Wide("0")).c_str(), nullptr);
        shotSpec.hasTeleport = ParseTeleport(ReadText(iniPath, secName.c_str(), Wide("teleport"), Wide("")), shotSpec.teleportPos);
        shotSpec.setParamExpr = Narrow(ReadText(iniPath, secName.c_str(), Wide("set_param"), Wide("")));
        shotSpec.openWheel = IniInt(iniPath, secName.c_str(), Wide("open_wheel"), 0) != 0;
        shotSpec.closeWheel = IniInt(iniPath, secName.c_str(), Wide("close_wheel"), 0) != 0;
        shotSpec.selectSector = IniInt(iniPath, secName.c_str(), Wide("select_sector"), -2);
        return shotSpec;
    }

    // Jenkins one-at-a-time hash of the lowercase name, the game's model hash
    static uint32_t JoaatHash(const std::string& nameText) {
        uint32_t hashVal = 0;
        for (char nameChar : nameText) {
            hashVal += static_cast<uint32_t>(static_cast<unsigned char>((nameChar >= 'A' && nameChar <= 'Z') ? nameChar + 32 : nameChar));
            hashVal += hashVal << 10;
            hashVal ^= hashVal >> 6;
        }
        hashVal += hashVal << 3;
        hashVal ^= hashVal >> 11;
        hashVal += hashVal << 15;
        return hashVal;
    }

    void AppendStatus(const std::string& lineText) {
        FILE* statusFile = _wfopen((outDir_ + Wide("\\status.txt")).c_str(), Wide("a").c_str());
        if (!statusFile) return;
        std::fprintf(statusFile, "%s\n", lineText.c_str());
        std::fclose(statusFile);
    }

    void TickWaitWorld(VToonNativeInvoker& natives, uint64_t nowMs) {
        const int pedHandle = natives.CallInt(kPlayerPedId);
        const bool worldReady = natives.CallInt(kLoadingScreenActive) == 0 && natives.CallInt(kSwitchInProgress) == 0 &&
                                natives.CallInt(kEntityExists, pedHandle) != 0;
        if (!worldReady) {
            readySinceMs_ = 0;
            return;
        }
        if (readySinceMs_ == 0) readySinceMs_ = nowMs;
        if (nowMs - readySinceMs_ >= 4000) testStage_ = kStageSetup;
    }

    void TickSetup(VToonNativeInvoker& natives, uint64_t nowMs, const VToonDebugHudInfo& hudInfo) {
        const int playerId = natives.CallInt(kPlayerId);
        const int pedHandle = natives.CallInt(kPlayerPedId);
        natives.Call(kSetMaxWanted, 0);
        natives.Call(kSetWantedLevel, playerId, 0, false);
        natives.Call(kScreenFadeIn, 0);
        natives.Call(kDisplayHud, false);
        natives.Call(kDisplayRadar, false);
        natives.Call(kWeatherPersist, weatherName_.c_str());
        natives.Call(kSetClockTime, runHour_, 0, 0);
        natives.Call(kPauseClock, true);
        if (hasTeleport_) MovePlayer(natives, pedHandle, teleportPos_);
        AppendStatus("settings debug_mode=" + std::to_string(hudInfo.debugMode) + " hair_zwrite=" + std::to_string(hudInfo.hairZWrite ? 1 : 0) +
                     " hair_unity_alpha=" + std::to_string(hudInfo.hairUnityAlpha ? 1 : 0) +
                     " alpha_light_transfer=" + std::to_string(hudInfo.alphaLightTransfer ? 1 : 0));
        waitUntilMs_ = nowMs + (hasTeleport_ ? 4000 : 500);
        shotCursor_ = 0;
        testStage_ = kStageModel;
    }

    // "x, y, z, heading" -> outPos; false when the text is empty or incomplete
    static bool ParseTeleport(const std::wstring& teleportText, float (&outPos)[4]) {
        return std::swscanf(teleportText.c_str(), Wide("%f , %f , %f , %f").c_str(), &outPos[0], &outPos[1], &outPos[2], &outPos[3]) == 4;
    }

    static void MovePlayer(VToonNativeInvoker& natives, int pedHandle, const float (&targetPos)[4]) {
        natives.Call(kFreezePosition, pedHandle, false);
        natives.Call(kSetEntityCoords, pedHandle, targetPos[0], targetPos[1], targetPos[2], false, false, false, true);
        natives.Call(kSetEntityHeading, pedHandle, targetPos[3]);
        natives.Call(kCollisionAtCoord, targetPos[0], targetPos[1], targetPos[2]);
    }

    void TickModel(VToonNativeInvoker& natives, uint64_t nowMs) {
        if (nowMs < waitUntilMs_) return;
        const ShotSpec& shotSpec = shotList_[shotCursor_];
        if (shotSpec.hasTeleport && teleportedShot_ != shotCursor_ + 1) { // move first, let the area stream in
            MovePlayer(natives, natives.CallInt(kPlayerPedId), shotSpec.teleportPos);
            teleportedShot_ = shotCursor_ + 1;
            waitUntilMs_ = nowMs + 5000;
            return;
        }
        const uint32_t modelHash = shotSpec.modelName.empty() ? 0u : JoaatHash(shotSpec.modelName);
        if (modelHash == 0u || modelHash == currentModel_) {
            testStage_ = kStagePose;
            return;
        }
        if (modelRequestMs_ == 0) modelRequestMs_ = nowMs;
        natives.Call(kRequestModel, modelHash);
        if (natives.CallInt(kHasModelLoaded, modelHash) == 0) {
            if (nowMs - modelRequestMs_ > 15000) {
                AppendStatus("model load timeout: " + shotSpec.modelName);
                modelRequestMs_ = 0;
                testStage_ = kStagePose;
            }
            return;
        }
        natives.Call(kSetPlayerModel, natives.CallInt(kPlayerId), modelHash);
        natives.Call(kDefaultComponents, natives.CallInt(kPlayerPedId));
        natives.Call(kModelNoLongerNeeded, modelHash);
        currentModel_ = modelHash;
        modelRequestMs_ = 0;
        waitUntilMs_ = nowMs + 3000;
    }

    // Stops and freezes the ped, then waits so the camera is placed from its settled heading
    void TickPose(VToonNativeInvoker& natives, uint64_t nowMs) {
        if (nowMs < waitUntilMs_) return;
        const ShotSpec& shotSpec = shotList_[shotCursor_];
        const int pedHandle = natives.CallInt(kPlayerPedId);
        natives.Call(kSetInvincible, pedHandle, true);
        natives.Call(kClearTasksNow, pedHandle);
        natives.Call(kTaskStandStill, pedHandle, -1);
        natives.Call(kFreezePosition, pedHandle, true);
        natives.Call(kAmbientAnims, pedHandle, false);
        natives.Call(kGestureAnims, pedHandle, false);
        // Peds turn their head toward points of interest; keep it looking straight ahead
        const VToonNativeVec3 headPos = natives.CallVec3(kGetPedBoneCoords, pedHandle, kHeadBoneId, 0.0f, 0.0f, 0.0f);
        const float lookRad = natives.CallFloat(kGetEntityHeading, pedHandle) * 0.0174533f;
        natives.Call(kLookAtCoord, pedHandle, headPos.posX - std::sin(lookRad) * 5.0f, headPos.posY + std::cos(lookRad) * 5.0f,
                     headPos.posZ, -1, 0, 2);
        natives.Call(kSetClockTime, shotSpec.shotHour >= 0 ? shotSpec.shotHour : runHour_, 0, 0);
        waitUntilMs_ = nowMs + 1500;
        testStage_ = kStageFrame;
    }

    void TickFrame(VToonNativeInvoker& natives, uint64_t nowMs) {
        if (nowMs < waitUntilMs_) return;
        const ShotSpec& shotSpec = shotList_[shotCursor_];
        const int pedHandle = natives.CallInt(kPlayerPedId);
        VToonNativeVec3 aimPos = shotSpec.bodyFrame ? natives.CallVec3(kGetEntityCoords, pedHandle, true)
                                                     : natives.CallVec3(kGetPedBoneCoords, pedHandle, kHeadBoneId, 0.0f, 0.0f, 0.0f);
        aimPos.posZ += shotSpec.bodyFrame ? 0.05f : 0.02f;
        frameHeading_ = natives.CallFloat(kGetEntityHeading, pedHandle);
        const float headRad = frameHeading_ * 0.0174533f;
        const float aziRad = shotSpec.azimuthDeg * 0.0174533f;
        const float fwdX = -std::sin(headRad);
        const float fwdY = std::cos(headRad);
        const float dirX = fwdX * std::cos(aziRad) + std::cos(headRad) * std::sin(aziRad);
        const float dirY = fwdY * std::cos(aziRad) + std::sin(headRad) * std::sin(aziRad);
        const float camDist = shotSpec.camDistance > 0.0f ? shotSpec.camDistance : (shotSpec.bodyFrame ? 2.4f : 0.95f);
        const float camFov = shotSpec.camFov > 0.0f ? shotSpec.camFov : (shotSpec.bodyFrame ? 40.0f : 35.0f);
        if (camHandle_ != 0) natives.Call(kDestroyCam, camHandle_, false);
        camHandle_ = natives.CallInt(kCreateCamParams, "DEFAULT_SCRIPTED_CAMERA", aimPos.posX + dirX * camDist,
                                     aimPos.posY + dirY * camDist, aimPos.posZ + (shotSpec.bodyFrame ? 0.15f : 0.0f), 0.0f, 0.0f,
                                     0.0f, camFov, true, 2);
        natives.Call(kPointCamAtCoord, camHandle_, aimPos.posX, aimPos.posY, aimPos.posZ);
        natives.Call(kSetCamActive, camHandle_, true);
        natives.Call(kRenderScriptCams, true, false, 0, true, false);
        ApplyAnimatorShotActions(natives, shotSpec);
        waitUntilMs_ = nowMs + settleMs_;
        testStage_ = kStageSettle;
    }

    static void ApplyAnimatorShotActions(VToonNativeInvoker& natives, const ShotSpec& shotSpec) {
        if (!shotSpec.setParamExpr.empty()) {
            const size_t eqPos = shotSpec.setParamExpr.find('=');
            if (eqPos != std::string::npos && eqPos > 0u) {
                const std::string prmName = shotSpec.setParamExpr.substr(0, eqPos);
                const float prmVal = static_cast<float>(std::atof(shotSpec.setParamExpr.c_str() + eqPos + 1));
                VToonAnimatorRuntime::Instance().SetParameter(prmName, prmVal);
            }
        }
        if (shotSpec.openWheel) {
            VToonRadialMenu::Instance().AutotestOpenWheel(natives);
        }
        if (shotSpec.selectSector >= -1 && shotSpec.selectSector < 8) {
            VToonRadialMenu::Instance().AutotestSelectSector(natives, shotSpec.selectSector);
        }
        if (shotSpec.closeWheel) {
            VToonRadialMenu::Instance().AutotestCloseWheel(natives);
        }
    }

    void TickSettle(VToonNativeInvoker& natives, uint64_t nowMs) {
        if (nowMs < waitUntilMs_) return;
        const float shotHeading = natives.CallFloat(kGetEntityHeading, natives.CallInt(kPlayerPedId));
        char fileName[160] = {};
        std::snprintf(fileName, sizeof(fileName), "%02d_%s.png", static_cast<int>(shotCursor_) + 1, shotList_[shotCursor_].shotName.c_str());
        char headingText[96] = {};
        std::snprintf(headingText, sizeof(headingText), " (heading at camera %.1f, at shot %.1f)", frameHeading_, shotHeading);
        lastFile_ = fileName;
        lastNote_ = std::string(headingText) + " | " +
            VToonAnimatorRuntime::Instance().DescribeStateSummary() + " | " +
            VToonRadialMenu::Instance().DescribeWheelState();
        VToonFrameCapture::Instance().Request(outDir_ + Wide("\\") + std::wstring(lastFile_.begin(), lastFile_.end()));
        waitUntilMs_ = nowMs + 6000;
        testStage_ = kStageCapture;
    }

    void TickCapture(uint64_t nowMs) {
        const int captureState = VToonFrameCapture::Instance().State();
        const bool captureEnded = captureState == VToonFrameCapture::kCaptureDone || captureState == VToonFrameCapture::kCaptureFailed;
        if (!captureEnded && nowMs < waitUntilMs_) return;
        AppendStatus((captureState == VToonFrameCapture::kCaptureDone ? "saved " : "capture failed ") + lastFile_ + lastNote_);
        VToonFrameCapture::Instance().Reset();
        ++shotCursor_;
        testStage_ = shotCursor_ < shotList_.size() ? kStageModel : kStageFinish;
    }

    void TickFinish(VToonNativeInvoker& natives) {
        VToonRadialMenu::Instance().AutotestCloseWheel(natives);
        const int pedHandle = natives.CallInt(kPlayerPedId);
        natives.Call(kRenderScriptCams, false, false, 0, true, false);
        if (camHandle_ != 0) natives.Call(kDestroyCam, camHandle_, false);
        camHandle_ = 0;
        natives.Call(kFreezePosition, pedHandle, false);
        natives.Call(kDisplayHud, true);
        natives.Call(kDisplayRadar, true);
        natives.Call(kPauseClock, false);
        FILE* doneFile = _wfopen((outDir_ + Wide("\\done.txt")).c_str(), Wide("w").c_str());
        if (doneFile) {
            std::fprintf(doneFile, "shots=%d\n", static_cast<int>(shotList_.size()));
            std::fclose(doneFile);
        }
        testStage_ = kStageDone;
    }

    std::wstring outDir_;
    std::string weatherName_;
    std::string lastFile_;
    std::string lastNote_;
    float frameHeading_ = 0.0f;
    std::vector<ShotSpec> shotList_;
    TestStage testStage_ = kStageIdle;
    uint64_t settleMs_ = 2500;
    uint64_t readySinceMs_ = 0;
    uint64_t waitUntilMs_ = 0;
    uint64_t modelRequestMs_ = 0;
    size_t shotCursor_ = 0;
    uint32_t currentModel_ = 0;
    int runHour_ = 13;
    int camHandle_ = 0;
    float teleportPos_[4] = {};
    bool hasTeleport_ = false;
    size_t teleportedShot_ = 0;
    bool showHud_ = false;
};

}  // namespace gtav_vtoon
