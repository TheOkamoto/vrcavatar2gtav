#pragma once
/*
 * u2r_cloth_sim.hpp
 * ===================
 * Unity Cloth, simulated by the plugin. u2r_cloth_export.py ships, in the `CLTH` section of u2r_morph.bin, one particle
 * per distinct vertex of every Cloth component, its coefficients, colliders and settings, and the particle surface each
 * exported vertex rides on. The solver follows PhysX cloth: position based, at the component's solver frequency, with
 * stretch, bend and tether constraints, the max-distance and back-stop limits around the skinned pose, sphere/capsule
 * collision with friction, and the velocity/acceleration scales for the character's own movement.
 *
 * Plain C++ (no Windows or D3D), so the regression suite compiles and runs it on its own.
 */

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <map>
#include <queue>
#include <string>
#include <utility>
#include <vector>

namespace u2r_cloth {

struct Vec3 {
    float valX = 0.0f, valY = 0.0f, valZ = 0.0f;
};
inline Vec3 operator+(const Vec3& lhs, const Vec3& rhs) { return {lhs.valX + rhs.valX, lhs.valY + rhs.valY, lhs.valZ + rhs.valZ}; }
inline Vec3 operator-(const Vec3& lhs, const Vec3& rhs) { return {lhs.valX - rhs.valX, lhs.valY - rhs.valY, lhs.valZ - rhs.valZ}; }
inline Vec3 operator*(const Vec3& lhs, float scale) { return {lhs.valX * scale, lhs.valY * scale, lhs.valZ * scale}; }
inline float Dot(const Vec3& lhs, const Vec3& rhs) { return lhs.valX * rhs.valX + lhs.valY * rhs.valY + lhs.valZ * rhs.valZ; }
inline Vec3 Cross(const Vec3& lhs, const Vec3& rhs) { return {lhs.valY * rhs.valZ - lhs.valZ * rhs.valY, lhs.valZ * rhs.valX - lhs.valX * rhs.valZ, lhs.valX * rhs.valY - lhs.valY * rhs.valX}; }
inline float Length(const Vec3& lhs) { return std::sqrt(Dot(lhs, lhs)); }
inline Vec3 Normal(const Vec3& lhs) {
    const float length = Length(lhs);
    return length > 1e-9f ? lhs * (1.0f / length) : Vec3{0.0f, 0.0f, 1.0f};
}
inline Vec3 Mix(const Vec3& lhs, const Vec3& rhs, float blend) { return lhs + (rhs - lhs) * blend; }

// Row major 3x4: rows hold the rotation, the fourth column the translation
struct Mat34 {
    float cell[12] = {1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0};
};
inline Vec3 Turn(const Mat34& xform, const Vec3& vec) {
    return {xform.cell[0] * vec.valX + xform.cell[1] * vec.valY + xform.cell[2] * vec.valZ, xform.cell[4] * vec.valX + xform.cell[5] * vec.valY + xform.cell[6] * vec.valZ,
            xform.cell[8] * vec.valX + xform.cell[9] * vec.valY + xform.cell[10] * vec.valZ};
}
inline Vec3 TurnBack(const Mat34& xform, const Vec3& vec) {  // transpose of the rotation: its inverse for a rigid move
    return {xform.cell[0] * vec.valX + xform.cell[4] * vec.valY + xform.cell[8] * vec.valZ, xform.cell[1] * vec.valX + xform.cell[5] * vec.valY + xform.cell[9] * vec.valZ,
            xform.cell[2] * vec.valX + xform.cell[6] * vec.valY + xform.cell[10] * vec.valZ};
}
inline Vec3 Place(const Mat34& xform, const Vec3& point) { return Turn(xform, point) + Vec3{xform.cell[3], xform.cell[7], xform.cell[11]}; }
inline Mat34 Mul(const Mat34& lhs, const Mat34& rhs) {
    Mat34 out;
    for (int row = 0; row < 3; ++row) {
        for (int col = 0; col < 4; ++col) {
            out.cell[row * 4 + col] = lhs.cell[row * 4] * rhs.cell[col] + lhs.cell[row * 4 + 1] * rhs.cell[4 + col] + lhs.cell[row * 4 + 2] * rhs.cell[8 + col] +
                                   (col == 3 ? lhs.cell[row * 4 + 3] : 0.0f);
        }
    }
    return out;
}

static constexpr uint32_t kNoSphere = 0xFFFFFFFFu;
static constexpr uint32_t kGravity = 1u, kTethers = 2u, kVirtualParticles = 4u;
static constexpr float kStiffnessFrequency = 10.0f;  // PhysX: stiffness and damping are "per 1/10 s"
static constexpr int kFabricPasses = 2;           // Gauss-Seidel passes a substep (fabric and colliders): one is stretchy
static constexpr float kTearSlack = 1.1f;         // longest a particle may get from its pin, over the cloth between them
static constexpr float kTeleport = 2.0f;             // metres in one frame: the cloth starts over

struct Particle {
    Vec3 position, normal;
    float maxDistance = -1.0f, backStop = -1.0f;
    uint16_t bone[4] = {0, 0, 0, 0};
    float weight[4] = {0, 0, 0, 0};
};
struct Bone {
    uint32_t tag = 0;
    Mat34 inverseBind;
};
struct Sphere {
    uint32_t bone = 0;
    Vec3 centre;
    float radius = 0.0f;
};
struct Bound {
    uint32_t vertex = 0, triangle = 0;
    float barycentric[3] = {1, 0, 0};
    float height = 0.0f;
    uint16_t bone[4] = {0, 0, 0, 0};
    float weight[4] = {0, 0, 0, 0};
};
struct Link {
    uint32_t first = 0, second = 0;
    float rest = 0.0f;
};

struct Sheet {
    uint32_t flags = 0;
    float stretching = 1.0f, bending = 0.0f, damping = 0.0f, friction = 0.5f, frequency = 120.0f;
    float velocityScale = 0.5f, accelerationScale = 1.0f;
    Vec3 external, random;
    std::vector<Bone> bones;
    std::vector<Particle> particles;
    std::vector<uint32_t> triangles;
    std::vector<Sphere> spheres;
    std::vector<std::pair<uint32_t, uint32_t>> pairs;
    std::vector<Bound> bound;
    // built from the above
    std::vector<Link> stretch, bend;
    std::vector<int32_t> anchor;  // nearest pinned particle along the cloth (-1: none)
    std::vector<float> reach;     // and how far it is along the cloth
};

inline bool Pinned(const Particle& particle) { return particle.maxDistance == 0.0f; }

// Edges (stretch), the two corners facing each other across an edge (bend) and the way back to a pinned particle (tether)
inline void BuildConstraints(Sheet& sheet) {
    std::map<std::pair<uint32_t, uint32_t>, std::vector<uint32_t>> edges;
    for (size_t base = 0; base + 2 < sheet.triangles.size(); base += 3) {
        for (int side = 0; side < 3; ++side) {
            uint32_t lhs = sheet.triangles[base + side], rhs = sheet.triangles[base + (side + 1) % 3];
            if (lhs > rhs) std::swap(lhs, rhs);
            edges[{lhs, rhs}].push_back(sheet.triangles[base + (side + 2) % 3]);
        }
    }
    auto rest = [&sheet](uint32_t lhs, uint32_t rhs) { return Length(sheet.particles[lhs].position - sheet.particles[rhs].position); };
    sheet.stretch.clear();
    sheet.bend.clear();
    std::vector<std::vector<std::pair<uint32_t, float>>> linked(sheet.particles.size());
    for (const auto& edge : edges) {
        const uint32_t lhs = edge.first.first, rhs = edge.first.second;
        sheet.stretch.push_back({lhs, rhs, rest(lhs, rhs)});
        linked[lhs].push_back({rhs, rest(lhs, rhs)});
        linked[rhs].push_back({lhs, rest(lhs, rhs)});
        for (size_t other = 1; other < edge.second.size(); ++other) {
            if (edge.second[0] != edge.second[other]) sheet.bend.push_back({edge.second[0], edge.second[other], rest(edge.second[0], edge.second[other])});
        }
    }
    sheet.anchor.assign(sheet.particles.size(), -1);
    sheet.reach.assign(sheet.particles.size(), 1e30f);
    using Step = std::pair<float, uint32_t>;
    std::priority_queue<Step, std::vector<Step>, std::greater<Step>> open;
    for (uint32_t node = 0; node < sheet.particles.size(); ++node) {
        if (!Pinned(sheet.particles[node])) continue;
        sheet.anchor[node] = static_cast<int32_t>(node);
        sheet.reach[node] = 0.0f;
        open.push({0.0f, node});
    }
    while (!open.empty()) {
        const Step step = open.top();
        open.pop();
        if (step.first > sheet.reach[step.second]) continue;
        for (const auto& next : linked[step.second]) {
            const float length = step.first + next.second;
            if (length >= sheet.reach[next.first]) continue;
            sheet.reach[next.first] = length;
            sheet.anchor[next.first] = sheet.anchor[step.second];
            open.push({length, next.first});
        }
    }
}

// Reads the "CLTH" section starting at `cursor`; a file without one simply has no cloth
inline bool ParseSection(const std::string& bytes, size_t cursor, uint32_t vertexCount, std::vector<Sheet>& out) {
    out.clear();
    if (cursor >= bytes.size()) return true;
    auto read = [&](void* target, size_t count) {
        if (cursor > bytes.size() || count > bytes.size() - cursor) return false;
        if (count) std::memcpy(target, bytes.data() + cursor, count);
        cursor += count;
        return true;
    };
    char magic[4] = {};
    uint32_t version = 0u, sheetCount = 0u;
    if (!read(magic, 4) || std::memcmp(magic, "CLTH", 4) != 0 || !read(&version, 4) || version != 1u || !read(&sheetCount, 4) ||
        sheetCount > 256u) {
        return false;
    }
    std::vector<Sheet> sheets(sheetCount);
    for (Sheet& sheet : sheets) {
        uint32_t counts[7] = {};  // particles, triangles, bones, spheres, pairs, bound, flags
        float params[13] = {};
        if (!read(counts, sizeof(counts)) || !read(params, sizeof(params))) return false;
        if (counts[0] > 65535u || counts[1] > 400000u || counts[2] > 1024u || counts[3] > 256u || counts[4] > 256u ||
            counts[5] > vertexCount) {
            return false;
        }
        sheet.flags = counts[6];
        sheet.stretching = params[0];
        sheet.bending = params[1];
        sheet.damping = params[2];
        sheet.friction = params[3];
        sheet.frequency = params[4];
        sheet.velocityScale = params[5];
        sheet.accelerationScale = params[6];
        sheet.external = {params[7], params[8], params[9]};
        sheet.random = {params[10], params[11], params[12]};
        sheet.bones.resize(counts[2]);
        for (Bone& bone : sheet.bones) {
            if (!read(&bone.tag, 4) || !read(bone.inverseBind.cell, 48)) return false;
        }
        sheet.particles.resize(counts[0]);
        for (Particle& particle : sheet.particles) {
            if (!read(&particle.position, 12) || !read(&particle.normal, 12) || !read(&particle.maxDistance, 4) ||
                !read(&particle.backStop, 4) || !read(particle.bone, 8) || !read(particle.weight, 16)) {
                return false;
            }
            for (uint16_t bone : particle.bone) {
                if (counts[2] && bone >= counts[2]) return false;
            }
        }
        sheet.triangles.resize(static_cast<size_t>(counts[1]) * 3u);
        if (!read(sheet.triangles.data(), sheet.triangles.size() * 4u)) return false;
        for (uint32_t node : sheet.triangles) {
            if (node >= counts[0]) return false;
        }
        sheet.spheres.resize(counts[3]);
        for (Sphere& sphere : sheet.spheres) {
            if (!read(&sphere.bone, 4) || !read(&sphere.centre, 12) || !read(&sphere.radius, 4) || sphere.bone >= counts[2]) return false;
        }
        sheet.pairs.resize(counts[4]);
        for (auto& pair : sheet.pairs) {
            if (!read(&pair.first, 4) || !read(&pair.second, 4) || pair.first >= counts[3] ||
                (pair.second != kNoSphere && pair.second >= counts[3])) {
                return false;
            }
        }
        sheet.bound.resize(counts[5]);
        for (Bound& bound : sheet.bound) {
            if (!read(&bound.vertex, 4) || !read(&bound.triangle, 4) || !read(bound.barycentric, 12) || !read(&bound.height, 4) ||
                !read(bound.bone, 8) || !read(bound.weight, 16)) {
                return false;
            }
            if (bound.vertex >= vertexCount || bound.triangle >= counts[1]) return false;
            for (uint16_t bone : bound.bone) {
                if (counts[2] && bone >= counts[2]) return false;
            }
        }
        if (sheet.particles.empty() || sheet.bones.empty()) return false;
        BuildConstraints(sheet);
    }
    out.swap(sheets);
    return true;
}

struct State {
    bool ready = false;
    std::vector<Vec3> now, before;            // particle positions and the ones of the previous substep
    std::vector<Vec3> skinned, skinnedLast;   // where the pose puts them, this frame and the last
    std::vector<Vec3> balls, ballsLast;       // collider spheres, likewise
    std::vector<Mat34> skin;                  // pose * inverse bind, per bone
    Mat34 pedLast;
    Vec3 drift;                               // last frame's apparent move of a still point, from the ped's movement
    uint32_t seed = 0x9E3779B9u;
};

inline Vec3 SkinPoint(const std::vector<Mat34>& skin, const uint16_t* bone, const float* weight, const Vec3& rest) {
    Vec3 sum{};
    float total = 0.0f;
    for (int slot = 0; slot < 4; ++slot) {
        if (weight[slot] <= 0.0f) continue;
        sum = sum + Place(skin[bone[slot]], rest) * weight[slot];
        total += weight[slot];
    }
    return total > 1e-6f ? sum * (1.0f / total) : rest;
}

inline float NextRandom(uint32_t& seed) {  // -1..1
    seed ^= seed << 13;
    seed ^= seed >> 17;
    seed ^= seed << 5;
    return static_cast<float>(seed % 20001u) / 10000.0f - 1.0f;
}

inline void Pull(std::vector<Vec3>& points, const Sheet& sheet, const Link& link, float stiffness) {
    const float freeFirst = Pinned(sheet.particles[link.first]) ? 0.0f : 1.0f;
    const float freeSecond = Pinned(sheet.particles[link.second]) ? 0.0f : 1.0f;
    if (freeFirst + freeSecond == 0.0f) return;
    const Vec3 across = points[link.second] - points[link.first];
    const float length = Length(across);
    if (length < 1e-9f) return;
    const Vec3 fix = across * (stiffness * (length - link.rest) / (length * (freeFirst + freeSecond)));
    points[link.first] = points[link.first] + fix * freeFirst;
    points[link.second] = points[link.second] - fix * freeSecond;
}

// The point of the capsule (tapered between its two spheres) nearest to `point`: where on the axis, and how thick there
struct Nearest {
    Vec3 onAxis, away;
    float radius = 0.0f, distance = 0.0f, along = 0.0f;  // along: 0 at the first sphere, 1 at the second
};
inline Nearest Capsule(const Vec3& point, const Vec3& lhs, float radiusA, const Vec3& rhs, float radiusB) {
    const Vec3 axis = rhs - lhs;
    const float square = Dot(axis, axis);
    const float along = square > 1e-12f ? (std::min)(1.0f, (std::max)(0.0f, Dot(point - lhs, axis) / square)) : 0.0f;
    Nearest out;
    out.onAxis = lhs + axis * along;
    out.along = along;
    const Vec3 from = point - out.onAxis;
    out.distance = Length(from);
    out.radius = radiusA + (radiusB - radiusA) * along;
    out.away = out.distance > 1e-9f ? from * (1.0f / out.distance) : Vec3{0.0f, -1.0f, 0.0f};
    return out;
}

// Pushes every particle (and, with virtual particles, every face centre) out of the capsules, the shortest way, as
// PhysX does (remembering the side a particle came from made it follow Unity's cloth far worse)
inline void Collide(const Sheet& sheet, State& state, const std::vector<Vec3>& balls, const std::vector<Vec3>& earlier, bool faces) {
    const float grip = (std::min)(1.0f, (std::max)(0.0f, sheet.friction)) / static_cast<float>(kFabricPasses);
    for (const auto& pair : sheet.pairs) {
        const uint32_t second = pair.second == kNoSphere ? pair.first : pair.second;
        const Vec3 &lhs = balls[pair.first], &rhs = balls[second];
        const float radiusA = sheet.spheres[pair.first].radius, radiusB = sheet.spheres[second].radius;
        const Vec3 middle = (lhs + rhs) * 0.5f;  // a ball around the capsule: most of the cloth is nowhere near it
        const float around = Length(rhs - lhs) * 0.5f + (std::max)(radiusA, radiusB), reachable = around * around;
        auto far_from = [&](const Vec3& point) { return Dot(point - middle, point - middle) >= reachable; };
        for (size_t node = 0; node < sheet.particles.size(); ++node) {
            if (far_from(state.now[node]) || Pinned(sheet.particles[node])) continue;
            const Nearest now = Capsule(state.now[node], lhs, radiusA, rhs, radiusB);
            if (now.distance >= now.radius) continue;
            const Vec3 out = now.onAxis + now.away * now.radius;
            // friction works against sliding over the limb's surface, so a moving limb takes the cloth along (PhysX)
            const Vec3 carried = Mix(balls[pair.first] - earlier[pair.first], balls[second] - earlier[second], now.along);
            const Vec3 moved = out - state.before[node] - carried;
            const Vec3 slide = moved - now.away * Dot(moved, now.away);
            state.now[node] = out - slide * grip;
        }
        if (!faces || !(sheet.flags & kVirtualParticles)) continue;
        for (size_t base = 0; base + 2 < sheet.triangles.size(); base += 3) {  // a point in each face catches thin limbs
            const uint32_t* corner = &sheet.triangles[base];
            const Vec3 centre = (state.now[corner[0]] + state.now[corner[1]] + state.now[corner[2]]) * (1.0f / 3.0f);
            if (far_from(centre)) continue;
            const Nearest face = Capsule(centre, lhs, radiusA, rhs, radiusB);
            if (face.distance >= face.radius) continue;
            for (int side = 0; side < 3; ++side) {
                if (!Pinned(sheet.particles[corner[side]])) state.now[corner[side]] = state.now[corner[side]] + face.away * (face.radius - face.distance);
            }
        }
    }
}

// One frame. `bones` are the matrices of sheet.bones in ped space, `ped` the ped's place in the world
inline void Advance(const Sheet& sheet, State& state, const Mat34* bones, const Mat34& ped, float seconds) {
    const size_t count = sheet.particles.size();
    state.skin.resize(sheet.bones.size());
    for (size_t bone = 0; bone < sheet.bones.size(); ++bone) state.skin[bone] = Mul(bones[bone], sheet.bones[bone].inverseBind);
    state.skinnedLast = state.skinned;
    state.ballsLast = state.balls;
    state.skinned.resize(count);
    for (size_t node = 0; node < count; ++node) {
        const Particle& particle = sheet.particles[node];
        state.skinned[node] = SkinPoint(state.skin, particle.bone, particle.weight, particle.position);
    }
    state.balls.resize(sheet.spheres.size());
    for (size_t ball = 0; ball < sheet.spheres.size(); ++ball) state.balls[ball] = Place(bones[sheet.spheres[ball].bone], sheet.spheres[ball].centre);

    const Vec3 travelled{ped.cell[3] - state.pedLast.cell[3], ped.cell[7] - state.pedLast.cell[7], ped.cell[11] - state.pedLast.cell[11]};
    if (!state.ready || state.now.size() != count || seconds > 0.25f || Length(travelled) > kTeleport) {
        state.now = state.skinned;
        state.before = state.skinned;
        state.skinnedLast = state.skinned;
        state.ballsLast = state.balls;
        state.pedLast = ped;
        state.drift = {};
        state.ready = true;
        return;
    }
    if (!(seconds > 1e-4f)) return;

    // The ped moved: seen from the ped, a point that stayed where it was in the world moved the other way
    auto stayed = [&](const Vec3& local) { return TurnBack(ped, Place(state.pedLast, local) - Vec3{ped.cell[3], ped.cell[7], ped.cell[11]}); };
    const Vec3 drift = stayed({});
    const Vec3 jerk = (drift - state.drift) * (sheet.accelerationScale - sheet.velocityScale);
    for (size_t node = 0; node < count; ++node) {
        if (Pinned(sheet.particles[node])) continue;
        state.now[node] = Mix(state.now[node], stayed(state.now[node]), sheet.velocityScale) + jerk;
        state.before[node] = Mix(state.before[node], stayed(state.before[node]), sheet.velocityScale);
    }
    state.drift = drift;
    state.pedLast = ped;

    const int steps = (std::max)(1, (std::min)(32, static_cast<int>(std::lround(seconds * sheet.frequency))));
    const float step = seconds / static_cast<float>(steps);
    const float share = step * kStiffnessFrequency;
    // stretching is how much of the error one pass removes (Unity's default 1 is "does not stretch"); bending is soft:
    // its share of a 1/10 s, as PhysX scales it
    const float stretching = (std::min)(1.0f, (std::max)(0.0f, sheet.stretching));
    const float bending = 1.0f - std::pow(1.0f - (std::min)(0.9999f, (std::max)(0.0f, sheet.bending)), share);
    const float keep = std::pow(1.0f - (std::min)(0.9999f, (std::max)(0.0f, sheet.damping)), share);
    Vec3 force = sheet.external;
    force = force + Vec3{sheet.random.valX * NextRandom(state.seed), sheet.random.valY * NextRandom(state.seed), sheet.random.valZ * NextRandom(state.seed)};
    if (sheet.flags & kGravity) force = force + TurnBack(ped, {0.0f, 0.0f, -9.81f});
    const Vec3 push = force * (step * step);
    // damping works against motion relative to the character (PhysX local space), not against the world
    const Vec3 along = drift * (-sheet.velocityScale / static_cast<float>(steps));

    std::vector<Vec3> pose(count), balls = state.ballsLast, earlier;
    for (int index = 1; index <= steps; ++index) {
        const float part = static_cast<float>(index) / static_cast<float>(steps);
        for (size_t node = 0; node < count; ++node) {
            pose[node] = Mix(state.skinnedLast[node], state.skinned[node], part);
            if (Pinned(sheet.particles[node])) {
                state.before[node] = state.now[node] = pose[node];
                continue;
            }
            const Vec3 velocity = along + (state.now[node] - state.before[node] - along) * keep;
            state.before[node] = state.now[node];
            state.now[node] = state.now[node] + velocity + push;
        }
        // PhysX's order: limits around the pose, tethers, fabric, back-stop, and collision last so nothing undoes it
        for (size_t node = 0; node < count; ++node) {
            const Particle& particle = sheet.particles[node];
            if (Pinned(particle)) continue;
            if (particle.maxDistance > 0.0f) {
                const Vec3 from = state.now[node] - pose[node];
                const float length = Length(from);
                if (length > particle.maxDistance) state.now[node] = pose[node] + from * (particle.maxDistance / length);
            }
            if ((sheet.flags & kTethers) && sheet.anchor[node] >= 0) {  // never farther from the pins than the cloth is long
                const Vec3& pin = pose[static_cast<size_t>(sheet.anchor[node])];
                const Vec3 from = state.now[node] - pin;
                const float length = Length(from);
                if (length > sheet.reach[node] && length > 1e-9f) state.now[node] = pin + from * (sheet.reach[node] / length);
            }
        }
        for (size_t node = 0; node < count; ++node) {
            const Particle& particle = sheet.particles[node];
            if (Pinned(particle) || particle.backStop < 0.0f) continue;  // may not sink under the posed surface further than this
            Vec3 normal{};
            for (int slot = 0; slot < 4; ++slot) normal = normal + Turn(state.skin[particle.bone[slot]], particle.normal) * particle.weight[slot];
            normal = Normal(normal);
            const float height = Dot(state.now[node] - pose[node], normal);
            if (height < -particle.backStop) state.now[node] = state.now[node] + normal * (-particle.backStop - height);
        }
        earlier = balls;
        for (size_t ball = 0; ball < balls.size(); ++ball) balls[ball] = Mix(state.ballsLast[ball], state.balls[ball], part);
        for (int pass = 0; pass < kFabricPasses; ++pass) {  // together, so that fabric and limbs settle on one answer
            for (const Link& link : sheet.stretch) Pull(state.now, sheet, link, stretching);
            for (const Link& link : sheet.bend) Pull(state.now, sheet, link, bending);
            Collide(sheet, state, balls, earlier, pass == kFabricPasses - 1);
        }
        // A limb that swallows the pins themselves would drag their neighbours out into spikes: the cloth's own length wins
        for (size_t node = 0; node < count; ++node) {
            if (Pinned(sheet.particles[node]) || sheet.anchor[node] < 0) continue;
            const Vec3& pin = pose[static_cast<size_t>(sheet.anchor[node])];
            const Vec3 from = state.now[node] - pin;
            const float length = Length(from), longest = sheet.reach[node] * kTearSlack + 0.005f;
            if (length > longest) state.now[node] = pin + from * (longest / length);
        }
    }
}

// Adds to `offsets` (3 floats per exported vertex, bind space) what moves every bound vertex to the simulated surface
inline void AddOffsets(const Sheet& sheet, const State& state, std::vector<float>& offsets) {
    if (!state.ready) return;
    for (const Bound& bound : sheet.bound) {
        const uint32_t* corner = &sheet.triangles[static_cast<size_t>(bound.triangle) * 3u];
        Vec3 moved{}, posed{};
        for (int side = 0; side < 3; ++side) {
            moved = moved + state.now[corner[side]] * bound.barycentric[side];
            posed = posed + state.skinned[corner[side]] * bound.barycentric[side];
        }
        const Vec3 movedNormal = Normal(Cross(state.now[corner[1]] - state.now[corner[0]], state.now[corner[2]] - state.now[corner[0]]));
        const Vec3 posedNormal = Normal(Cross(state.skinned[corner[1]] - state.skinned[corner[0]], state.skinned[corner[2]] - state.skinned[corner[0]]));
        const Vec3 delta = moved - posed + (movedNormal - posedNormal) * bound.height;
        // the game skins what we write: take the move back through this vertex's own skin matrix
        float rot[9] = {0, 0, 0, 0, 0, 0, 0, 0, 0};
        float total = 0.0f;
        for (int slot = 0; slot < 4; ++slot) {
            if (bound.weight[slot] <= 0.0f) continue;
            const Mat34& matrix = state.skin[bound.bone[slot]];
            for (int row = 0; row < 3; ++row) {
                for (int col = 0; col < 3; ++col) rot[row * 3 + col] += matrix.cell[row * 4 + col] * bound.weight[slot];
            }
            total += bound.weight[slot];
        }
        if (total <= 1e-6f) continue;
        for (float& value : rot) value /= total;
        const float determinant = rot[0] * (rot[4] * rot[8] - rot[5] * rot[7]) - rot[1] * (rot[3] * rot[8] - rot[5] * rot[6]) + rot[2] * (rot[3] * rot[7] - rot[4] * rot[6]);
        if (std::fabs(determinant) < 1e-4f) continue;
        const float inverse = 1.0f / determinant;
        const Vec3 local{
            ((rot[4] * rot[8] - rot[5] * rot[7]) * delta.valX + (rot[2] * rot[7] - rot[1] * rot[8]) * delta.valY + (rot[1] * rot[5] - rot[2] * rot[4]) * delta.valZ) * inverse,
            ((rot[5] * rot[6] - rot[3] * rot[8]) * delta.valX + (rot[0] * rot[8] - rot[2] * rot[6]) * delta.valY + (rot[2] * rot[3] - rot[0] * rot[5]) * delta.valZ) * inverse,
            ((rot[3] * rot[7] - rot[4] * rot[6]) * delta.valX + (rot[1] * rot[6] - rot[0] * rot[7]) * delta.valY + (rot[0] * rot[4] - rot[1] * rot[3]) * delta.valZ) * inverse};
        const size_t slotAt = static_cast<size_t>(bound.vertex) * 3u;
        if (slotAt + 2u >= offsets.size()) continue;
        offsets[slotAt] += local.valX;
        offsets[slotAt + 1u] += local.valY;
        offsets[slotAt + 2u] += local.valZ;
    }
}

}  // namespace u2r_cloth
