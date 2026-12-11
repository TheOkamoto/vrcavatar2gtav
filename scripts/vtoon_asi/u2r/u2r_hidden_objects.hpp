#pragma once
/*
 * u2r_hidden_objects.hpp
 * ======================
 * Tells GTAVPhysBones.asi which menu objects of the avatar on screen are switched off, so physics bones shared by two
 * hairstyles follow the one that is shown. Layout and hashes are mirrored in physbones_asi/gtav_physbones_variants.hpp.
 */
#include <windows.h>

#include <cstdint>
#include <cstdio>
#include <string>

namespace gtav_vtoon {

constexpr uint32_t kU2RHiddenMagic = 0x44484255u;
constexpr uint32_t kU2RHiddenMax = 96u;

struct U2RHiddenShared {
    uint32_t magic;
    volatile LONG seq;
    uint32_t model;  // JOAAT of the ped model name
    uint32_t count;
    uint32_t hash[kU2RHiddenMax];
};

/** `names` are the "@path" records and `factors` their state: an off object is published by its own name. */
template <typename ShapeSet, typename FactorVec>
inline void U2RPublishHidden(const std::string& pedName, const ShapeSet& set, const FactorVec& factors) {
    static U2RHiddenShared* view = nullptr;
    if (!view) {
        char name[80]{};
        std::snprintf(name, sizeof(name), "Local\\VRC2GTAV_HiddenObjects_%lu", GetCurrentProcessId());
        HANDLE mapping = CreateFileMappingA(INVALID_HANDLE_VALUE, nullptr, PAGE_READWRITE, 0u, sizeof(U2RHiddenShared), name);
        if (!mapping) return;
        view = static_cast<U2RHiddenShared*>(MapViewOfFile(mapping, FILE_MAP_WRITE, 0u, 0u, sizeof(U2RHiddenShared)));
        if (!view) return;
    }
    auto lower = [](char letter) { return static_cast<uint8_t>(letter >= 'A' && letter <= 'Z' ? letter + 32 : letter); };
    uint32_t model = 0u;
    for (const char letter : pedName) {
        model += lower(letter);
        model += model << 10;
        model ^= model >> 6;
    }
    model += model << 3;
    model ^= model >> 11;
    model += model << 15;
    InterlockedIncrement(&view->seq);
    view->magic = kU2RHiddenMagic;
    view->model = model;
    uint32_t count = 0u;
    for (size_t index = 0; index < set.shapes.size() && count < kU2RHiddenMax; ++index) {
        const std::string& path = set.shapes[index].name;
        if (factors[index] == 0.0f || path.empty() || path[0] != '@') continue;
        const size_t slash = path.find_last_of('/');
        uint32_t hash = 2166136261u;
        for (size_t cursor = slash == std::string::npos ? 1u : slash + 1u; cursor < path.size() && path[cursor] != '$'; ++cursor) {
            hash = (hash ^ lower(path[cursor])) * 16777619u;
        }
        view->hash[count++] = hash;
    }
    view->count = count;
    InterlockedIncrement(&view->seq);
}

}  // namespace gtav_vtoon
