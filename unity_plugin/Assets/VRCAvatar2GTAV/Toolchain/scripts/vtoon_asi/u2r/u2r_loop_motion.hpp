#pragma once
/*
 * u2r_loop_motion.hpp
 * =====================
 * Accessories that move by themselves. The builder (u2r_loop_motion.py) appends to u2r_morph.bin one track per
 * moving part: a looping list of rigid moves in game space and the vertices that follow them, with their weights.
 * Only the stretch of each vertex buffer that holds such vertices is rewritten every frame.
 */

#include <cmath>
#include <cstdint>
#include <cstring>
#include <string>
#include <utility>
#include <vector>

namespace gtav_vtoon {

struct U2RLoopTrack {
    float period = 0.0f;
    std::vector<float> samples;  // 7 per sample: quaternion x y z w, shift x y z
    std::vector<uint32_t> ids;
    std::vector<float> weights;
};

// Reads the "LOOP" section starting at `cursor` (left after it); a file without one simply has no tracks
inline bool ParseU2RLoopTracks(const std::string& bytes, size_t& cursor, uint32_t vertexCount, std::vector<U2RLoopTrack>& out) {
    auto read = [&](void* target, size_t count) {
        if (count > bytes.size() - cursor) return false;
        if (count) std::memcpy(target, bytes.data() + cursor, count);
        cursor += count;
        return true;
    };
    char magic[4] = {};
    uint32_t trackCount = 0u;
    if (cursor >= bytes.size()) return true;
    if (!read(magic, 4) || std::memcmp(magic, "LOOP", 4) != 0 || !read(&trackCount, 4) || trackCount > 4096u) return false;
    out.resize(trackCount);
    for (U2RLoopTrack& track : out) {
        uint32_t sampleCount = 0u, entries = 0u;
        if (!read(&track.period, 4) || !read(&sampleCount, 4) || sampleCount == 0u || sampleCount > 4096u) return false;
        track.samples.resize(static_cast<size_t>(sampleCount) * 7u);
        if (!read(track.samples.data(), track.samples.size() * 4u) || !read(&entries, 4) || entries > vertexCount) return false;
        track.ids.resize(entries);
        track.weights.resize(entries);
        if (!read(track.ids.data(), entries * 4u) || !read(track.weights.data(), entries * 4u)) return false;
        for (uint32_t vertexId : track.ids) {
            if (vertexId >= vertexCount) return false;
        }
        if (!(track.period > 0.0f)) return false;
    }
    return true;
}

struct U2RLoopBinding {
    uint32_t vertex;  // index in the vertex buffer
    uint32_t track;
    float weight;
};

// A vertex buffer repeats the same vertex id along UV and normal seams: every copy has to move, or the ones left
// behind stretch their triangles. `vertexIds` is the id of each buffer vertex (-1: not one of ours).
inline std::vector<U2RLoopBinding> U2RBindLoops(const std::vector<U2RLoopTrack>& tracks, const std::vector<int32_t>& vertexIds,
                                                uint32_t vertexCount) {
    std::vector<U2RLoopBinding> bound;
    if (tracks.empty()) return bound;
    std::vector<int32_t> first(vertexCount, -1), next(vertexIds.size(), -1);
    for (size_t vertex = vertexIds.size(); vertex-- > 0u;) {
        const int32_t vertexId = vertexIds[vertex];
        if (vertexId < 0) continue;
        next[vertex] = first[static_cast<size_t>(vertexId)];
        first[static_cast<size_t>(vertexId)] = static_cast<int32_t>(vertex);
    }
    for (size_t track = 0; track < tracks.size(); ++track) {
        for (size_t entry = 0; entry < tracks[track].ids.size(); ++entry) {
            for (int32_t vertex = first[tracks[track].ids[entry]]; vertex >= 0; vertex = next[static_cast<size_t>(vertex)]) {
                bound.push_back({static_cast<uint32_t>(vertex), static_cast<uint32_t>(track), tracks[track].weights[entry]});
            }
        }
    }
    return bound;
}

// Runs [first, past) of buffer vertices holding everything that moves by itself (looping parts and cloth): only these
// are rewritten every frame. Runs closer than `gap` vertices are joined; a buffer with nothing of the kind has none
inline std::vector<std::pair<size_t, size_t>> U2RMovedRuns(const std::vector<int32_t>& vertexIds, const std::vector<char>& cloth,
                                                         const std::vector<U2RLoopBinding>& loops, size_t gap = 16u) {
    std::vector<char> moves(vertexIds.size(), 0);
    for (size_t vertex = 0u; vertex < vertexIds.size(); ++vertex) {
        const int32_t vertexId = vertexIds[vertex];
        if (vertexId >= 0 && static_cast<size_t>(vertexId) < cloth.size() && cloth[static_cast<size_t>(vertexId)]) moves[vertex] = 1;
    }
    for (const U2RLoopBinding& bound : loops) moves[bound.vertex] = 1;
    std::vector<std::pair<size_t, size_t>> runs;
    for (size_t vertex = 0u; vertex < moves.size(); ++vertex) {
        if (!moves[vertex]) continue;
        if (!runs.empty() && vertex - runs.back().second <= gap) runs.back().second = vertex + 1u;
        else runs.push_back({vertex, vertex + 1u});
    }
    return runs;
}

// The move at `seconds`, blended between the two nearest samples (the last one blends back into the first)
inline void U2RLoopPose(const U2RLoopTrack& track, double seconds, float* pose) {
    const size_t count = track.samples.size() / 7u;
    const double place = std::fmod(seconds, static_cast<double>(track.period)) / track.period * static_cast<double>(count);
    const size_t first = static_cast<size_t>(place) % count;
    const size_t second = (first + 1u) % count;
    const float blend = static_cast<float>(place - std::floor(place));
    const float* from = &track.samples[first * 7u];
    const float* into = &track.samples[second * 7u];
    const float sign = from[0] * into[0] + from[1] * into[1] + from[2] * into[2] + from[3] * into[3] < 0.0f ? -1.0f : 1.0f;
    float norm = 0.0f;
    for (int part = 0; part < 4; ++part) {
        pose[part] = from[part] * (1.0f - blend) + into[part] * sign * blend;
        norm += pose[part] * pose[part];
    }
    norm = norm > 1e-12f ? 1.0f / std::sqrt(norm) : 0.0f;
    for (int part = 0; part < 4; ++part) pose[part] *= norm;
    for (int part = 4; part < 7; ++part) pose[part] = from[part] * (1.0f - blend) + into[part] * blend;
}

// xyz += weight * (R * xyz + shift - xyz)
inline void U2RLoopMovePoint(const float* pose, float weight, float* xyz) {
    const float cross[3] = {2.0f * (pose[1] * xyz[2] - pose[2] * xyz[1]),
                            2.0f * (pose[2] * xyz[0] - pose[0] * xyz[2]),
                            2.0f * (pose[0] * xyz[1] - pose[1] * xyz[0])};
    const float turned[3] = {xyz[0] + pose[3] * cross[0] + pose[1] * cross[2] - pose[2] * cross[1],
                             xyz[1] + pose[3] * cross[1] + pose[2] * cross[0] - pose[0] * cross[2],
                             xyz[2] + pose[3] * cross[2] + pose[0] * cross[1] - pose[1] * cross[0]};
    for (int axis = 0; axis < 3; ++axis) xyz[axis] += weight * (turned[axis] + pose[4 + axis] - xyz[axis]);
}

}  // namespace gtav_vtoon
