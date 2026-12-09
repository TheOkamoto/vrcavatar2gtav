#pragma once
/*
 * u2r_particle_sim.hpp
 * ====================
 * Unity ParticleSystem subset for the avatar's effects, read from `u2r_particles.json` (u2r_particle_export.py).
 * Plain C++ without game or D3D calls: emitters live in the frame of a ped bone, the caller supplies that frame each
 * step and receives world-space sprites. Covers main/emission/bursts/shape, velocity, size and color over lifetime,
 * speed limit, texture sheets and sub-emitters. Collision sub-emitters fire when their parent particle dies.
 */

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <memory>
#include <string>
#include <unordered_map>
#include <utility>
#include <vector>

#include "u2r_animator_json.hpp"

namespace gtav_vtoon {

using U2RVec3 = std::array<float, 3>;
using U2RColor = std::array<float, 4>;

inline U2RVec3 U2RAdd(const U2RVec3& one, const U2RVec3& two) { return {one[0] + two[0], one[1] + two[1], one[2] + two[2]}; }
inline U2RVec3 U2RSub(const U2RVec3& one, const U2RVec3& two) { return {one[0] - two[0], one[1] - two[1], one[2] - two[2]}; }
inline U2RVec3 U2RScale(const U2RVec3& vec, float factor) { return {vec[0] * factor, vec[1] * factor, vec[2] * factor}; }
inline float U2RDot(const U2RVec3& one, const U2RVec3& two) { return one[0] * two[0] + one[1] * two[1] + one[2] * two[2]; }
inline float U2RLength(const U2RVec3& vec) { return std::sqrt(U2RDot(vec, vec)); }
inline U2RVec3 U2RCross(const U2RVec3& one, const U2RVec3& two) {
    return {one[1] * two[2] - one[2] * two[1], one[2] * two[0] - one[0] * two[2], one[0] * two[1] - one[1] * two[0]};
}
inline U2RVec3 U2RNormalize(const U2RVec3& vec) {
    const float len = U2RLength(vec);
    return len > 1e-6f ? U2RScale(vec, 1.0f / len) : U2RVec3{0.0f, 0.0f, 0.0f};
}

// World placement of a ped bone: its origin and the world directions of its three axes
struct U2RBoneFrame {
    U2RVec3 origin{0.0f, 0.0f, 0.0f};
    U2RVec3 axisOne{1.0f, 0.0f, 0.0f};
    U2RVec3 axisTwo{0.0f, 1.0f, 0.0f};
    U2RVec3 axisUp{0.0f, 0.0f, 1.0f};

    U2RVec3 Direction(const U2RVec3& local) const {
        return U2RAdd(U2RAdd(U2RScale(axisOne, local[0]), U2RScale(axisTwo, local[1])), U2RScale(axisUp, local[2]));
    }
    U2RVec3 Point(const U2RVec3& local) const { return U2RAdd(origin, Direction(local)); }
};

struct U2REmitterDef {
    std::string path;
    std::string texture;
    std::vector<std::string> chainPaths;
    std::vector<bool> chainActive;
    int boneTag = 0;
    U2RVec3 position{}, forward{0.0f, 0.0f, 1.0f}, upward{0.0f, 1.0f, 0.0f};
    std::array<float, 2> lifetime{}, speed{}, size{}, rotation{}, gravity{}, spin{};
    U2RColor colorLow{1, 1, 1, 1}, colorHigh{1, 1, 1, 1}, tint{1, 1, 1, 1};
    float duration = 5.0f, startDelay = 0.0f, rate = 0.0f, shapeRadius = 0.0f, shapeAngle = 0.0f;
    float speedLimit = -1.0f, dampen = 0.0f, lengthScale = 1.0f, speedScale = 0.0f;
    bool looping = false, playOnAwake = true, worldSpace = false, additive = false, addColor = false;
    int maxParticles = 100, shape = -1, renderMode = 0, tilesX = 1, tilesY = 1, parent = -1, parentTrigger = 0;
    std::vector<std::array<float, 2>> bursts;
    std::vector<U2RVec3> velocity;
    std::vector<float> sizeCurve;
    std::vector<U2RColor> colorCurve;
};

template <size_t Count>
inline std::array<float, Count> U2RReadNumbers(const JsonValue* node, std::array<float, Count> fallback) {
    if (node && node->kind == JsonKind::ArrayVal && node->arrVal.size() >= Count) {
        for (size_t idx = 0u; idx < Count; ++idx) fallback[idx] = static_cast<float>(node->arrVal[idx].numVal);
    }
    return fallback;
}

inline std::vector<U2REmitterDef> U2RReadEmitters(const JsonValue& root) {
    std::vector<U2REmitterDef> defs;
    const JsonValue* rows = root.Find("emitters");
    if (!rows || rows->kind != JsonKind::ArrayVal) return defs;
    for (const JsonValue& row : rows->arrVal) {
        U2REmitterDef def;
        def.path = row.Str("path");
        def.texture = row.Str("texture");
        const JsonValue* paths = row.Find("chain_paths");
        const JsonValue* actives = row.Find("chain_active");
        if (paths && actives) {
            for (size_t idx = 0u; idx < paths->arrVal.size() && idx < actives->arrVal.size(); ++idx) {
                def.chainPaths.push_back(paths->arrVal[idx].strVal);
                def.chainActive.push_back(actives->arrVal[idx].boolVal);
            }
        }
        def.boneTag = row.Int("bone_tag");
        def.position = U2RReadNumbers<3>(row.Find("position"), def.position);
        def.forward = U2RReadNumbers<3>(row.Find("forward"), def.forward);
        def.upward = U2RReadNumbers<3>(row.Find("upward"), def.upward);
        def.lifetime = U2RReadNumbers<2>(row.Find("lifetime"), def.lifetime);
        def.speed = U2RReadNumbers<2>(row.Find("speed"), def.speed);
        def.size = U2RReadNumbers<2>(row.Find("size"), def.size);
        def.rotation = U2RReadNumbers<2>(row.Find("rotation"), def.rotation);
        def.gravity = U2RReadNumbers<2>(row.Find("gravity"), def.gravity);
        def.spin = U2RReadNumbers<2>(row.Find("spin"), def.spin);
        def.colorLow = U2RReadNumbers<4>(row.Find("color_low"), def.colorLow);
        def.colorHigh = U2RReadNumbers<4>(row.Find("color_high"), def.colorHigh);
        def.tint = U2RReadNumbers<4>(row.Find("tint"), def.tint);
        def.duration = (std::max)(0.05f, row.Flt("duration", def.duration));
        def.startDelay = row.Flt("start_delay");
        def.rate = row.Flt("rate");
        def.shapeRadius = row.Flt("shape_radius");
        def.shapeAngle = row.Flt("shape_angle");
        def.speedLimit = row.Flt("speed_limit", -1.0f);
        def.dampen = row.Flt("dampen");
        def.lengthScale = row.Flt("length_scale", 1.0f);
        def.speedScale = row.Flt("speed_scale");
        def.looping = row.Bool("looping");
        def.playOnAwake = row.Bool("play_on_awake", true);
        def.worldSpace = row.Bool("world_space");
        def.additive = row.Bool("additive");
        def.addColor = row.Bool("add_color");
        def.maxParticles = (std::min)(1000, (std::max)(0, row.Int("max_particles", 100)));
        def.shape = row.Int("shape", -1);
        def.renderMode = row.Int("render_mode");
        def.tilesX = (std::min)(64, (std::max)(1, row.Int("tiles_x", 1)));  // the product below must not overflow an int
        def.tilesY = (std::min)(64, (std::max)(1, row.Int("tiles_y", 1)));
        def.parent = row.Int("parent", -1);
        def.parentTrigger = row.Int("parent_trigger");
        if (const JsonValue* bursts = row.Find("bursts")) {
            for (const JsonValue& item : bursts->arrVal) def.bursts.push_back(U2RReadNumbers<2>(&item, {0.0f, 0.0f}));
        }
        if (const JsonValue* curve = row.Find("velocity")) {
            for (const JsonValue& item : curve->arrVal) def.velocity.push_back(U2RReadNumbers<3>(&item, U2RVec3{}));
        }
        if (const JsonValue* curve = row.Find("size_curve")) {
            for (const JsonValue& item : curve->arrVal) def.sizeCurve.push_back(static_cast<float>(item.numVal));
        }
        if (const JsonValue* curve = row.Find("color_curve")) {
            for (const JsonValue& item : curve->arrVal) def.colorCurve.push_back(U2RReadNumbers<4>(&item, U2RColor{1, 1, 1, 1}));
        }
        defs.push_back(std::move(def));
    }
    const int total = static_cast<int>(defs.size());
    for (U2REmitterDef& def : defs) {
        if (def.parent >= total || def.parent < -1) def.parent = -1;
    }
    // A sub-emitter must lead to a root: its own index, or a loop of parents, would make Step spawn into the list it iterates.
    for (int idx = 0; idx < total; ++idx) {
        int above = defs[static_cast<size_t>(idx)].parent;
        for (int hops = 0; above >= 0; ++hops) {
            if (above == idx || hops > total) {
                defs[static_cast<size_t>(idx)].parent = -1;
                break;
            }
            above = defs[static_cast<size_t>(above)].parent;
        }
    }
    return defs;
}

// Particle count from a float that may be negative, NaN or huge: 0 .. `limit` (a plain cast of those values is undefined)
inline int U2RClampCount(float value, int limit = 1000) {
    if (!(value > 0.0f)) return 0;
    return value >= static_cast<float>(limit) ? limit : static_cast<int>(value);
}

// Half-size RGBA8 image; colors are weighted by alpha so see-through texels do not darken the edges
inline std::vector<uint8_t> U2RHalveImage(const std::vector<uint8_t>& source, uint32_t wide, uint32_t high) {
    const uint32_t outWide = (std::max)(1u, wide / 2u), outHigh = (std::max)(1u, high / 2u);
    std::vector<uint8_t> out(static_cast<size_t>(outWide) * outHigh * 4u);
    for (uint32_t row = 0u; row < outHigh; ++row) {
        for (uint32_t col = 0u; col < outWide; ++col) {
            uint32_t color[3] = {}, plain[3] = {}, alpha = 0u;
            for (uint32_t corner = 0u; corner < 4u; ++corner) {
                const uint32_t srcCol = (std::min)(wide - 1u, col * 2u + (corner & 1u));
                const uint32_t srcRow = (std::min)(high - 1u, row * 2u + (corner >> 1u));
                const uint8_t* texel = &source[(static_cast<size_t>(srcRow) * wide + srcCol) * 4u];
                for (uint32_t chan = 0u; chan < 3u; ++chan) {
                    color[chan] += texel[chan] * texel[3];
                    plain[chan] += texel[chan];
                }
                alpha += texel[3];
            }
            uint8_t* result = &out[(static_cast<size_t>(row) * outWide + col) * 4u];
            for (uint32_t chan = 0u; chan < 3u; ++chan) result[chan] = static_cast<uint8_t>(alpha ? color[chan] / alpha : plain[chan] / 4u);
            result[3] = static_cast<uint8_t>((alpha + 2u) / 4u);
        }
    }
    return out;
}

// One thing to draw, in world space; `tail` differs from `head` only for stretched billboards
struct U2RSprite {
    U2RVec3 head{}, tail{};
    float size = 0.0f, spin = 0.0f;
    U2RColor color{1, 1, 1, 1};
    U2RColor plus{0, 0, 0, 0};  // added on top of the texture (additive color mode)
    std::array<float, 4> uvRect{0.0f, 0.0f, 1.0f, 1.0f};
    int emitter = 0;
};

class U2RParticleSim {
public:
    using Toggles = std::unordered_map<std::string, bool>;
    using Frames = std::unordered_map<int, U2RBoneFrame>;

    void Reset(std::shared_ptr<const std::vector<U2REmitterDef>> defs) {
        defs_ = std::move(defs);
        states_.assign(defs_ ? defs_->size() : 0u, State{});
        order_.clear();
        for (size_t idx = 0u; idx < states_.size(); ++idx) order_.push_back(idx);
        std::stable_sort(order_.begin(), order_.end(), [this](size_t one, size_t two) { return Depth(one) < Depth(two); });
    }

    // Objects the animator switched off (the emitter or any parent of it) emit nothing and keep no particle
    static bool IsActive(const U2REmitterDef& def, const Toggles& toggles) {
        bool active = true;
        for (size_t idx = 0u; idx < def.chainPaths.size() && active; ++idx) {
            const auto found = toggles.find(def.chainPaths[idx]);
            active = (found != toggles.end()) ? found->second : def.chainActive[idx];
        }
        return active;
    }

    void Step(float step, const Toggles& toggles, const Frames& frames) {
        if (!defs_) return;
        size_t alive = 0u;
        for (size_t idx = 0u; idx < states_.size(); ++idx) {
            const U2REmitterDef& def = (*defs_)[idx];
            State& state = states_[idx];
            state.births.clear();
            state.deaths.clear();
            state.active = IsActive(def, toggles) && frames.count(def.boneTag) != 0u;
            if (!state.active) {
                state.parts.clear();
                state.clock = 0.0f;
                state.carry = 0.0f;
                continue;
            }
            Advance(def, state, frames.find(def.boneTag)->second, step);
            alive += state.parts.size();
        }
        for (size_t idx : order_) {
            const U2REmitterDef& def = (*defs_)[idx];
            State& state = states_[idx];
            if (!state.active) continue;
            const U2RBoneFrame& frame = frames.find(def.boneTag)->second;
            if (def.parent < 0) {
                EmitRoot(def, state, frame, step, alive);
                continue;
            }
            const State& source = states_[static_cast<size_t>(def.parent)];
            if (!source.active) continue;
            const U2REmitterDef& above = (*defs_)[static_cast<size_t>(def.parent)];
            int burst = 0;
            for (const auto& entry : def.bursts) burst += U2RClampCount(entry[1]);
            if (def.parentTrigger == 0) {  // follows each living parent particle
                for (const Particle& part : source.parts) {
                    const int count = U2RClampCount(def.rate * step + Random());
                    Spawn(def, state, frame, count, alive, true, WorldOf(above, part, frames));
                }
                for (const U2RVec3& where : source.births) Spawn(def, state, frame, burst, alive, true, where);
            } else {
                const int count = burst > 0 ? burst : U2RClampCount(def.rate * (std::min)(def.duration, 0.25f));
                for (const U2RVec3& where : source.deaths) Spawn(def, state, frame, count, alive, true, where);
            }
        }
    }

    // Sprites of every living particle, grouped by emitter
    void Collect(const Frames& frames, std::vector<U2RSprite>& sprites) const {
        sprites.clear();
        if (!defs_) return;
        for (size_t idx = 0u; idx < states_.size(); ++idx) {
            const U2REmitterDef& def = (*defs_)[idx];
            if (def.renderMode == 5 || frames.count(def.boneTag) == 0u) continue;
            const U2RBoneFrame& frame = frames.find(def.boneTag)->second;
            for (const Particle& part : states_[idx].parts) {
                const float time = (std::min)(1.0f, part.age / part.life);
                U2RSprite sprite;
                sprite.emitter = static_cast<int>(idx);
                sprite.head = part.inWorld ? part.pos : frame.Point(part.pos);
                sprite.tail = sprite.head;
                sprite.size = part.size * Sample(def.sizeCurve, time, 1.0f);
                sprite.spin = part.angle;
                const U2RColor fade = Sample(def.colorCurve, time, U2RColor{1, 1, 1, 1});
                for (size_t chan = 0u; chan < 4u; ++chan) {
                    const float particle = (std::max)(0.0f, part.color[chan] * fade[chan]);
                    const bool added = def.addColor && chan < 3u;
                    sprite.color[chan] = (added ? 1.0f : particle) * (std::max)(0.0f, def.tint[chan]);
                    sprite.plus[chan] = added ? particle : 0.0f;
                }
                if (def.renderMode == 1) {
                    const U2RVec3 moving = part.inWorld ? part.vel : frame.Direction(part.vel);
                    const float pace = U2RLength(moving);
                    const float reach = sprite.size * std::fabs(def.lengthScale) + pace * std::fabs(def.speedScale);
                    sprite.tail = U2RSub(sprite.head, U2RScale(U2RNormalize(moving), reach));
                }
                const int tiles = def.tilesX * def.tilesY;
                if (tiles > 1) {
                    const int tile = (std::min)(tiles - 1, static_cast<int>(time * static_cast<float>(tiles)));
                    const float wide = 1.0f / static_cast<float>(def.tilesX);
                    const float high = 1.0f / static_cast<float>(def.tilesY);
                    sprite.uvRect = {wide * static_cast<float>(tile % def.tilesX), high * static_cast<float>(tile / def.tilesX), wide, high};
                }
                sprites.push_back(sprite);
            }
        }
    }

    size_t LiveCount() const {
        size_t total = 0u;
        for (const State& state : states_) total += state.parts.size();
        return total;
    }

    static constexpr size_t kMaxParticles = 4096u;

private:
    struct Particle {
        U2RVec3 pos{}, vel{};
        float age = 0.0f, life = 1.0f, size = 0.0f, angle = 0.0f, spin = 0.0f, gravity = 0.0f;
        U2RColor color{1, 1, 1, 1};
        bool inWorld = false;
    };
    struct State {
        bool active = false;
        float clock = 0.0f;
        float carry = 0.0f;
        std::vector<Particle> parts;
        std::vector<U2RVec3> births, deaths;  // world places of this step, for sub-emitters
    };

    int Depth(size_t idx) const {
        int depth = 0;
        for (int above = (*defs_)[idx].parent; above >= 0 && depth < 8; above = (*defs_)[static_cast<size_t>(above)].parent) ++depth;
        return depth;
    }

    static U2RVec3 WorldOf(const U2REmitterDef& def, const Particle& part, const Frames& frames) {
        if (part.inWorld) return part.pos;
        const auto found = frames.find(def.boneTag);
        return found != frames.end() ? found->second.Point(part.pos) : part.pos;
    }

    template <typename Value>
    static Value Mix(const Value& one, const Value& two, float blend) {
        Value mixed = one;
        for (size_t idx = 0u; idx < mixed.size(); ++idx) mixed[idx] = one[idx] + (two[idx] - one[idx]) * blend;
        return mixed;
    }
    static float Mix(float one, float two, float blend) { return one + (two - one) * blend; }

    template <typename Value>
    static Value Sample(const std::vector<Value>& curve, float time, const Value& fallback) {
        if (curve.empty()) return fallback;
        const float place = (std::max)(0.0f, (std::min)(1.0f, time)) * static_cast<float>(curve.size() - 1u);
        const size_t low = static_cast<size_t>(place);
        const size_t high = (std::min)(low + 1u, curve.size() - 1u);
        return Mix(curve[low], curve[high], place - static_cast<float>(low));
    }

    float Random() {
        seed_ ^= seed_ << 13;
        seed_ ^= seed_ >> 17;
        seed_ ^= seed_ << 5;
        return static_cast<float>(seed_ & 0xFFFFFFu) / 16777216.0f;
    }
    float Between(const std::array<float, 2>& range) { return Mix(range[0], range[1], Random()); }

    void Advance(const U2REmitterDef& def, State& state, const U2RBoneFrame& frame, float step) {
        const U2RVec3 localUp{frame.axisOne[2], frame.axisTwo[2], frame.axisUp[2]};  // world up seen from the bone
        size_t kept = 0u;
        for (Particle& part : state.parts) {
            part.age += step;
            if (part.age >= part.life) {
                state.deaths.push_back(part.inWorld ? part.pos : frame.Point(part.pos));
                continue;
            }
            const U2RVec3 skyward = part.inWorld ? U2RVec3{0.0f, 0.0f, 1.0f} : localUp;
            part.vel = U2RSub(part.vel, U2RScale(skyward, part.gravity * step));
            if (def.speedLimit >= 0.0f) {
                const float pace = U2RLength(part.vel);
                if (pace > def.speedLimit) {
                    const float pull = 1.0f - std::pow(1.0f - (std::min)(1.0f, (std::max)(0.0f, def.dampen)), step * 30.0f);
                    part.vel = U2RScale(part.vel, (pace - (pace - def.speedLimit) * pull) / pace);
                }
            }
            U2RVec3 drift = Sample(def.velocity, part.age / part.life, U2RVec3{});
            if (part.inWorld) drift = frame.Direction(drift);
            part.pos = U2RAdd(part.pos, U2RScale(U2RAdd(part.vel, drift), step));
            part.angle += part.spin * step;
            state.parts[kept++] = part;
        }
        state.parts.resize(kept);
    }

    void EmitRoot(const U2REmitterDef& def, State& state, const U2RBoneFrame& frame, float step, size_t& alive) {
        if (!def.playOnAwake) return;
        state.clock += step;
        const float now = state.clock - def.startDelay;
        if (now <= 0.0f) return;
        const float before = (std::max)(0.0f, now - step);
        if (!def.looping && before >= def.duration) return;
        state.carry += def.rate * (now - before);
        const int steady = U2RClampCount(state.carry);
        state.carry -= static_cast<float>(steady);
        int count = steady;
        for (const auto& burst : def.bursts) {
            const auto passed = [&](float moment) {  // times the burst has happened before `moment`
                if (!def.looping) return moment > burst[0] ? 1 : 0;
                return (std::max)(0, static_cast<int>(std::ceil((moment - burst[0]) / def.duration)));
            };
            if (passed(now) > passed(before)) count += U2RClampCount(burst[1]);
        }
        Spawn(def, state, frame, count, alive, false, U2RVec3{});
    }

    void Spawn(const U2REmitterDef& def, State& state, const U2RBoneFrame& frame, int count, size_t& alive,
               bool fromParent, const U2RVec3& parentPlace) {
        const U2RVec3 ahead = U2RNormalize(def.forward);
        const U2RVec3 over = U2RNormalize(def.upward);
        const U2RVec3 side = U2RCross(over, ahead);
        for (int made = 0; made < count && alive < kMaxParticles && state.parts.size() < static_cast<size_t>(def.maxParticles); ++made) {
            const float turn = Random() * 6.2831853f;
            const float spread = std::sqrt(Random());
            const U2RVec3 radial = U2RAdd(U2RScale(side, std::cos(turn)), U2RScale(over, std::sin(turn)));
            U2RVec3 offset{};
            U2RVec3 heading = ahead;
            if (def.shape >= 0 && def.shape <= 3) {  // sphere and hemisphere
                float height = Random() * 2.0f - 1.0f;
                if (def.shape >= 2) height = std::fabs(height);
                const float ring = std::sqrt((std::max)(0.0f, 1.0f - height * height));
                heading = U2RAdd(U2RScale(radial, ring), U2RScale(ahead, height));
                offset = U2RScale(heading, def.shapeRadius * std::cbrt(Random()));
            } else if (def.shape == 4 || (def.shape >= 7 && def.shape <= 9)) {  // cones
                const float tilt = def.shapeAngle * 0.01745329f * spread;
                heading = U2RAdd(U2RScale(ahead, std::cos(tilt)), U2RScale(radial, std::sin(tilt)));
                offset = U2RScale(radial, def.shapeRadius * spread);
            } else if (def.shape == 10 || def.shape == 11 || def.shape == 17) {  // circle and donut
                heading = radial;
                offset = U2RScale(radial, def.shapeRadius * spread);
            } else if (def.shape >= 0) {  // boxes, edges and meshes: scattered around the emitter
                offset = U2RScale(U2RAdd(radial, U2RScale(ahead, Random() * 2.0f - 1.0f)), def.shapeRadius * spread);
            }
            Particle part;
            part.life = (std::max)(0.02f, Between(def.lifetime));
            part.size = Between(def.size);
            part.angle = Between(def.rotation);
            part.spin = Between(def.spin);
            part.gravity = Between(def.gravity);
            part.color = Mix(def.colorLow, def.colorHigh, Random());
            part.inWorld = fromParent || def.worldSpace;
            part.vel = U2RScale(heading, Between(def.speed));
            if (fromParent) {
                part.pos = U2RAdd(parentPlace, frame.Direction(offset));
            } else {
                part.pos = U2RAdd(def.position, offset);
                if (def.worldSpace) part.pos = frame.Point(part.pos);
            }
            if (part.inWorld) part.vel = frame.Direction(part.vel);
            state.births.push_back(part.inWorld ? part.pos : frame.Point(part.pos));
            state.parts.push_back(part);
            ++alive;
        }
    }

    std::shared_ptr<const std::vector<U2REmitterDef>> defs_;
    std::vector<State> states_;
    std::vector<size_t> order_;
    uint32_t seed_ = 0x9E3779B9u;
};

// Game camera as the final rendered view reports it (rotation order 2: pitch, roll, yaw in degrees)
struct U2RCameraView {
    U2RVec3 eye{}, right{1.0f, 0.0f, 0.0f}, ahead{0.0f, 1.0f, 0.0f}, upward{0.0f, 0.0f, 1.0f};
    float tanHalf = 0.5f;

    static U2RCameraView From(const U2RVec3& eyePos, const U2RVec3& angles, float fovDegrees) {
        const float pitch = angles[0] * 0.01745329f;
        const float roll = angles[1] * 0.01745329f;
        const float yaw = angles[2] * 0.01745329f;
        const auto rotate = [&](const U2RVec3& vec) {
            const U2RVec3 rolled{vec[0] * std::cos(roll) + vec[2] * std::sin(roll), vec[1],
                                 vec[2] * std::cos(roll) - vec[0] * std::sin(roll)};
            const U2RVec3 pitched{rolled[0], rolled[1] * std::cos(pitch) - rolled[2] * std::sin(pitch),
                                  rolled[1] * std::sin(pitch) + rolled[2] * std::cos(pitch)};
            return U2RVec3{pitched[0] * std::cos(yaw) - pitched[1] * std::sin(yaw),
                           pitched[0] * std::sin(yaw) + pitched[1] * std::cos(yaw), pitched[2]};
        };
        U2RCameraView view;
        view.eye = eyePos;
        view.right = rotate({1.0f, 0.0f, 0.0f});
        view.ahead = rotate({0.0f, 1.0f, 0.0f});
        view.upward = rotate({0.0f, 0.0f, 1.0f});
        view.tanHalf = std::tan((std::max)(1.0f, fovDegrees) * 0.5f * 0.01745329f);
        return view;
    }

    // Screen place with both axes in half screen heights; false behind the camera
    bool Project(const U2RVec3& world, float& across, float& height, float& depth) const {
        const U2RVec3 rel = U2RSub(world, eye);
        depth = U2RDot(rel, ahead);
        if (depth < 0.15f) return false;
        across = U2RDot(rel, right) / (depth * tanHalf);
        height = U2RDot(rel, upward) / (depth * tanHalf);
        return true;
    }
};

struct U2RParticleVert {
    float posX = 0.0f, posY = 0.0f, texU = 0.0f, texV = 0.0f;
    float colR = 1.0f, colG = 1.0f, colB = 1.0f, colA = 1.0f;
    float addR = 0.0f, addG = 0.0f, addB = 0.0f, addA = 0.0f;
};

// Two triangles for one sprite, in normalized device coordinates; false when it cannot be seen
inline bool U2RAppendQuad(const U2REmitterDef& def, const U2RSprite& sprite, const U2RCameraView& view, float aspect,
                          std::vector<U2RParticleVert>& verts) {
    float across = 0.0f, height = 0.0f, depth = 0.0f;
    if (!view.Project(sprite.head, across, height, depth) || sprite.size <= 0.0f || aspect <= 0.0f) return false;
    std::array<std::array<float, 2>, 4> corner{};  // bottom left, top left, top right, bottom right
    const float half = sprite.size * 0.5f / (depth * view.tanHalf);
    const float cosine = std::cos(sprite.spin);
    const float sine = std::sin(sprite.spin);
    constexpr float kSides[4][2] = {{-1.0f, -1.0f}, {-1.0f, 1.0f}, {1.0f, 1.0f}, {1.0f, -1.0f}};
    float tailAcross = 0.0f, tailHeight = 0.0f, tailDepth = 0.0f;
    const bool stretched = def.renderMode == 1 && view.Project(sprite.tail, tailAcross, tailHeight, tailDepth) &&
                           std::hypot(across - tailAcross, height - tailHeight) > 1e-5f;
    if (stretched) {
        const float len = std::hypot(across - tailAcross, height - tailHeight);
        const float normalX = -(height - tailHeight) / len * half;
        const float normalY = (across - tailAcross) / len * half;
        corner = {{{tailAcross - normalX, tailHeight - normalY}, {tailAcross + normalX, tailHeight + normalY},
                   {across + normalX, height + normalY}, {across - normalX, height - normalY}}};
    } else if (def.renderMode == 2 || def.renderMode == 3) {  // lying flat, or standing upright
        const U2RVec3 first = def.renderMode == 2 ? U2RVec3{1.0f, 0.0f, 0.0f} : view.right;
        const U2RVec3 second = def.renderMode == 2 ? U2RVec3{0.0f, 1.0f, 0.0f} : U2RVec3{0.0f, 0.0f, 1.0f};
        for (size_t idx = 0u; idx < 4u; ++idx) {
            const float one = (kSides[idx][0] * cosine - kSides[idx][1] * sine) * sprite.size * 0.5f;
            const float two = (kSides[idx][0] * sine + kSides[idx][1] * cosine) * sprite.size * 0.5f;
            const U2RVec3 place = U2RAdd(sprite.head, U2RAdd(U2RScale(first, one), U2RScale(second, two)));
            float cornerDepth = 0.0f;
            if (!view.Project(place, corner[idx][0], corner[idx][1], cornerDepth)) return false;
        }
    } else {
        for (size_t idx = 0u; idx < 4u; ++idx) {
            corner[idx] = {across + (kSides[idx][0] * cosine - kSides[idx][1] * sine) * half,
                           height + (kSides[idx][0] * sine + kSides[idx][1] * cosine) * half};
        }
    }
    const float left = sprite.uvRect[0], top = sprite.uvRect[1];
    const float rightEdge = left + sprite.uvRect[2], bottom = top + sprite.uvRect[3];
    // stretched sprites run the texture from tail (left) to head (right)
    const float coords[4][2] = {{left, bottom}, {left, top}, {rightEdge, top}, {rightEdge, bottom}};
    constexpr size_t kOrder[6] = {0u, 1u, 2u, 0u, 2u, 3u};
    for (size_t idx : kOrder) {
        verts.push_back({corner[idx][0] / aspect, corner[idx][1], coords[idx][0], coords[idx][1],
                         sprite.color[0], sprite.color[1], sprite.color[2], sprite.color[3],
                         sprite.plus[0], sprite.plus[1], sprite.plus[2], sprite.plus[3]});
    }
    return true;
}

}  // namespace gtav_vtoon
