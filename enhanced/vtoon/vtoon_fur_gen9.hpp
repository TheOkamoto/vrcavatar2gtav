#pragma once
// lilToon Fur of the Enhanced: the data (this file), the geometry shader that grows the fins and the pass that draws them (vtoon_fur_draw.hpp).
// VToonTrace_fur.bin is written by vtoon_gen9_profiles.py (fur_blob) and read once at start, like the other sidecars: a 512-byte header
// (0 magic "VFR1", 1 banks, 2 slice size, then from word 16 per bank: byte offset, slice count, character id, byte offset of the noise mip chains
// or 0) and the raw RGBA8 slices of every avatar that has fur, each followed by the mip chains of its noise slices. Slices 0..3 are the parameter maps in atlas space (region, shape, direction, masks) and the rest are noise
// textures; the layout of the slices is described in common_tools/vtoon_fur.py. The shaders read it as a root SRV (t6, space3), with no
// descriptor heap, and trust the header, so anything that does not fit itself is refused here.
#include <cstdint>
#include <cstring>
#include <vector>

namespace vtoon_gen9 {
inline constexpr uint32_t kFurMagic = 0x31524656u; // "VFR1"
inline constexpr uint32_t kFurSliceSize = 512u, kFurHeaderBytes = 512u, kFurParamSlices = 4u, kFurMaxSlices = 254u;
inline constexpr uint64_t kFurMipBytes = 349524u; // levels 1..9 of one noise slice, R of RGBA8 (the shader reads them from vtoon_fur_data.hlsli)
inline ComPtr<ID3D12Resource> furBuffer{}; // root SRV t6 space3; empty when no avatar has fur
inline std::atomic<UINT> furBankMask{};    // bit n: the avatar of bank n has fur (the draw skips the fin pass when this is 0)

// true when `data` is a well formed fur file for `banks` avatars; `mask` then has a bit for every bank that has slices
inline bool ValidateFur(const uint8_t* data, size_t size, uint32_t banks, uint32_t& mask) {
    mask = 0u;
    if (!data || size < kFurHeaderBytes || banks < 1u || banks > 16u) return false;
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
inline HRESULT UploadFur(ID3D12Device* device, const uint8_t* data, size_t size, uint32_t banks) {
    uint32_t mask{};
    if (!ValidateFur(data, size, banks, mask)) return E_INVALIDARG;
    const HRESULT status = UploadBytesBuffer(device, std::vector<uint8_t>(data, data + size), furBuffer);
    if (SUCCEEDED(status)) furBankMask.store(mask);
    return status;
}
} // namespace vtoon_gen9
