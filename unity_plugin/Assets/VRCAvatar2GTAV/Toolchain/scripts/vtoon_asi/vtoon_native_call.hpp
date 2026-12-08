#pragma once
/*
 * vtoon_native_call.hpp
 * =====================
 * Calls game script natives through ScriptHookV's exported nativeInit / nativePush64 / nativeCall.
 * Only usable from a ScriptHookV script thread (vtoon_debug_hud.hpp, vtoon_autotest.hpp).
 * ScriptHookV ends the game on an unknown native hash, so every hash used with this class must be
 * checked against a native table of the same game build before it ships.
 */

#include <windows.h>

#include <cstdint>
#include <cstring>

namespace gtav_vtoon {

// ScriptHookV returns Vector3 as three floats, each padded to 8 bytes
struct VToonNativeVec3 {
    float posX = 0.0f;
    float posY = 0.0f;
    float posZ = 0.0f;
};

class VToonNativeInvoker {
public:
    // Resolves the three call exports; false when any is missing
    bool Bind(HMODULE shvModule) {
        if (!shvModule) return false;
        nativeInit_ = reinterpret_cast<FnNativeInit>(GetProcAddress(shvModule, "?nativeInit@@YAX_K@Z"));
        nativePush_ = reinterpret_cast<FnNativePush>(GetProcAddress(shvModule, "?nativePush64@@YAX_K@Z"));
        nativeCall_ = reinterpret_cast<FnNativeCall>(GetProcAddress(shvModule, "?nativeCall@@YAPEA_KXZ"));
        return IsBound();
    }

    bool IsBound() const { return nativeInit_ && nativePush_ && nativeCall_; }

    // Returns ScriptHookV's result buffer (valid until the next call), or nullptr when unbound
    template <typename... ArgTypes>
    uint64_t* Call(uint64_t nativeHash, ArgTypes... nativeArgs) {
        if (!IsBound()) return nullptr;
        nativeInit_(nativeHash);
        (PushArg(nativeArgs), ...);
        return nativeCall_();
    }

    template <typename... ArgTypes>
    int CallInt(uint64_t nativeHash, ArgTypes... nativeArgs) {
        const uint64_t* resultPtr = Call(nativeHash, nativeArgs...);
        return resultPtr ? static_cast<int>(*resultPtr & 0xFFFFFFFFull) : 0;
    }

    template <typename... ArgTypes>
    float CallFloat(uint64_t nativeHash, ArgTypes... nativeArgs) {
        const uint64_t* resultPtr = Call(nativeHash, nativeArgs...);
        float resultVal = 0.0f;
        if (resultPtr) std::memcpy(&resultVal, resultPtr, sizeof(resultVal));
        return resultVal;
    }

    template <typename... ArgTypes>
    VToonNativeVec3 CallVec3(uint64_t nativeHash, ArgTypes... nativeArgs) {
        const uint64_t* resultPtr = Call(nativeHash, nativeArgs...);
        VToonNativeVec3 resultVec;
        if (resultPtr) {
            std::memcpy(&resultVec.posX, resultPtr, sizeof(float));
            std::memcpy(&resultVec.posY, resultPtr + 1, sizeof(float));
            std::memcpy(&resultVec.posZ, resultPtr + 2, sizeof(float));
        }
        return resultVec;
    }

private:
    using FnNativeInit = void (*)(uint64_t);
    using FnNativePush = void (*)(uint64_t);
    using FnNativeCall = uint64_t* (*)();

    void PushArg(int argVal) { PushRaw(&argVal, sizeof(argVal)); }
    void PushArg(bool argVal) { PushArg(argVal ? 1 : 0); }
    void PushArg(uint32_t argVal) { PushRaw(&argVal, sizeof(argVal)); }
    void PushArg(float argVal) { PushRaw(&argVal, sizeof(argVal)); }
    void PushArg(const char* argVal) { nativePush_(reinterpret_cast<uint64_t>(argVal)); }
    void PushArg(int* argVal) { nativePush_(reinterpret_cast<uint64_t>(argVal)); }  // natives that clear the handle

    void PushRaw(const void* srcPtr, size_t byteLen) {
        uint64_t rawVal = 0;
        std::memcpy(&rawVal, srcPtr, byteLen);
        nativePush_(rawVal);
    }

    FnNativeInit nativeInit_ = nullptr;
    FnNativePush nativePush_ = nullptr;
    FnNativeCall nativeCall_ = nullptr;
};

}  // namespace gtav_vtoon
