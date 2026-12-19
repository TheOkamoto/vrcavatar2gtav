#pragma once
/*
 * u2r_morph_runtime.hpp
 * =======================
 * BlendShapes in game, on any mesh of the avatar. GTA V ped drawables have no morph targets, so the builder ships
 * `animator_profiles/<ped>/u2r_morph.bin` (u2r_morph_export.py) and this moves the vertices:
 *   1. the files are read on a worker thread when the plugin starts;
 *   2. `ID3D11Device::CreateBuffer` recognises the avatar's vertex buffers by their positions and keeps a copy
 *      (an immutable buffer is created as a default one so it can be rewritten);
 *   3. at the frame boundary, when the animator's weights change, the positions are rewritten. Every pass that draws
 *      the buffer (colour, depth, shadows) sees the same shape. Normals keep their built values.
 * Records named "@object/path" are objects switched by the animator (`m_IsActive` toggles).
 * Accessories with a loop of their own come after the shapes: u2r_loop_motion.hpp, rewritten every frame.
 * Unity Cloth comes last: u2r_cloth_runtime.hpp simulates it and its vertex offsets are added to the shapes.
 */

#include <d3d11.h>
#include <windows.h>

#include <algorithm>
#include <atomic>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <fstream>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <unordered_map>
#include <vector>

#include "u2r_cloth_runtime.hpp"
#include "u2r_loop_motion.hpp"
#include "u2r_hidden_objects.hpp"

#include <limits>

static constexpr const char* kU2RTogglePrefix = "@";

inline std::string U2RToggleKey(const std::string& objectPath) {
    return std::string(kU2RTogglePrefix) + objectPath;
}

inline bool U2RIsToggle(const std::string& shapeName) {
    return !shapeName.empty() && shapeName[0] == '@';
}

template <typename Values>
inline void U2RWriteToggle(Values& layer, const std::string& objectPath, float curveVal, float clipWeight) {
    auto& object = layer[U2RToggleKey(objectPath)];
    object.sum += curveVal * 100.0f * clipWeight;
    object.cover += clipWeight;
}

inline float U2RToggleFactor(float weight) {
    return weight < 50.0f ? 1.0f : 0.0f;
}

template <typename ShapeSet, typename FactorVec>
inline std::vector<char> U2RHiddenVertices(const ShapeSet& set, const FactorVec& factors) {
    std::vector<char> hidden(set.vertexCount, 0);
    for (size_t index = 0; index < set.shapes.size(); ++index) {
        if (factors[index] == 0.0f || !U2RIsToggle(set.shapes[index].name)) continue;
        for (uint32_t vertexId : set.shapes[index].ids) {
            if (vertexId < hidden.size()) hidden[vertexId] = 1;
        }
    }
    return hidden;
}

inline float U2RHiddenCoord() {
    return std::numeric_limits<float>::quiet_NaN();
}

namespace gtav_vtoon {

// What the animator layers wrote into one `mesh.shape`: weighted sum of the curve values and how much of the
// built default they replaced (final = sum + default * (1 - cover))
struct U2RShapeValue {
    float sum = 0.0f;
    float cover = 0.0f;
};
using U2RShapeValues = std::unordered_map<std::string, U2RShapeValue>;

// "Outfit/Dress" + "Wide" -> "dress.Wide", the name used in u2r_morph.bin
inline std::string U2RShapeKey(const std::string& meshPath, const std::string& shapeName) {
    const size_t slashPos = meshPath.find_last_of('/');
    std::string leaf = meshPath.substr(slashPos == std::string::npos ? 0u : slashPos + 1u);
    for (char& letter : leaf) {
        if (letter >= 'A' && letter <= 'Z') letter = static_cast<char>(letter - 'A' + 'a');
    }
    return leaf + "." + shapeName;
}

// Write Defaults off: what the layer's state no longer animates keeps its last value, as in VRChat
inline void U2RHoldShapes(U2RShapeValues& held, bool writeDefaults, U2RShapeValues& layer) {
    if (!writeDefaults) {
        for (const auto& entry : held) layer.emplace(entry.first, entry.second);
    }
    held = layer;
}

// Fold one layer (its blend tree clips already summed) over the layers below it
inline void U2RBlendShapeLayer(const U2RShapeValues& layer, bool additive, U2RShapeValues& total) {
    for (const auto& entry : layer) {
        U2RShapeValue& out = total[entry.first];
        if (additive) {
            out.sum += entry.second.sum;
            continue;
        }
        const float keep = 1.0f - (std::min)(1.0f, entry.second.cover);
        out.sum = out.sum * keep + entry.second.sum;
        out.cover = out.cover * keep + (1.0f - keep);
    }
}

struct U2RMorphShape {
    std::string name;
    float defaultWeight = 0.0f;
    std::vector<uint32_t> ids;
    std::vector<float> offsets;  // 3 per id, for weight 100
};

struct U2RMorphSet {
    std::string pedName;
    uint32_t vertexCount = 0;
    std::unordered_map<uint64_t, uint32_t> vertexByPos;
    std::vector<U2RMorphShape> shapes;
    std::vector<U2RLoopTrack> loops;
    std::vector<u2r_cloth::Sheet> cloths;
    std::vector<char> cloth;  // vertices a cloth moves
    uint32_t model = 0u;      // joaat of pedName
};

// One hashed key per 0.01 mm cell; `step` addresses a neighbouring cell. Parts of an avatar can lie hundreds of metres
// out, so every real position keeps its own key. 0 means "not a position" and is never stored: when everything beyond
// 10 m shared one key, the map's own buffers passed as a hidden avatar part and vanished
inline uint64_t U2RMorphPosKey(const float* xyz, const int* step = nullptr) {
    uint64_t key = 14695981039346656037ull;
    for (int axis = 0; axis < 3; ++axis) {
        if (!(std::fabs(xyz[axis]) < 100000.0f)) return 0u;  // also rejects NaN and infinity
        const long long cell = std::llround(static_cast<double>(xyz[axis]) * 100000.0) + (step ? step[axis] : 0);
        key = (key ^ static_cast<uint64_t>(cell)) * 1099511628211ull;
    }
    return key ? key : 1u;
}

inline bool U2RFindVertex(const U2RMorphSet& set, const float* xyz, uint32_t& vertexId) {
    auto found = set.vertexByPos.find(U2RMorphPosKey(xyz));
    for (int cell = 0; cell < 27 && found == set.vertexByPos.end(); ++cell) {  // a value on a rounding edge
        const int step[3] = {cell % 3 - 1, (cell / 3) % 3 - 1, cell / 9 - 1};
        found = set.vertexByPos.find(U2RMorphPosKey(xyz, step));
    }
    if (found == set.vertexByPos.end()) return false;
    vertexId = found->second;
    return true;
}

inline bool ParseU2RMorphFile(const std::string& bytes, U2RMorphSet& out) {
    size_t cursor = 0u;
    auto read = [&](void* target, size_t count) {
        if (count > bytes.size() - cursor) return false;
        if (count) std::memcpy(target, bytes.data() + cursor, count);
        cursor += count;
        return true;
    };
    char magic[4] = {};
    uint32_t version = 0u, shapeCount = 0u;
    if (!read(magic, 4) || std::memcmp(magic, "U2RM", 4) != 0 || !read(&version, 4) || version != 1u) return false;
    if (!read(&out.vertexCount, 4) || !read(&shapeCount, 4) || out.vertexCount > 4000000u || shapeCount > 20000u) return false;
    std::vector<float> positions(static_cast<size_t>(out.vertexCount) * 3u);
    if (!read(positions.data(), positions.size() * 4u)) return false;
    std::vector<char> moves(out.vertexCount, 0);
    std::vector<char> toggled(out.vertexCount, 0);  // belongs to an object that can be switched off
    out.shapes.resize(shapeCount);
    for (U2RMorphShape& shape : out.shapes) {
        uint16_t nameLen = 0u;
        uint32_t entries = 0u;
        if (!read(&nameLen, 2)) return false;
        shape.name.resize(nameLen);
        if (!read(shape.name.data(), nameLen) || !read(&shape.defaultWeight, 4) || !read(&entries, 4)) return false;
        if (entries > out.vertexCount) return false;
        shape.ids.resize(entries);
        shape.offsets.resize(static_cast<size_t>(entries) * 3u);
        if (!read(shape.ids.data(), entries * 4u) || !read(shape.offsets.data(), shape.offsets.size() * 4u)) return false;
        for (uint32_t vertexId : shape.ids) {
            if (vertexId >= out.vertexCount) return false;
            (U2RIsToggle(shape.name) ? toggled : moves)[vertexId] = 1;
        }
    }
    if (!ParseU2RLoopTracks(bytes, cursor, out.vertexCount, out.loops)) return false;
    for (const U2RLoopTrack& track : out.loops) {
        for (uint32_t vertexId : track.ids) moves[vertexId] = 1;
    }
    if (!u2r_cloth::ParseSection(bytes, cursor, out.vertexCount, out.cloths)) return false;
    out.cloth.assign(out.vertexCount, 0);
    for (const u2r_cloth::Sheet& sheet : out.cloths) {
        for (const u2r_cloth::Bound& bound : sheet.bound) moves[bound.vertex] = out.cloth[bound.vertex] = 1;
    }
    // Coinciding vertices (double-sided copies, layers): the one that some shape moves wins, else the one never hidden
    out.vertexByPos.reserve(out.vertexCount * 2u);
    for (uint32_t vertexId = 0; vertexId < out.vertexCount; ++vertexId) {
        const uint64_t key = U2RMorphPosKey(&positions[static_cast<size_t>(vertexId) * 3u]);
        if (!key) continue;
        auto found = out.vertexByPos.find(key);
        if (found == out.vertexByPos.end()) out.vertexByPos.emplace(key, vertexId);
        else if (moves[found->second]) continue;
        else if (moves[vertexId] || (toggled[found->second] && !toggled[vertexId])) found->second = vertexId;
    }
    return true;
}

class U2RMorphRuntime {
    friend struct U2RStartupPose;  // CPU-only evaluation during Gen9 conversion
public:
    using FnCreateBuffer = HRESULT(STDMETHODCALLTYPE*)(ID3D11Device*, const D3D11_BUFFER_DESC*, const D3D11_SUBRESOURCE_DATA*, ID3D11Buffer**);

    static U2RMorphRuntime& Instance() {
        static U2RMorphRuntime instance;
        return instance;
    }

    // Bone tags the cloths of the avatar worn by `model` are skinned to or collide with (empty: it has none)
    std::vector<uint32_t> ClothBoneTags(uint32_t model) const {
        std::vector<uint32_t> tags;
        if (!ready_.load(std::memory_order_acquire)) return tags;
        for (const auto& set : sets_) {
            if (set->model != model) continue;
            for (const u2r_cloth::Sheet& sheet : set->cloths) {
                for (const u2r_cloth::Bone& bone : sheet.bones) tags.push_back(bone.tag);
            }
        }
        return tags;
    }

    // `gameRootDir` ends with a separator
    void StartLoading(const std::string& gameRootDir) {
        std::thread([this, gameRootDir]() { LoadAll(gameRootDir + "animator_profiles\\"); }).detach();
    }

    HRESULT CreateBuffer(FnCreateBuffer original, ID3D11Device* device, const D3D11_BUFFER_DESC* desc,
                         const D3D11_SUBRESOURCE_DATA* initial, ID3D11Buffer** outBuffer) {
        Tracked tracked;
        if (!ready_.load(std::memory_order_acquire) || !outBuffer || !Recognise(desc, initial, tracked)) {
            return original(device, desc, initial, outBuffer);
        }
        D3D11_BUFFER_DESC writable = *desc;
        if (writable.Usage == D3D11_USAGE_IMMUTABLE) writable.Usage = D3D11_USAGE_DEFAULT;
        // Items that load switched off are born hidden, before the animator is up
        tracked.applied = Factors(*tracked.set, U2RShapeValues());
        std::vector<unsigned char> born = tracked.original;
        // its own pose: this is the game's loading thread, the cache belongs to the drawing thread
        const Posed first{tracked.applied, Offsets(*tracked.set, tracked.applied), U2RHiddenVertices(*tracked.set, tracked.applied)};
        Compose(tracked, first, nullptr, born);
        D3D11_SUBRESOURCE_DATA start = *initial;
        start.pSysMem = born.data();
        const HRESULT result = original(device, &writable, &start, outBuffer);
        if (FAILED(result) || !*outBuffer) return result;
        (*outBuffer)->AddRef();  // released in Apply once the game has dropped its own references
        tracked.buffer = *outBuffer;
        FindMovedRuns(tracked);
        tracked.dynamic = writable.Usage == D3D11_USAGE_DYNAMIC;
        std::lock_guard<std::mutex> lockGuard(mutex_);
        buffers_.push_back(std::move(tracked));
        return result;
    }

    // A short line for the plugin log when what the morphs are doing changes (capped, so it cannot fill the disk)
    std::string TakeStatus(const std::string& activePed, const U2RShapeValues& values) {
        std::lock_guard<std::mutex> lockGuard(mutex_);
        if (!report_.empty()) {
            std::string once;
            once.swap(report_);
            return once;
        }
        if (reports_ >= 120) return std::string();
        size_t buffers = 0u, moving = 0u;
        std::string movingNames;
        for (const Tracked& tracked : buffers_) {
            if (tracked.set->pedName != activePed) continue;
            ++buffers;
            size_t count = 0u;
            std::string names;
            for (size_t shape = 0u; shape < tracked.applied.size() && shape < tracked.set->shapes.size(); ++shape) {
                if (tracked.applied[shape] == 0.0f) continue;
                ++count;
                if (count <= 4u) names += (names.empty() ? "" : ",") + tracked.set->shapes[shape].name;
            }
            if (count > moving) { moving = count; movingNames = names; }
        }
        // sets_ is filled by the loader thread: it may only be read once ready_ says the loader is done
        if (!ready_.load(std::memory_order_acquire) || activePed.empty()) return std::string();
        const std::string line = "[U2R morph] ped=" + activePed + " files=" + std::to_string(sets_.size()) +
            " buffers=" + std::to_string(buffers) + " shapes_moved=" + std::to_string(moving) + " [" + movingNames + "]";
        if (line == lastStatus_) return std::string();
        lastStatus_ = line;
        ++reports_;
        return line + " animator_values=" + std::to_string(values.size());
    }

    // Render thread, immediate context
    void Apply(ID3D11DeviceContext* context, const std::string& activePed, const U2RShapeValues& values) {
        std::lock_guard<std::mutex> lockGuard(mutex_);
        const U2RClothPose pose = U2RClothFrame::Instance().Read();
        LARGE_INTEGER ticks{}, perSecond{};
        QueryPerformanceCounter(&ticks);
        QueryPerformanceFrequency(&perSecond);
        const U2RMorphSet* summed = nullptr;
        double solveMillis = -1.0;  // of the player's cloth, when it has one this frame
        std::vector<float> factors;  // of the avatar on screen, made once for all of its buffers
        const double seconds = static_cast<double>(GetTickCount64()) / 1000.0;
        for (size_t index = 0; index < buffers_.size();) {
            Tracked& tracked = buffers_[index];
            tracked.buffer->AddRef();
            if (tracked.buffer->Release() == 1u) {  // only ours is left: the model was streamed out
                tracked.buffer->Release();
                buffers_.erase(buffers_.begin() + static_cast<std::ptrdiff_t>(index));
                continue;
            }
            ++index;
            if (!context) continue;
            // the player's cloth, whether or not an animator drives this avatar
            const std::vector<float>* cloth = nullptr;
            if (!tracked.set->cloths.empty()) {
                Cloth& entry = cloths_[tracked.set];
                if (entry.ticks != ticks.QuadPart) {  // once a frame for the avatar, whatever its buffer count
                    entry.ticks = ticks.QuadPart;
                    const std::vector<float> now = tracked.set->pedName == activePed ? Factors(*tracked.set, values)
                        : (tracked.applied.empty() ? Factors(*tracked.set, U2RShapeValues{}) : tracked.applied);
                    SwitchedOff(*tracked.set, now, entry);
                    entry.ready = entry.player.Advance(tracked.set->cloths, entry.hidden, tracked.set->model, pose,
                                                       ticks.QuadPart, static_cast<double>(perSecond.QuadPart),
                                                       tracked.set->vertexCount);
                }
                if (entry.ready) cloth = &entry.player.Offsets();
                if (entry.ready) solveMillis = entry.player.SolveMillis();
            }
            if (tracked.set->pedName != activePed) {
                // another character on screen: its looping accessories keep moving, the rest stays as it was
                if (tracked.runs.empty()) continue;
                if (tracked.loops.empty() && !cloth && !tracked.draped) continue;
                const std::vector<float> rest = tracked.applied.empty() ? Factors(*tracked.set, U2RShapeValues{}) : std::vector<float>();
                const Posed& kept = PosedFor(*tracked.set, tracked.applied.empty() ? rest : tracked.applied);
                tracked.draped = cloth != nullptr;
                if (tracked.dynamic) Upload(context, tracked, kept, cloth, seconds);
                else UploadMovedRuns(context, tracked, kept, cloth, seconds);
                continue;
            }
            if (summed != tracked.set) {
                summed = tracked.set;
                factors = Factors(*summed, values);
                U2RPublishHidden(activePed, *summed, factors);
            }
            const bool changed = Changed(tracked.applied, factors);
            // the cloth is the whole avatar's: a buffer without any of it has nothing of its own to rewrite
            const bool looping = !tracked.runs.empty() && (!tracked.loops.empty() || cloth || tracked.draped);
            if (!changed && !looping) continue;
            const Posed& posed = PosedFor(*summed, factors);
            tracked.draped = cloth != nullptr;  // the buffer will need its rest shape back once the cloth is gone
            if (changed || tracked.dynamic) {
                Upload(context, tracked, posed, cloth, seconds);
                tracked.applied = factors;
            } else {
                UploadMovedRuns(context, tracked, posed, cloth, seconds);
            }
        }
        if (solveMillis >= 0.0) Measure(ticks.QuadPart, perSecond.QuadPart, solveMillis);
    }

private:
    // One line a session in GTAVVToon.log: what the cloth costs the solver thread and the drawing thread
    void Measure(long long started, long long perSecond, double solveMillis) {
        if (measured_ > kMeasureFrames) return;
        LARGE_INTEGER now{};
        QueryPerformanceCounter(&now);
        solveSum_ += solveMillis;
        frameSum_ += static_cast<double>(now.QuadPart - started) * 1000.0 / static_cast<double>(perSecond);
        if (++measured_ != kMeasureFrames) return;
        char line[160] = {};
        std::snprintf(line, sizeof(line), "[U2R cloth] solve avg=%.3f ms on its own thread, drawing thread avg=%.3f ms (%d frames)",
                      solveSum_ / kMeasureFrames, frameSum_ / kMeasureFrames, kMeasureFrames);
        report_ = line;
        ++measured_;
    }

    struct Cloth {
        U2RClothPlayer player;
        std::vector<float> factors;  // the ones `hidden` was found with
        std::vector<char> hidden;    // per sheet: all of what it moves is switched off
        long long ticks = 0;
        bool ready = false;
    };

    // A garment that is not worn is not solved
    static void SwitchedOff(const U2RMorphSet& set, const std::vector<float>& factors, Cloth& entry) {
        if (entry.hidden.size() == set.cloths.size() && entry.factors == factors) return;
        entry.factors = factors;
        const std::vector<char> vertices = U2RHiddenVertices(set, factors);
        entry.hidden.assign(set.cloths.size(), 0);
        for (size_t index = 0; index < set.cloths.size(); ++index) {
            entry.hidden[index] = u2r_cloth::SheetHidden(set.cloths[index], vertices) ? 1 : 0;
        }
    }

    struct Tracked {
        ID3D11Buffer* buffer = nullptr;
        const U2RMorphSet* set = nullptr;
        UINT stride = 0;
        bool dynamic = false;
        std::vector<unsigned char> original;
        std::vector<int32_t> vertexIds;
        std::vector<float> applied;  // weight offset from the built shape, per shape
        std::vector<std::pair<size_t, size_t>> runs;  // buffer vertices that some looping part or cloth moves
        bool draped = false;                  // the buffer holds a simulated cloth
        std::vector<U2RLoopBinding> loops;
    };

    void LoadAll(const std::string& profilesRoot) {
        WIN32_FIND_DATAA found{};
        HANDLE handle = FindFirstFileA((profilesRoot + "*").c_str(), &found);
        if (handle == INVALID_HANDLE_VALUE) return;
        do {
            const std::string pedName(found.cFileName);
            if (!(found.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) || pedName == "." || pedName == "..") continue;
            std::ifstream file(profilesRoot + pedName + "\\u2r_morph.bin", std::ios::binary);
            if (!file) continue;
            const std::string bytes((std::istreambuf_iterator<char>(file)), std::istreambuf_iterator<char>());
            auto set = std::make_unique<U2RMorphSet>();
            set->pedName = pedName;
            set->model = U2RJoaat(pedName);
            if (ParseU2RMorphFile(bytes, *set)) sets_.push_back(std::move(set));
        } while (FindNextFileA(handle, &found));
        FindClose(handle);
        ready_.store(!sets_.empty(), std::memory_order_release);  // sets_ is read-only from here on
    }

    // Position is the first element of every ped vertex; the stride is whatever makes all samples land on the avatar
    bool Recognise(const D3D11_BUFFER_DESC* desc, const D3D11_SUBRESOURCE_DATA* initial, Tracked& out) const {
        if (!desc || !initial || !initial->pSysMem || !(desc->BindFlags & D3D11_BIND_VERTEX_BUFFER)) return false;
        if (desc->ByteWidth < 1536u || desc->Usage == D3D11_USAGE_STAGING) return false;
        const auto* data = static_cast<const unsigned char*>(initial->pSysMem);
        auto lookUp = [data](const U2RMorphSet& set, size_t offset, uint32_t& vertexId) {
            float xyz[3];
            std::memcpy(xyz, data + offset, sizeof(xyz));
            return U2RFindVertex(set, xyz, vertexId);
        };
        for (const auto& set : sets_) {
            uint32_t vertexId = 0u;
            if (!lookUp(*set, 0u, vertexId)) continue;
            for (UINT stride = 24u; stride <= 128u; stride += 4u) {
                if (desc->ByteWidth % stride) continue;
                const size_t count = desc->ByteWidth / stride;
                if (count < 16u) break;
                size_t sample = 1u;
                while (sample < 16u && lookUp(*set, (sample * (count - 1u) / 15u) * stride, vertexId)) ++sample;
                if (sample < 16u) continue;
                out.vertexIds.assign(count, -1);
                size_t matched = 0u;
                for (size_t vertex = 0; vertex < count; ++vertex) {
                    if (!lookUp(*set, vertex * stride, vertexId)) continue;
                    out.vertexIds[vertex] = static_cast<int32_t>(vertexId);
                    ++matched;
                }
                if (matched * 100u < count * 98u) continue;
                out.set = set.get();
                out.stride = stride;
                out.original.assign(data, data + desc->ByteWidth);
                return true;
            }
        }
        return false;
    }

    // Per shape: weight offset from the built shape; per toggle object: 1 while switched off
    static std::vector<float> Factors(const U2RMorphSet& set, const U2RShapeValues& values) {
        std::vector<float> factors(set.shapes.size(), 0.0f);
        for (size_t index = 0; index < set.shapes.size(); ++index) {
            const U2RMorphShape& shape = set.shapes[index];
            const auto found = values.find(shape.name);
            float weight = shape.defaultWeight;
            if (found != values.end()) weight = found->second.sum + shape.defaultWeight * (1.0f - (std::min)(1.0f, found->second.cover));
            if (U2RIsToggle(shape.name)) factors[index] = U2RToggleFactor(weight);
            else factors[index] = (weight - shape.defaultWeight) / 100.0f;
        }
        return factors;
    }

    static bool Changed(const std::vector<float>& before, const std::vector<float>& after) {
        for (size_t index = 0; index < after.size(); ++index) {
            const float delta = std::fabs(after[index] - before[index]);
            if (delta > 0.002f || (after[index] == 0.0f && delta > 0.0f)) return true;
        }
        return false;
    }

    static std::vector<float> Offsets(const U2RMorphSet& set, const std::vector<float>& factors) {
        std::vector<float> moved(static_cast<size_t>(set.vertexCount) * 3u, 0.0f);
        for (size_t index = 0; index < set.shapes.size(); ++index) {
            const U2RMorphShape& shape = set.shapes[index];
            if (factors[index] == 0.0f || U2RIsToggle(shape.name)) continue;
            for (size_t entry = 0; entry < shape.ids.size(); ++entry) {
                for (size_t axis = 0; axis < 3u; ++axis) {
                    moved[shape.ids[entry] * 3u + axis] += factors[index] * shape.offsets[entry * 3u + axis];
                }
            }
        }
        return moved;
    }

    struct Posed {  // an avatar's shape offsets and switched-off vertices for one set of factors
        std::vector<float> factors, moved;
        std::vector<char> hidden;
    };

    // Recomputed only when the factors change: it walks every shape and vertex of the avatar
    const Posed& PosedFor(const U2RMorphSet& set, const std::vector<float>& factors) {
        Posed& entry = posed_[&set];
        if (entry.moved.empty() || entry.factors != factors) {
            entry.factors = factors;
            entry.moved = Offsets(set, factors);
            entry.hidden = U2RHiddenVertices(set, factors);
        }
        return entry;
    }

    // `bytes` holds the built vertices from `first` on; the cloth's offsets add to the shapes'
    static void Compose(const Tracked& tracked, const Posed& posed, const std::vector<float>* cloth,
                        std::vector<unsigned char>& bytes, size_t first = 0u) {
        const float gone = U2RHiddenCoord();
        const float* draped = cloth && cloth->size() == posed.moved.size() ? cloth->data() : nullptr;
        for (size_t vertex = first; vertex < first + bytes.size() / tracked.stride; ++vertex) {
            const int32_t vertexId = tracked.vertexIds[vertex];
            if (vertexId < 0) continue;
            unsigned char* place = bytes.data() + (vertex - first) * tracked.stride;
            float xyz[3];
            std::memcpy(xyz, place, sizeof(xyz));
            for (size_t axis = 0; axis < 3u; ++axis) {
                const size_t slot = static_cast<size_t>(vertexId) * 3u + axis;
                const float offset = posed.moved[slot] + (draped ? draped[slot] : 0.0f);
                xyz[axis] = posed.hidden[static_cast<size_t>(vertexId)] ? gone : xyz[axis] + offset;
            }
            std::memcpy(place, xyz, sizeof(xyz));
        }
    }

    static void FindMovedRuns(Tracked& tracked) {
        tracked.loops = U2RBindLoops(tracked.set->loops, tracked.vertexIds, tracked.set->vertexCount);
        tracked.runs = U2RMovedRuns(tracked.vertexIds, tracked.set->cloth, tracked.loops);
    }

    // Applies every looping part to the buffer vertices of `bytes` (which starts at vertex `first`)
    void ComposeLoops(const Tracked& tracked, const std::vector<char>& hidden, double seconds,
                      std::vector<unsigned char>& bytes, size_t first) {
        if (tracked.loops.empty()) return;
        poses_.resize(tracked.set->loops.size() * 7u);
        for (size_t track = 0; track < tracked.set->loops.size(); ++track) {
            U2RLoopPose(tracked.set->loops[track], seconds, &poses_[track * 7u]);
        }
        const size_t past = first + bytes.size() / tracked.stride;
        for (const U2RLoopBinding& bound : tracked.loops) {
            if (bound.vertex < first || bound.vertex >= past) continue;
            if (hidden[static_cast<size_t>(tracked.vertexIds[bound.vertex])]) continue;
            unsigned char* place = bytes.data() + (bound.vertex - first) * tracked.stride;
            float xyz[3];
            std::memcpy(xyz, place, sizeof(xyz));
            U2RLoopMovePoint(&poses_[bound.track * 7u], bound.weight, xyz);
            std::memcpy(place, xyz, sizeof(xyz));
        }
    }

    // Rewrites only what moves: sending everything between the first and the last moving vertex cost milliseconds
    void UploadMovedRuns(ID3D11DeviceContext* context, const Tracked& tracked, const Posed& posed,
                         const std::vector<float>* cloth, double seconds) {
        for (const auto& run : tracked.runs) {
            const size_t begin = run.first * tracked.stride, end = run.second * tracked.stride;
            scratch_.assign(tracked.original.begin() + static_cast<std::ptrdiff_t>(begin),
                            tracked.original.begin() + static_cast<std::ptrdiff_t>(end));
            Compose(tracked, posed, cloth, scratch_, run.first);
            ComposeLoops(tracked, posed.hidden, seconds, scratch_, run.first);
            const D3D11_BOX range = {static_cast<UINT>(begin), 0u, 0u, static_cast<UINT>(end), 1u, 1u};
            context->UpdateSubresource(tracked.buffer, 0u, &range, scratch_.data(), 0u, 0u);
        }
    }

    void Upload(ID3D11DeviceContext* context, const Tracked& tracked, const Posed& posed, const std::vector<float>* cloth,
                double seconds) {
        scratch_ = tracked.original;
        Compose(tracked, posed, cloth, scratch_);
        ComposeLoops(tracked, posed.hidden, seconds, scratch_, 0u);
        if (!tracked.dynamic) {
            context->UpdateSubresource(tracked.buffer, 0u, nullptr, scratch_.data(), 0u, 0u);
            return;
        }
        D3D11_MAPPED_SUBRESOURCE mapped{};
        if (SUCCEEDED(context->Map(tracked.buffer, 0u, D3D11_MAP_WRITE_DISCARD, 0u, &mapped))) {
            std::memcpy(mapped.pData, scratch_.data(), scratch_.size());
            context->Unmap(tracked.buffer, 0u);
        }
    }

    std::atomic<bool> ready_{false};
    std::vector<std::unique_ptr<U2RMorphSet>> sets_;
    std::mutex mutex_;
    std::vector<Tracked> buffers_;
    std::unordered_map<const U2RMorphSet*, Posed> posed_;
    std::unordered_map<const U2RMorphSet*, Cloth> cloths_;
    static constexpr int kMeasureFrames = 600;
    int measured_ = 0;
    double solveSum_ = 0.0, frameSum_ = 0.0;
    std::string report_;
    std::vector<unsigned char> scratch_;
    std::vector<float> poses_;  // current move of each looping part
    std::string lastStatus_;
    int reports_ = 0;
};

}  // namespace gtav_vtoon
