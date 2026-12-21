// Camera of the frame being drawn. The Scene cbuffer camera is sampled by the script thread and
// can be a frame or more away from the rendered one, which shows on hard camera cuts. The game's
// misc_globals carries the forward vector of this very frame; fall back when it cannot be trusted.
void VToonCameraFromGpu(float3 gpuForward, bool trusted, inout float3 backDir, inout float3 rightDir) {
    if (!trusted || !(abs(length(gpuForward) - 1.0) < 0.02) || abs(gpuForward.z) > 0.999) return;
    backDir = -gpuForward;
    rightDir = normalize(float3(gpuForward.y, -gpuForward.x, 0.0));
}
