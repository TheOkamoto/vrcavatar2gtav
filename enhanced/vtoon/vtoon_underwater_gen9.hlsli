// Light of the translucent pass (the bangs, the veils) when the camera is under the water; the overlay shares the function but the game
// does not draw it there (under water it lights the scene with another pipeline, see docs/VTOON_DX11_VS_DX12). The opaque parts are
// lit by the game on our G-buffer albedo and already match the Legacy.
// kVToonUnderwaterFloor: the share that never fades; kVToonUnderwaterPerMetre: how fast the rest dies with the camera depth under the
// surface. Measured on the NiS at 2.2 m against the Legacy: without any fade the bangs came out 165 of luminance (Legacy 134), with a fade
// down to 1% they came out black (60), and 0.55 gives 137. The depth is the CAMERA's, not each pixel's.
static const float kVToonUnderwaterFloor = 0.55;
static const float kVToonUnderwaterPerMetre = 1.0;
// Depth in metres under the water of the camera (0 in the air); returns the factor for the whole lit colour.
float VToonUnderwaterLight(float depthMetres) {
    return lerp(kVToonUnderwaterFloor, 1.0, exp(-kVToonUnderwaterPerMetre * max(depthMetres, 0.0)));
}
