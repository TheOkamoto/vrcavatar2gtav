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

#include "vtoon_fur_validate.hpp"

namespace vtoon_gen9 {
inline ComPtr<ID3D12Resource> furBuffer{}; // root SRV t6 space3; empty when no avatar has fur
inline std::atomic<UINT> furBankMask{};    // bit n: the avatar of bank n has fur (the draw skips the fin pass when this is 0)
inline HRESULT UploadFur(ID3D12Device* device, const uint8_t* data, size_t size, uint32_t banks) {
    uint32_t mask{};
    if (!ValidateFur(data, size, banks, mask)) return E_INVALIDARG;
    const HRESULT status = UploadBytesBuffer(device, std::vector<uint8_t>(data, data + size), furBuffer);
    if (SUCCEEDED(status)) furBankMask.store(mask);
    return status;
}
} // namespace vtoon_gen9
