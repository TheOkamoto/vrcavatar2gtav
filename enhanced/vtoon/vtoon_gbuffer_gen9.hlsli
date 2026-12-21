// What the game's own lighting pass takes from the G-buffer for a lit pixel.
// misc_globals[12] and [13] look like the natural ambient scale and the portal flag, but that pass never reads
// them: they hold whatever the last draw left there, which changed for one frame at a time and made the
// character lose sky light (less blue) several times a second.
float VToonNaturalAo(float encoded) { return saturate(encoded * encoded * 2.0); } // t15.x, as Legacy natTmp
// stencil bit 8 marks interior pixels; the script's outdoor flag covers the rest
float VToonIndoors(uint stencil, float outdoorFlag) {
    return (stencil & 8u) != 0u ? 1.0 : 1.0 - saturate(outdoorFlag);
}
