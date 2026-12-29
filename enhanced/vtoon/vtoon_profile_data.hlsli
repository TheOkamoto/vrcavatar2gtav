// The per-avatar profile, read at run time from VToonTrace_profiles.bin (written by vtoon_gen9_profiles.py, uploaded once by the ASI) in
// place of the HLSL constants this used to be generated as: a new avatar is new files, the ASI is not rebuilt. Needs VToonMaterialData
// (vtoon_buffer_core.hlsli). The order of the fields below is the order of FIELDS in vtoon_gen9_profiles.py (a test compares them).
//
// File (32-bit words): 16 header words (0 magic "VPD1", 1 avatars, 2 fields, 3 slots, 4..7 sizes and 8..11 CRC32 of the four panel
// files, checked by the ASI), then one character id per avatar padded to a multiple of 4, then per avatar light0 (4), light1 (4),
// bumpiness (4), then for each of the 16 material slots every field (slot-major: a slot's 29 vectors are contiguous, 464 bytes).
ByteAddressBuffer profileBuf : register(t5, space3);

static const uint kProfileSlots = 16u;
static const uint kProfileFields = 29;
static const uint kProfileHeaderWords = 16u;
static const uint kProfileBlockWords = 12u + kProfileFields * kProfileSlots * 4u;
static const uint kProfileMaxBanks = 24u; // vtoon_bump_gen9.hpp kProfileMaxBanks

uint VToonBankCount() { return min(profileBuf.Load(4u), kProfileMaxBanks); }

// the ASI refuses a file whose counts do not fit, so a bank below the count is always inside the buffer
uint VToonBlockBase(uint bank) {
    uint count = VToonBankCount();
    uint directory = (count + 3u) & ~3u;
    return kProfileHeaderWords + directory + ((bank < count) ? bank : 0u) * kProfileBlockWords; // a bank that is not there: the first avatar, as before
}

float4 ProfileVec(uint word) { return asfloat(profileBuf.Load4(word * 4u)); }

bool VToonSupportsChar(uint charId) {
    uint count = VToonBankCount();
    for (uint bank = 0u; bank < count; ++bank)
        if (profileBuf.Load((kProfileHeaderWords + bank) * 4u) == charId) return true;
    return false;
}

uint VToonCharBank(uint charId) {
    uint count = VToonBankCount();
    for (uint bank = 0u; bank < count; ++bank)
        if (profileBuf.Load((kProfileHeaderWords + bank) * 4u) == charId) return bank;
    return 0u;
}

float4 VToonLighting0(uint bank) { return ProfileVec(VToonBlockBase(bank)); }
float4 VToonLighting1(uint bank) { return ProfileVec(VToonBlockBase(bank) + 4u); }
float VToonMainBumpiness(uint bank) { return asfloat(profileBuf.Load((VToonBlockBase(bank) + 8u) * 4u)); }

VToonMaterialData ProfileForBank(uint bank, uint slot) {
    VToonMaterialData m = (VToonMaterialData)0;
    slot = min(slot, kProfileSlots - 1u);
    uint base = VToonBlockBase(bank) + 12u + slot * kProfileFields * 4u;
    m.colorTint = ProfileVec(base + 0u * 4u);
    m.shadowColor = ProfileVec(base + 1u * 4u);
    m.shadow2ndColor = ProfileVec(base + 2u * 4u);
    m.shadowBorderColor = ProfileVec(base + 3u * 4u);
    m.shadow3rdColor = ProfileVec(base + 4u * 4u);
    m.shadowExtra = ProfileVec(base + 5u * 4u);
    m.tuningA = ProfileVec(base + 6u * 4u);
    m.tuningB = ProfileVec(base + 7u * 4u);
    m.tuningC = ProfileVec(base + 8u * 4u);
    m.rimColor = ProfileVec(base + 9u * 4u);
    m.matcapColor = ProfileVec(base + 10u * 4u);
    m.rimShadeColor = ProfileVec(base + 11u * 4u);
    m.rimShadeParams = ProfileVec(base + 12u * 4u);
    m.backlightColor = ProfileVec(base + 13u * 4u);
    m.backlightParams = ProfileVec(base + 14u * 4u);
    m.backlightExtra = ProfileVec(base + 15u * 4u);
    m.reflectionColor = ProfileVec(base + 16u * 4u);
    m.reflectionParams = ProfileVec(base + 17u * 4u);
    m.reflectionToon = ProfileVec(base + 18u * 4u);
    m.reflectionApply = ProfileVec(base + 19u * 4u);
    m.matcap2ndColor = ProfileVec(base + 20u * 4u);
    m.matcap2ndParams = ProfileVec(base + 21u * 4u);
    m.matcap2ndExtra = ProfileVec(base + 22u * 4u);
    m.glitterColor = ProfileVec(base + 23u * 4u);
    m.glitterParams1 = ProfileVec(base + 24u * 4u);
    m.glitterParams2 = ProfileVec(base + 25u * 4u);
    m.glitterExtra = ProfileVec(base + 26u * 4u);
    m.outlineColor = ProfileVec(base + 27u * 4u);
    m.flagsMisc = ProfileVec(base + 28u * 4u);
    return m;
}
VToonMaterialData Profile(uint slot) { return ProfileForBank(0u, slot); }
