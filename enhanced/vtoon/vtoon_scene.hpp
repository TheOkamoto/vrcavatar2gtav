#pragma once
#include "vtoon_gen9.hpp"
namespace vtoon_gen9 {
inline void (*scriptWait)(DWORD);
inline void (*init)(UINT64);
inline void (*push)(UINT64);
inline UINT64* (*call)();

inline UINT64 Read(UINT64 hash) {
    init(hash);
    auto result = call();
    return result ? result[0] : 0;
}
// GET_FINAL_RENDERED_CAM_FOV and GET_FINAL_RENDERED_CAM_NEAR_CLIP, the same two natives the Legacy reads for its distance outline.
inline void SampleLens() {
    const UINT64 fovBits = Read(0x80EC114669DAEFF4ull);
    const UINT64 nearBits = Read(0xD0082607100D7193ull);
    float fov{}, nearClip{};
    std::memcpy(&fov, &fovBits, 4);
    std::memcpy(&nearClip, &nearBits, 4);
    const bool sane = std::isfinite(fov) && std::isfinite(nearClip) && fov > 1.f && fov < 170.f && nearClip > 0.001f && nearClip < 10.f;
    outlineLens.store(sane ? 0.5f / (std::tan(fov * 0.5f * 0.01745329f) * nearClip) : 0.f, std::memory_order_relaxed);
    // the projection needs the fov only: an invalid near clip must not send the overlay back to one camera axis for the screen
    const bool fovSane = std::isfinite(fov) && fov > 1.f && fov < 170.f;
    cameraProjection.store(fovSane ? 1.f / std::tan(fov * 0.5f * 0.01745329f) : 0.f, std::memory_order_relaxed);
}
// GET_FINAL_RENDERED_CAM_COORD and GET_WATER_HEIGHT at the camera: how deep under the surface the frame is drawn.
inline void SampleWater() {
    init(0xA200EB1EE790F448ull);
    auto coord = call();
    if (!coord) { cameraDepth.store(0.f, std::memory_order_relaxed); return; }
    float where[3]{};
    for (int axis = 0; axis < 3; ++axis) std::memcpy(&where[axis], coord + axis, 4);
    float height{};
    init(0xF6829842C06AE524ull);
    for (float value : where) { UINT64 bits{}; std::memcpy(&bits, &value, 4); push(bits); }
    push(reinterpret_cast<UINT64>(&height));
    auto found = call();
    cameraDepth.store(UnderwaterDepth(found && (*found & 0xFFu) != 0u, height, where[2]), std::memory_order_relaxed);
}
inline void Scene() {
    for (;;) {
        SampleLens();
        SampleWater();
        // GET_FINAL_RENDERED_CAM_ROT(2), including scripted shot cameras.
        init(0x5B4E4C817FCC2DFBull);
        push(2);
        if (auto result = call()) {
            float pitch{}, yaw{};
            std::memcpy(&pitch, result, 4);
            std::memcpy(&yaw, result + 2, 4);
            const unsigned hours = unsigned(Read(0x25223CA6B4D20B7Full));
            const unsigned minutes = unsigned(Read(0x13D2B8ADD79640F2ull));
            const auto ped = Read(0xD80958FC74E988A6ull);
            init(0x2107BA504071A6BBull);
            push(ped);
            auto inside = call();
            if (inside && ped && hours < 24 && minutes < 60 && std::isfinite(pitch) && std::isfinite(yaw))
                frame.store(Pack(pitch,yaw,60*hours+minutes, unsigned(*inside) == 0));
        }
        scriptWait(0);
    }
}
inline bool Subscribe(HMODULE shv, HMODULE self) {
    using Register = void(*)(HMODULE,void(*)());
    auto bind = [shv](auto& fn, const char* symbol) {
        fn = reinterpret_cast<std::remove_reference_t<decltype(fn)>>(GetProcAddress(shv,symbol));
        return fn != nullptr;
    };
    Register subscribe{};
    if (!bind(subscribe,"?scriptRegister@@YAXPEAUHINSTANCE__@@P6AXXZ@Z") ||
        !bind(scriptWait,"?scriptWait@@YAXK@Z") || !bind(init,"?nativeInit@@YAX_K@Z") ||
        !bind(push,"?nativePush64@@YAX_K@Z") || !bind(call,"?nativeCall@@YAPEA_KXZ")) return false;
    subscribe(self,Scene);
    return true;
}
} // namespace vtoon_gen9
