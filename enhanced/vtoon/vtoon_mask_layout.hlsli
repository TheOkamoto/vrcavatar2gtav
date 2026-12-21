// Opaque-mask layout shared by the mask writer, the deferred overlay and the forward pass.
// The frame id lives in the buffer itself and is read at GPU execution time: GTA V records
// command lists on several threads, across Present(), so a tag picked on the CPU while a
// list is being recorded can belong to another frame and hide whole submeshes for a frame.
static const uint kMaskHeaderBytes = 256u;
static const uint kMaskCurrentFrame = 0u; // advanced on the GPU right after the overlay draw
static const uint kMaskLitFrame = 4u;     // frame lit by the last overlay, read by the forward pass
uint MaskTagOf(uint frameId) { return (frameId % 0xFFFFu) + 1u; }
// The mask is written while the character is drawn; something drawn later in front of it (a prop, a
// cigarette) leaves the entry behind. Depth is reversed: a larger value is closer to the camera.
// Farther than the mask is rejected too: the 16-bit frame tag repeats after some minutes, and an entry left
// over the background would light up again as a ghost of the character.
bool MaskHidden(float sceneDepth, float maskDepth) {
    return sceneDepth > maskDepth * 1.001 + 1e-7 || sceneDepth < maskDepth * 0.999 - 1e-7;
}
uint MaskEntryOffset(int2 pixelAt, uint maskWidth) {
    return kMaskHeaderBytes + (uint(pixelAt.y) * maskWidth + uint(pixelAt.x)) * 32u;
}
