#pragma once
/*
 * u2r_animator_autotest.hpp
 * ===========================
 * Independent automated in-game test runner for the VRChat Animator runtime,
 * Weapon-Wheel radial menu, and live ped animations. Triggered ONLY when
 * `GTAVAnimator_autotest.ini` sits next to `GTAVVToon.asi`, leaving Claude's
 * `vtoon_autotest.hpp` (`GTAVVToon_autotest.ini`) completely untouched.
 *
 * Unlike VToon's static lookdev autotest, this runner does NOT freeze the ped
 * or call `TaskStandStill` / `ClearTasksNow` on animation shots (`freeze_ped=0`),
 * so emotes, dances, and poses play freely across frames and are captured live.
 * Locomotion shots: `place=x,y,z,heading` moves the ped to open ground, `move=walk|run|sprint|stop`
 * drives it and `follow=1` keeps the camera attached while it moves.
 * Story characters: `npc=<model>` spawns that ped in front of the player and frames it, `cutscene=<name>`
 * plays a story cutscene with its own camera (consecutive shots with the same name keep it running).
 */

#include <windows.h>

#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <string>
#include <vector>

#include "u2r_animator_driver.hpp"
#include "u2r_animator_runtime.hpp"
#include "u2r_autotest_actors.hpp"
#include "../vtoon_frame_capture.hpp"
#include "../vtoon_native_call.hpp"
#include "u2r_radial_menu.hpp"

namespace gtav_vtoon {

class VToonAnimatorAutoTest {
public:
    static VToonAnimatorAutoTest& Instance() {
        static VToonAnimatorAutoTest testInst;
        return testInst;
    }

    void Load(HMODULE ownModule) {
        wchar_t modPath[MAX_PATH] = {};
        if (!ownModule || !GetModuleFileNameW(ownModule, modPath, MAX_PATH)) return;
        std::wstring gameDir(modPath);
        gameDir = gameDir.substr(0, gameDir.find_last_of(Wide("\\/")) + 1);
        const std::wstring iniPath = gameDir + Wide("GTAVAnimator_autotest.ini");
        if (GetFileAttributesW(iniPath.c_str()) == INVALID_FILE_ATTRIBUTES) return;
        outDir_ = gameDir + ReadText(iniPath, Wide("Run"), Wide("output_dir"), Wide("vtoon_autotest_animator"));
        CreateDirectoryW(outDir_.c_str(), nullptr);
        settleMs_ = static_cast<uint64_t>(IniInt(iniPath, Wide("Run"), Wide("settle_ms"), 2200));
        runHour_ = static_cast<int>(IniInt(iniPath, Wide("Run"), Wide("hour"), 13));
        weatherName_ = Narrow(ReadText(iniPath, Wide("Run"), Wide("weather"), Wide("EXTRASUNNY")));
        const int shotCount = static_cast<int>(IniInt(iniPath, Wide("Run"), Wide("shot_count"), 0));
        for (int shotIdx = 1; shotIdx <= shotCount; ++shotIdx) shotList_.push_back(ReadShot(iniPath, shotIdx));
        testStage_ = shotList_.empty() ? kStageIdle : kStageWaitWorld;
        AppendStatus("animator_autotest loaded, shots=" + std::to_string(shotList_.size()));
    }

    /** Shot being run, top left, so a screenshot or a video frame says which character and step it shows. */
    void DrawShotLabel(VToonNativeInvoker& natives) {
        if (labelText_.empty()) return;
        natives.Call(kSetTextFont, 0);
        natives.Call(kSetTextScale, 0.0f, 0.45f);
        natives.Call(kSetTextColour, 255, 235, 90, 255);
        natives.Call(kSetTextOutline);
        natives.Call(kBeginTextDisplay, "STRING");
        natives.Call(kAddTextPlayerName, labelText_.c_str());
        natives.Call(kEndTextDisplay, 0.012f, 0.012f, 0);
    }

    bool IsActive() const { return testStage_ != kStageIdle && testStage_ != kStageDone; }
    // `allow_input = 1` in a shot: the wheel keeps reading the real keyboard (a test injects the keys), so the real key paths can be tested
    bool WantsUserInput() const { return IsActive() && shotCursor_ < shotList_.size() && shotList_[shotCursor_].allowInput; }

    bool Tick(VToonNativeInvoker& natives) {
        if (!IsActive() || !natives.IsBound()) return false;
        const uint64_t nowMs = GetTickCount64();
        if (testStage_ >= kStageSetup && testStage_ < kStageFinish) {
            natives.Call(kDisplayHud, false);
            natives.Call(kDisplayRadar, false);
            natives.Call(kHideHudComponent, 10);
            natives.Call(kSetMaxWanted, 0);  // test spots include restricted areas: no police
            natives.Call(kPoliceIgnore, natives.CallInt(kPlayerId), true);
            DrawShotLabel(natives);
            BlockPhoneCalls(natives);
        }
        switch (testStage_) {
            case kStageWaitWorld: TickWaitWorld(natives, nowMs); break;
            case kStageSetup: TickSetup(natives, nowMs); break;
            case kStageModel: TickModel(natives, nowMs); break;
            case kStageFrame: TickFrame(natives, nowMs); break;
            case kStageSettle: TickSettle(natives, nowMs); break;
            case kStageCapture: TickCapture(nowMs); break;
            case kStageFinish: TickFinish(natives); break;
            default: break;
        }
        return IsActive();
    }

private:
    // A story call would talk over the shot (and counts as speech for the mouth lock). The run closes the game unsaved.
    void BlockPhoneCalls(VToonNativeInvoker& natives) {
        if (!phoneBlocked_) {
            phoneBlocked_ = true;
            natives.Call(kTerminateScripts, "cellphone_controller");
        }
        if (natives.CallInt(kPhoneCallOngoing) == 0) return;
        natives.Call(kStopConversation, false);
        natives.Call(kDestroyPhone);
    }

    bool phoneBlocked_ = false;
    enum TestStage { kStageIdle, kStageWaitWorld, kStageSetup, kStageModel, kStageFrame, kStageSettle, kStageCapture, kStageFinish, kStageDone };

    struct AnimShotSpec {
        std::string shotName;
        std::string modelName;
        bool bodyFrame = true;
        float azimuthDeg = 0.0f;
        float camDistance = 0.0f;
        float camFov = 0.0f;
        bool freezePed = false;
        bool resetPose = false;
        int waitMs = -1;
        std::string setParamExpr;
        bool openWheel = false;
        bool closeWheel = false;
        int selectSector = -2;
        float puppetValue = -1.0f;  // `puppet_value = 0..1`: turns the radial puppet opened by select_sector / select_path to that value
        std::string selectPath;
        std::string moveGait;
        int baseLayer = -1;    // `base_layer = 0|1`: turns the avatar's VRChat locomotion layer off or on
        bool logPose = false;  // `log_pose = 1`: every frame of the shot goes to pose_log.csv
        std::string placeSpec;
        std::string outfitSpec;  // `outfit = component,drawable,texture`: a clothing variation (3 = torso), as missions force
        bool followCam = false;
        float lookSpinDegPerSec = 0.0f;  // first person: the view turns around this fast (a full circle every 360/spin seconds)
        float lookPitchDeg = 0.0f;       // first person: how far the spinning view tips up and down (sine of the heading)
        bool firstPerson = false;  // `view = first_person`: the game's own first-person camera instead of the framing camera
        float aimHeight = 0.0f;  // raises or lowers what the camera looks at (negative: feet)
        int hour = -1;  // `hour`/`weather`: this shot's light, one run can cover day, dusk and night
        std::string weather;
        std::string npcModel;  // one model, or a comma list for a row of peds side by side
        float rowSpacing = 1.1f;
        int rowFocus = -1;        // `focus = index`: which ped of the row the camera looks at (default: the middle one)
        bool allowInput = false;
        bool hidePlayer = false;  // `hide_player = 1`: keeps the player's own ped out of a wide row shot
        std::string cutsceneName;
        std::string saySpeech;
        float wetHeight = -1.0f;  // `wet_height = metres`: the game soaks the ped up to that height (2 = all over); negative keeps it dry
        bool keepWet = false;  // `keep_wet = 1`: do not clear the ped's wetness when this shot starts (drying after the water)
        int logCb = 0;  // `log_cb = 1`: every second of the shot a live snapshot of gDynamicBakesAndWetness and the ped's water state; 2: all constant buffers too
    };

    static constexpr uint64_t kTerminateScripts = 0x9DC711BC69C548DFull;
    static constexpr uint64_t kStopConversation = 0xD79DEEFB53455EBAull;
    static constexpr uint64_t kPhoneCallOngoing = 0x7497D2CE2C30D24Cull;
    static constexpr uint64_t kDestroyPhone = 0x3BC861DF703E5097ull;
    static constexpr uint64_t kPlayerId = 0x4F8644AF03D0E0D6ull;
    static constexpr uint64_t kPlayerPedId = 0xD80958FC74E988A6ull;
    static constexpr uint64_t kSetPlayerModel = 0x00A1CADD00108836ull;
    static constexpr uint64_t kRequestModel = 0x963D27A58DF860ACull;
    static constexpr uint64_t kHasModelLoaded = 0x98A4EB5D89A0C952ull;
    static constexpr uint64_t kModelNoLongerNeeded = 0xE532F5D78798DAABull;
    static constexpr uint64_t kDefaultComponents = 0x45EEE61580806D63ull;
    static constexpr uint64_t kSetEntityVisible = 0xEA1C610A04DB6BBBull;
    static constexpr uint64_t kSetComponentVariation = 0x262B14F48D29DE80ull;
    static constexpr uint64_t kGetDrawableVariation = 0x67F3780DD425D4FCull;
    static constexpr uint64_t kGetEntityHeading = 0xE83D4F9BA2A38914ull;
    static constexpr uint64_t kGetEntityCoords = 0x3FEF770D40960D5Aull;
    static constexpr uint64_t kGetPedBoneCoords = 0x17C07FC640E86B4Eull;
    static constexpr uint64_t kClearTasksNow = 0xAAA34F8A7CB32098ull;
    static constexpr uint64_t kFreezePosition = 0x428CA6DBD1094446ull;
    static constexpr uint64_t kSetInvincible = 0x3882114BDE571AD4ull;
    static constexpr uint64_t kSetClockTime = 0x47C3B5848C3E45D8ull;
    static constexpr uint64_t kPauseClock = 0x4055E40BD2DBEC1Dull;
    static constexpr uint64_t kWeatherPersist = 0xED712CA327900C8Aull;
    static constexpr uint64_t kSetPedWetnessHeight = 0x44CB6447D2571AA0ull;
    static constexpr uint64_t kSetPedWetnessThisFrame = 0xB5485E4907B53019ull;
    static constexpr uint64_t kClearPedWetness = 0x9C720776DAA43E7Eull;
    static constexpr uint64_t kIsEntityInWater = 0xCFB0A0D8EDD145A3ull;
    static constexpr uint64_t kGetEntitySubmergedLevel = 0xE81AFC1BC4CC41CEull;
    static constexpr uint64_t kIsPedSwimming = 0x9DE327631295B4C2ull;
    static constexpr uint64_t kCreateCamParams = 0xB51194800B257161ull;
    static constexpr uint64_t kSetCamActive = 0x026FB97D0A425F84ull;
    static constexpr uint64_t kSetFollowPedCamViewMode = 0x5A4F9EDF1673F704ull;
    static constexpr uint64_t kSetGameplayCamRelativeHeading = 0xB4EC2312F4E5B1F1ull;
    static constexpr uint64_t kSetGameplayCamRelativePitch = 0x6D0858B8EDFD2B7Dull;
    static constexpr uint64_t kRenderScriptCams = 0x07E5B515DB0636FCull;
    static constexpr uint64_t kPointCamAtCoord = 0xF75497BB865F0803ull;
    static constexpr uint64_t kDestroyCam = 0x865908C81A2C22E9ull;
    static constexpr uint64_t kLoadingScreenActive = 0x10D0A8F259E93EC9ull;
    static constexpr uint64_t kSwitchInProgress = 0xD9D2CFFF49FAB35Full;
    static constexpr uint64_t kEntityExists = 0x7239B21A38F536BAull;
    static constexpr uint64_t kScreenFadeIn = 0xD4E8E24955024033ull;
    static constexpr uint64_t kSetWantedLevel = 0x39FF19C64EF7DA5Bull;
    static constexpr uint64_t kSetMaxWanted = 0xAA5F02DB48D704B9ull;
    static constexpr uint64_t kDisplayHud = 0xA6294919E56FF02Aull;
    static constexpr uint64_t kSetTextFont = 0x66E0276CC5F6B9DAull;
    static constexpr uint64_t kSetTextScale = 0x07C837F9A01C34C9ull;
    static constexpr uint64_t kSetTextColour = 0xBE6B23FFA53FB442ull;
    static constexpr uint64_t kSetTextOutline = 0x2513DFB0FB8400FEull;
    static constexpr uint64_t kBeginTextDisplay = 0x25FBB336DF1804CBull;
    static constexpr uint64_t kAddTextPlayerName = 0x6C188BE134E074AAull;
    static constexpr uint64_t kEndTextDisplay = 0xCD015E5BB0D96A57ull;
    std::string labelText_;  // member: the native keeps the pointer until the frame is drawn
    static constexpr uint64_t kDisplayRadar = 0xA0EBB943C300E693ull;
    static constexpr uint64_t kHideHudComponent = 0x6806C51AD12B83B8ull;
    static constexpr uint64_t kPoliceIgnore = 0x32C62AA929C2DA6Aull;
    static constexpr uint64_t kRequestCollision = 0x07503F7948F491A7ull;
    static constexpr uint64_t kSetFocusPosAndVel = 0xBB7454BAFF08FE25ull;       // the map streams around this point instead of the player
    static constexpr uint64_t kClearFocus = 0x31B73D1EA9F01DA2ull;
    static constexpr uint64_t kNewLoadSceneStartSphere = 0xACCFB4ACF53551B0ull;
    static constexpr uint64_t kNewLoadSceneStop = 0xC197616D221FF4A4ull;
    static constexpr uint64_t kSetEntityCoords = 0x239A3351AC1DA385ull;
    static constexpr uint64_t kSetEntityHeading = 0x8E2530AA8ADA980Eull;
    static constexpr uint64_t kGoStraightToCoord = 0xD76B57B44F1E6F8Bull;
    static constexpr uint64_t kClearTasks = 0xE1EF3C1216AFF2CDull;
    static constexpr uint64_t kAttachCamToEntity = 0xFEDB7D269E8C60E3ull;
    static constexpr uint64_t kPointCamAtEntity = 0x5640BFF86B16E8DCull;
    static constexpr uint64_t kPlayPedAmbientSpeechNative = 0x8E04FEDD28D42462ull;
    static constexpr int kHeadBoneId = 31086;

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

    static uint32_t JoaatHash(const std::string& nameText) {
        uint32_t hashVal = 0u;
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

    static AnimShotSpec ReadShot(const std::wstring& iniPath, int shotIdx) {
        const std::wstring secName = Wide("Shot") + std::to_wstring(shotIdx);
        AnimShotSpec shotSpec;
        shotSpec.shotName = Narrow(ReadText(iniPath, secName.c_str(), Wide("name"), Wide("shot") + std::to_wstring(shotIdx)));
        shotSpec.modelName = Narrow(ReadText(iniPath, secName.c_str(), Wide("model"), Wide("")));
        shotSpec.bodyFrame = ReadText(iniPath, secName.c_str(), Wide("frame"), Wide("body")) == Wide("body");
        shotSpec.azimuthDeg = std::wcstof(ReadText(iniPath, secName.c_str(), Wide("azimuth"), Wide("0")).c_str(), nullptr);
        shotSpec.camDistance = std::wcstof(ReadText(iniPath, secName.c_str(), Wide("distance"), Wide("0")).c_str(), nullptr);
        shotSpec.camFov = std::wcstof(ReadText(iniPath, secName.c_str(), Wide("fov"), Wide("0")).c_str(), nullptr);
        shotSpec.freezePed = IniInt(iniPath, secName.c_str(), Wide("freeze_ped"), 0) != 0;
        shotSpec.resetPose = IniInt(iniPath, secName.c_str(), Wide("reset_pose"), 0) != 0;
        shotSpec.waitMs = IniInt(iniPath, secName.c_str(), Wide("wait_ms"), -1);
        shotSpec.setParamExpr = Narrow(ReadText(iniPath, secName.c_str(), Wide("set_param"), Wide("")));
        shotSpec.openWheel = IniInt(iniPath, secName.c_str(), Wide("open_wheel"), 0) != 0;
        shotSpec.closeWheel = IniInt(iniPath, secName.c_str(), Wide("close_wheel"), 0) != 0;
        shotSpec.selectSector = IniInt(iniPath, secName.c_str(), Wide("select_sector"), -2);
        shotSpec.selectPath = Narrow(ReadText(iniPath, secName.c_str(), Wide("select_path"), Wide("")));
        shotSpec.puppetValue = std::wcstof(ReadText(iniPath, secName.c_str(), Wide("puppet_value"), Wide("-1")).c_str(), nullptr);
        shotSpec.moveGait = Narrow(ReadText(iniPath, secName.c_str(), Wide("move"), Wide("")));
        shotSpec.baseLayer = static_cast<int>(IniInt(iniPath, secName.c_str(), Wide("base_layer"), -1));
        shotSpec.logPose = IniInt(iniPath, secName.c_str(), Wide("log_pose"), 0) != 0;
        shotSpec.placeSpec = Narrow(ReadText(iniPath, secName.c_str(), Wide("place"), Wide("")));
        shotSpec.outfitSpec = Narrow(ReadText(iniPath, secName.c_str(), Wide("outfit"), Wide("")));
        shotSpec.followCam = IniInt(iniPath, secName.c_str(), Wide("follow"), 0) != 0;
        shotSpec.lookSpinDegPerSec = std::wcstof(ReadText(iniPath, secName.c_str(), Wide("look_spin"), Wide("0")).c_str(), nullptr);
        shotSpec.lookPitchDeg = std::wcstof(ReadText(iniPath, secName.c_str(), Wide("look_pitch"), Wide("0")).c_str(), nullptr);
        shotSpec.firstPerson = ReadText(iniPath, secName.c_str(), Wide("view"), Wide("")) == Wide("first_person");
        shotSpec.aimHeight = std::wcstof(ReadText(iniPath, secName.c_str(), Wide("height"), Wide("0")).c_str(), nullptr);
        shotSpec.npcModel = Narrow(ReadText(iniPath, secName.c_str(), Wide("npc"), Wide("")));
        shotSpec.hour = static_cast<int>(IniInt(iniPath, secName.c_str(), Wide("hour"), -1));
        shotSpec.weather = Narrow(ReadText(iniPath, secName.c_str(), Wide("weather"), Wide("")));
        shotSpec.rowSpacing = std::wcstof(ReadText(iniPath, secName.c_str(), Wide("spacing"), Wide("1.1")).c_str(), nullptr);
        shotSpec.rowFocus = static_cast<int>(std::wcstol(ReadText(iniPath, secName.c_str(), Wide("focus"), Wide("-1")).c_str(), nullptr, 10));
        shotSpec.allowInput = ReadText(iniPath, secName.c_str(), Wide("allow_input"), Wide("0")) == Wide("1");
        shotSpec.hidePlayer = ReadText(iniPath, secName.c_str(), Wide("hide_player"), Wide("0")) == Wide("1");
        shotSpec.cutsceneName = Narrow(ReadText(iniPath, secName.c_str(), Wide("cutscene"), Wide("")));
        shotSpec.saySpeech = Narrow(ReadText(iniPath, secName.c_str(), Wide("say"), Wide("")));
        shotSpec.wetHeight = std::wcstof(ReadText(iniPath, secName.c_str(), Wide("wet_height"), Wide("-1")).c_str(), nullptr);
        shotSpec.logCb = static_cast<int>(IniInt(iniPath, secName.c_str(), Wide("log_cb"), 0));
        shotSpec.keepWet = IniInt(iniPath, secName.c_str(), Wide("keep_wet"), 0) != 0;
        return shotSpec;
    }

    // Pelvis, chest, head, then thigh/calf/foot and upper arm/forearm/hand of the left and the right side
    void LogPose(VToonNativeInvoker& natives, const std::string& shotName, uint64_t nowMs) {
        static const std::vector<int> kLogTags = {11816, 24818, 31086, 58271, 63931, 14201, 45509, 61163, 18905,
                                                  51826, 36864, 52301, 40269, 28252, 57005, 39317};  // last: SKEL_Neck_1
        const int ped = natives.CallInt(kPlayerPedId);
        std::vector<float> xyz;
        if (!VToonAnimatorDriver::Instance().PedBonePositions(natives, ped, kLogTags, xyz)) return;
        FILE* logFile = _wfopen((outDir_ + Wide("\\pose_log.csv")).c_str(), Wide("a").c_str());
        if (!logFile) return;
        std::fprintf(logFile, "%s,%llu,%.4f,%.4f", shotName.c_str(), static_cast<unsigned long long>(nowMs),
                     VToonAnimatorRuntime::Instance().GetParamFloat("VelocityX", 0.0f),
                     VToonAnimatorRuntime::Instance().GetParamFloat("VelocityZ", 0.0f));
        for (float value : xyz) std::fprintf(logFile, ",%.4f", value);
        std::fprintf(logFile, "\n");
        std::fclose(logFile);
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

    void TickSetup(VToonNativeInvoker& natives, uint64_t nowMs) {
        const int playerId = natives.CallInt(kPlayerId);
        natives.Call(kSetMaxWanted, 0);
        natives.Call(kSetWantedLevel, playerId, 0, false);
        natives.Call(kScreenFadeIn, 0);
        natives.Call(kDisplayHud, false);
        natives.Call(kDisplayRadar, false);
        natives.Call(kWeatherPersist, weatherName_.c_str());
        natives.Call(kSetClockTime, runHour_, 0, 0);
        natives.Call(kPauseClock, true);
        waitUntilMs_ = nowMs + 500;
        shotCursor_ = 0;
        testStage_ = kStageModel;
    }

    void TickModel(VToonNativeInvoker& natives, uint64_t nowMs) {
        if (nowMs < waitUntilMs_) return;
        const AnimShotSpec& shotSpec = shotList_[shotCursor_];
        labelText_ = std::to_string(shotCursor_ + 1) + "/" + std::to_string(shotList_.size()) + "  " + shotSpec.shotName;
        if (shotSpec.cutsceneName.empty()) actors_.StopCutscene(natives);
        if (!shotSpec.npcModel.empty() || !shotSpec.cutsceneName.empty()) {
            PrepareActor(natives, shotSpec, nowMs);
            return;
        }
        const uint32_t modelHash = shotSpec.modelName.empty() ? 0u : JoaatHash(shotSpec.modelName);
        if (modelHash == 0u || modelHash == currentModel_) {
            testStage_ = kStageFrame;
            return;
        }
        if (modelRequestMs_ == 0) modelRequestMs_ = nowMs;
        natives.Call(kRequestModel, modelHash);
        if (natives.CallInt(kHasModelLoaded, modelHash) == 0) {
            if (nowMs - modelRequestMs_ > 15000) {
                AppendStatus("model load timeout: " + shotSpec.modelName);
                modelRequestMs_ = 0;
                testStage_ = kStageFrame;
            }
            return;
        }
        natives.Call(kSetPlayerModel, natives.CallInt(kPlayerId), modelHash);
        natives.Call(kDefaultComponents, natives.CallInt(kPlayerPedId));
        natives.Call(kModelNoLongerNeeded, modelHash);
        currentModel_ = modelHash;
        modelRequestMs_ = 0;
        waitUntilMs_ = nowMs + 2800;
    }

    // Spawns the shot's NPC or starts its cutscene; the shot goes on once that is up (or failed)
    void PrepareActor(VToonNativeInvoker& natives, const AnimShotSpec& shotSpec, uint64_t nowMs) {
        const bool isScene = !shotSpec.cutsceneName.empty();
        if (preparedShot_ != shotCursor_ + 1) {
            if (isScene) ReleaseCamera(natives);  // the cutscene brings its own camera
            const U2RAutotestActors::Step step = isScene
                ? actors_.PlayCutscene(natives, shotSpec.cutsceneName, nowMs)
                : SpawnShotNpc(natives, shotSpec, nowMs);
            if (step == U2RAutotestActors::Step::kWaiting) return;
            const std::string what = isScene ? "cutscene " + shotSpec.cutsceneName : "npc " + shotSpec.npcModel;
            AppendStatus(what + (step == U2RAutotestActors::Step::kReady ? " ready" : " FAILED"));
            preparedShot_ = shotCursor_ + 1;
            waitUntilMs_ = nowMs + (isScene ? 0u : 2500u);
            return;
        }
        testStage_ = kStageFrame;
    }

    U2RAutotestActors::Step SpawnShotNpc(VToonNativeInvoker& natives, const AnimShotSpec& shotSpec, uint64_t nowMs) {
        if (shotSpec.npcModel.find(',') == std::string::npos) return actors_.SpawnNpc(natives, JoaatHash(shotSpec.npcModel), nowMs);
        std::vector<uint32_t> models;
        size_t start = 0;
        while (start <= shotSpec.npcModel.size()) {
            size_t end = shotSpec.npcModel.find(',', start);
            if (end == std::string::npos) end = shotSpec.npcModel.size();
            std::string name = shotSpec.npcModel.substr(start, end - start);
            name.erase(0, name.find_first_not_of(' '));
            name.erase(name.find_last_not_of(' ') + 1);
            if (!name.empty()) models.push_back(JoaatHash(name));
            start = end + 1;
        }
        return actors_.SpawnRow(natives, models, shotSpec.rowSpacing, shotSpec.rowFocus, nowMs);
    }

    void ReleaseCamera(VToonNativeInvoker& natives) {
        if (camHandle_ == 0) return;
        natives.Call(kRenderScriptCams, false, false, 0, true, false);
        natives.Call(kDestroyCam, camHandle_, false);
        camHandle_ = 0;
    }

    void TickFrame(VToonNativeInvoker& natives, uint64_t nowMs) {
        if (nowMs < waitUntilMs_) return;
        const AnimShotSpec& shotSpec = shotList_[shotCursor_];
        LogVToonMessage("AutotestShot " + shotSpec.shotName + " wet_height=" + std::to_string(shotSpec.wetHeight));
        natives.Call(kWeatherPersist, (shotSpec.weather.empty() ? weatherName_ : shotSpec.weather).c_str());
        natives.Call(kSetClockTime, shotSpec.hour >= 0 ? shotSpec.hour : runHour_, 0, 0);
        if (!shotSpec.cutsceneName.empty()) {
            waitUntilMs_ = nowMs + (shotSpec.waitMs > 0 ? static_cast<uint64_t>(shotSpec.waitMs) : settleMs_);
            testStage_ = kStageSettle;
            return;
        }
        const bool isNpc = !shotSpec.npcModel.empty() && actors_.NpcHandle() != 0;
        const int pedHandle = isNpc ? actors_.NpcHandle() : natives.CallInt(kPlayerPedId);
        natives.Call(kSetInvincible, pedHandle, true);
        natives.Call(kFreezePosition, pedHandle, shotSpec.freezePed);
        if (shotSpec.wetHeight < 0.0f && !shotSpec.keepWet) natives.Call(kClearPedWetness, pedHandle);
        if (shotSpec.resetPose) {
            natives.Call(kClearTasksNow, pedHandle);
        }
        PlacePed(natives, pedHandle, shotSpec.placeSpec);
        WearOutfit(natives, pedHandle, shotSpec.outfitSpec);

        if (shotSpec.firstPerson) {
            ReleaseCamera(natives);
            natives.Call(kSetFollowPedCamViewMode, 4);  // CAM_VIEW_MODE_FIRST_PERSON
            MovePed(natives, pedHandle, shotSpec.moveGait);
            shotStartMs_ = nowMs;
            waitUntilMs_ = nowMs + ((shotSpec.waitMs > 0) ? static_cast<uint64_t>(shotSpec.waitMs) : settleMs_);
            testStage_ = kStageSettle;
            return;
        }
        natives.Call(kSetFollowPedCamViewMode, 1);  // back to the third-person view for the framing camera
        natives.Call(kSetEntityVisible, natives.CallInt(kPlayerPedId), !shotSpec.hidePlayer, false);

        // Keep camera framed cleanly on the ped using initial hallway heading so animations that turn the ped never clip the camera through walls
        VToonNativeVec3 aimPos = shotSpec.bodyFrame ? natives.CallVec3(kGetEntityCoords, pedHandle, true)
                                                     : natives.CallVec3(kGetPedBoneCoords, pedHandle, kHeadBoneId, 0.0f, 0.0f, 0.0f);
        aimPos.posZ += (shotSpec.bodyFrame ? 0.05f : 0.02f) + shotSpec.aimHeight;
        if (!hasBaseHeading_) {
            baseHeadingDeg_ = natives.CallFloat(kGetEntityHeading, pedHandle);
            hasBaseHeading_ = true;
        }
        const float headRad = (isNpc ? natives.CallFloat(kGetEntityHeading, pedHandle) : baseHeadingDeg_) * 0.0174533f;
        const float aziRad = shotSpec.azimuthDeg * 0.0174533f;
        const float fwdX = -std::sin(headRad);
        const float fwdY = std::cos(headRad);
        const float dirX = fwdX * std::cos(aziRad) + std::cos(headRad) * std::sin(aziRad);
        const float dirY = fwdY * std::cos(aziRad) + std::sin(headRad) * std::sin(aziRad);
        const float camDist = shotSpec.camDistance > 0.0f ? shotSpec.camDistance : (shotSpec.bodyFrame ? 2.55f : 0.95f);
        const float camFov = shotSpec.camFov > 0.0f ? shotSpec.camFov : (shotSpec.bodyFrame ? 42.0f : 35.0f);
        if (camHandle_ != 0) natives.Call(kDestroyCam, camHandle_, false);
        camHandle_ = natives.CallInt(kCreateCamParams, "DEFAULT_SCRIPTED_CAMERA", aimPos.posX + dirX * camDist,
                                     aimPos.posY + dirY * camDist, aimPos.posZ + (shotSpec.bodyFrame ? 0.14f : 0.0f), 0.0f, 0.0f,
                                     0.0f, camFov, true, 2);
        natives.Call(kPointCamAtCoord, camHandle_, aimPos.posX, aimPos.posY, aimPos.posZ);
        if (shotSpec.followCam) {
            natives.Call(kAttachCamToEntity, camHandle_, pedHandle, std::sin(aziRad) * camDist, std::cos(aziRad) * camDist, 0.19f + shotSpec.aimHeight, true);
            natives.Call(kPointCamAtEntity, camHandle_, pedHandle, 0.0f, 0.0f, 0.05f + shotSpec.aimHeight, true);
        }
        MovePed(natives, pedHandle, shotSpec.moveGait);
        if (shotSpec.baseLayer >= 0) VToonAnimatorRuntime::Instance().SetBaseLayerEnabled(shotSpec.baseLayer != 0);
        natives.Call(kSetCamActive, camHandle_, true);
        natives.Call(kRenderScriptCams, true, false, 0, true, false);

        if (!shotSpec.setParamExpr.empty()) {
            size_t exprStart = 0u;
            while (exprStart < shotSpec.setParamExpr.size()) {
                const size_t exprComma = shotSpec.setParamExpr.find(',', exprStart);
                const std::string itemExpr = shotSpec.setParamExpr.substr(
                    exprStart, (exprComma == std::string::npos) ? std::string::npos : (exprComma - exprStart));
                const size_t eqPos = itemExpr.find('=');
                if (eqPos != std::string::npos && eqPos > 0u) {
                    const std::string prmName = itemExpr.substr(0, eqPos);
                    const float prmVal = static_cast<float>(std::atof(itemExpr.c_str() + eqPos + 1));
                    VToonAnimatorRuntime::Instance().SetParameter(prmName, prmVal);
                }
                if (exprComma == std::string::npos) break;
                exprStart = exprComma + 1u;
            }
        }
        if (shotSpec.openWheel) VToonRadialMenu::Instance().AutotestOpenWheel(natives);
        if (!shotSpec.selectPath.empty()) {
            size_t curPos = 0u;
            while (curPos < shotSpec.selectPath.size()) {
                size_t commaPos = shotSpec.selectPath.find(',', curPos);
                const std::string tokStr = shotSpec.selectPath.substr(
                    curPos, (commaPos == std::string::npos) ? std::string::npos : (commaPos - curPos));
                const int secIdx = std::atoi(tokStr.c_str());
                if (secIdx >= -1 && secIdx < 8) {
                    VToonRadialMenu::Instance().AutotestSelectSector(natives, secIdx);
                }
                if (commaPos == std::string::npos) break;
                curPos = commaPos + 1u;
            }
        }
        if (shotSpec.selectSector >= -1 && shotSpec.selectSector < 8) {
            VToonRadialMenu::Instance().AutotestSelectSector(natives, shotSpec.selectSector);
        }
        if (shotSpec.puppetValue >= 0.0f) VToonRadialMenu::Instance().AutotestSetPuppetValue(shotSpec.puppetValue);
        if (shotSpec.closeWheel) VToonRadialMenu::Instance().AutotestCloseWheel(natives);
        if (!shotSpec.saySpeech.empty()) {
            natives.Call(kPlayPedAmbientSpeechNative, pedHandle, shotSpec.saySpeech.c_str(), "SPEECH_PARAMS_FORCE", 0);
        }

        const uint64_t shotWait = (shotSpec.waitMs > 0) ? static_cast<uint64_t>(shotSpec.waitMs) : settleMs_;
        waitUntilMs_ = nowMs + shotWait;
        testStage_ = kStageSettle;
    }

    void WearOutfit(VToonNativeInvoker& natives, int pedHandle, const std::string& outfitSpec) {
        int component = 0, drawable = 0, texture = 0;
        if (std::sscanf(outfitSpec.c_str(), "%d,%d,%d", &component, &drawable, &texture) < 2) return;
        natives.Call(kSetComponentVariation, pedHandle, component, drawable, texture, 0);
        AppendStatus("outfit " + outfitSpec + " -> drawable now " + std::to_string(natives.CallInt(kGetDrawableVariation, pedHandle, component)));
    }

    void PlacePed(VToonNativeInvoker& natives, int pedHandle, const std::string& placeSpec) {
        float posX = 0.0f, posY = 0.0f, posZ = 0.0f, heading = 0.0f;
        if (std::sscanf(placeSpec.c_str(), "%f,%f,%f,%f", &posX, &posY, &posZ, &heading) != 4) {
            natives.Call(kNewLoadSceneStop);  // an earlier shot may have moved the streaming focus away
            natives.Call(kClearFocus);
            return;
        }
        natives.Call(kRequestCollision, posX, posY, posZ);
        // An NPC placed far from the player: stream the scenery around the NPC, not around the player
        natives.Call(kSetFocusPosAndVel, posX, posY, posZ, 0.0f, 0.0f, 0.0f);
        natives.Call(kNewLoadSceneStop);
        natives.Call(kNewLoadSceneStartSphere, posX, posY, posZ, 300.0f, 0);
        natives.Call(kSetEntityCoords, pedHandle, posX, posY, posZ, false, false, false);
        natives.Call(kSetEntityHeading, pedHandle, heading);
        baseHeadingDeg_ = heading;
        hasBaseHeading_ = true;
    }

    // Walks the ped straight ahead of the base heading; the speeds are the game's own gait blend values
    void MovePed(VToonNativeInvoker& natives, int pedHandle, const std::string& gaitName) {
        if (gaitName == "stop") natives.Call(kClearTasks, pedHandle);
        const float gait = gaitName == "walk" ? 1.0f : gaitName == "run" ? 2.0f : gaitName == "sprint" ? 3.0f : 0.0f;
        if (gait <= 0.0f) return;
        const VToonNativeVec3 fromPos = natives.CallVec3(kGetEntityCoords, pedHandle, true);
        const float headRad = baseHeadingDeg_ * 0.0174533f;
        natives.Call(kGoStraightToCoord, pedHandle, fromPos.posX - std::sin(headRad) * 150.0f,
                     fromPos.posY + std::cos(headRad) * 150.0f, fromPos.posZ, gait, -1, baseHeadingDeg_, 0.5f);
    }

    // Soaks the shot's ped every frame (the game only keeps it for one) and asks for the constants the shader receives
    void TickWetness(VToonNativeInvoker& natives, const AnimShotSpec& shotSpec, uint64_t nowMs) {
        if (shotSpec.wetHeight >= 0.0f) {
            const bool isNpc = !shotSpec.npcModel.empty() && actors_.NpcHandle() != 0;
            const int pedHandle = isNpc ? actors_.NpcHandle() : natives.CallInt(kPlayerPedId);
            natives.Call(kSetPedWetnessHeight, pedHandle, shotSpec.wetHeight);
            natives.Call(kSetPedWetnessThisFrame, pedHandle);
        }
        if (shotSpec.logCb < 2) LiveDumpShot().store(0, std::memory_order_release);
        if (shotSpec.logCb > 0 && nowMs - lastCbDumpMs_ >= 1000) {
            lastCbDumpMs_ = nowMs;
            const bool isNpc = !shotSpec.npcModel.empty() && actors_.NpcHandle() != 0;
            const int pedHandle = isNpc ? actors_.NpcHandle() : natives.CallInt(kPlayerPedId);
            LogVToonMessage("AutotestWet shot=" + shotSpec.shotName + " in_water=" + std::to_string(natives.CallInt(kIsEntityInWater, pedHandle)) +
                            " submerged=" + std::to_string(natives.CallFloat(kGetEntitySubmergedLevel, pedHandle)) +
                            " swimming=" + std::to_string(natives.CallInt(kIsPedSwimming, pedHandle)));
            LiveDumpShot().store(shotSpec.logCb >= 2 ? static_cast<int>(shotCursor_) + 1 : 0, std::memory_order_release);
            LiveDumpRequested().store(true, std::memory_order_release);
        }
    }

    void TickSettle(VToonNativeInvoker& natives, uint64_t nowMs) {
        const AnimShotSpec& lookShot = shotList_[shotCursor_];
        TickWetness(natives, lookShot, nowMs);
        if (lookShot.firstPerson && lookShot.lookSpinDegPerSec != 0.0f && nowMs < waitUntilMs_) {
            // look around in circles: the heading sweeps on, the pitch tips up and down with it
            const float turnDeg = lookShot.lookSpinDegPerSec * static_cast<float>(nowMs - shotStartMs_) / 1000.0f;
            natives.Call(kSetGameplayCamRelativeHeading, turnDeg);
            natives.Call(kSetGameplayCamRelativePitch, lookShot.lookPitchDeg * std::sin(turnDeg * 0.0174533f), 1.0f);
            return;
        }
        if (nowMs < waitUntilMs_) {
            if (lookShot.logPose) LogPose(natives, lookShot.shotName, nowMs);
            return;
        }
        char fileName[160] = {};
        std::snprintf(fileName, sizeof(fileName), "%02d_%s.png", static_cast<int>(shotCursor_) + 1, shotList_[shotCursor_].shotName.c_str());
        lastFile_ = fileName;
        lastNote_ = std::string("cutscene=") + (actors_.CutsceneRunning(natives) ? "1" : "0") + " | " +
            VToonAnimatorRuntime::Instance().DescribeStateSummary() + " | " +
            VToonAnimatorDriver::Instance().DescribeDriverState() + " | " +
            VToonRadialMenu::Instance().DescribeWheelState();
        VToonFrameCapture::Instance().Request(outDir_ + Wide("\\") + std::wstring(lastFile_.begin(), lastFile_.end()));
        waitUntilMs_ = nowMs + 6000;
        testStage_ = kStageCapture;
    }

    void TickCapture(uint64_t nowMs) {
        const int captureState = VToonFrameCapture::Instance().State();
        const bool captureEnded = captureState == VToonFrameCapture::kCaptureDone || captureState == VToonFrameCapture::kCaptureFailed;
        if (!captureEnded && nowMs < waitUntilMs_) return;
        AppendStatus((captureState == VToonFrameCapture::kCaptureDone ? "saved " : "capture failed ") + lastFile_ + " | " + lastNote_);
        VToonFrameCapture::Instance().Reset();
        ++shotCursor_;
        testStage_ = shotCursor_ < shotList_.size() ? kStageModel : kStageFinish;
    }

    void TickFinish(VToonNativeInvoker& natives) {
        LiveDumpShot().store(0, std::memory_order_release);
        VToonRadialMenu::Instance().AutotestCloseWheel(natives);
        actors_.StopCutscene(natives);
        actors_.RemoveNpc(natives);
        const int pedHandle = natives.CallInt(kPlayerPedId);
        natives.Call(kRenderScriptCams, false, false, 0, true, false);
        if (camHandle_ != 0) natives.Call(kDestroyCam, camHandle_, false);
        camHandle_ = 0;
        natives.Call(kFreezePosition, pedHandle, false);
        natives.Call(kNewLoadSceneStop);
        natives.Call(kClearFocus);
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
    uint64_t lastCbDumpMs_ = 0;
    std::string lastFile_;
    std::string lastNote_;
    std::vector<AnimShotSpec> shotList_;
    U2RAutotestActors actors_;
    size_t preparedShot_ = 0;
    TestStage testStage_ = kStageIdle;
    uint64_t settleMs_ = 2200;
    uint64_t readySinceMs_ = 0;
    uint64_t waitUntilMs_ = 0;
    uint64_t shotStartMs_ = 0;
    uint64_t modelRequestMs_ = 0;
    size_t shotCursor_ = 0;
    uint32_t currentModel_ = 0;
    int runHour_ = 13;
    int camHandle_ = 0;
    bool hasBaseHeading_ = false;
    float baseHeadingDeg_ = 0.0f;
};

}  // namespace gtav_vtoon
