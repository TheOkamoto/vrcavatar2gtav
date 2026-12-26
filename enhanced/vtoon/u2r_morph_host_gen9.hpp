#pragma once
// The Legacy's morph logic (u2r_morph_runtime.hpp) without Direct3D 11, for the Enhanced: it keeps, per avatar mesh, the bytes the game's vertex pool holds, and
// when the shape values (or the cloth, or the clock of a looping part) change it works out WHICH runs of vertices must be rewritten and with WHAT bytes. Nothing
// here touches the GPU: the caller copies the runs into the pool (a GPU copy, the pool has no CPU access). The maths are the Legacy's own functions (Factors,
// Changed, Offsets, U2RHiddenVertices, U2RBindLoops, U2RMovedRuns, U2RLoopPose, U2RLoopMovePoint; the private ones through the friend struct the conversion
// already uses) and Compose mirrors U2RMorphRuntime::Compose line by line, so the result is the Legacy's result.
// Rules kept from the Legacy (research/paridade_legacy_enhanced_rc3.md 8c): recompute only when the weights change (Changed); while the weights stand still
// only the runs that a cloth or a looping part moves are composed and compared (UploadMovedRuns); only the ACTIVE ped receives the weights of the animator;
// a run is written only when its bytes differ from what the pool holds; hidden vertices are NaN (reversible); the geometry is never removed.
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <limits>
#include <string>
#include <vector>

#include "../../scripts/vtoon_asi/u2r/u2r_animator_runtime.hpp"
#include "u2r_gen9_sidecar.hpp"

namespace gtav_vtoon {
// Named like the friend declared in the Legacy classes (u2r_morph_runtime.hpp, u2r_animator_runtime.hpp). One definition per program.
struct U2RStartupPose {
    static std::vector<float> Factors(const U2RMorphSet& set, const U2RShapeValues& values) { return U2RMorphRuntime::Factors(set, values); }
    static bool Changed(const std::vector<float>& before, const std::vector<float>& after) { return U2RMorphRuntime::Changed(before, after); }
    static std::vector<float> Offsets(const U2RMorphSet& set, const std::vector<float>& factors) { return U2RMorphRuntime::Offsets(set, factors); }
};
}  // namespace gtav_vtoon

namespace u2r_morph_gen9 {

struct Run {
    uint32_t first{}, count{};  // buffer vertices of the mesh
    size_t at{};                // where the bytes of this run start in Update::bytes
};
struct Update {
    size_t mesh{};               // index in the sidecar
    std::vector<Run> runs;       // what the pool must be given
    std::vector<uint8_t> bytes;  // the new bytes of all the runs, one after another: run r is bytes[r.at, r.at + r.count * stride)
};
struct Frame {
    double seconds = 0.0;     // the clock of the looping parts
    bool clothMoved = false;  // the cloth simulation produced a new result
    bool active = true;       // this avatar is the one the animator drives (the others keep their weights and only loop and drape)
};

constexpr uint32_t kRunGap = 16;  // two changed runs closer than this many vertices are written as one

// the same lines as U2RMorphRuntime::Compose, for the vertices [first, first + count) of the mesh; `out` holds count * stride bytes
inline void ComposeRange(const u2r_gen9::Mesh& mesh, const std::vector<float>& moved, const std::vector<char>& hidden, const std::vector<float>* cloth, uint32_t first,
                         uint32_t count, uint8_t* out) {
    std::memcpy(out, mesh.original.data() + size_t(first) * mesh.stride, size_t(count) * mesh.stride);
    const float gone = U2RHiddenCoord();
    const float* draped = cloth && cloth->size() == moved.size() ? cloth->data() : nullptr;
    for (uint32_t vertex = first; vertex < first + count; ++vertex) {
        const int32_t vertexId = mesh.vertexIds[vertex];
        if (vertexId < 0) continue;
        uint8_t* place = out + size_t(vertex - first) * mesh.stride;
        float xyz[3];
        std::memcpy(xyz, place, sizeof(xyz));
        for (size_t axis = 0; axis < 3u; ++axis) {
            const size_t slot = static_cast<size_t>(vertexId) * 3u + axis;
            const float offset = moved[slot] + (draped ? draped[slot] : 0.0f);
            xyz[axis] = hidden[static_cast<size_t>(vertexId)] ? gone : xyz[axis] + offset;
        }
        std::memcpy(place, xyz, sizeof(xyz));
    }
}

// U2RMorphRuntime::ComposeLoops: every looping part moves the vertices bound to it, unless the vertex is hidden.
// `loops` must be sorted by vertex (SortLoops; stable, so the bindings of one vertex keep the order the Legacy applies them in): only the bindings inside
// [first, first + count) are visited, found by binary search, so a frame with many small runs does not walk every binding once per run.
inline void SortLoops(std::vector<gtav_vtoon::U2RLoopBinding>& loops) {
    std::stable_sort(loops.begin(), loops.end(), [](const gtav_vtoon::U2RLoopBinding& left, const gtav_vtoon::U2RLoopBinding& right) { return left.vertex < right.vertex; });
}
inline void ApplyLoops(const u2r_gen9::Mesh& mesh, const std::vector<gtav_vtoon::U2RLoopBinding>& loops, const std::vector<float>& poses, const std::vector<char>& hidden,
                       uint32_t first, uint32_t count, uint8_t* out) {
    auto from = std::lower_bound(loops.begin(), loops.end(), first, [](const gtav_vtoon::U2RLoopBinding& bound, uint32_t vertex) { return bound.vertex < vertex; });
    for (; from != loops.end() && from->vertex < first + count; ++from) {
        const gtav_vtoon::U2RLoopBinding& bound = *from;
        if (hidden[static_cast<size_t>(mesh.vertexIds[bound.vertex])]) continue;
        uint8_t* place = out + size_t(bound.vertex - first) * mesh.stride;
        float xyz[3];
        std::memcpy(xyz, place, sizeof(xyz));
        gtav_vtoon::U2RLoopMovePoint(&poses[bound.track * 7u], bound.weight, xyz);
        std::memcpy(place, xyz, sizeof(xyz));
    }
}

// the whole mesh the slow way (the Legacy's Upload): what the fast path must always agree with
inline std::vector<uint8_t> Compose(const u2r_gen9::Mesh& mesh, const std::vector<float>& moved, const std::vector<char>& hidden, const std::vector<float>* cloth,
                                    const std::vector<gtav_vtoon::U2RLoopBinding>* loops = nullptr, const std::vector<float>* poses = nullptr) {
    std::vector<uint8_t> bytes(mesh.bytes);
    ComposeRange(mesh, moved, hidden, cloth, 0u, mesh.vertexCount, bytes.data());
    if (loops && poses) ApplyLoops(mesh, *loops, *poses, hidden, 0u, mesh.vertexCount, bytes.data());
    return bytes;
}

class Host {
public:
    // `set` and `sidecar` must outlive the host. Every mesh starts as the original bytes (what the converted avatar holds in the pool).
    Host(const gtav_vtoon::U2RMorphSet& set, const u2r_gen9::Sidecar& sidecar) : set_(set), sidecar_(sidecar) {
        for (const u2r_gen9::Mesh& mesh : sidecar.meshes) {
            applied_.push_back(mesh.original);
            resync_.push_back(0);
            loops_.push_back(gtav_vtoon::U2RBindLoops(set.loops, mesh.vertexIds, set.vertexCount));
            SortLoops(loops_.back());  // after U2RMovedRuns would also do: it only looks at which vertices are bound
            runs_.push_back(gtav_vtoon::U2RMovedRuns(mesh.vertexIds, set.cloth, loops_.back()));
            animated_ = animated_ || !loops_.back().empty();
        }
    }

    // New shape values (when this avatar is the active one), the clock and, when the cloth simulation produced a new result, its offsets per avatar vertex (3
    // floats each). Returns what must be written. With the weights unchanged, no new cloth and no looping part it returns nothing and costs a loop over the shapes.
    std::vector<Update> Evaluate(const gtav_vtoon::U2RShapeValues& values, const std::vector<float>* cloth, const Frame& frame) {
        const gtav_vtoon::U2RShapeValues none;
        const auto factors = gtav_vtoon::U2RStartupPose::Factors(set_, frame.active ? values : none);
        const bool weights = !have_ || (frame.active && gtav_vtoon::U2RStartupPose::Changed(factors_, factors));
        if (!weights && !frame.clothMoved && !animated_ && !anyResync_) return {};
        if (weights) {
            factors_ = factors;
            moved_ = gtav_vtoon::U2RStartupPose::Offsets(set_, factors);
            hidden_ = U2RHiddenVertices(set_, factors);  // a free function of the Legacy header, in the global namespace
            have_ = true;
            ++version_;
        }
        if (animated_) {
            poses_.resize(set_.loops.size() * 7u);
            for (size_t track = 0; track < set_.loops.size(); ++track) gtav_vtoon::U2RLoopPose(set_.loops[track], frame.seconds, &poses_[track * 7u]);
        }
        std::vector<Update> updates;
        std::vector<uint8_t> slice;
        for (size_t index = 0; index < sidecar_.meshes.size(); ++index) {
            const u2r_gen9::Mesh& mesh = sidecar_.meshes[index];
            Update update;
            update.mesh = index;
            auto compare = [&](uint32_t first, uint32_t count) {
                slice.resize(size_t(count) * mesh.stride);
                ComposeRange(mesh, moved_, hidden_, cloth, first, count, slice.data());
                ApplyLoops(mesh, loops_[index], poses_, hidden_, first, count, slice.data());
                Diff(index, first, count, slice, update);
            };
            if (resync_[index] == 2) {
                resync_[index] = 0;
                slice.resize(size_t(mesh.vertexCount) * mesh.stride);
                ComposeRange(mesh, moved_, hidden_, cloth, 0u, mesh.vertexCount, slice.data());
                ApplyLoops(mesh, loops_[index], poses_, hidden_, 0u, mesh.vertexCount, slice.data());
                if (mesh.vertexCount > 0u) {
                    update.runs.push_back({0u, mesh.vertexCount, 0u});
                    update.bytes = slice;
                }
                applied_[index] = slice;
            } else if (weights || resync_[index]) {
                resync_[index] = 0;
                compare(0u, mesh.vertexCount);
            } else {
                for (const auto& run : runs_[index]) compare(static_cast<uint32_t>(run.first), static_cast<uint32_t>(run.second - run.first));
            }
            if (!update.runs.empty()) updates.push_back(std::move(update));
        }
        anyResync_ = false;
        return updates;
    }

    // The pool no longer holds what `applied_` says (the game streamed the mesh out and in again, or a write was lost): the next Evaluate compares the WHOLE mesh
    // against the bytes that are really there, which are the converted originals again, and writes everything that differs.
    void Invalidate(size_t mesh) {
        applied_[mesh] = sidecar_.meshes[mesh].original;
        resync_[mesh] = 1;
        anyResync_ = true;
    }
    // The pool holds unknown bytes (dropped updates after hitting the queue cap): rewrite the whole mesh unconditionally and refresh `applied_`.
    void ForceRewrite(size_t mesh) {
        resync_[mesh] = 2;
        anyResync_ = true;
    }

    const std::vector<uint8_t>& Applied(size_t mesh) const { return applied_[mesh]; }
    const std::vector<float>& Poses() const { return poses_; }
    const std::vector<float>& Moved() const { return moved_; }
    const std::vector<char>& Hidden() const { return hidden_; }
    const std::vector<float>& Factors() const { return factors_; }
    uint32_t Version() const { return version_; }  // counts the times the weights were recomputed
    const std::vector<gtav_vtoon::U2RLoopBinding>& Loops(size_t mesh) const { return loops_[mesh]; }
    bool Animated() const { return animated_; }

private:
    // the vertices of the slice whose bytes differ from the pool's become runs (gaps up to kRunGap merged), their new bytes go into the update and into `applied_`
    void Diff(size_t mesh, uint32_t first, uint32_t count, const std::vector<uint8_t>& slice, Update& update) {
        const uint32_t stride = sidecar_.meshes[mesh].stride;
        std::vector<uint8_t>& applied = applied_[mesh];
        const size_t before = update.runs.size();
        for (uint32_t offset = 0; offset < count; ++offset) {
            const uint32_t vertex = first + offset;
            if (!std::memcmp(&applied[size_t(vertex) * stride], &slice[size_t(offset) * stride], stride)) continue;
            if (update.runs.size() > before && vertex - (update.runs.back().first + update.runs.back().count) <= kRunGap)
                update.runs.back().count = vertex + 1 - update.runs.back().first;
            else
                update.runs.push_back({vertex, 1u, 0});
        }
        for (size_t at = before; at < update.runs.size(); ++at) {
            Run& run = update.runs[at];
            run.at = update.bytes.size();
            const uint8_t* source = &slice[size_t(run.first - first) * stride];
            update.bytes.insert(update.bytes.end(), source, source + size_t(run.count) * stride);
            std::memcpy(&applied[size_t(run.first) * stride], source, size_t(run.count) * stride);
        }
    }

    const gtav_vtoon::U2RMorphSet& set_;
    const u2r_gen9::Sidecar& sidecar_;
    std::vector<std::vector<uint8_t>> applied_;
    std::vector<std::vector<gtav_vtoon::U2RLoopBinding>> loops_;
    std::vector<std::vector<std::pair<size_t, size_t>>> runs_;
    std::vector<float> factors_, moved_, poses_;
    std::vector<char> hidden_;
    std::vector<char> resync_;
    bool have_ = false, animated_ = false, anyResync_ = false;
    uint32_t version_ = 0;
};
}  // namespace u2r_morph_gen9
