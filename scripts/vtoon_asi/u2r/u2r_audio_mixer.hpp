#pragma once
/*
 * u2r_audio_mixer.hpp
 * =====================
 * Tiny software mixer for the avatar's sounds (AudioSource / VRCAnimatorPlayAudio ports). The Unity exporter hands every
 * clip over as PCM16 WAV, so no codec is needed: WAV files are decoded once into 48 kHz stereo int16 buffers and a
 * background thread mixes the playing voices into a winmm waveOut stream. Voices are addressed by a string key, so the
 * animator can start, retune (volume) and stop them without owning any audio handle.
 */

#include <windows.h>
#include <mmsystem.h>

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <memory>
#include <mutex>
#include <string>
#include <vector>

#include "../vtoon_config.hpp"

#pragma comment(lib, "winmm.lib")

namespace gtav_vtoon {

using U2RAudioBuffer = std::shared_ptr<const std::vector<int16_t>>;  // interleaved stereo, kU2RMixRate

static constexpr uint32_t kU2RMixRate = 48000u;
static constexpr size_t kU2RMixFrames = 1536u;  // 32 ms
static constexpr size_t kU2RMixBuffers = 4u;

// Decodes a PCM16 WAV file (any channel count / rate) into the mixer format; null on any problem.
static U2RAudioBuffer LoadU2RWav(const std::string& filePath) {
    FILE* fileHandle = std::fopen(filePath.c_str(), "rb");
    if (!fileHandle) return nullptr;
    std::vector<uint8_t> raw;
    std::fseek(fileHandle, 0, SEEK_END);
    const long fileSize = std::ftell(fileHandle);
    std::fseek(fileHandle, 0, SEEK_SET);
    if (fileSize > 44 && fileSize < (200l << 20)) {
        raw.resize(static_cast<size_t>(fileSize));
        if (std::fread(raw.data(), 1, raw.size(), fileHandle) != raw.size()) raw.clear();
    }
    std::fclose(fileHandle);
    if (raw.size() < 44u || std::memcmp(raw.data(), "RIFF", 4) != 0 || std::memcmp(raw.data() + 8, "WAVE", 4) != 0) return nullptr;

    uint16_t channelCount = 0u, bitDepth = 0u, formatTag = 0u;
    uint32_t srcRate = 0u;
    const uint8_t* pcmPtr = nullptr;
    size_t pcmBytes = 0u;
    size_t cursor = 12u;
    while (cursor + 8u <= raw.size()) {
        uint32_t chunkSize = 0u;
        std::memcpy(&chunkSize, raw.data() + cursor + 4, 4);
        const uint8_t* body = raw.data() + cursor + 8;
        const size_t avail = raw.size() - (cursor + 8u);
        if (std::memcmp(raw.data() + cursor, "fmt ", 4) == 0 && chunkSize >= 16u && avail >= 16u) {
            std::memcpy(&formatTag, body, 2);
            std::memcpy(&channelCount, body + 2, 2);
            std::memcpy(&srcRate, body + 4, 4);
            std::memcpy(&bitDepth, body + 14, 2);
        } else if (std::memcmp(raw.data() + cursor, "data", 4) == 0) {
            pcmPtr = body;
            pcmBytes = (std::min)(static_cast<size_t>(chunkSize), avail);
            break;
        }
        cursor += 8u + static_cast<size_t>(chunkSize) + (chunkSize & 1u);  // size_t: a 32-bit sum wrapped for sizes near 4 GiB
    }
    if (!pcmPtr || formatTag != 1u || bitDepth != 16u || channelCount == 0u || srcRate == 0u) return nullptr;

    const size_t srcFrames = pcmBytes / (2u * channelCount);
    if (srcFrames == 0u) return nullptr;
    const double dstFramesExact = static_cast<double>(srcFrames) * kU2RMixRate / srcRate;
    if (!(dstFramesExact >= 1.0) || dstFramesExact > static_cast<double>(kU2RMixRate) * 900.0) return nullptr;  // empty, or over 15 minutes
    const size_t dstFrames = static_cast<size_t>(dstFramesExact);
    auto outBuf = std::make_shared<std::vector<int16_t>>(dstFrames * 2u);
    const int16_t* srcSamples = reinterpret_cast<const int16_t*>(pcmPtr);
    for (size_t frame = 0u; frame < dstFrames; ++frame) {
        const double srcPos = static_cast<double>(frame) * srcRate / kU2RMixRate;
        const size_t idxLow = (std::min)(static_cast<size_t>(srcPos), srcFrames - 1u);
        const size_t idxHigh = (std::min)(idxLow + 1u, srcFrames - 1u);
        const float frac = static_cast<float>(srcPos - static_cast<double>(idxLow));
        for (size_t side = 0u; side < 2u; ++side) {
            const size_t chan = (std::min)(side, static_cast<size_t>(channelCount) - 1u);
            const float low = srcSamples[idxLow * channelCount + chan];
            const float high = srcSamples[idxHigh * channelCount + chan];
            (*outBuf)[frame * 2u + side] = static_cast<int16_t>(low + (high - low) * frac);
        }
    }
    return outBuf;
}

class U2RAudioMixer {
public:
    // Process-lifetime singleton: never destroyed, the worker thread dies with the process
    static U2RAudioMixer& Get() {
        static U2RAudioMixer* instancePtr = new U2RAudioMixer();
        return *instancePtr;
    }

    // Starts (or restarts) the voice `key`. `delaySec` postpones the first sample.
    void Start(const std::string& key, const U2RAudioBuffer& buffer, float volume, bool loop, float delaySec = 0.0f) {
        if (!buffer || buffer->empty()) return;
        std::lock_guard<std::mutex> lockGuard(mutex_);
        EnsureThreadLocked();
        Voice* voice = FindLocked(key);
        if (!voice) {
            voices_.emplace_back();
            voice = &voices_.back();
            voice->key = key;
        }
        voice->buffer = buffer;
        voice->position = 0u;
        voice->targetVolume = volume;
        voice->currentVolume = volume;
        voice->loop = loop;
        voice->delayFrames = static_cast<size_t>((std::max)(0.0f, delaySec) * kU2RMixRate);
        voice->active = true;
    }

    void SetVolume(const std::string& key, float volume) {
        std::lock_guard<std::mutex> lockGuard(mutex_);
        Voice* voice = FindLocked(key);
        if (voice) voice->targetVolume = volume;
    }

    void Stop(const std::string& key) {
        std::lock_guard<std::mutex> lockGuard(mutex_);
        Voice* voice = FindLocked(key);
        if (voice) voice->active = false;
    }

    void StopAll() {
        std::lock_guard<std::mutex> lockGuard(mutex_);
        for (Voice& voice : voices_) voice.active = false;
    }

    bool IsPlaying(const std::string& key) {
        std::lock_guard<std::mutex> lockGuard(mutex_);
        const Voice* voice = FindLocked(key);
        return voice && voice->active;
    }

    // Loudest sample (0..1) sent to the device since the last call: zero means the output really was silent
    float TakePeak() {
        std::lock_guard<std::mutex> lockGuard(mutex_);
        const float peak = peak_ / 32768.0f;
        peak_ = 0.0f;
        return peak;
    }

    void SetMasterVolume(float volume) {
        std::lock_guard<std::mutex> lockGuard(mutex_);
        masterVolume_ = (std::max)(0.0f, (std::min)(2.0f, volume));
    }

private:
    struct Voice {
        std::string key;
        U2RAudioBuffer buffer;
        size_t position = 0u;
        size_t delayFrames = 0u;
        float currentVolume = 1.0f;
        float targetVolume = 1.0f;
        bool loop = false;
        bool active = false;
    };

    U2RAudioMixer() = default;

    Voice* FindLocked(const std::string& key) {
        for (Voice& voice : voices_) {
            if (voice.key == key) return &voice;
        }
        return nullptr;
    }

    void EnsureThreadLocked() {
        if (threadStarted_) return;
        threadStarted_ = true;
        HANDLE threadHandle = CreateThread(nullptr, 0, &U2RAudioMixer::ThreadEntry, this, 0, nullptr);
        if (threadHandle) CloseHandle(threadHandle);
    }

    static DWORD WINAPI ThreadEntry(LPVOID param) {
        static_cast<U2RAudioMixer*>(param)->Run();
        return 0;
    }

    // Adds one buffer's worth of every active voice into `accum` (float stereo); volume ramps linearly to avoid clicks.
    void MixLocked(std::vector<float>& accum) {
        for (Voice& voice : voices_) {
            if (!voice.active || !voice.buffer) continue;
            const std::vector<int16_t>& samples = *voice.buffer;
            const size_t totalFrames = samples.size() / 2u;
            const float volStart = voice.currentVolume;
            const float volStep = (voice.targetVolume - volStart) / static_cast<float>(kU2RMixFrames);
            for (size_t frame = 0u; frame < kU2RMixFrames; ++frame) {
                if (voice.delayFrames > 0u) {
                    --voice.delayFrames;
                    continue;
                }
                if (voice.position >= totalFrames) {
                    if (!voice.loop) {
                        voice.active = false;
                        break;
                    }
                    voice.position = 0u;
                }
                const float gain = (volStart + volStep * static_cast<float>(frame)) * masterVolume_;
                accum[frame * 2u] += samples[voice.position * 2u] * gain;
                accum[frame * 2u + 1u] += samples[voice.position * 2u + 1u] * gain;
                ++voice.position;
            }
            voice.currentVolume = voice.targetVolume;
        }
    }

    void Run() {
        WAVEFORMATEX format = {};
        format.wFormatTag = WAVE_FORMAT_PCM;
        format.nChannels = 2;
        format.nSamplesPerSec = kU2RMixRate;
        format.wBitsPerSample = 16;
        format.nBlockAlign = 4;
        format.nAvgBytesPerSec = kU2RMixRate * 4u;
        HWAVEOUT device = nullptr;
        const MMRESULT openResult = waveOutOpen(&device, WAVE_MAPPER, &format, 0, 0, CALLBACK_NULL);
        LogVToonMessage("[U2R audio] waveOutOpen result=" + std::to_string(openResult) + (openResult == MMSYSERR_NOERROR ? " (device open)" : " (NO SOUND)"));
        if (openResult != MMSYSERR_NOERROR) return;

        std::vector<std::vector<int16_t>> pcm(kU2RMixBuffers, std::vector<int16_t>(kU2RMixFrames * 2u, 0));
        std::vector<WAVEHDR> headers(kU2RMixBuffers);
        for (size_t idx = 0u; idx < kU2RMixBuffers; ++idx) {
            std::memset(&headers[idx], 0, sizeof(WAVEHDR));
            headers[idx].lpData = reinterpret_cast<LPSTR>(pcm[idx].data());
            headers[idx].dwBufferLength = static_cast<DWORD>(pcm[idx].size() * sizeof(int16_t));
            waveOutPrepareHeader(device, &headers[idx], sizeof(WAVEHDR));
            headers[idx].dwFlags |= WHDR_DONE;  // queue-able from the start
        }
        std::vector<float> accum(kU2RMixFrames * 2u, 0.0f);
        for (;;) {
            bool wroteAny = false;
            for (size_t idx = 0u; idx < kU2RMixBuffers; ++idx) {
                if ((headers[idx].dwFlags & WHDR_DONE) == 0) continue;
                std::fill(accum.begin(), accum.end(), 0.0f);
                {
                    std::lock_guard<std::mutex> lockGuard(mutex_);
                    MixLocked(accum);
                    for (const float value : accum) peak_ = (std::max)(peak_, (std::min)(32767.0f, std::fabs(value)));
                }
                for (size_t pos = 0u; pos < accum.size(); ++pos) {
                    pcm[idx][pos] = static_cast<int16_t>((std::max)(-32768.0f, (std::min)(32767.0f, accum[pos])));
                }
                headers[idx].dwFlags &= ~static_cast<DWORD>(WHDR_DONE);
                waveOutWrite(device, &headers[idx], sizeof(WAVEHDR));
                wroteAny = true;
            }
            if (!wroteAny) Sleep(6);
        }
    }

    std::mutex mutex_;
    std::vector<Voice> voices_;
    float masterVolume_ = 1.0f;
    float peak_ = 0.0f;
    bool threadStarted_ = false;
};

}  // namespace gtav_vtoon
