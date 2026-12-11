#pragma once
/*
 * vtoon_emission_anim.hpp
 * =======================
 * The numbers of the blinking / scrolling emissions of one character (`emis_anim<n>` INI lines written by
 * vtoon_emission_anim.py) and their place in the VToon global constants.
 */

#include <windows.h>

#include <array>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

namespace gtav_vtoon {

static constexpr uint32_t kMaxVToonEmisAnim = 8u;              // MAX_EFFECTS in vtoon_emission_anim.py
static constexpr uint32_t kVToonEmisAnimRows = 1u + 4u * kMaxVToonEmisAnim;  // [0] = seconds, count
using VToonEmisEffect = std::array<float, 16>;                 // atlas rect, tiling + offset, scroll + rotation, blink

// `key` is "emis_anim<n>"; a malformed or out-of-range line is ignored
inline void ParseVToonEmisEffect(const std::string& key, const std::string& value, std::vector<VToonEmisEffect>& effects) {
    const unsigned long number = std::strtoul(key.c_str() + 9, nullptr, 10);
    if (number >= kMaxVToonEmisAnim) return;
    VToonEmisEffect parsed{};
    const char* cursor = value.c_str();
    for (float& field : parsed) {
        char* after = nullptr;
        field = std::strtof(cursor, &after);
        if (after == cursor) return;
        cursor = (*after == ',') ? after + 1 : after;
    }
    if (effects.size() <= number) effects.resize(number + 1u, VToonEmisEffect{});
    effects[number] = parsed;
}

inline void FillVToonEmisAnim(const std::vector<VToonEmisEffect>& effects, float (&rows)[kVToonEmisAnimRows][4]) {
    static const ULONGLONG started = GetTickCount64();
    rows[0][0] = static_cast<float>(static_cast<double>(GetTickCount64() - started) * 0.001);
    rows[0][1] = static_cast<float>(effects.size());
    for (size_t effect = 0; effect < effects.size() && effect < kMaxVToonEmisAnim; ++effect) {
        std::memcpy(rows[1u + effect * 4u], effects[effect].data(), sizeof(VToonEmisEffect));
    }
}

}  // namespace gtav_vtoon
