#pragma once
/*
 * u2r_radial_settings.hpp
 * =======================
 * Built-in settings the Expression Menu wheel adds next to the avatar's own menu. They are not avatar parameters:
 * the wheel handles them itself. Today there is one, the mouse sensitivity of the wheel pointer, shown as a radial
 * puppet on the root page (only when the page has a free sector, the wheel holds 8). The puppet value IS the
 * sensitivity (50 % = 0.50, the `mouse_sensitivity` default of GTAVAnimatorControls.json), applied while the user
 * turns the dial and written into the JSON when the puppet is left or the wheel closes.
 */

#include <windows.h>

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <fstream>
#include <sstream>
#include <string>

#include "u2r_animator_types.hpp"

namespace gtav_vtoon {

constexpr const char* kRadialMouseSensitivityParam = "__vtoon_mouse_sensitivity";
constexpr float kRadialMouseSensitivityMin = 0.03f;  // same clamp as the `mouse_sensitivity` key
constexpr float kRadialMouseSensitivityMax = 1.0f;

inline float ClampMouseSensitivity(float rawValue) {
    return (std::max)(kRadialMouseSensitivityMin, (std::min)(kRadialMouseSensitivityMax, rawValue));
}

inline AnimMenuControl MakeMouseSensitivityControl() {
    AnimMenuControl ctrl;
    ctrl.ctrlName = "Mouse sensitivity";
    ctrl.ctrlType = "radial_puppet";
    ctrl.typeId = 203;
    ctrl.subParams.push_back(kRadialMouseSensitivityParam);
    return ctrl;
}

// Pointer position (on the dial rim) that reads as `value`, the inverse of the angle -> value map of the radial puppet:
// opening the dial there keeps the value where it was until the user moves the pointer
inline void MouseSensitivityDialPointer(float value, float& pointerX, float& pointerY) {
    // 100 % is the full turn, which the dial reads back as 0: stay just before it
    const float angleRad = ((std::min)(value, 0.999f) * 360.0f - 90.0f) * 0.0174533f;
    pointerX = std::cos(angleRad) * 0.72f;
    pointerY = std::sin(angleRad) * 0.72f;
}

inline bool IsMouseSensitivityControl(const AnimMenuControl& ctrl) {
    return !ctrl.subParams.empty() && ctrl.subParams[0] == kRadialMouseSensitivityParam;
}

inline bool IsJsonBlank(char chr) { return chr == ' ' || chr == '\t' || chr == '\r' || chr == '\n'; }

// Rewrites only the number after "mouse_sensitivity" so the rest of the user's file (keys, order, spacing) stays as it
// is; adds the key when it is missing. The new file replaces the old one in one step.
inline bool SaveMouseSensitivityToJson(const std::string& jsonPath, float value) {
    std::string text;
    {
        std::ifstream inFile(jsonPath, std::ios::binary);
        if (!inFile.is_open()) return false;
        std::ostringstream buffer;
        buffer << inFile.rdbuf();
        text = buffer.str();
    }
    char numBuf[32] = {};
    std::snprintf(numBuf, sizeof(numBuf), "%.2f", static_cast<double>(ClampMouseSensitivity(value)));
    for (char& chr : numBuf) {
        if (chr == ',') chr = '.';
    }
    // The key is the quoted name followed (after blanks) by a colon: the same text inside a string value does not count
    const std::string keyText = "\"mouse_sensitivity\"";
    size_t keyPos = std::string::npos;
    size_t colonPos = std::string::npos;
    for (size_t scanPos = text.find(keyText); scanPos != std::string::npos; scanPos = text.find(keyText, scanPos + 1u)) {
        size_t afterKey = scanPos + keyText.size();
        while (afterKey < text.size() && IsJsonBlank(text[afterKey])) ++afterKey;
        if (afterKey < text.size() && text[afterKey] == ':') {
            keyPos = scanPos;
            colonPos = afterKey;
            break;
        }
    }
    if (keyPos != std::string::npos) {
        size_t numStart = colonPos + 1u;
        while (numStart < text.size() && IsJsonBlank(text[numStart])) ++numStart;
        size_t numEnd = numStart;
        while (numEnd < text.size() && text[numEnd] != ',' && text[numEnd] != '}' && text[numEnd] != '\r' && text[numEnd] != '\n' &&
               text[numEnd] != ' ' && text[numEnd] != '\t') {
            ++numEnd;
        }
        text.replace(numStart, numEnd - numStart, numBuf);
    } else {
        const size_t bracePos = text.find('{');
        if (bracePos == std::string::npos) return false;
        size_t nextPos = bracePos + 1u;
        while (nextPos < text.size() && IsJsonBlank(text[nextPos])) ++nextPos;
        const bool emptyObject = nextPos < text.size() && text[nextPos] == '}';
        text.insert(bracePos + 1u, std::string("\n  \"mouse_sensitivity\": ") + numBuf + (emptyObject ? "\n" : ","));
    }
    const std::string tmpPath = jsonPath + ".tmp";
    {
        std::ofstream outFile(tmpPath, std::ios::binary | std::ios::trunc);
        if (!outFile.is_open()) return false;
        outFile << text;
        if (!outFile.good()) return false;
    }
    if (MoveFileExA(tmpPath.c_str(), jsonPath.c_str(), MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH) != 0) return true;
    DeleteFileA(tmpPath.c_str());  // read-only file or locked: leave no stray .tmp beside the user's JSON
    return false;
}

}  // namespace gtav_vtoon
