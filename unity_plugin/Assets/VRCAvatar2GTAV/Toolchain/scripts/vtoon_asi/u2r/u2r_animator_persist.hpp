#pragma once
/*
 * u2r_animator_persist.hpp
 * ==========================
 * Per-avatar disk persistence (`animator_profiles/<ped>/animator_state.json`)
 * for VRChat Expression Menu parameters, active animations/toggles, and
 * BlendShape weights. Saves atomically (debounced 500 ms) whenever the user
 * modifies a parameter, and restores automatically on game restart, save reload,
 * or ped swap. Disabled while automated tests are running.
 */

#include <windows.h>

#include <cmath>
#include <cstdint>
#include <cstdio>
#include <fstream>
#include <sstream>
#include <string>
#include <unordered_map>

#include "u2r_animator_json.hpp"

namespace gtav_vtoon {

inline bool IsVrcBuiltinVolatileParam(const std::string& paramName) {
    static const char* const kVolatileList[] = {
        "VelocityX", "VelocityY", "VelocityZ", "VelocityMagnitude",
        "AngularY", "Upright", "Grounded", "Seated", "AFK", "InStation",
        "GestureLeft", "GestureRight", "GestureLeftWeight", "GestureRightWeight",
        "Viseme", "Voice", "IsLocal", "PreviewMode", "AvatarVersion",
        "TrackingType", "VRMode", "MuteSelf", "Earmuffs", "ScaleModified",
        "ScaleFactor", "ScaleFactorInverse", "EyeHeightAsMeters", "EyeHeightAsPercent"
    };
    for (const char* itemName : kVolatileList) {
        if (paramName == itemName) return true;
    }
    return false;
}

inline std::string EscapeAnimJsonString(const std::string& rawText) {
    std::string outText;
    outText.reserve(rawText.size() + 8u);
    for (unsigned char byteChr : rawText) {
        if (byteChr == '\\') outText += "\\\\";
        else if (byteChr == '"') outText += "\\\"";
        else if (byteChr == '\n') outText += "\\n";
        else if (byteChr == '\r') outText += "\\r";
        else if (byteChr == '\t') outText += "\\t";
        else if (byteChr >= 0x20u) outText.push_back(static_cast<char>(byteChr));
    }
    return outText;
}

inline bool LoadAnimatorPersistFile(
    const std::string& bundleDir,
    const std::string& expectedAvatarName,
    bool& outBaseLayerEnabled,
    std::unordered_map<std::string, float>& outSavedParams
) {
    outSavedParams.clear();
    if (bundleDir.empty()) return false;
    JsonValue rootVal;
    if (!ParseJsonFile(bundleDir + "animator_state.json", rootVal)) return false;
    if (rootVal.kind != JsonKind::ObjectVal) return false;
    // A state saved for another avatar (the ped slot was rebuilt with a different avatar) must not leak in
    const std::string savedAvatar = rootVal.Str("avatar_name");
    if (!savedAvatar.empty() && savedAvatar != expectedAvatarName) return false;
    outBaseLayerEnabled = rootVal.Bool("base_layer_enabled", outBaseLayerEnabled);
    const JsonValue* paramsObj = rootVal.Find("parameters");
    if (paramsObj && paramsObj->kind == JsonKind::ObjectVal) {
        for (const auto& entryPair : paramsObj->objVal) {
            if (IsVrcBuiltinVolatileParam(entryPair.first)) continue;
            if (entryPair.second.kind == JsonKind::NumberVal) {
                outSavedParams[entryPair.first] = static_cast<float>(entryPair.second.numVal);
            } else if (entryPair.second.kind == JsonKind::BoolVal) {
                outSavedParams[entryPair.first] = entryPair.second.boolVal ? 1.0f : 0.0f;
            }
        }
    }
    return true;
}

inline bool SaveAnimatorPersistFile(
    const std::string& bundleDir,
    const std::string& avatarName,
    const std::string& pedName,
    bool baseLayerEnabled,
    const std::unordered_map<std::string, float>& nonDefaultParams,
    const std::unordered_map<std::string, float>& evalBlendshapes,
    const std::unordered_map<std::string, bool>& evalToggles
) {
    if (bundleDir.empty()) return false;
    const std::string dstPath = bundleDir + "animator_state.json";
    const std::string tmpPath = dstPath + ".tmp";

    std::ostringstream outBuf;
    outBuf << "{\n";
    outBuf << "  \"schema_version\": 1,\n";
    outBuf << "  \"avatar_name\": \"" << EscapeAnimJsonString(avatarName) << "\",\n";
    outBuf << "  \"ped_name\": \"" << EscapeAnimJsonString(pedName) << "\",\n";
    outBuf << "  \"base_layer_enabled\": " << (baseLayerEnabled ? "true" : "false") << ",\n";

    outBuf << "  \"parameters\": {";
    bool firstEntry = true;
    for (const auto& paramPair : nonDefaultParams) {
        if (IsVrcBuiltinVolatileParam(paramPair.first)) continue;
        if (!std::isfinite(paramPair.second)) continue;  // "nan" / "inf" are not JSON: one bad value would lose the whole file
        char numBuf[64] = {};
        std::snprintf(numBuf, sizeof(numBuf), "%.4f", paramPair.second);
        outBuf << (firstEntry ? "\n" : ",\n");
        outBuf << "    \"" << EscapeAnimJsonString(paramPair.first) << "\": " << numBuf;
        firstEntry = false;
    }
    outBuf << (firstEntry ? "},\n" : "\n  },\n");

    outBuf << "  \"blendshapes\": {";
    firstEntry = true;
    for (const auto& shapePair : evalBlendshapes) {
        if (!std::isfinite(shapePair.second) || std::fabs(shapePair.second) < 1e-3f) continue;
        char numBuf[64] = {};
        std::snprintf(numBuf, sizeof(numBuf), "%.3f", shapePair.second);
        outBuf << (firstEntry ? "\n" : ",\n");
        outBuf << "    \"" << EscapeAnimJsonString(shapePair.first) << "\": " << numBuf;
        firstEntry = false;
    }
    outBuf << (firstEntry ? "},\n" : "\n  },\n");

    outBuf << "  \"toggles\": {";
    firstEntry = true;
    for (const auto& togPair : evalToggles) {
        outBuf << (firstEntry ? "\n" : ",\n");
        outBuf << "    \"" << EscapeAnimJsonString(togPair.first) << "\": " << (togPair.second ? "true" : "false");
        firstEntry = false;
    }
    outBuf << (firstEntry ? "}\n}\n" : "\n  }\n}\n");

    {
        std::ofstream outFile(tmpPath, std::ios::binary | std::ios::trunc);
        if (!outFile.is_open()) return false;
        const std::string payloadStr = outBuf.str();
        outFile.write(payloadStr.data(), static_cast<std::streamsize>(payloadStr.size()));
        if (!outFile.good()) return false;
    }
    return MoveFileExA(tmpPath.c_str(), dstPath.c_str(), MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH) != 0;
}

}  // namespace gtav_vtoon
