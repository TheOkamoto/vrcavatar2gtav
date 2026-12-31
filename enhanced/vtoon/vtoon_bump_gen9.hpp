#pragma once
// CPU mip-chain builder and upload helpers for Enhanced Main Normal (t1, space3)
// and lilToon Normal Map 2nd (t2, space3) packed as immutable RGBA8 ByteAddressBuffers.
#include <algorithm>
#include <array>
#include <atomic>
#include <cstdint>
#include <cstring>
#include <vector>
#include <d3d12.h>
#include <wrl/client.h>

namespace vtoon_gen9 {
using Microsoft::WRL::ComPtr;

struct BumpResources {
    ComPtr<ID3D12Resource> mainNormal{};
    ComPtr<ID3D12Resource> bumpSecond{};
    bool hasMainNormal{};
    bool hasBumpSecond{};
    UINT mainWidth{};
    UINT mainHeight{};
    UINT secondSize{};
    UINT secondSlices{};
};

inline BumpResources bumpMaps{};
inline ComPtr<ID3D12Resource> profileBuffer{}; // per-avatar material profiles read at run time (vtoon_profile_data.hlsli, root SRV t5)
inline ComPtr<ID3D12Resource> emissionBuffer{}; // blinking / scrolling emission, one blob per character (resource 104)

inline std::vector<uint8_t> HalveRgbaBox(const uint8_t* srcData, UINT srcWidth, UINT srcHeight, bool wrapMode) {
    const UINT dstWidth = (srcWidth > 1u) ? (srcWidth >> 1u) : 1u;
    const UINT dstHeight = (srcHeight > 1u) ? (srcHeight >> 1u) : 1u;
    std::vector<uint8_t> dstData(static_cast<size_t>(dstWidth) * dstHeight * 4u);
    for (UINT rowIdx = 0u; rowIdx < dstHeight; ++rowIdx) {
        for (UINT colIdx = 0u; colIdx < dstWidth; ++colIdx) {
            for (UINT chanIdx = 0u; chanIdx < 4u; ++chanIdx) {
                UINT sumVal = 0u;
                for (UINT tapIdx = 0u; tapIdx < 4u; ++tapIdx) {
                    UINT srcRow = rowIdx * 2u + (tapIdx >> 1u);
                    UINT srcCol = colIdx * 2u + (tapIdx & 1u);
                    if (wrapMode) {
                        srcRow %= srcHeight;
                        srcCol %= srcWidth;
                    } else {
                        srcRow = (std::min)(srcRow, srcHeight - 1u);
                        srcCol = (std::min)(srcCol, srcWidth - 1u);
                    }
                    sumVal += srcData[(static_cast<size_t>(srcRow) * srcWidth + srcCol) * 4u + chanIdx];
                }
                dstData[(static_cast<size_t>(rowIdx) * dstWidth + colIdx) * 4u + chanIdx] =
                    static_cast<uint8_t>((sumVal + 2u) / 4u);
            }
        }
    }
    return dstData;
}

inline UINT CountMipLevels(UINT widthVal, UINT heightVal) {
    UINT mipCount = 1u;
    UINT curDim = (std::max)(widthVal, heightVal);
    while ((curDim >> mipCount) > 0u) ++mipCount;
    return mipCount;
}

inline std::vector<uint8_t> BuildNormalBufferBytes(const uint8_t* rawData, SIZE_T rawSize, UINT& outWidth, UINT& outHeight, bool& outHasReal) {
    outWidth = 4u;
    outHeight = 4u;
    outHasReal = false;
    UINT srcWidth = 0u;
    UINT srcHeight = 0u;
    const uint8_t* srcPixels = nullptr;
    std::vector<uint8_t> fallback(4u * 4u * 4u);
    for (size_t pixIdx = 0u; pixIdx < 16u; ++pixIdx) {
        fallback[pixIdx * 4u + 0u] = 128u;
        fallback[pixIdx * 4u + 1u] = 128u;
        fallback[pixIdx * 4u + 2u] = 255u;
        fallback[pixIdx * 4u + 3u] = 255u;
    }
    if (rawData && rawSize >= 8u) {
        std::memcpy(&srcWidth, rawData, 4u);
        std::memcpy(&srcHeight, rawData + 4u, 4u);
        const SIZE_T expected = 8ull + static_cast<SIZE_T>(srcWidth) * srcHeight * 4ull;
        if (srcWidth >= 4u && srcHeight >= 4u && srcWidth <= 4096u && srcHeight <= 4096u && rawSize == expected) {
            srcPixels = rawData + 8u;
            outWidth = srcWidth;
            outHeight = srcHeight;
            for (SIZE_T pixIdx = 0u; pixIdx < static_cast<SIZE_T>(srcWidth) * srcHeight; ++pixIdx) {
                const int diffX = static_cast<int>(srcPixels[pixIdx * 4u + 0u]) - 128;
                const int diffY = static_cast<int>(srcPixels[pixIdx * 4u + 1u]) - 128;
                if (diffX * diffX + diffY * diffY > 4) {
                    outHasReal = true;
                    break;
                }
            }
        }
    }
    if (!srcPixels) srcPixels = fallback.data();
    const UINT mipCount = CountMipLevels(outWidth, outHeight);
    std::vector<uint8_t> packed(16u);
    const UINT header[4]{outWidth, outHeight, mipCount, outHasReal ? 1u : 0u};
    std::memcpy(packed.data(), header, sizeof(header));
    std::vector<uint8_t> curLevel(srcPixels, srcPixels + static_cast<size_t>(outWidth) * outHeight * 4u);
    UINT curWidth = outWidth;
    UINT curHeight = outHeight;
    for (UINT mipIdx = 0u; mipIdx < mipCount; ++mipIdx) {
        packed.insert(packed.end(), curLevel.begin(), curLevel.end());
        if (mipIdx + 1u < mipCount) {
            curLevel = HalveRgbaBox(curLevel.data(), curWidth, curHeight, false);
            curWidth = (curWidth > 1u) ? (curWidth >> 1u) : 1u;
            curHeight = (curHeight > 1u) ? (curHeight >> 1u) : 1u;
        }
    }
    return packed;
}

inline std::vector<uint8_t> BuildBump2ndBufferBytes(const uint8_t* rawData, SIZE_T rawSize, UINT& outSize, UINT& outSlices, bool& outHasReal) {
    outSize = 4u;
    outSlices = 1u;
    outHasReal = false;
    UINT sliceSize = 0u;
    UINT sliceCount = 0u;
    const uint8_t* srcPixels = nullptr;
    std::vector<uint8_t> fallback(4u * 4u * 4u, 0u);
    if (rawData && rawSize >= 8u) {
        std::memcpy(&sliceSize, rawData, 4u);
        std::memcpy(&sliceCount, rawData + 4u, 4u);
        const SIZE_T expected = 8ull + static_cast<SIZE_T>(sliceSize) * sliceSize * sliceCount * 4ull;
        const bool isPow2 = sliceSize >= 4u && (sliceSize & (sliceSize - 1u)) == 0u;
        if (isPow2 && sliceSize <= 1024u && sliceCount >= 1u && sliceCount <= 255u && rawSize == expected) {
            srcPixels = rawData + 8u;
            outSize = sliceSize;
            outSlices = sliceCount;
            outHasReal = (sliceCount >= 2u);
        }
    }
    if (!srcPixels) srcPixels = fallback.data();
    const UINT mipCount = CountMipLevels(outSize, outSize);
    UINT slicePixels = 0u;
    UINT curDim = outSize;
    for (UINT mipIdx = 0u; mipIdx < mipCount; ++mipIdx) {
        slicePixels += curDim * curDim;
        curDim = (curDim > 1u) ? (curDim >> 1u) : 1u;
    }
    std::vector<uint8_t> packed(16u);
    const UINT header[4]{outSize, outSlices, mipCount, slicePixels};
    std::memcpy(packed.data(), header, sizeof(header));
    const size_t rawSliceBytes = static_cast<size_t>(outSize) * outSize * 4u;
    for (UINT sliceIdx = 0u; sliceIdx < outSlices; ++sliceIdx) {
        std::vector<uint8_t> curLevel(
            srcPixels + static_cast<size_t>(sliceIdx) * rawSliceBytes,
            srcPixels + static_cast<size_t>(sliceIdx + 1u) * rawSliceBytes);
        UINT curSize = outSize;
        const bool wrapMode = (sliceIdx > 0u);
        for (UINT mipIdx = 0u; mipIdx < mipCount; ++mipIdx) {
            packed.insert(packed.end(), curLevel.begin(), curLevel.end());
            if (mipIdx + 1u < mipCount) {
                curLevel = HalveRgbaBox(curLevel.data(), curSize, curSize, wrapMode);
                curSize = (curSize > 1u) ? (curSize >> 1u) : 1u;
            }
        }
    }
    return packed;
}

inline HRESULT UploadBytesBuffer(ID3D12Device* device, const std::vector<uint8_t>& bytes, ComPtr<ID3D12Resource>& outRes) {
    if (!device || bytes.empty()) return E_INVALIDARG;
    D3D12_HEAP_PROPERTIES heap{};
    heap.Type = D3D12_HEAP_TYPE_UPLOAD;
    heap.CreationNodeMask = heap.VisibleNodeMask = 1;
    D3D12_RESOURCE_DESC desc{};
    desc.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
    desc.Width = bytes.size();
    desc.Height = desc.SampleDesc.Count = 1;
    desc.DepthOrArraySize = desc.MipLevels = 1;
    desc.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
    ComPtr<ID3D12Resource> staging;
    HRESULT status = device->CreateCommittedResource(
        &heap, D3D12_HEAP_FLAG_NONE, &desc, D3D12_RESOURCE_STATE_GENERIC_READ, nullptr, IID_PPV_ARGS(&staging));
    if (FAILED(status)) return status;
    D3D12_RANGE empty{};
    void* mapped{};
    status = staging->Map(0, &empty, &mapped);
    if (FAILED(status)) return status;
    std::memcpy(mapped, bytes.data(), bytes.size());
    staging->Unmap(0, nullptr);
    ComPtr<ID3D12Resource> gpuCopy = CopyToGpuMemory(device, staging.Get(), bytes.size());
    lastUploadInGpuMemory.store(gpuCopy != nullptr);
    outRes = gpuCopy ? gpuCopy : staging;
    return S_OK;
}

inline constexpr UINT kVmc2Magic = 0x32434D56u; // "VMC2" multi-character container

// VToonTrace_profiles.bin (vtoon_gen9_profiles.py, read by vtoon_profile_data.hlsli): 16 header words, one character id per avatar padded to
// a multiple of 4, then one block per avatar. The shaders trust the counts, so a file that does not fit itself is refused here.
inline constexpr uint32_t kProfileMagic = 0x31445056u; // "VPD1"
inline constexpr uint32_t kProfileFields = 29u, kProfileSlots = 16u, kProfileHeaderWords = 16u, kProfileMaxBanks = 24u;
inline constexpr uint32_t kProfileBlockWords = 12u + kProfileFields * kProfileSlots * 4u;
inline constexpr uint32_t kProfileMaxBlobBytes = 512u << 20; // one panel / normal / bump2nd / emission file; 24 avatars of panels are 504 MB (a raw buffer view holds at most 2^27 words)
struct ProfileInfo {
    uint32_t banks{};
    uint32_t sizes[4]{};  // panels, normal, bump2nd, emission
    uint32_t crcs[4]{};
    uint32_t furSize{};   // VToonTrace_fur.bin (header words 12, 13): 0 when no avatar has fur
    uint32_t furCrc{};
};
// CRC-32 (zlib's), eight bytes per step: the files are about 140 MB and this runs before the hooks go in. Little-endian only (x64).
inline uint32_t Crc32(const uint8_t* data, size_t size) {
    static const auto table = [] {
        std::array<std::array<uint32_t, 256>, 8> built{};
        for (uint32_t n = 0; n < 256u; ++n) {
            uint32_t c = n;
            for (int k = 0; k < 8; ++k) c = (c & 1u) ? 0xEDB88320u ^ (c >> 1) : c >> 1;
            built[0][n] = c;
        }
        for (uint32_t n = 0; n < 256u; ++n)
            for (size_t k = 1; k < 8; ++k) built[k][n] = (built[k - 1][n] >> 8) ^ built[0][built[k - 1][n] & 0xFFu];
        return built;
    }();
    uint32_t crc = 0xFFFFFFFFu;
    for (; size >= 8; data += 8, size -= 8) {
        uint32_t low = 0, high = 0;
        std::memcpy(&low, data, 4);
        std::memcpy(&high, data + 4, 4);
        low ^= crc;
        crc = table[7][low & 0xFFu] ^ table[6][(low >> 8) & 0xFFu] ^ table[5][(low >> 16) & 0xFFu] ^ table[4][low >> 24] ^
              table[3][high & 0xFFu] ^ table[2][(high >> 8) & 0xFFu] ^ table[1][(high >> 16) & 0xFFu] ^ table[0][high >> 24];
    }
    for (; size; ++data, --size) crc = table[0][(crc ^ *data) & 0xFFu] ^ (crc >> 8);
    return crc ^ 0xFFFFFFFFu;
}
inline bool ParseProfiles(const uint8_t* data, size_t size, ProfileInfo& info) {
    if (!data || size < kProfileHeaderWords * 4u) return false;
    uint32_t head[kProfileHeaderWords]{};
    std::memcpy(head, data, sizeof(head));
    if (head[0] != kProfileMagic || head[1] < 1u || head[1] > kProfileMaxBanks || head[2] != kProfileFields || head[3] != kProfileSlots) return false;
    const uint64_t words = uint64_t(kProfileHeaderWords) + ((head[1] + 3u) & ~3u) + uint64_t(head[1]) * kProfileBlockWords;
    if (words * 4u != size) return false;
    // character ids 1..31 (the Legacy range), none twice: 0 would match every untagged ped, a repeat hides the second avatar
    uint32_t seen = 0u;
    for (uint32_t bank = 0; bank < head[1]; ++bank) {
        uint32_t id = 0u;
        std::memcpy(&id, data + (kProfileHeaderWords + bank) * 4u, 4);
        if (id < 1u || id > 31u || (seen & (1u << id))) return false;
        seen |= 1u << id;
    }
    // every blob must exist: an empty one (size 0, CRC 0) would pass the check below with the file missing
    for (int part = 0; part < 4; ++part)
        if (head[4 + part] == 0u || head[4 + part] > kProfileMaxBlobBytes) return false;
    if (head[12] > kProfileMaxBlobBytes || (head[12] == 0u && head[13] != 0u)) return false;
    info.banks = head[1];
    for (int part = 0; part < 4; ++part) { info.sizes[part] = head[4 + part]; info.crcs[part] = head[8 + part]; }
    info.furSize = head[12];
    info.furCrc = head[13];
    return true;
}
// How many avatars of a parsed profile file have 0 in the 2nd shadow strength (rimShadeParams.w, field 12) of ALL their slots: what a file
// made before the shadow_2nd_alpha key looks like (the generator wrote 0 in that reserved value). An avatar that really switched the 2nd
// shadow off everywhere looks the same, so the plugin only says it in the log and draws what the file says. Call after ParseProfiles.
inline uint32_t CountBanksWithoutSecondShadow(const uint8_t* data, size_t size, const ProfileInfo& info) {
    constexpr uint32_t kRimShadeParamsField = 12u;
    const uint64_t directory = (uint64_t(info.banks) + 3u) & ~uint64_t(3u);
    uint32_t count = 0;
    for (uint32_t bank = 0; bank < info.banks; ++bank) {
        const uint64_t slots = uint64_t(kProfileHeaderWords) + directory + uint64_t(bank) * kProfileBlockWords + 12u;
        bool allZero = true;
        for (uint32_t slot = 0; slot < kProfileSlots && allZero; ++slot) {
            const uint64_t word = slots + uint64_t(slot) * kProfileFields * 4u + kRimShadeParamsField * 4u + 3u;
            if ((word + 1u) * 4u > size) return 0u;  // a file ParseProfiles accepted always fits; never read past it anyway
            float value = 0.0f;
            std::memcpy(&value, data + word * 4u, 4);
            allZero = (value == 0.0f);
        }
        if (allZero) ++count;
    }
    return count;
}
inline HRESULT UploadProfiles(ID3D12Device* device, const uint8_t* data, size_t size) {
    ProfileInfo info;
    if (!ParseProfiles(data, size, info)) return E_INVALIDARG;
    return UploadBytesBuffer(device, std::vector<uint8_t>(data, data + size), profileBuffer);
}

inline std::vector<uint8_t> PackMultiCharBuffer(
    const uint8_t* rawData,
    SIZE_T rawSize,
    bool isSecond,
    UINT& outWidthOrSize,
    UINT& outHeightOrSlices,
    bool& outHasReal
) {
    if (!rawData || rawSize < 8u) {
        return isSecond ? BuildBump2ndBufferBytes(rawData, rawSize, outWidthOrSize, outHeightOrSlices, outHasReal)
                        : BuildNormalBufferBytes(rawData, rawSize, outWidthOrSize, outHeightOrSlices, outHasReal);
    }
    UINT magic = 0u, count = 0u;
    std::memcpy(&magic, rawData, 4u);
    std::memcpy(&count, rawData + 4u, 4u);
    if (magic != kVmc2Magic || count == 0u || count > kProfileMaxBanks || rawSize < 8ull + static_cast<SIZE_T>(count) * 8ull) {
        return isSecond ? BuildBump2ndBufferBytes(rawData, rawSize, outWidthOrSize, outHeightOrSlices, outHasReal)
                        : BuildNormalBufferBytes(rawData, rawSize, outWidthOrSize, outHeightOrSlices, outHasReal);
    }
    std::vector<std::vector<uint8_t>> banks;
    banks.reserve(count);
    outHasReal = false;
    outWidthOrSize = 0u;
    outHeightOrSlices = 0u;
    for (UINT idx = 0u; idx < count; ++idx) {
        UINT offBytes = 0u, lenBytes = 0u;
        std::memcpy(&offBytes, rawData + 8u + idx * 8u, 4u);
        std::memcpy(&lenBytes, rawData + 12u + idx * 8u, 4u);
        // A bank that runs past the end of the file (a truncated copy) is the same as no file: neutral maps, VToon keeps running.
        if (static_cast<SIZE_T>(offBytes) + lenBytes > rawSize) {
            return isSecond ? BuildBump2ndBufferBytes(nullptr, 0, outWidthOrSize, outHeightOrSlices, outHasReal)
                            : BuildNormalBufferBytes(nullptr, 0, outWidthOrSize, outHeightOrSlices, outHasReal);
        }
        UINT wVal = 0u, hVal = 0u;
        bool bankReal = false;
        auto packed = isSecond
            ? BuildBump2ndBufferBytes(rawData + offBytes, lenBytes, wVal, hVal, bankReal)
            : BuildNormalBufferBytes(rawData + offBytes, lenBytes, wVal, hVal, bankReal);
        if (idx == 0u || (bankReal && !outHasReal)) {
            outWidthOrSize = wVal;
            outHeightOrSlices = hVal;
        }
        outHasReal = outHasReal || bankReal;
        banks.push_back(std::move(packed));
    }
    const UINT headerWords = 4u + count;
    std::vector<uint8_t> merged(static_cast<size_t>(headerWords) * 4u, 0u);
    std::memcpy(merged.data(), &kVmc2Magic, 4u);
    std::memcpy(merged.data() + 4u, &count, 4u);
    UINT cursorWords = headerWords;
    for (UINT idx = 0u; idx < count; ++idx) {
        std::memcpy(merged.data() + (4u + idx) * 4u, &cursorWords, 4u);
        merged.insert(merged.end(), banks[idx].begin(), banks[idx].end());
        cursorWords += static_cast<UINT>(banks[idx].size() / 4u);
    }
    return merged;
}

// The overlay trusts the sizes in the header, so a blob that does not fit itself is refused here, not read past its end.
inline bool EmissionBankFits(const uint8_t* bank, size_t length) {
    if (length < 16u) return false;
    uint32_t head[4]{};
    std::memcpy(head, bank, sizeof(head));
    if (head[0] == 0u) return true; // no effect: the header alone
    const bool shape = head[0] <= 8u && head[1] >= 2u && head[2] >= 4u && head[2] <= 1024u && (head[2] & (head[2] - 1u)) == 0u;
    return shape && length >= 16u + 512u + size_t(head[1]) * head[2] * head[2] * 4u;
}
inline bool EmissionBlobFits(const uint8_t* data, size_t size) {
    if (size < 16u) return false;
    uint32_t magic = 0u, count = 0u;
    std::memcpy(&magic, data, 4);
    if (magic != 0x32434D56u) return EmissionBankFits(data, size); // "VMC2": a directory of banks follows
    std::memcpy(&count, data + 4, 4);
    if (count > (size - 8u) / 8u) return false;
    for (uint32_t bank = 0; bank < count; ++bank) {
        uint32_t offset = 0u, length = 0u;
        std::memcpy(&offset, data + 8u + bank * 8u, 4);
        std::memcpy(&length, data + 12u + bank * 8u, 4);
        if ((offset & 3u) != 0u || offset > size || length > size - offset || !EmissionBankFits(data + offset, length)) return false;
    }
    return true;
}

// A missing, empty or inconsistent resource uploads a header with zero effects, so the root SRV is always valid.
inline HRESULT UploadEmission(ID3D12Device* device, const void* raw, SIZE_T size) {
    const bool usable = raw && size >= 16u && EmissionBlobFits(static_cast<const uint8_t*>(raw), size);
    std::vector<uint8_t> bytes(usable ? size : 16u, 0u);
    if (usable) std::memcpy(bytes.data(), raw, size);
    return UploadBytesBuffer(device, bytes, emissionBuffer);
}

inline HRESULT UploadBumpMaps(
    ID3D12Device* device,
    const void* mainRaw,
    SIZE_T mainSize,
    const void* secondRaw,
    SIZE_T secondSize
) {
    auto mainPacked = PackMultiCharBuffer(
        static_cast<const uint8_t*>(mainRaw), mainSize, false, bumpMaps.mainWidth, bumpMaps.mainHeight, bumpMaps.hasMainNormal);
    auto secondPacked = PackMultiCharBuffer(
        static_cast<const uint8_t*>(secondRaw), secondSize, true, bumpMaps.secondSize, bumpMaps.secondSlices, bumpMaps.hasBumpSecond);
    HRESULT status = UploadBytesBuffer(device, mainPacked, bumpMaps.mainNormal);
    if (FAILED(status)) return status;
    return UploadBytesBuffer(device, secondPacked, bumpMaps.bumpSecond);
}

inline bool HasTangentInputs(const char* inputText) {
    return inputText && std::strstr(inputText, "TEXCOORD5@5/") && std::strstr(inputText, "TEXCOORD6@6/");
}
// The damage coordinates of the game's ped vertex shader (a ped with blood and wounds: ped.sps), on register 7 right after the tangent frame.
inline bool HasDamageInput(const char* inputText) {
    return inputText && std::strstr(inputText, "TEXCOORD7@7/");
}
} // namespace vtoon_gen9
