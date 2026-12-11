// u2r_cloth_harness.cpp
// Runs the plugin's cloth solver (u2r/u2r_cloth_sim.hpp) outside the game, for the regression suite and for offline
// previews: `u2r_cloth_harness <u2r_morph.bin> <motion.bin> <out.bin>`.
//
// motion.bin: u32 frames, u32 bones, u32 tag[bones], f32 seconds_per_frame; per frame f32 ped[12], f32 bone[bones][12]
//             (row major 3x4, ped space, ped in world space).
// out.bin:    u32 sheets, u32 vertices, u32 particles[sheets]; per frame, per sheet f32 now[particles][3] and
//             skinned[particles][3], then f32 offsets[vertices][3] (bind space).

#if defined(_WIN32)
#include <windows.h>  // the plugin includes it first: its macros (near, far, min, max) must not break the solver
#endif
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <iterator>
#include <string>
#include <vector>

#include "u2r/u2r_cloth_lane.hpp"
#include "u2r/u2r_cloth_sim.hpp"
#include "u2r/u2r_loop_motion.hpp"

static std::string ReadFile(const char* path) {
    std::ifstream file(path, std::ios::binary);
    return std::string((std::istreambuf_iterator<char>(file)), std::istreambuf_iterator<char>());
}

struct Cursor {
    const std::string& bytes;
    size_t offset = 0;
    bool Read(void* target, size_t count) {
        if (offset > bytes.size() || count > bytes.size() - offset) return false;
        if (count) std::memcpy(target, bytes.data() + offset, count);
        offset += count;
        return true;
    }
};

// `u2r_cloth_harness stretch <flags>`: one flag per buffer vertex (1 a cloth moves it, 0 still, - not the avatar's);
// prints the runs the plugin would rewrite every frame (joined across gaps of 2 here) and their count
static int PrintStretch(const char* flags) {
    std::vector<int32_t> vertexIds;
    std::vector<char> cloth;
    for (const char* flag = flags; *flag; ++flag) {
        vertexIds.push_back(*flag == '-' ? -1 : static_cast<int32_t>(cloth.size()));
        if (*flag != '-') cloth.push_back(*flag == '1' ? 1 : 0);
    }
    const auto runs = gtav_vtoon::U2RMovedRuns(vertexIds, cloth, {}, 2u);
    for (const auto& run : runs) std::printf("%zu-%zu ", run.first, run.second);
    std::printf("%zu\n", runs.size());
    return 0;
}

// `u2r_cloth_harness lane <u2r_morph.bin> <motion.bin>`: the plugin's solver thread against solving here, frame by frame;
// then the first sheet switched off (nothing moves) and on again (it starts over from the pose)
static int CheckLane(const std::vector<u2r_cloth::Sheet>& sheets, uint32_t vertexCount, const std::vector<u2r_cloth::Mat34>& peds,
                     const std::vector<std::vector<std::vector<u2r_cloth::Mat34>>>& bones, float seconds) {
    u2r_cloth::Lane lane;
    std::vector<u2r_cloth::State> states(sheets.size());
    auto hand = [&](size_t frame, char off) {
        lane.Finish();
        u2r_cloth::Job& job = lane.Next();
        job.sheets = &sheets;
        job.bones = bones[frame];
        job.hidden.assign(sheets.size(), off);
        job.ped = peds[frame];
        job.seconds = seconds;
        job.vertexCount = vertexCount;
        lane.Start();
        lane.Finish();
    };
    bool same = !peds.empty();
    for (size_t frame = 0; frame < peds.size(); ++frame) {
        std::vector<float> here(static_cast<size_t>(vertexCount) * 3u, 0.0f);
        for (size_t index = 0; index < sheets.size(); ++index) {
            u2r_cloth::Advance(sheets[index], states[index], bones[frame][index].data(), peds[frame], seconds);
            u2r_cloth::AddOffsets(sheets[index], states[index], here);
        }
        hand(frame, 0);
        same = same && lane.Offsets() == here;
    }
    hand(peds.size() - 1u, 1);
    const bool off = lane.Offsets().empty();
    hand(peds.size() - 1u, 0);  // the first frame of a sheet is the pose itself: nothing to move
    bool fresh = !lane.Offsets().empty();
    for (float value : lane.Offsets()) fresh = fresh && value > -1e-5f && value < 1e-5f;
    std::vector<char> vertices(vertexCount, 0);
    bool hidden = !sheets.empty() && !u2r_cloth::SheetHidden(sheets[0], vertices);
    for (const u2r_cloth::Bound& bound : sheets[0].bound) vertices[bound.vertex] = 1;
    hidden = hidden && u2r_cloth::SheetHidden(sheets[0], vertices);
    std::printf("same=%d off=%d fresh=%d hidden=%d\n", same, off, fresh, hidden);
    return 0;
}

int main(int argc, char** argv) {
    if (argc == 3 && std::strcmp(argv[1], "stretch") == 0) return PrintStretch(argv[2]);
    const bool lane = argc == 4 && std::strcmp(argv[1], "lane") == 0;
    if (lane) ++argv;  // the two files follow the mode name
    else if (argc != 4) {
        std::fprintf(stderr, "usage: u2r_cloth_harness <u2r_morph.bin> <motion.bin> <out.bin>\n");
        return 2;
    }
    const std::string morph = ReadFile(argv[1]);
    Cursor head{morph};
    char magic[4] = {};
    uint32_t version = 0, vertexCount = 0, shapeCount = 0;
    if (!head.Read(magic, 4) || std::memcmp(magic, "U2RM", 4) != 0 || !head.Read(&version, 4) || !head.Read(&vertexCount, 4) ||
        !head.Read(&shapeCount, 4)) {
        std::fprintf(stderr, "not a U2RM file\n");
        return 1;
    }
    head.offset += static_cast<size_t>(vertexCount) * 12u;
    for (uint32_t shape = 0; shape < shapeCount; ++shape) {
        uint16_t nameLen = 0;
        float weight = 0;
        uint32_t entries = 0;
        if (!head.Read(&nameLen, 2)) return 1;
        head.offset += nameLen;
        if (!head.Read(&weight, 4) || !head.Read(&entries, 4)) return 1;
        head.offset += static_cast<size_t>(entries) * 16u;
    }
    std::vector<gtav_vtoon::U2RLoopTrack> loops;
    std::vector<u2r_cloth::Sheet> sheets;
    size_t cursor = head.offset;
    if (!gtav_vtoon::ParseU2RLoopTracks(morph, cursor, vertexCount, loops) ||
        !u2r_cloth::ParseSection(morph, cursor, vertexCount, sheets)) {
        std::fprintf(stderr, "bad loop or cloth section\n");
        return 1;
    }

    const std::string motion = ReadFile(argv[2]);
    Cursor in{motion};
    uint32_t frames = 0, boneCount = 0;
    float seconds = 0;
    if (!in.Read(&frames, 4) || !in.Read(&boneCount, 4) || boneCount > 4096) return 1;
    std::vector<uint32_t> tags(boneCount);
    if (!in.Read(tags.data(), boneCount * 4u) || !in.Read(&seconds, 4)) return 1;

    if (lane) {
        std::vector<u2r_cloth::Mat34> peds(frames), pose(boneCount);
        std::vector<std::vector<std::vector<u2r_cloth::Mat34>>> bones(frames);
        for (uint32_t frame = 0; frame < frames; ++frame) {
            if (!in.Read(peds[frame].cell, 48)) return 1;
            for (u2r_cloth::Mat34& bone : pose) {
                if (!in.Read(bone.cell, 48)) return 1;
            }
            for (const u2r_cloth::Sheet& sheet : sheets) {
                bones[frame].emplace_back(sheet.bones.size(), u2r_cloth::Mat34{});
                for (size_t bone = 0; bone < sheet.bones.size(); ++bone) {
                    size_t found = 0;
                    while (found < tags.size() && tags[found] != sheet.bones[bone].tag) ++found;
                    if (found == tags.size()) return 1;
                    bones[frame].back()[bone] = pose[found];
                }
            }
        }
        return CheckLane(sheets, vertexCount, peds, bones, seconds);
    }

    std::ofstream out(argv[3], std::ios::binary);
    auto put = [&out](const void* data, size_t count) { out.write(static_cast<const char*>(data), static_cast<std::streamsize>(count)); };
    const uint32_t sheetCount = static_cast<uint32_t>(sheets.size());
    put(&sheetCount, 4);
    put(&vertexCount, 4);
    for (const u2r_cloth::Sheet& sheet : sheets) {
        const uint32_t particles = static_cast<uint32_t>(sheet.particles.size());
        put(&particles, 4);
    }
    std::vector<u2r_cloth::State> states(sheets.size());
    std::vector<u2r_cloth::Mat34> pose(boneCount), bones;
    std::vector<float> offsets;
    double solving = 0.0;  // seconds in the solver itself, file writing apart
    for (uint32_t frame = 0; frame < frames; ++frame) {
        u2r_cloth::Mat34 ped;
        if (!in.Read(ped.cell, 48)) return 1;
        for (u2r_cloth::Mat34& bone : pose) {
            if (!in.Read(bone.cell, 48)) return 1;
        }
        offsets.assign(static_cast<size_t>(vertexCount) * 3u, 0.0f);
        for (size_t index = 0; index < sheets.size(); ++index) {
            const u2r_cloth::Sheet& sheet = sheets[index];
            bones.assign(sheet.bones.size(), u2r_cloth::Mat34{});
            for (size_t bone = 0; bone < sheet.bones.size(); ++bone) {
                size_t found = 0;
                while (found < tags.size() && tags[found] != sheet.bones[bone].tag) ++found;
                if (found == tags.size()) {
                    std::fprintf(stderr, "motion has no bone %u\n", sheet.bones[bone].tag);
                    return 1;
                }
                bones[bone] = pose[found];
            }
            const auto started = std::chrono::steady_clock::now();
            u2r_cloth::Advance(sheet, states[index], bones.data(), ped, seconds);
            u2r_cloth::AddOffsets(sheet, states[index], offsets);
            solving += std::chrono::duration<double>(std::chrono::steady_clock::now() - started).count();
            put(states[index].now.data(), states[index].now.size() * 12u);
            put(states[index].skinned.data(), states[index].skinned.size() * 12u);
        }
        put(offsets.data(), offsets.size() * 4u);
    }
    std::printf("solve_ms=%.3f\n", frames ? solving * 1000.0 / frames : 0.0);
    return out ? 0 : 1;
}
