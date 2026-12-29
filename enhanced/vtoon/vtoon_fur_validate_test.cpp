// Offline test (no GPU) of ValidateFur (vtoon_fur_validate.hpp): the limit of banks. The limit was 16 while the profile data went to 24 avatars, so with 17 or more avatars the file
// of fur was refused as a whole and nobody had fur (audit of 29/12/2026). A bank without fur costs 16 bytes of the header; the bank that has fur carries 5 slices of 1 MB.
#include "vtoon_fur_validate.hpp"

#include <cstdio>
#include <vector>

namespace {
int checks = 0;
int failures = 0;
void Expect(bool condition, const char* what) {
    ++checks;
    if (!condition) {
        std::printf("FAIL %s\n", what);
        ++failures;
    }
}

// `banks` avatars, the ones in `withFur` (1-based) have 5 slices of fur and the id `bank`; the rest have none
std::vector<uint8_t> MakeFile(uint32_t banks, std::initializer_list<uint32_t> withFur) {
    const uint64_t sliceBytes = uint64_t(vtoon_gen9::kFurSliceSize) * vtoon_gen9::kFurSliceSize * 4u;
    std::vector<uint8_t> data(vtoon_gen9::kFurHeaderBytes + withFur.size() * 5u * sliceBytes, 0);
    const uint32_t head[4] = {vtoon_gen9::kFurMagic, banks, vtoon_gen9::kFurSliceSize, 0u};
    std::memcpy(data.data(), head, sizeof(head));
    uint64_t offset = vtoon_gen9::kFurHeaderBytes;
    for (uint32_t bank : withFur) {
        const uint32_t entry[4] = {static_cast<uint32_t>(offset), 5u, bank, 0u};
        std::memcpy(data.data() + 64u + 16u * (bank - 1u), entry, sizeof(entry));
        offset += 5u * sliceBytes;
    }
    return data;
}
}  // namespace

int main() {
    uint32_t mask = 0;
    Expect(vtoon_gen9::kFurMaxBanks == 24u, "the limit of banks of the fur is 24 (the same as the profile data)");
    {
        const auto file = MakeFile(4, {1u, 3u});
        Expect(vtoon_gen9::ValidateFur(file.data(), file.size(), 4u, mask) && mask == 0b0101u, "4 avatars, fur in the 1st and the 3rd: valid, mask 0101");
    }
    {
        const auto file = MakeFile(16, {16u});
        Expect(vtoon_gen9::ValidateFur(file.data(), file.size(), 16u, mask) && mask == (1u << 15), "16 avatars, fur in the last: valid");
    }
    {
        const auto file = MakeFile(18, {5u, 6u, 7u, 13u});
        Expect(vtoon_gen9::ValidateFur(file.data(), file.size(), 18u, mask) && mask == ((1u << 4) | (1u << 5) | (1u << 6) | (1u << 12)),
               "18 avatars (the installation of 29/12/2026: fur in the banks 5, 6, 7 and 13): valid, the fur is not lost");
    }
    {
        const auto file = MakeFile(17, {17u});
        Expect(vtoon_gen9::ValidateFur(file.data(), file.size(), 17u, mask) && mask == (1u << 16), "17 avatars, fur in the 17th: valid");
    }
    {
        const auto file = MakeFile(24, {1u, 24u});
        Expect(vtoon_gen9::ValidateFur(file.data(), file.size(), 24u, mask) && mask == ((1u << 0) | (1u << 23)), "24 avatars, fur in the first and the last: valid");
    }
    {
        const auto file = MakeFile(25, {1u});
        Expect(!vtoon_gen9::ValidateFur(file.data(), file.size(), 25u, mask) && mask == 0u, "25 avatars: refused (more than the profile data holds)");
    }
    {
        const auto file = MakeFile(0, {});
        Expect(!vtoon_gen9::ValidateFur(file.data(), file.size(), 0u, mask), "0 avatars: refused");
    }
    {
        auto file = MakeFile(24, {24u});
        const uint32_t wrong = 23u;
        std::memcpy(file.data() + 4, &wrong, sizeof(wrong));  // the header says 23 banks, the caller 24
        Expect(!vtoon_gen9::ValidateFur(file.data(), file.size(), 24u, mask), "the count of the header must be the count of the profile data");
    }
    std::printf("vtoon_fur_validate_test: %d checks, %d failures\n", checks, failures);
    return failures ? 1 : 0;
}
