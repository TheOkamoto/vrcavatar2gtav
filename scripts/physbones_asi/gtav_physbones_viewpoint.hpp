/**
 * gtav_physbones_viewpoint.hpp
 * First-person viewpoint of the VRChat Avatar Descriptor (`ViewPosition`).
 *
 * The builder converts the descriptor's viewpoint into the frame of the ped's head bone and writes it to
 * `GTAVView.ini` (`[<ped model>]  view = x, y, z`). In the game's first-person view the player ped then gets a scripted
 * camera placed on that point (it follows the head bone live, so crouching, leaning and the idle sway carry the camera)
 * that copies the rotation and field of view of the gameplay camera, with a raised near clip so the hair and the face
 * that surround the eyes are not drawn. Without a profile nothing here runs and the game's own camera stays in charge.
 */
#pragma once

#include "gtav_physbones_skeleton.hpp"

#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <initializer_list>
#include <sstream>
#include <string>
#include <vector>

namespace gtav_physbones {

constexpr uint64_t kNativeGetFollowPedCamViewMode = 0x8D4D46230B2C353AULL;
constexpr uint64_t kNativeIsPedInAnyVehicle = 0x997ABD671D25CA0BULL;
constexpr uint64_t kNativeGetRenderingCam = 0x5234F9F10919EABAULL;
constexpr uint64_t kNativeIsCutscenePlaying = 0x6EC47A344923E1EDULL;
constexpr uint64_t kNativeCreateCam = 0xC3981DCE61D9E13FULL;
constexpr uint64_t kNativeDoesCamExist = 0xA7A932170592B50EULL;
constexpr uint64_t kNativeSetCamCoord = 0x4D41783FB745E42EULL;
constexpr uint64_t kNativeSetCamRot = 0x85973643155D0B07ULL;
constexpr uint64_t kNativeSetCamFov = 0xB13C14F66A00D047ULL;
constexpr uint64_t kNativeSetCamNearClip = 0xC7848EFCCC545182ULL;
constexpr uint64_t kNativeSetCamActive = 0x026FB97D0A425F84ULL;
constexpr uint64_t kNativeRenderScriptCams = 0x07E5B515DB0636FCULL;
constexpr uint64_t kNativeDestroyCam = 0x865908C81A2C22E9ULL;
constexpr uint64_t kNativeGetGameplayCamRot = 0x837765A25378F0BBULL;
constexpr uint64_t kNativeGetFinalRenderedCamCoord = 0xA200EB1EE790F448ULL;  // the camera the player actually sees (also in cutscenes)
constexpr uint64_t kNativeGetGameplayCamFov = 0x80EC114669DAEFF4ULL;

constexpr int kCamViewModeFirstPerson = 4;
constexpr int kEulerOrderYxz = 2;
constexpr float kDefaultViewNearClip = 0.12f;
constexpr int kViewReloadFrames = 90;

/** Viewpoint of one avatar: eye point in the frame of `SKEL_Head` and how close the camera starts to draw. */
struct ViewProfile {
    uint32_t modelHash = 0;
    Vec3 eyeInHead{0.0f, 0.0f, 0.0f};
    float nearClip = kDefaultViewNearClip;
};

inline std::vector<ViewProfile> g_viewProfiles;
inline FILETIME g_viewIniStamp{};
inline int g_viewReloadCountdown = 0;
inline int g_viewCam = 0;

inline std::string ViewIniPath() { return g_baseDir + "\\GTAVView.ini"; }

inline const ViewProfile* FindViewProfile(uint32_t modelHash) {
    if (modelHash == 0U) return nullptr;
    for (const ViewProfile& prof : g_viewProfiles) {
        if (prof.modelHash == modelHash) return &prof;
    }
    return nullptr;
}

inline bool ParseVec3Text(const char* text, Vec3& out) {
    float vals[3]{};
    if (text == nullptr || std::sscanf(text, "%f , %f , %f", &vals[0], &vals[1], &vals[2]) != 3) return false;
    out = {vals[0], vals[1], vals[2]};
    return true;
}

/** Read `GTAVView.ini` again when its timestamp changed (checked every `kViewReloadFrames` frames). */
inline void ReloadViewProfilesIfChanged() {
    if (--g_viewReloadCountdown > 0) return;
    g_viewReloadCountdown = kViewReloadFrames;
    const std::string path = ViewIniPath();
    WIN32_FILE_ATTRIBUTE_DATA attr{};
    if (!GetFileAttributesExA(path.c_str(), GetFileExInfoStandard, &attr)) {
        if (!g_viewProfiles.empty()) g_viewProfiles.clear();
        std::memset(&g_viewIniStamp, 0, sizeof(g_viewIniStamp));
        return;
    }
    if (std::memcmp(&attr.ftLastWriteTime, &g_viewIniStamp, sizeof(FILETIME)) == 0) return;
    g_viewIniStamp = attr.ftLastWriteTime;

    std::vector<char> names(32768, '\0');
    const DWORD used = GetPrivateProfileSectionNamesA(names.data(), static_cast<DWORD>(names.size()), path.c_str());
    std::vector<ViewProfile> next;
    for (const char* name = names.data(); used > 0 && *name != '\0'; name += std::strlen(name) + 1) {
        char text[128]{};
        GetPrivateProfileStringA(name, "view", "", text, sizeof(text), path.c_str());
        ViewProfile prof;
        if (!ParseVec3Text(text, prof.eyeInHead)) continue;
        GetPrivateProfileStringA(name, "near_clip", "", text, sizeof(text), path.c_str());
        if (text[0] != '\0') prof.nearClip = (std::max)(0.0f, static_cast<float>(std::atof(text)));
        prof.modelHash = JoaatLower(name);
        next.push_back(prof);
    }
    g_viewProfiles = std::move(next);
    WriteLog("[INIT] GTAVView.ini loaded: " + std::to_string(g_viewProfiles.size()) + " viewpoint(s)");
}

inline uint64_t* ShvCall(uint64_t hash, std::initializer_list<uint64_t> args) {
    g_shv.nativeInit(hash);
    for (uint64_t value : args) g_shv.nativePush64(value);
    return g_shv.nativeCall();
}

inline int ShvInt(uint64_t hash, std::initializer_list<uint64_t> args = {}) {
    uint64_t* res = ShvCall(hash, args);
    return res ? static_cast<int>(static_cast<int32_t>(res[0])) : 0;
}

inline float ShvFloat(uint64_t hash, std::initializer_list<uint64_t> args = {}) {
    uint64_t* res = ShvCall(hash, args);
    float out = 0.0f;
    if (res) std::memcpy(&out, res, sizeof(out));
    return out;
}

inline Vec3 ShvVec3(uint64_t hash, std::initializer_list<uint64_t> args = {}) {
    uint64_t* res = ShvCall(hash, args);
    if (!res) return {0.0f, 0.0f, 0.0f};
    ScriptVector3 vec{};
    std::memcpy(&vec, res, sizeof(vec));
    return {vec.coord_x, vec.coord_y, vec.coord_z};
}

/** Give the camera back to the game (does nothing while the viewpoint camera is not up). */
inline void ReleaseViewCamera() {
    if (g_viewCam == 0) return;
    if (ShvInt(kNativeDoesCamExist, {PackArg(g_viewCam)}) != 0) {
        ShvCall(kNativeRenderScriptCams, {PackArg(0), PackArg(0), PackArg(0), PackArg(1), PackArg(0)});
        ShvCall(kNativeDestroyCam, {PackArg(g_viewCam), PackArg(0)});
    }
    g_viewCam = 0;
}

/** True while some other script (a cutscene, a mod) has taken the screen: the viewpoint must not fight it. */
inline bool AnotherCameraInControl() {
    const int rendering = ShvInt(kNativeGetRenderingCam);
    return (rendering != -1 && rendering != g_viewCam) || ShvInt(kNativeIsCutscenePlaying) != 0;
}

/**
 * One frame of the first-person viewpoint for the player ped `slot` (whose skeleton is resolved). Returns whether the
 * viewpoint camera is the one on screen this frame.
 */
inline bool UpdateFirstPersonView(const TrackedPedSlot& slot, const Mat34V& entMtx) {
    const ViewProfile* prof = FindViewProfile(slot.modelHash);
    const bool firstPerson = ShvInt(kNativeGetFollowPedCamViewMode) == kCamViewModeFirstPerson;
    const Mat34V* objMats = slot.skel.objectMatrices;
    const bool headOk = objMats != nullptr && slot.skel.headIndex >= 0 &&
                        static_cast<uint32_t>(slot.skel.headIndex) < slot.skel.numBones;
    if (prof == nullptr || !firstPerson || !headOk || ShvInt(kNativeIsPedInAnyVehicle, {PackArg(slot.pedHandle), PackArg(0)}) != 0 ||
        AnotherCameraInControl()) {
        ReleaseViewCamera();
        return false;
    }
    Mat34V headObj{};
    if (!SafeReadMat34(reinterpret_cast<uint64_t>(objMats + slot.skel.headIndex), headObj) || !IsValidMat34(headObj)) {
        ReleaseViewCamera();
        return false;
    }
    if (g_viewCam == 0 || ShvInt(kNativeDoesCamExist, {PackArg(g_viewCam)}) == 0) {
        static const char* kCamName = "DEFAULT_SCRIPTED_CAMERA";
        g_viewCam = ShvInt(kNativeCreateCam, {PackArg(kCamName), PackArg(1)});
        if (g_viewCam == 0) return false;
        ShvCall(kNativeSetCamNearClip, {PackArg(g_viewCam), PackArg(prof->nearClip)});
        ShvCall(kNativeSetCamActive, {PackArg(g_viewCam), PackArg(1)});
        ShvCall(kNativeRenderScriptCams, {PackArg(1), PackArg(0), PackArg(0), PackArg(1), PackArg(0)});
        std::ostringstream cam_oss;
        cam_oss << "[INFO] First-person viewpoint camera up for model=0x" << std::hex << slot.modelHash;
        WriteLog(cam_oss.str());
    }
    const Vec3 eye = TransformPoint(MulMat34(entMtx, headObj), prof->eyeInHead);
    const Vec3 rot = ShvVec3(kNativeGetGameplayCamRot, {PackArg(kEulerOrderYxz)});
    const float fov = ShvFloat(kNativeGetGameplayCamFov);
    ShvCall(kNativeSetCamCoord, {PackArg(g_viewCam), PackArg(eye.coord_x), PackArg(eye.coord_y), PackArg(eye.coord_z)});
    ShvCall(kNativeSetCamRot, {PackArg(g_viewCam), PackArg(rot.coord_x), PackArg(rot.coord_y), PackArg(rot.coord_z),
                               PackArg(kEulerOrderYxz)});
    if (fov > 1.0f) ShvCall(kNativeSetCamFov, {PackArg(g_viewCam), PackArg(fov)});
    return true;
}

}  // namespace gtav_physbones
