#pragma once
/*
 * u2r_perf_meter.hpp
 * ====================
 * How much of each game frame the Unity-to-RAGE runtime takes. It runs on the game's script thread, so time spent here
 * is time the GPU waits: GTAVVToon.log gets the frame rate and the cost per frame, first after 10 s and then every minute.
 */

#include <windows.h>

#include <cstdio>
#include <string>

#include "../vtoon_config.hpp"
#include "u2r_pose_hook.hpp"

namespace gtav_vtoon {

class U2RPerfMeter {
public:
    U2RPerfMeter() {
        LARGE_INTEGER freq{};
        QueryPerformanceFrequency(&freq);
        millisPerTick_ = (freq.QuadPart > 0) ? (1000.0 / static_cast<double>(freq.QuadPart)) : 0.0;
    }

    void Begin() { QueryPerformanceCounter(&beginTick_); }

    // Call right after the measured work; `frameSec` is the duration of the whole game frame
    void End(float frameSec) {
        LARGE_INTEGER endTick{};
        QueryPerformanceCounter(&endTick);
        if (frameSec <= 0.0f || frameSec > 0.5f) return;  // loading screens and pauses are not frames
        const double millis = static_cast<double>(endTick.QuadPart - beginTick_.QuadPart) * millisPerTick_;
        sumMillis_ += millis;
        if (millis > worstMillis_) worstMillis_ = millis;
        sumFrameSec_ += frameSec;
        ++frameCount_;
        if (sumFrameSec_ < reportAfterSec_) return;
        char lineText[160] = {};
        std::snprintf(lineText, sizeof(lineText), "[U2R perf] fps=%.1f runtime avg=%.3f ms worst=%.2f ms (%u frames)",
                      frameCount_ / sumFrameSec_, sumMillis_ / frameCount_, worstMillis_, frameCount_);
        const char* hookText = U2RPoseHook::Instance().Active() ? " pose_hook=active"
                               : (U2RPoseHook::Instance().Installed() ? " pose_hook=idle" : " pose_hook=off");
        LogVToonMessage(std::string(lineText) + hookText);
        sumMillis_ = 0.0;
        worstMillis_ = 0.0;
        sumFrameSec_ = 0.0;
        frameCount_ = 0u;
        reportAfterSec_ = 60.0;
    }

private:
    LARGE_INTEGER beginTick_{};
    double millisPerTick_ = 0.0;
    double sumMillis_ = 0.0;
    double worstMillis_ = 0.0;
    double sumFrameSec_ = 0.0;
    double reportAfterSec_ = 10.0;
    unsigned frameCount_ = 0u;
};

}  // namespace gtav_vtoon
