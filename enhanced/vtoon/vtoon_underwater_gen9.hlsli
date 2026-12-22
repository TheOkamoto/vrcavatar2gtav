// Light that reaches the avatar when the camera is under the water, shared by the overlay (opaque) and the translucent pass.
// The Legacy keeps the game's own lighting, which is dark down there; ours computed full sun and the skin glowed white.
// kVToonUnderwaterFloor: the share that never fades (the sea is not black); kVToonUnderwaterPerMetre: how fast the rest dies with the
// camera depth under the surface. The depth is the CAMERA's, not each pixel's: parts of the avatar at the surface stay brighter than
// they should, which a per-pixel depth (world position in the overlay) would fix.
static const float kVToonUnderwaterFloor = 0.01;
static const float kVToonUnderwaterPerMetre = 4.5;
// Depth in metres under the water of the camera (0 in the air); returns the factor for the whole lit colour.
float VToonUnderwaterLight(float depthMetres) {
    return lerp(kVToonUnderwaterFloor, 1.0, exp(-kVToonUnderwaterPerMetre * max(depthMetres, 0.0)));
}
