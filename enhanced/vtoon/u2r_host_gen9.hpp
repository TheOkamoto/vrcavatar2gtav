#pragma once
// M1 of research/paridade_legacy_enhanced_rc3.md: the Legacy's common runtime hosted in the Enhanced plugin.
// The animator (parameters, layers, state machines, blend trees, the VRChat state behaviours, the VANI curves) is code with no graphics API: it
// compiled headless for the conversion already (vtoon_animator.cpp), and here it runs in the game, as a ScriptHookV script that ticks it once
// per frame. This first slice is "headless": it evaluates the layers of the avatar bundle in animator_profiles/<ped>/ and logs what they do;
// nothing is applied to the ped yet (the vertices are M2, the pose and the menu come after).
// On unless VToonTrace.ini says `u2r_host = 0` (on by default since 26/12/2026, with the M2): a script thread that calls natives can end the game on a hash the
// Enhanced build lacks, so the natives of the runtime were checked one slice at a time and game_fingerprint.ps1 tells when the game changed.
#include <windows.h>

#include <algorithm>
#include <atomic>
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <map>
#include <mutex>
#include <string>
#include <vector>

#include "../../scripts/vtoon_asi/u2r/u2r_animator_runtime.hpp"
#include "../../scripts/vtoon_asi/u2r/u2r_particle_runtime.hpp"
#include "../../scripts/vtoon_asi/u2r/u2r_radial_menu.hpp"
#include "../../scripts/physbones_asi/u2r_skeleton_share.hpp"
#include "u2r_action_gen9.hpp"
#include "u2r_menu_test_gen9.hpp"

namespace vtoon_u2r_host {

using ScriptRegisterFn = void (*)(HMODULE, void (*)());
using ScriptWaitFn = void (*)(DWORD);

inline HMODULE g_self{};
inline const char* g_registeredWith = "";
inline ScriptWaitFn g_wait{};
inline std::wstring g_logPath;
inline gtav_vtoon::VToonNativeInvoker g_natives;
// M2: called once per frame from the script thread with the shape values of the avatar the animator drives (null: not used)
using FrameHook = void (*)(const std::string& activePed, const gtav_vtoon::U2RShapeValues& values, double seconds, gtav_vtoon::VToonNativeInvoker& natives);
inline std::atomic<FrameHook> g_frameHook{nullptr};  // set by the plugin thread, read by the script thread
inline std::atomic<bool> g_menuOn{false};  // M3: the radial menu of the Legacy (VToonTrace.ini `u2r_menu`)
// Says whether the wheel can be seen right now (the plugin sets it: M2 on, hook of Present attached, main queue known, renderer not failed). Null = no overlay to wait for.
inline std::atomic<bool (*)()> g_overlayUsable{nullptr};
inline std::atomic<bool> g_vanillaEmotes{false};  // VToonTrace.ini `u2r_emote_fallback`: the animations of the game for the proxy emotes (natives never run in the Enhanced)
inline std::atomic<bool> g_particlesOn{false};  // M4: the particle effects of the avatar (VToonTrace.ini `u2r_particles`): the script thread ticks their simulation, the hook of Present draws them
inline std::atomic<bool> g_poseOn{false};  // M3: the body pose of the animations (VToonTrace.ini `u2r_pose`)
inline std::string (*g_overlayStatus)() = nullptr;  // what the wheel overlay (u2r_radial_overlay_gen9.hpp, drawn in the hook of Present) is doing, for the log: set by the plugin before Register
inline std::wstring g_menuTestPath;       // the script that drives it without a screen (`u2r_menu_test`), empty when there is none
inline std::mutex g_logMutex;  // the script thread, the present hook and the loader all write lines: two opens of the file at once drop one of them

inline void Log(const char* format, ...) {
    std::lock_guard<std::mutex> hold(g_logMutex);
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

// Every page from the root, one text per control: "<page> > <label> [<type>]". A sub menu is followed once.
inline std::vector<std::string> MenuTree(const gtav_vtoon::VToonAnimatorRuntime& runtime) {
    std::vector<std::string> rows;
    std::vector<std::string> pending{runtime.GetRootMenuId()}, seen;
    while (!pending.empty() && rows.size() < 400u) {
        const std::string pageId = pending.back();
        pending.pop_back();
        if (pageId.empty() || std::find(seen.begin(), seen.end(), pageId) != seen.end()) continue;
        seen.push_back(pageId);
        gtav_vtoon::AnimMenuPage page;
        if (!runtime.CopyMenuPage(pageId, page)) continue;
        for (const gtav_vtoon::AnimMenuControl& control : page.controls) {
            rows.push_back(page.pageTitle + " > " + control.ctrlName + " [" + control.ctrlType + "]");
            if (control.ctrlType == "sub_menu" && !control.subMenuId.empty()) pending.push_back(control.subMenuId);
        }
    }
    return rows;
}

inline vtoon_u2r_menu::Bridge MenuBridge(gtav_vtoon::VToonAnimatorRuntime& runtime, gtav_vtoon::VToonRadialMenu& radial) {
    vtoon_u2r_menu::Bridge bridge;
    bridge.parameter = [&runtime](const std::string& name, float fallback) { return runtime.GetParamFloat(name, fallback); };
    bridge.setParameter = [&runtime](const std::string& name, float value) { runtime.SetParameter(name, value); };
    bridge.open = [&radial]() { radial.AutotestOpenWheel(g_natives); };
    bridge.sector = [&radial](int index) { radial.AutotestSelectSector(g_natives, index); };
    bridge.puppet = [&radial](float value) { radial.AutotestSetPuppetValue(value); };
    bridge.close = [&radial]() { radial.AutotestCloseWheel(g_natives); };
    bridge.wheelState = [&radial]() { return radial.DescribeWheelState(); };
    bridge.sectorCount = [&radial]() { return radial.GetRenderSnapshot().sectorCount; };
    bridge.label = [&radial](int index) { const auto snapshot = radial.GetRenderSnapshot(); return index >= 0 && index < 8 ? snapshot.sectors[index].labelText : std::string(); };
    bridge.tree = [&runtime]() { return MenuTree(runtime); };
    bridge.log = [](const std::string& text) { Log("%s", text.c_str()); };
    return bridge;
}

inline void ScriptMain() {
    auto& runtime = gtav_vtoon::VToonAnimatorRuntime::Instance();
    runtime.Initialize(g_self, false);  // the M2 of the Enhanced reads the morph files itself
    Log("u2r host: animator runtime started (registered with %s), profiles scanned", g_registeredWith);
    auto& radial = gtav_vtoon::VToonRadialMenu::Instance();
    const bool menuOn = g_menuOn.load();
    vtoon_u2r_menu::MenuScript menuScript;
    vtoon_u2r_menu::Bridge menuBridge;
    std::string lastWheel, lastOverlay, lastAction;
    const bool poseOn = g_poseOn.load();
    // ~80 KB with the live bridge: not on the stack of the fiber of ScriptHookV, and it lives as long as the hook that points to it (never destroyed: at the end of the process the loader lock is held)
    static u2r_action12::Driver& action = *new u2r_action12::Driver;
    action.SetVanillaFallback(g_vanillaEmotes.load());
    u2r_share::Share skeletonReader;
    bool skeletonOpen = false;
    ULONGLONG lastSkeletonPoll = 0;
    bool wasPlaying = false, wheelGoneSaid = false;
    // the animations start from the wheel: with the menu off nothing asks for one, and the pass of the game is not touched (an old VToonTrace.ini that gains `u2r_pose = 1` from a sync keeps its menu off)
    if (poseOn && menuOn) Log("u2r host: animation pose hook: %s", u2r_pose_job::Install().c_str());
    else if (poseOn) Log("u2r host: animation pose hook not installed: the menu is off");
    if (menuOn) {
        radial.Initialize(g_self);  // the controls file (GTAVAnimatorControls.json) is read, or made, next to the plugin
        Log("u2r host: radial menu on (controls in GTAVAnimatorControls.json)");
        if (!g_menuTestPath.empty() && menuScript.LoadFile(g_menuTestPath)) {
            menuBridge = MenuBridge(runtime, radial);
            Log("u2r host: menu test script loaded, %zu steps", menuScript.StepCount());
        }
    }
    ULONGLONG lastLog = 0, startedAt = GetTickCount64();
    // The clock of the animator is the performance counter, as the Legacy's (GetTickCount64 moves in steps of 15.6 ms: at 144 fps two ticks in three read zero, and the runtime
    // takes a zero step for a missing one, which made every clip, transition and PhysBone run 2.35 times too fast in the Legacy until 07/12/2026).
    LARGE_INTEGER counterFrequency{}, lastCounter{};
    QueryPerformanceFrequency(&counterFrequency);
    QueryPerformanceCounter(&lastCounter);
    bool sceneChecked = false;
    std::string lastSummary, lastShapes;
    constexpr int kMaxLayerLines = 240;  // the lines of the layers and shapes per game start (about the first minutes of play)
    int logged = 0;
    bool ceilingSaid = false;
    for (;;) {
        const ULONGLONG now = GetTickCount64();
        LARGE_INTEGER nowCounter{};
        QueryPerformanceCounter(&nowCounter);
        float seconds = static_cast<float>(static_cast<double>(nowCounter.QuadPart - lastCounter.QuadPart) / static_cast<double>(counterFrequency.QuadPart));
        lastCounter = nowCounter;
        if (seconds > 0.25f) seconds = 1.0f / 60.0f;
        runtime.Tick(g_natives, seconds);
        if (g_particlesOn.load(std::memory_order_relaxed)) gtav_vtoon::U2RParticleRuntime::Instance().Tick(g_natives, seconds);
        if (poseOn) {
            if (now - lastSkeletonPoll >= 250) {  // the player's matrices, as GTAVPhysBones.asi publishes them: the hook of the pass recognises the player's job by them
                lastSkeletonPoll = now;
                if (!skeletonOpen) skeletonOpen = skeletonReader.Open(false);
                u2r_share::Snapshot shared;
                if (skeletonOpen && skeletonReader.Read(shared, now, 1000) && shared.objectMatrices) {
                    u2r_pose_job::SetPlayerMatrices(shared.objectMatrices, shared.boneCount);
                } else if (action.PlayingPose() || runtime.IsLoaded()) {  // PhysBones publishes nothing for this ped: the skeleton class of the pose finds the player's matrices itself
                    uint64_t found = 0u;
                    uint32_t foundBones = 0u;
                    if (action.LocatePlayerMatrices(g_natives, found, foundBones)) u2r_pose_job::SetPlayerMatrices(found, foundBones);
                    else u2r_pose_job::SetPlayerMatrices(0u, 0u);  // no ped: an old address must not make another ped pass for the player
                } else {
                    u2r_pose_job::SetPlayerMatrices(0u, 0u);  // nothing of ours is loaded (the player is another ped now): the last address is no longer the player's
                }
            }
            action.Tick(g_natives, seconds, menuOn ? radial.CurrentTimeScale() : 1.0f);
            const bool playingNow = action.PlayingPose();
            u2r_pose_job::g_chainsAfterPose.store(playingNow, std::memory_order_release);  // the chains of PhysBones follow the body pose in the same hook while an animation plays
            if (wasPlaying && !playingNow) u2r_pose_job::NoteActionStopped();  // after the line above: the chains go back to the PhysBones thread now, whether or not a job of the player comes
            else if (!playingNow && GetTickCount64() < u2r_pose_job::g_releaseUntil.load(std::memory_order_relaxed)) u2r_pose_job::ReleasePhysBonesHook();  // and again every tick for 2.5 s: a job that was already running can write the mark once more after the first release
            wasPlaying = playingNow;
            const std::string actionState = action.State();
            if (actionState != lastAction && logged < kMaxLayerLines) {
                Log("action: %s (pass runs for the player %u of %u calls)", actionState.c_str(), u2r_pose_job::g_playerRuns.load(), u2r_pose_job::g_calls.load());
                lastAction = actionState;
                ++logged;
            }
        }
        if (menuOn) {
            runtime.SetPersistenceEnabled(!menuScript.Active());  // a script that toggles the outfit never rewrites the saved state (animator_state.json) of the player, as the Legacy autotest does
            if (menuScript.Active()) menuScript.Tick(now, menuBridge);
            const auto usableNow = g_overlayUsable.load(std::memory_order_acquire);
            const bool wheelUsable = !usableNow || usableNow();
            if (!wheelUsable && !wheelGoneSaid) {  // F7 would open a wheel nobody sees (slow motion, controls taken): it is closed and the keys are ignored until the overlay is back
                wheelGoneSaid = true;
                Log("wheel: the overlay cannot be drawn (M2 off, Present not hooked, no main queue or the renderer failed): the wheel is closed and the keys are ignored");
            } else if (wheelUsable) {
                wheelGoneSaid = false;
            }
            if (!wheelUsable && !menuScript.Active()) radial.ForceShutdownCleanup(g_natives);
            radial.Tick(g_natives, !menuScript.Active() && wheelUsable);  // the keys are ignored while a script drives the wheel
            const std::string wheel = radial.DescribeWheelState();
            if (wheel != lastWheel && logged < kMaxLayerLines) { Log("wheel: %s", wheel.c_str()); lastWheel = wheel; ++logged; }
            if (g_overlayStatus) {
                const std::string overlay = g_overlayStatus();
                if (overlay != lastOverlay && logged < kMaxLayerLines) { Log("wheel overlay: %s", overlay.c_str()); lastOverlay = overlay; ++logged; }
            }
        }
        const FrameHook frameHook = g_frameHook.load(std::memory_order_acquire);
        if (frameHook) {  // also with no avatar of ours loaded: the active ped is then empty and the avatars that had cloth get their mesh without it
            std::string drivenPed;
            gtav_vtoon::U2RShapeValues driven;
            runtime.CopyShapeValues(drivenPed, driven);
            frameHook(drivenPed, driven, static_cast<double>(now) * 0.001, g_natives);
        }
        if (!sceneChecked && now - startedAt >= 15000) {  // the plugin's own script (camera, water, hour) must still be running next to this one
            sceneChecked = true;
            Log("u2r host: the scene script of the plugin %s (frame=%llu)", vtoon_gen9::frame.load() ? "is alive" : "has NOT written anything",
                static_cast<unsigned long long>(vtoon_gen9::frame.load()));
        }
        if (now - lastLog >= 1000) {  // at most once a second, and only when it changed
            lastLog = now;
            const std::string summary = runtime.DescribeStateSummary();
            if (summary != lastSummary && logged < kMaxLayerLines) { Log("%s", summary.c_str()); lastSummary = summary; ++logged; }
            if (runtime.IsLoaded()) {
                std::string pedName;
                gtav_vtoon::U2RShapeValues values;
                runtime.CopyShapeValues(pedName, values);
                const std::string shapes = DescribeShapes(values);
                if (shapes != lastShapes && logged < kMaxLayerLines) { Log("%s %s", pedName.c_str(), shapes.c_str()); lastShapes = shapes; ++logged; }
            }
            if (logged == kMaxLayerLines && !ceilingSaid) { ceilingSaid = true; Log("u2r host: the log of the layers stops here (%d lines): it would grow with the play time", kMaxLayerLines); }
        }
        g_wait(0);
    }
}

// Called from the plugin's thread once ScriptHookV is loaded and AFTER vtoon_gen9::Subscribe: the plugin's own script (the scene) took the module's one
// scriptRegister, so this one is an additional thread of the same module. False when the script API is not there.
inline bool Register(HMODULE shv, HMODULE self, const std::wstring& logPath) {
    if (!shv) return false;
    auto additional = reinterpret_cast<ScriptRegisterFn>(GetProcAddress(shv, "?scriptRegisterAdditionalThread@@YAXPEAUHINSTANCE__@@P6AXXZ@Z"));
    if (!additional) additional = reinterpret_cast<ScriptRegisterFn>(GetProcAddress(shv, "scriptRegisterAdditionalThread"));
    g_wait = reinterpret_cast<ScriptWaitFn>(GetProcAddress(shv, "?scriptWait@@YAXK@Z"));
    if (!additional || !g_wait || !g_natives.Bind(shv)) return false;  // no fallback to scriptRegister: it would take the scene script's place
    g_self = self;
    g_logPath = logPath;
    {  // one log per game start (the plugin's own VToonTrace.log does the same): the file does not grow with the play time (audit 66 final, Opus 2)
        FILE* fresh = nullptr;
        if (_wfopen_s(&fresh, logPath.c_str(), L"w") == 0 && fresh) fclose(fresh);
    }
    g_registeredWith = "scriptRegisterAdditionalThread";
    additional(self, ScriptMain);
    return true;
}

}  // namespace vtoon_u2r_host
