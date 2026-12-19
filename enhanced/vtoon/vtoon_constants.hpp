#pragma once
#include <cstddef>

namespace vtoon_dx12 {

// GPU layout of the shared HLSL. These are VToon-owned buffers, not Gen9 offsets.
struct alignas(16) Row {
    float red, green, blue, alpha;
};

struct Material {
    Row colorTint, shadowColor, shadow2ndColor, shadowBorderColor;
    Row rimColor, matcapColor, tuningA, tuningB, tuningC, flagsMisc;
    Row outlineColor, shadow3rdColor, shadowExtra, rimShadeColor, rimShadeParams;
    Row backlightColor, backlightParams, backlightExtra;
    Row reflectionColor, reflectionParams, reflectionToon, reflectionApply;
    Row matcap2ndColor, matcap2ndParams, matcap2ndExtra;
    Row glitterColor, glitterParams1, glitterParams2, glitterExtra;
};

struct GlobalConstants { // b7, overlay and forward
    Row globalParams0, globalParams1, charParams, extraParams;
    Material activeMaterials[16];
    Row outlineParams, emisAnim[33], lightParams;
};

struct DrawConstants { // b9, G-buffer
    Row drawCharInfo, drawTint, drawSlotPad[10];
};

static_assert(sizeof(Material) == 29 * 16);
static_assert(sizeof(GlobalConstants) == 503 * 16);
static_assert(sizeof(DrawConstants) == 12 * 16);

} // namespace vtoon_dx12
