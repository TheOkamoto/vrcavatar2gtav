#pragma once
/*
 * vtoon_config.hpp
 * ================
 * Layer 1 (Configuration, Material Tables & WIC Texture Loading): Defines
 * per-material lilToon parameters (`VToonMaterialSlot`), per-character profiles
 * (`VToonCharacterProfile`), PNG-to-ID3D11ShaderResourceView loading via Windows
 * Imaging Component (WIC), and live hot-reloadable `GTAVVToon.ini` parsing.
 */

#define WIN32_LEAN_AND_MEAN
#include "vtoon_emission_anim.hpp"
#include <windows.h>
#include <d3d11.h>
#include <wincodec.h>

#include <cctype>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <mutex>
#include <sstream>
#include <string>
#include <vector>

namespace gtav_vtoon {

constexpr int kMaxVToonCharacters = 32;  // ids 1..31: the 'seen' mask of the draw hook is one bit per id
constexpr int kMaxVToonMaterialSlots = 16;
constexpr float kMinLumDefault = 0.25f;
constexpr float kMaxLumDefault = 0.86f;

/** Unpacked GPU-ready per-material lilToon shading parameters (float4 rows, mirrored field by field by `VToonMaterialData` in HLSL). */
struct alignas(16) VToonGpuMaterial {
    float colorTint[4];        // rgb = _Color linear/tint, w = cutoff
    float shadowColor[4];      // rgb = _ShadowColor, w = _ShadowBorder
    float shadow2ndColor[4];   // rgb = _Shadow2ndColor, w = _ShadowBlur
    float shadowBorderColor[4];// rgb = _ShadowBorderColor, w = _ShadowBorderRange
    float rimColor[4];         // rgb = _RimColor, w = _RimBorder
    float matcapColor[4];      // rgb = _MatCapColor, w = _MatCapBlend
    float tuningA[4];          // x=_ShadowStrength, y=_Shadow2ndBorder, z=_Shadow2ndBlur, w=_ShadowReceive
    float tuningB[4];          // x=_LightMinLimit, y=_LightMaxLimit, z=_RimBlur, w=_RimFresnelPower
    float tuningC[4];          // x=_RimMainStrength, y=_RimEnable, z=_MatCapEnable, w=_SpecularIntensity
    float flagsMisc[4];        // x=slotType(0=cloth,1=skin,2=face,3=eyes,4=hair,5=hairAlpha,6=nails,7=metal), y=doubleSided, z=lutIndex, w=reserved
    float outlineColor[4];     // rgb = lilToon _OutlineColor (linear), w = _OutlineWidth (0 = the material has no outline)
    float shadow3rdColor[4];   // rgb = _Shadow3rdColor (linear), w = its alpha (0 = no 3rd shadow)
    float shadowExtra[4];      // x=_Shadow3rdBorder, y=_Shadow3rdBlur, z=_ShadowMainStrength, w=_ShadowPostAO
    float rimShadeColor[4];    // rgb = _RimShadeColor (linear), w = its alpha (0 = no Rim Shade)
    float rimShadeParams[4];   // x=_RimShadeBorder, y=_RimShadeBlur, z=_RimShadeFresnelPower, w=_Shadow2ndColor alpha (1 = full 2nd shadow)
    float backlightColor[4];   // rgb = _BacklightColor (linear HDR), w = its alpha (0 = no Backlight)
    float backlightParams[4];  // x=_BacklightBorder, y=_BacklightBlur, z=_BacklightDirectivity, w=_BacklightViewStrength
    float backlightExtra[4];   // x=_BacklightMainStrength, y=_BacklightReceiveShadow, zw=reserved
    float reflectionColor[4];  // rgb = _ReflectionColor (linear HDR), w = its alpha (0 = no lilToon Reflection)
    float reflectionParams[4]; // x=_Smoothness, y=_Metallic, z=_Reflectance, w=_ReflectionBlendMode
    float reflectionToon[4];   // x=_SpecularToon, y=_SpecularBorder, z=_SpecularBlur, w=_GemEnvContrast (0 = not a lilToon Gem)
    float reflectionApply[4];  // x=_ApplySpecular, y=_GemParticleLoop, z=_GemChromaticAberration, w=_GemParticleColor strength (vtoon_gem_hlsl.hpp)
    float matcap2ndColor[4];   // rgb = _MatCap2ndColor (linear), w = its alpha (0 = no MatCap 2nd)
    float matcap2ndParams[4];  // x=_MatCap2ndBlend, y=_MatCap2ndBlendMode, z=_MatCap2ndEnableLighting, w=_MatCap2ndShadowMask
    float matcap2ndExtra[4];   // x=_MatCap2ndMainStrength, y=grid tile (-1 = no texture), z=main MatCap grid tile (-1 = role quadrant), w=reserved
    float glitterColor[4];     // rgb = _GlitterColor (linear HDR), w = its alpha (0 = no Glitter)
    float glitterParams1[4];   // xy=cell tiling in atlas UV, z=particle size, w=contrast (vtoon_glitter_hlsl.hpp)
    float glitterParams2[4];   // x=_GlitterShadowMask, y=angle, z=light direction, w=random colour
    float glitterExtra[4];     // x=_GlitterSensitivity, y=_GlitterPostContrast, z=_GlitterMainStrength, w=_GlitterEnableLighting
};

/** Global VToon lighting & exposure constants passed in constant buffer `b7` / `b9`. */
struct alignas(16) VToonGpuGlobalCB {
    float globalParams0[4];    // x=enabled, y=daylightScale, z=minWorldLum, w=maxWorldLum
    float globalParams1[4];    // x=sunSoftCap, y=ambientBoost, z=shadowScale, w=alphaBoost
    float charParams[4];       // x=activeCharId, y=activeSlotMask, z=hasLut, w=hasMatcap
    float extraParams[4];      // x=screenWidth, y=screenHeight, z=sampleCount, w=debugMode
    VToonGpuMaterial activeMaterials[kMaxVToonMaterialSlots];
    float outlineParams[4];    // x=outline on, y=max/fixed line px at 1080p, z=depth step ratio, w=lens px factor (vtoon_overlay_hlsl.hpp)
    float emisAnim[kVToonEmisAnimRows][4]; // animated emission: [0] x=seconds y=count, then 4 rows per effect
    float lightParams[4];      // x=flat_light, y=rain_wetness
};

/** Global VToon draw-call override constants passed in `b9` for GBuffer / ForwardAlpha. */
struct alignas(16) VToonDrawCB {
    float drawCharInfo[4];     // x=encodedCharId, y=cutoff, z=alphaScale, w=doubleSided
    float drawTint[4];         // x=rain_wetness, w=isCutout
    VToonGpuMaterial forwardSlot;
};

/** Loaded CPU-side character profile including paths to UV LUT and MatCap PNGs. */
struct VToonCharacterProfile {
    int charId = 1;
    std::string name;
    std::string lutPngPath;
    std::string matcapPngPath;
    std::string shadowPngPath; // atlas-space lilToon AO map (rgb, _ShadowBorderMask) + strength mask (a)
    std::string bump2ndPngPath; // tiled lilToon Normal Map 2nd: region map + detail normals strip (vtoon_bump2nd.hpp)
    std::string emisPngPath;    // blinking / scrolling emission strip (vtoon_emission_anim.hpp)
    std::vector<VToonEmisEffect> emisEffects; // its numbers, from the emis_anim<n> lines
    std::string furPngPath;     // lilToon Fur: parameter maps + noise strip for the fin geometry shader (vtoon_fur.hpp)
    std::vector<VToonGpuMaterial> slots;
    ID3D11ShaderResourceView* lutSrv = nullptr;
    ID3D11ShaderResourceView* matcapSrv = nullptr;
    ID3D11ShaderResourceView* shadowSrv = nullptr;
    ID3D11ShaderResourceView* bump2ndSrv = nullptr;
    ID3D11ShaderResourceView* emisSrv = nullptr;
    ID3D11ShaderResourceView* furSrv = nullptr; // loaded by VToonFur on the first fur-eligible draw
    uint32_t matcapLayout = 0;  // 0 = single matcap, 1 = 2x2 role atlas, 2 = role atlas + MatCap 2nd grid (1024x512)
    bool texturesAttempted = false;
    bool furAttempted = false;
};

/** Top-level runtime configuration synchronized across threads. */
struct VToonRuntimeConfig {
    bool enabled = true;
    int debugMode = 0;
    float daylightScale = 0.94f;
    float minWorldLum = kMinLumDefault;
    float maxWorldLum = kMaxLumDefault;
    float sunSoftCap = 0.96f;
    float flatLight = 1.0f;    // 0 = the game's ambient per pixel normal, 1 = one light colour per view (lilToon)
    float rainWetness = 1.0f;  // 0 = rain never wets avatars, 1 = as wet as the game makes the ped (darker, shinier)
    float ambientBoost = 1.00f;
    float shadowScale = 0.85f;
    float alphaBoost = 1.0f;
    bool alphaLightTransfer = true; // ped_alpha inherits the deferred lighting of the adjacent opaque surface
    bool hairZWrite = true;         // ped_alpha hair slots write depth like lilToon hair in Unity
    bool hairUnityAlpha = true;     // ped_alpha hair blends with its plain alpha like Unity (no opacity compensation)
    int localLightReceive = 0;      // experimental bit mask (vtoon_local_receive.hpp): 1 lamps follow _ShadowReceive, 2 flat ped ambient under the mild SSAO
    bool probeLocalLights = false;  // dev probe of GTA deferred local light passes (vtoon_local_light.hpp)
    bool debugHud = false;          // on-screen panel with the test switches (vtoon_debug_hud.hpp)
    bool outline = true;            // screen-space lilToon outline on slots whose material uses an outline shader
    float outlinePx = 1.5f;         // fixed width (px at 1080p, _OutlineWidth 0.05) without distance mode; cap = 2x this with it
    float outlineDepth = 0.04f;     // a tap counts as farther surface when its depth is this ratio behind the pixel
    bool outlineDistance = true;    // 1: lilToon width in metres, thinner with distance (outline_px is then the cap)
    float outlineScale = 1.0f;      // multiplies the lilToon width in distance mode
    std::vector<VToonCharacterProfile> characters;
};

inline std::mutex& GetVToonLogMutex() {
    static std::mutex logMutex;
    return logMutex;
}

inline std::string GetModuleDirectoryA() {
    char bufPath[MAX_PATH] = {};
    HMODULE modHandle = nullptr;
    GetModuleHandleExA(
        GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
        reinterpret_cast<LPCSTR>(&GetModuleDirectoryA),
        &modHandle
    );
    GetModuleFileNameA(modHandle, bufPath, MAX_PATH);
    std::string fullStr(bufPath);
    size_t slashPos = fullStr.find_last_of("\\/");
    return (slashPos != std::string::npos) ? fullStr.substr(0, slashPos) : ".";
}

// Lines are appended by their own thread: one open-write-close on a game thread froze it for over 100 ms when the
// game sits on a hard disk. What is queued is written within a tenth of a second
struct VToonLogQueue {
    std::string pending;
    bool writerStarted = false;
};

inline VToonLogQueue& GetVToonLogQueue() {
    static VToonLogQueue logQueue;
    return logQueue;
}

inline DWORD WINAPI VToonLogWriterProc(LPVOID /*unused*/) {
    const std::string logPath = GetModuleDirectoryA() + "\\GTAVVToon.log";
    for (;;) {
        Sleep(100);
        std::string batch;
        {
            std::lock_guard<std::mutex> lockGuard(GetVToonLogMutex());
            batch.swap(GetVToonLogQueue().pending);
        }
        if (batch.empty()) continue;
        if (FILE* fileHandle = std::fopen(logPath.c_str(), "a")) {
            std::fputs(batch.c_str(), fileHandle);
            std::fclose(fileHandle);
        }
    }
}

inline void LogVToonMessage(const std::string& msgText) {
    std::lock_guard<std::mutex> lockGuard(GetVToonLogMutex());
    VToonLogQueue& logQueue = GetVToonLogQueue();
    logQueue.pending += "[VToon] " + msgText + "\n";
    if (logQueue.writerStarted) return;
    logQueue.writerStarted = true;
    if (HANDLE writer = CreateThread(nullptr, 0, VToonLogWriterProc, nullptr, 0, nullptr)) CloseHandle(writer);
}

inline void ResetVToonLogFile() {
    std::lock_guard<std::mutex> lockGuard(GetVToonLogMutex());
    GetVToonLogQueue().pending.clear();
    std::string logPath = GetModuleDirectoryA() + "\\GTAVVToon.log";
    FILE* fileHandle = std::fopen(logPath.c_str(), "w");
    if (fileHandle) {
        std::fprintf(fileHandle, "[VToon] Log initialized\n");
        std::fclose(fileHandle);
    }
}

inline std::string TrimWhitespace(const std::string& rawStr) {
    size_t startIdx = 0;
    while (startIdx < rawStr.size() && std::isspace(static_cast<unsigned char>(rawStr[startIdx]))) {
        startIdx++;
    }
    size_t endIdx = rawStr.size();
    while (endIdx > startIdx && std::isspace(static_cast<unsigned char>(rawStr[endIdx - 1]))) {
        endIdx--;
    }
    return rawStr.substr(startIdx, endIdx - startIdx);
}

inline std::string ToLowerAscii(std::string inputStr) {
    for (char& charVal : inputStr) {
        charVal = static_cast<char>(std::tolower(static_cast<unsigned char>(charVal)));
    }
    return inputStr;
}

inline VToonGpuMaterial MakeDefaultMaterialSlot() {
    VToonGpuMaterial mat{};
    mat.colorTint[0] = 1.0f;
    mat.colorTint[1] = 1.0f;
    mat.colorTint[2] = 1.0f;
    mat.colorTint[3] = 0.001f;
    mat.shadowColor[0] = 0.85f;
    mat.shadowColor[1] = 0.80f;
    mat.shadowColor[2] = 0.84f;
    mat.shadowColor[3] = 0.50f;
    mat.shadow2ndColor[0] = 0.78f;
    mat.shadow2ndColor[1] = 0.76f;
    mat.shadow2ndColor[2] = 0.82f;
    mat.shadow2ndColor[3] = 0.17f;
    mat.shadowBorderColor[0] = 1.0f;   // lilToon default _ShadowBorderColor (1, 0.1, 0), linear: it lightens the shadow edge per channel
    mat.shadowBorderColor[1] = 0.0063f;
    mat.shadowBorderColor[2] = 0.0f;
    mat.shadowBorderColor[3] = 0.08f;
    mat.rimColor[0] = 0.75f;
    mat.rimColor[1] = 0.75f;
    mat.rimColor[2] = 0.80f;
    mat.rimColor[3] = 0.50f;
    mat.matcapColor[0] = 1.0f;
    mat.matcapColor[1] = 1.0f;
    mat.matcapColor[2] = 1.0f;
    mat.matcapColor[3] = 0.50f;
    mat.tuningA[0] = 1.0f;  // shadowStrength
    mat.tuningA[1] = 0.38f; // shadow2ndBorder
    mat.tuningA[2] = 0.30f; // shadow2ndBlur
    mat.tuningA[3] = 0.65f; // shadowReceive
    mat.tuningB[0] = 0.12f; // lightMinLimit
    mat.tuningB[1] = 1.00f; // lightMaxLimit
    mat.tuningB[2] = 0.15f; // rimBlur
    mat.tuningB[3] = 2.50f; // rimFresnelPower
    mat.tuningC[0] = 0.25f; // rimMainStrength
    mat.tuningC[1] = 1.0f;  // rimEnable
    mat.tuningC[2] = 0.0f;  // matcapEnable
    mat.tuningC[3] = 0.0f;  // specularIntensity
    mat.flagsMisc[3] = 0.0f; // anisotropy
    mat.shadowExtra[0] = 0.25f; // shadow3rdBorder
    mat.shadowExtra[1] = 0.10f; // shadow3rdBlur
    mat.rimShadeParams[0] = 0.5f; // rimShadeBorder
    mat.rimShadeParams[1] = 1.0f; // rimShadeBlur
    mat.rimShadeParams[2] = 1.0f; // rimShadeFresnelPower
    mat.rimShadeParams[3] = 1.0f; // shadow2ndAlpha: a profile written before the key existed keeps the full 2nd shadow
    mat.backlightParams[0] = 0.35f; // backlightBorder
    mat.backlightParams[1] = 0.05f; // backlightBlur
    mat.backlightParams[2] = 5.0f;  // backlightDirectivity
    mat.backlightParams[3] = 1.0f;  // backlightViewStrength
    mat.backlightExtra[1] = 1.0f;   // backlightReceiveShadow
    mat.reflectionParams[0] = 1.0f;  // smoothness
    mat.reflectionParams[2] = 0.04f; // reflectance
    mat.reflectionParams[3] = 1.0f;  // blend mode Add
    mat.reflectionToon[1] = 0.5f;    // specularBorder
    mat.reflectionApply[0] = 1.0f;   // applySpecular
    mat.matcap2ndParams[0] = 1.0f;   // matcap2ndBlend
    mat.matcap2ndParams[1] = 1.0f;   // blend mode Add
    mat.matcap2ndParams[2] = 1.0f;   // enableLighting
    mat.matcap2ndExtra[1] = -1.0f;   // no grid tile
    mat.matcap2ndExtra[2] = -1.0f;   // main MatCap from the role quadrant
    mat.glitterExtra[1] = 1.0f;      // glitterPostContrast
    mat.glitterExtra[3] = 1.0f;      // glitterEnableLighting
    return mat;
}

inline void ParseVec4Field(const std::string& rawVal, float outArr[4], int countMax = 4) {
    std::string cleaned = rawVal;
    for (char& chItem : cleaned) {
        if (chItem == ',') {
            chItem = ' ';
        }
    }
    std::istringstream strStream(cleaned);
    for (int idx = 0; idx < countMax; ++idx) {
        float parsedVal = 0.0f;
        if (!(strStream >> parsedVal)) {
            break;
        }
        outArr[idx] = parsedVal;
    }
}

inline bool LoadVToonIniConfig(const std::string& iniPath, VToonRuntimeConfig& outConfig) {
    std::ifstream iniFile(iniPath);
    if (!iniFile.is_open()) {
        return false;
    }

    VToonRuntimeConfig parsedCfg{};
    std::string curSection;
    VToonCharacterProfile* curCharPtr = nullptr;
    VToonGpuMaterial* curMatPtr = nullptr;
    int secondColorKeys = 0;  // slots that have a 2nd shadow colour...
    int secondAlphaKeys = 0;  // ...and how many of them also carry its alpha (a profile written before shadow_2nd_alpha lacks it)

    std::string lineTxt;
    while (std::getline(iniFile, lineTxt)) {
        size_t semiPos = lineTxt.find(';');
        if (semiPos != std::string::npos) {
            lineTxt.resize(semiPos);
        }
        size_t hashPos = lineTxt.find('#');
        if (hashPos != std::string::npos) {
            lineTxt.resize(hashPos);
        }
        std::string trimmed = TrimWhitespace(lineTxt);
        if (trimmed.empty()) {
            continue;
        }
        if (trimmed.front() == '[' && trimmed.back() == ']') {
            curSection = TrimWhitespace(trimmed.substr(1, trimmed.size() - 2));
            curCharPtr = nullptr;
            curMatPtr = nullptr;
            std::string lowSec = ToLowerAscii(curSection);
            if (lowSec.rfind("char_", 0) == 0) {
                VToonCharacterProfile prof{};
                prof.charId = std::atoi(lowSec.c_str() + 5);
                if (prof.charId < 1) {
                    prof.charId = static_cast<int>(parsedCfg.characters.size()) + 1;
                }
                prof.slots.assign(kMaxVToonMaterialSlots, MakeDefaultMaterialSlot());
                parsedCfg.characters.push_back(prof);
                curCharPtr = &parsedCfg.characters.back();
            } else if (lowSec.rfind("mat_", 0) == 0) {
                int parsedCharId = 0;
                int parsedSlotId = 0;
                if (std::sscanf(lowSec.c_str(), "mat_%d_%d", &parsedCharId, &parsedSlotId) == 2) {
                    for (VToonCharacterProfile& itemProf : parsedCfg.characters) {
                        if (itemProf.charId == parsedCharId && parsedSlotId >= 0 &&
                            parsedSlotId < kMaxVToonMaterialSlots) {
                            curMatPtr = &itemProf.slots[static_cast<size_t>(parsedSlotId)];
                            break;
                        }
                    }
                }
            }
            continue;
        }

        size_t eqPos = trimmed.find('=');
        if (eqPos == std::string::npos) {
            continue;
        }
        std::string keyStr = ToLowerAscii(TrimWhitespace(trimmed.substr(0, eqPos)));
        std::string valStr = TrimWhitespace(trimmed.substr(eqPos + 1));

        if (ToLowerAscii(curSection) == "global") {
            if (keyStr == "enabled") parsedCfg.enabled = (std::atoi(valStr.c_str()) != 0);
            else if (keyStr == "debug_mode") parsedCfg.debugMode = std::atoi(valStr.c_str());
            else if (keyStr == "local_light_receive") parsedCfg.localLightReceive = std::atoi(valStr.c_str());
            else if (keyStr == "probe_local_lights") parsedCfg.probeLocalLights = (std::atoi(valStr.c_str()) != 0);
            else if (keyStr == "daylight_scale") parsedCfg.daylightScale = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "min_world_lum") parsedCfg.minWorldLum = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "max_world_lum") parsedCfg.maxWorldLum = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "sun_soft_cap") parsedCfg.sunSoftCap = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "flat_light") parsedCfg.flatLight = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "rain_wetness") parsedCfg.rainWetness = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "ambient_boost") parsedCfg.ambientBoost = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "shadow_scale") parsedCfg.shadowScale = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "alpha_boost") parsedCfg.alphaBoost = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "alpha_light_transfer") parsedCfg.alphaLightTransfer = (std::atoi(valStr.c_str()) != 0);
            else if (keyStr == "hair_zwrite") parsedCfg.hairZWrite = (std::atoi(valStr.c_str()) != 0);
            else if (keyStr == "hair_unity_alpha") parsedCfg.hairUnityAlpha = (std::atoi(valStr.c_str()) != 0);
            else if (keyStr == "debug_hud") parsedCfg.debugHud = (std::atoi(valStr.c_str()) != 0);
            else if (keyStr == "outline") parsedCfg.outline = (std::atoi(valStr.c_str()) != 0);
            else if (keyStr == "outline_px") parsedCfg.outlinePx = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "outline_depth") parsedCfg.outlineDepth = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "outline_distance") parsedCfg.outlineDistance = (std::atoi(valStr.c_str()) != 0);
            else if (keyStr == "outline_scale") parsedCfg.outlineScale = std::strtof(valStr.c_str(), nullptr);
        } else if (curCharPtr != nullptr) {
            if (keyStr == "name") curCharPtr->name = valStr;
            else if (keyStr == "lut_png") curCharPtr->lutPngPath = valStr;
            else if (keyStr == "matcap_png") curCharPtr->matcapPngPath = valStr;
            else if (keyStr == "shadow_png") curCharPtr->shadowPngPath = valStr;
            else if (keyStr == "bump2nd_png") curCharPtr->bump2ndPngPath = valStr;
            else if (keyStr == "fur_png") curCharPtr->furPngPath = valStr;
            else if (keyStr == "emis_png") curCharPtr->emisPngPath = valStr;
            else if (keyStr.rfind("emis_anim", 0) == 0) ParseVToonEmisEffect(keyStr, valStr, curCharPtr->emisEffects);
        } else if (curMatPtr != nullptr) {
            if (keyStr == "color") ParseVec4Field(valStr, curMatPtr->colorTint, 3);
            else if (keyStr == "cutoff") curMatPtr->colorTint[3] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "shadow_color") ParseVec4Field(valStr, curMatPtr->shadowColor, 3);
            else if (keyStr == "shadow_border") curMatPtr->shadowColor[3] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "shadow_2nd_color") { ParseVec4Field(valStr, curMatPtr->shadow2ndColor, 3); ++secondColorKeys; }
            else if (keyStr == "shadow_blur") curMatPtr->shadow2ndColor[3] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "shadow_border_color") ParseVec4Field(valStr, curMatPtr->shadowBorderColor, 3);
            else if (keyStr == "shadow_border_range") curMatPtr->shadowBorderColor[3] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "rim_color") ParseVec4Field(valStr, curMatPtr->rimColor, 3);
            else if (keyStr == "rim_border") curMatPtr->rimColor[3] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "matcap_color") ParseVec4Field(valStr, curMatPtr->matcapColor, 4);
            else if (keyStr == "matcap_main_strength") curMatPtr->backlightExtra[2] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "shadow_strength") curMatPtr->tuningA[0] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "shadow_2nd_border") curMatPtr->tuningA[1] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "shadow_2nd_blur") curMatPtr->tuningA[2] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "shadow_receive") curMatPtr->tuningA[3] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "light_min_limit") curMatPtr->tuningB[0] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "light_max_limit") curMatPtr->tuningB[1] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "rim_blur") curMatPtr->tuningB[2] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "rim_fresnel") curMatPtr->tuningB[3] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "rim_main_strength") curMatPtr->tuningC[0] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "use_rim") curMatPtr->tuningC[1] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "use_matcap") curMatPtr->tuningC[2] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "specular_intensity") curMatPtr->tuningC[3] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "slot_type") curMatPtr->flagsMisc[0] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "double_sided") curMatPtr->flagsMisc[1] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "outline_color") ParseVec4Field(valStr, curMatPtr->outlineColor, 3);
            else if (keyStr == "outline_width") curMatPtr->outlineColor[3] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "shadow_3rd_color") ParseVec4Field(valStr, curMatPtr->shadow3rdColor, 4);
            else if (keyStr == "shadow_3rd_border") curMatPtr->shadowExtra[0] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "shadow_3rd_blur") curMatPtr->shadowExtra[1] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "shadow_main_strength") curMatPtr->shadowExtra[2] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "shadow_post_ao") curMatPtr->shadowExtra[3] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "rim_shade_color") ParseVec4Field(valStr, curMatPtr->rimShadeColor, 4);
            else if (keyStr == "rim_shade_border") curMatPtr->rimShadeParams[0] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "rim_shade_blur") curMatPtr->rimShadeParams[1] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "rim_shade_fresnel") curMatPtr->rimShadeParams[2] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "shadow_2nd_alpha") { curMatPtr->rimShadeParams[3] = std::strtof(valStr.c_str(), nullptr); ++secondAlphaKeys; }
            else if (keyStr == "backlight_color") ParseVec4Field(valStr, curMatPtr->backlightColor, 4);
            else if (keyStr == "backlight_border") curMatPtr->backlightParams[0] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "backlight_blur") curMatPtr->backlightParams[1] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "backlight_directivity") curMatPtr->backlightParams[2] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "backlight_view_strength") curMatPtr->backlightParams[3] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "backlight_main_strength") curMatPtr->backlightExtra[0] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "backlight_receive_shadow") curMatPtr->backlightExtra[1] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "reflection_color") ParseVec4Field(valStr, curMatPtr->reflectionColor, 4);
            else if (keyStr == "reflection_smoothness") curMatPtr->reflectionParams[0] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "reflection_metallic") curMatPtr->reflectionParams[1] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "reflection_reflectance") curMatPtr->reflectionParams[2] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "reflection_blend_mode") curMatPtr->reflectionParams[3] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "reflection_specular_toon") curMatPtr->reflectionToon[0] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "reflection_specular_border") curMatPtr->reflectionToon[1] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "reflection_specular_blur") curMatPtr->reflectionToon[2] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "reflection_apply_specular") curMatPtr->reflectionApply[0] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "gem_env_contrast") curMatPtr->reflectionToon[3] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "gem_particle_loop") curMatPtr->reflectionApply[1] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "gem_chromatic") curMatPtr->reflectionApply[2] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "gem_particle_strength") curMatPtr->reflectionApply[3] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "matcap2nd_color") ParseVec4Field(valStr, curMatPtr->matcap2ndColor, 4);
            else if (keyStr == "matcap2nd_blend") curMatPtr->matcap2ndParams[0] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "matcap2nd_blend_mode") curMatPtr->matcap2ndParams[1] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "matcap2nd_enable_lighting") curMatPtr->matcap2ndParams[2] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "matcap2nd_shadow_mask") curMatPtr->matcap2ndParams[3] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "matcap2nd_main_strength") curMatPtr->matcap2ndExtra[0] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "matcap2nd_tile") curMatPtr->matcap2ndExtra[1] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "matcap_tile") curMatPtr->matcap2ndExtra[2] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "glitter_color") ParseVec4Field(valStr, curMatPtr->glitterColor, 4);
            else if (keyStr == "glitter_tiling") ParseVec4Field(valStr, curMatPtr->glitterParams1, 2);
            else if (keyStr == "glitter_size") curMatPtr->glitterParams1[2] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "glitter_contrast") curMatPtr->glitterParams1[3] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "glitter_shadow_mask") curMatPtr->glitterParams2[0] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "glitter_angle") curMatPtr->glitterParams2[1] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "glitter_light_direction") curMatPtr->glitterParams2[2] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "glitter_random_color") curMatPtr->glitterParams2[3] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "glitter_sensitivity") curMatPtr->glitterExtra[0] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "glitter_post_contrast") curMatPtr->glitterExtra[1] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "glitter_main_strength") curMatPtr->glitterExtra[2] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "glitter_enable_lighting") curMatPtr->glitterExtra[3] = std::strtof(valStr.c_str(), nullptr);
            else if (keyStr == "anisotropy") {
                float parsedAniso = std::strtof(valStr.c_str(), nullptr);
                curMatPtr->flagsMisc[3] = (parsedAniso < 0.0f) ? 0.0f : ((parsedAniso > 1.0f) ? 1.0f : parsedAniso);
            }
        }
    }

    if (secondAlphaKeys < secondColorKeys) {
        // a slot without the alpha keeps its 2nd shadow at full strength, which a 2nd shadow switched off in Unity (alpha 0) shows as a dark band
        LogVToonMessage("GTAVVToon.ini: " + std::to_string(secondColorKeys - secondAlphaKeys) +
                        " slots have no shadow_2nd_alpha; rebuild those avatars so the 2nd shadow follows the lilToon alpha");
    }
    outConfig = parsedCfg;
    return !outConfig.characters.empty();
}

/** Decodes a PNG (path relative to the ASI folder or absolute) into tightly packed RGBA8 rows. */
inline bool DecodePngFileRgba8(const std::string& rawRelOrAbsPath, std::vector<uint8_t>& outPixels, UINT& outWidth, UINT& outHeight) {
    outWidth = outHeight = 0;
    if (rawRelOrAbsPath.empty()) return false;
    std::string resolvedPath = rawRelOrAbsPath;
    if (resolvedPath.size() < 2 || (resolvedPath[1] != ':' && resolvedPath[0] != '\\' &&resolvedPath[0] != '/')) {
        resolvedPath = GetModuleDirectoryA() + "\\" + resolvedPath;
    }
    int wideLen = MultiByteToWideChar(CP_UTF8, 0, resolvedPath.c_str(), -1, nullptr, 0);
    if (wideLen <= 0) return false;
    std::wstring widePath(static_cast<size_t>(wideLen), wchar_t(0));
    MultiByteToWideChar(CP_UTF8, 0, resolvedPath.c_str(), -1, &widePath[0], wideLen);

    HRESULT comRes = CoInitializeEx(nullptr, COINIT_MULTITHREADED);
    IWICImagingFactory* wicFactory = nullptr;
    if (FAILED(CoCreateInstance(CLSID_WICImagingFactory, nullptr, CLSCTX_INPROC_SERVER, IID_PPV_ARGS(&wicFactory))) || !wicFactory) {
        if (SUCCEEDED(comRes)) CoUninitialize();
        return false;
    }
    IWICBitmapDecoder* wicDecoder = nullptr;
    IWICBitmapFrameDecode* wicFrame = nullptr;
    IWICFormatConverter* wicConverter = nullptr;
    bool decodedOk = false;
    if (SUCCEEDED(wicFactory->CreateDecoderFromFilename(widePath.c_str(), nullptr, GENERIC_READ, WICDecodeMetadataCacheOnLoad, &wicDecoder)) &&
        wicDecoder &&
        SUCCEEDED(wicDecoder->GetFrame(0, &wicFrame)) &&
        wicFrame &&
        SUCCEEDED(wicFactory->CreateFormatConverter(&wicConverter)) &&
        wicConverter &&
        SUCCEEDED(wicConverter->Initialize(wicFrame, GUID_WICPixelFormat32bppRGBA, WICBitmapDitherTypeNone, nullptr, 0.0, WICBitmapPaletteTypeCustom))) {
        wicConverter->GetSize(&outWidth, &outHeight);
        if (outWidth > 0 && outHeight > 0) {
            outPixels.resize(static_cast<size_t>(outWidth) * outHeight * 4);
            decodedOk = SUCCEEDED(wicConverter->CopyPixels(nullptr, outWidth * 4, static_cast<UINT>(outPixels.size()), outPixels.data()));
        }
    }
    if (wicConverter) wicConverter->Release();
    if (wicFrame) wicFrame->Release();
    if (wicDecoder) wicDecoder->Release();
    wicFactory->Release();
    if (SUCCEEDED(comRes)) CoUninitialize();
    return decodedOk;
}

inline ID3D11ShaderResourceView* LoadPngFileToSrv(
    ID3D11Device* d3dDevice,
    const std::string& rawRelOrAbsPath,
    bool forcePointOrUnorm = true,
    UINT* outWidth = nullptr
) {
    std::vector<uint8_t> rgbaPixels;
    UINT imgWidth = 0;
    UINT imgHeight = 0;
    if (!d3dDevice || !DecodePngFileRgba8(rawRelOrAbsPath, rgbaPixels, imgWidth, imgHeight)) return nullptr;
    if (outWidth) *outWidth = imgWidth;
    D3D11_TEXTURE2D_DESC texDesc{};
    texDesc.Width = imgWidth;
    texDesc.Height = imgHeight;
    texDesc.MipLevels = 1;
    texDesc.ArraySize = 1;
    texDesc.Format = forcePointOrUnorm ? DXGI_FORMAT_R8G8B8A8_UNORM : DXGI_FORMAT_R8G8B8A8_UNORM_SRGB;
    texDesc.SampleDesc.Count = 1;
    texDesc.Usage = D3D11_USAGE_IMMUTABLE;
    texDesc.BindFlags = D3D11_BIND_SHADER_RESOURCE;
    D3D11_SUBRESOURCE_DATA initData{rgbaPixels.data(), imgWidth * 4, 0};
    ID3D11ShaderResourceView* outSrv = nullptr;
    ID3D11Texture2D* tex2d = nullptr;
    if (SUCCEEDED(d3dDevice->CreateTexture2D(&texDesc, &initData, &tex2d)) && tex2d) {
        D3D11_SHADER_RESOURCE_VIEW_DESC srvDesc{};
        srvDesc.Format = texDesc.Format;
        srvDesc.ViewDimension = D3D11_SRV_DIMENSION_TEXTURE2D;
        srvDesc.Texture2D.MipLevels = 1;
        d3dDevice->CreateShaderResourceView(tex2d, &srvDesc, &outSrv);
        tex2d->Release();
    }
    return outSrv;
}

}  // namespace gtav_vtoon
