// The standalone replica of the game's opaque ped pixel shader (E2): only the native algorithm, see vtoon_ped_native_a.hlsli.
#include "vtoon_ped_native_a.hlsli"

GBufferOut MainPedReplicaA(PedInput i) { return NativePedA(i); }
