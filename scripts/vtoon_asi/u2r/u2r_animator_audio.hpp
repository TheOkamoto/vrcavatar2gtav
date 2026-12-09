#pragma once
/*
 * u2r_animator_audio.hpp
 * ========================
 * Plays the avatar's sounds in GTA V, driven by the ported VRChat animator:
 *   - AudioSource components (any plugin or prefab may have added them): a source sounds while its GameObject chain is
 *     active, its component is enabled and its volume is above zero. Activation (`m_IsActive`), `AudioSource.m_Enabled`
 *     and `AudioSource.m_Volume` animation curves override the authored defaults exactly like in Unity; a source whose
 *     animation stops driving it falls back to its default, as with Write Defaults.
 *   - VRCAnimatorPlayAudio state behaviours (play/stop on enter/exit, random or sequential clip, volume range, delay).
 * Positional falloff is not modelled: sounds are 2D at their authored volume.
 * Sound check: with a `U2RAudioTest.flag` file next to GTA5.exe, every clip of the loaded bundle is played once in turn
 * (sounds that VRChat triggers by contact cannot fire here) and GTAVVToon.log records the device, each voice and the peak.
 */

#include <algorithm>
#include <cstdint>
#include <cstdlib>
#include <string>
#include <unordered_map>
#include <vector>

#include "u2r_animator_json.hpp"
#include "u2r_animator_types.hpp"
#include "u2r_audio_mixer.hpp"

namespace gtav_vtoon {

// Fills the audio fields of a `play_audio` behaviour (no-op for any other kind)
static void ParseU2RAudioBehaviour(const JsonValue& behavItem, AnimBehaviour& behavObj) {
    if (behavObj.kindName != "play_audio") return;
    behavObj.audioSource = behavItem.Str("source_path");
    behavObj.playOnEnter = behavItem.Bool("play_on_enter");
    behavObj.stopOnEnter = behavItem.Bool("stop_on_enter");
    behavObj.playOnExit = behavItem.Bool("play_on_exit");
    behavObj.stopOnExit = behavItem.Bool("stop_on_exit");
    behavObj.audioLoop = behavItem.Bool("loop");
    behavObj.playbackOrder = behavItem.Int("playback_order", 0);
    behavObj.audioDelaySec = behavItem.Flt("delay_seconds", 0.0f);
    const JsonValue* volArr = behavItem.Find("volume_range");
    if (volArr && volArr->kind == JsonKind::ArrayVal && volArr->arrVal.size() >= 2u) {
        behavObj.volumeMin = static_cast<float>(volArr->arrVal[0].numVal);
        behavObj.volumeMax = static_cast<float>(volArr->arrVal[1].numVal);
    }
    const JsonValue* clipArr = behavItem.Find("clips");
    if (clipArr && clipArr->kind == JsonKind::ArrayVal) {
        for (const JsonValue& clipItem : clipArr->arrVal) {
            const std::string assetPath = clipItem.Str("asset_path");
            if (!assetPath.empty()) behavObj.audioAssets.push_back(assetPath);
        }
    }
}

class U2RAnimatorAudio {
public:
    void Load(const JsonValue& manifestRoot, const std::string& bundleDir) {
        Clear();
        const JsonValue* audioRoot = manifestRoot.Find("audio");
        if (!audioRoot) return;
        bundleDir_ = bundleDir;
        const JsonValue* sourceArr = audioRoot->Find("sources");
        if (sourceArr && sourceArr->kind == JsonKind::ArrayVal) {
            for (const JsonValue& item : sourceArr->arrVal) {
                SourceDef def;
                def.key = "src:" + std::to_string(sources_.size());
                def.path = item.Str("path");
                def.file = item.Str("file");
                def.volume = item.Flt("volume", 1.0f);
                def.loop = item.Bool("loop");
                def.playOnAwake = item.Bool("play_on_awake", true);
                def.enabled = item.Bool("enabled", true);
                def.mute = item.Bool("mute");
                const JsonValue* chainPaths = item.Find("chain_paths");
                const JsonValue* chainActive = item.Find("chain_active");
                if (chainPaths && chainActive && chainPaths->kind == JsonKind::ArrayVal && chainActive->kind == JsonKind::ArrayVal) {
                    for (size_t idx = 0u; idx < chainPaths->arrVal.size() && idx < chainActive->arrVal.size(); ++idx) {
                        def.chainPaths.push_back(chainPaths->arrVal[idx].strVal);
                        def.chainActive.push_back(chainActive->arrVal[idx].boolVal);
                    }
                }
                if (!def.file.empty()) sources_.push_back(std::move(def));
            }
        }
        const JsonValue* fileObj = audioRoot->Find("files");
        if (fileObj && fileObj->kind == JsonKind::ObjectVal) {
            for (const auto& pairItem : fileObj->objVal) fileByAsset_[pairItem.first] = pairItem.second.strVal;
        }
        LogVToonMessage("[U2R audio] bundle: " + std::to_string(sources_.size()) + " source(s), " + std::to_string(fileByAsset_.size()) + " behaviour clip(s)");
        PrepareSoundCheck();
    }

    void Clear() {
        U2RAudioMixer::Get().StopAll();
        sources_.clear();
        fileByAsset_.clear();
        bufferByFile_.clear();
        sequenceByKey_.clear();
        bundleDir_.clear();
        checkQueue_.clear();
        checkIndex_ = 0u;
        checkNextMs_ = 0ull;
    }

    // Once per animator evaluation: applies the activation / enabled / volume state of every AudioSource
    void Update(const std::unordered_map<std::string, bool>& toggles, const std::unordered_map<std::string, float>& floats) {
        AdvanceSoundCheck();
        if (sources_.empty()) return;
        U2RAudioMixer& mixer = U2RAudioMixer::Get();
        for (SourceDef& def : sources_) {
            bool active = true;
            for (size_t idx = 0u; idx < def.chainPaths.size() && active; ++idx) {
                const auto toggleIt = toggles.find(def.chainPaths[idx]);
                active = (toggleIt != toggles.end()) ? toggleIt->second : def.chainActive[idx];
            }
            bool enabled = def.enabled;
            const auto enabledIt = floats.find(def.path + "|AudioSource.m_Enabled");
            if (enabledIt != floats.end()) enabled = enabledIt->second >= 0.5f;
            float volume = def.volume;
            const auto volumeIt = floats.find(def.path + "|AudioSource.m_Volume");
            if (volumeIt != floats.end()) volume = ClampVolume(volumeIt->second);  // curve overshoot or NaN must not become noise
            const bool want = active && enabled && !def.mute && def.playOnAwake;

            if (def.playing && !mixer.IsPlaying(def.key)) {
                def.playing = false;
                def.finished = true;  // a finished one-shot stays silent until its source is switched off and on again
            }
            if (!want) {
                if (def.playing) mixer.Stop(def.key);
                def.playing = false;
                def.finished = false;
            } else if (def.playing) {
                mixer.SetVolume(def.key, volume);
            } else if (!def.finished) {
                const U2RAudioBuffer buffer = BufferFor(def.file);
                if (buffer) {
                    mixer.Start(def.key, buffer, volume, def.loop);
                    def.playing = true;
                    LogVToonMessage("[U2R audio] start source " + def.path + " vol=" + std::to_string(volume) + (def.loop ? " loop" : ""));
                }
            }
        }
    }

    void OnStateEnter(const std::vector<AnimBehaviour>& behaviours) { Run(behaviours, true); }
    void OnStateExit(const std::vector<AnimBehaviour>& behaviours) { Run(behaviours, false); }

private:
    struct SourceDef {
        std::string key;
        std::string path;
        std::string file;
        float volume = 1.0f;
        bool loop = false;
        bool playOnAwake = true;
        bool enabled = true;
        bool mute = false;
        bool playing = false;
        bool finished = false;
        std::vector<std::string> chainPaths;
        std::vector<bool> chainActive;
    };

    static float ClampVolume(float value) {
        if (!(value == value)) return 0.0f;
        return (std::min)(1.0f, (std::max)(0.0f, value));
    }

    U2RAudioBuffer BufferFor(const std::string& relFile) {
        auto foundIt = bufferByFile_.find(relFile);
        if (foundIt != bufferByFile_.end()) return foundIt->second;
        U2RAudioBuffer loaded = LoadU2RWav(bundleDir_ + relFile);
        bufferByFile_[relFile] = loaded;  // failures are cached too: one attempt per file
        return loaded;
    }

    void PrepareSoundCheck() {
        const std::string flagPath = GetModuleDirectoryA() + "\\U2RAudioTest.flag";
        if (GetFileAttributesA(flagPath.c_str()) == INVALID_FILE_ATTRIBUTES) return;
        std::unordered_map<std::string, bool> seen;
        for (const SourceDef& def : sources_) {
            if (!seen[def.file]) checkQueue_.emplace_back(def.file, def.volume > 0.05f ? def.volume : 0.8f);
            seen[def.file] = true;
        }
        for (const auto& pairItem : fileByAsset_) {
            if (!seen[pairItem.second]) checkQueue_.emplace_back(pairItem.second, 0.8f);
            seen[pairItem.second] = true;
        }
        checkNextMs_ = GetTickCount64() + 3000ull;
        LogVToonMessage("[U2R audio] sound check: " + std::to_string(checkQueue_.size()) + " clip(s) queued");
    }

    // One clip every few seconds; the peak logged for a clip is what the mixer really sent while it was playing
    void AdvanceSoundCheck() {
        if (checkNextMs_ == 0ull || GetTickCount64() < checkNextMs_) return;
        U2RAudioMixer& mixer = U2RAudioMixer::Get();
        if (checkIndex_ > 0u) {
            LogVToonMessage("[U2R audio] sound check " + std::to_string(checkIndex_) + " peak=" + std::to_string(mixer.TakePeak()));
            mixer.Stop("check");
        }
        if (checkIndex_ >= checkQueue_.size()) {
            checkNextMs_ = 0ull;
            LogVToonMessage("[U2R audio] sound check finished");
            return;
        }
        const auto& entry = checkQueue_[checkIndex_];
        const U2RAudioBuffer buffer = BufferFor(entry.first);
        LogVToonMessage("[U2R audio] sound check " + std::to_string(checkIndex_ + 1u) + "/" + std::to_string(checkQueue_.size()) + " " + entry.first +
                        (buffer ? " vol=" + std::to_string(entry.second) : " could not be loaded"));
        mixer.TakePeak();
        if (buffer) mixer.Start("check", buffer, entry.second, false);
        ++checkIndex_;
        checkNextMs_ = GetTickCount64() + 2500ull;
    }

    void Run(const std::vector<AnimBehaviour>& behaviours, bool entering) {
        for (const AnimBehaviour& behav : behaviours) {
            if (behav.kindName != "play_audio") continue;
            const std::string voiceKey = "beh:" + behav.audioSource;
            if (entering ? behav.stopOnEnter : behav.stopOnExit) U2RAudioMixer::Get().Stop(voiceKey);
            if (!(entering ? behav.playOnEnter : behav.playOnExit) || behav.audioAssets.empty()) continue;
            size_t pick = 0u;
            if (behav.audioAssets.size() > 1u) {
                size_t& counter = sequenceByKey_[voiceKey];
                pick = (behav.playbackOrder == 1) ? (counter++ % behav.audioAssets.size())
                                                  : (static_cast<size_t>(std::rand()) % behav.audioAssets.size());
            }
            const auto fileIt = fileByAsset_.find(behav.audioAssets[pick]);
            if (fileIt == fileByAsset_.end()) continue;
            const U2RAudioBuffer buffer = BufferFor(fileIt->second);
            const float unitRand = static_cast<float>(std::rand()) / static_cast<float>(RAND_MAX);
            const float volume = ClampVolume(behav.volumeMin + unitRand * (behav.volumeMax - behav.volumeMin));
            if (buffer) {
                U2RAudioMixer::Get().Start(voiceKey, buffer, volume, behav.audioLoop, behav.audioDelaySec);
                LogVToonMessage("[U2R audio] start behaviour " + voiceKey + " vol=" + std::to_string(volume));
            }
        }
    }

    std::vector<std::pair<std::string, float>> checkQueue_;
    size_t checkIndex_ = 0u;
    uint64_t checkNextMs_ = 0ull;
    std::string bundleDir_;
    std::vector<SourceDef> sources_;
    std::unordered_map<std::string, std::string> fileByAsset_;
    std::unordered_map<std::string, U2RAudioBuffer> bufferByFile_;
    std::unordered_map<std::string, size_t> sequenceByKey_;
};

}  // namespace gtav_vtoon
