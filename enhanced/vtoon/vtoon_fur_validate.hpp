#pragma once
// The format of VToonTrace_fur.bin and its validation (ValidateFur), apart from the upload (vtoon_fur_gen9.hpp), so that vtoon_fur_validate_test.cpp can run it on its own.
// The layout is described in vtoon_fur_gen9.hpp and written by vtoon_gen9_profiles.py (fur_blob).
#include <cstdint>
#include <cstring>

namespace vtoon_gen9 {
inline constexpr uint32_t kFurMagic = 0x31524656u; // "VFR1"
inline constexpr uint32_t kFurSliceSize = 512u, kFurHeaderBytes = 512u, kFurParamSlices = 4u, kFurMaxSlices = 254u;
// One bank per avatar, as many as the profile data (kProfileMaxBanks of vtoon_bump_gen9.hpp, MAX_PROFILE_BANKS of vtoon_gen9_profiles.py): 16 here while the profiles went to 24 made
// ValidateFur refuse the file of 17 to 24 avatars and every avatar lost its fur (found by the audit of 29/12/2026). The header holds 64 + 16 x 24 = 448 of its 512 bytes, the mask 32 bits.
inline constexpr uint32_t kFurMaxBanks = 24u;
inline constexpr uint64_t kFurMipBytes = 349524u; // levels 1..9 of one noise slice, R of RGBA8 (the shader reads them from vtoon_fur_data.hlsli)

// true when `data` is a well formed fur file for `banks` avatars; `mask` then has a bit for every bank that has slices
inline bool ValidateFur(const uint8_t* data, size_t size, uint32_t banks, uint32_t& mask) {
    mask = 0u;
    if (!data || size < kFurHeaderBytes || banks < 1u || banks > kFurMaxBanks) return false;
    uint32_t head[4]{};
    std::memcpy(head, data, sizeof(head));
    if (head[0] != kFurMagic || head[1] != banks || head[2] != kFurSliceSize) return false;
    const uint64_t sliceBytes = uint64_t(kFurSliceSize) * kFurSliceSize * 4u;
    for (uint32_t bank = 0; bank < banks; ++bank) {
        uint32_t entry[4]{};
        std::memcpy(entry, data + 64u + 16u * bank, sizeof(entry));
        if (entry[1] == 0u) { if (entry[0] != 0u || entry[2] != 0u || entry[3] != 0u) return false; continue; }
        if (entry[2] < 1u || entry[2] > 31u) return false; // the id the geometry shader reads from the atlas to pick this bank
        if (entry[1] <= kFurParamSlices || entry[1] > kFurMaxSlices) return false;
        if (entry[0] < kFurHeaderBytes || (entry[0] & 3u) != 0u) return false;
        if (uint64_t(entry[0]) + uint64_t(entry[1]) * sliceBytes > size) return false;
        if (entry[3] != 0u) {  // the mip chains of the noise slices, after the slices of the bank
            if ((entry[3] & 3u) != 0u || uint64_t(entry[3]) < uint64_t(entry[0]) + uint64_t(entry[1]) * sliceBytes) return false;
            if (uint64_t(entry[3]) + uint64_t(entry[1] - kFurParamSlices) * kFurMipBytes > size) return false;
        }
        mask |= 1u << bank;
    }
    return mask != 0u;
}
} // namespace vtoon_gen9
