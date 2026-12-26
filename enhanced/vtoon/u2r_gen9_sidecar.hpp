#pragma once
// u2r_gen9_vertices.bin: what the M2 needs from the converted avatar and cannot read from the game (the vertex pool is video memory without CPU access).
// Written by the conversion (enhanced/animator_gen9.py, builder environment), read once by the plugin off the game's threads.
//   header   char magic[4] = "U2GV"; uint32 version = 1; uint32 meshCount; uint32 reserved = 0
//   per mesh uint32 indices, stride, bytes, vertexCount (bytes == vertexCount * stride, stride 64 or 72)
//            int32  vertexIds[vertexCount]   id of the vertex in u2r_morph.bin, -1 when it belongs to no shape
//            uint8  original[bytes]          the vertex bytes as converted, BEFORE any pose was baked into them
//   trailer  uint32 crc32 (zlib polynomial, Python's zlib.crc32) of every byte before it
// All integers little endian. The key (indices, stride, bytes) names a mesh of the game's geometry table and is unique in a file.
#include <cstdint>
#include <cstring>
#include <string>
#include <vector>

namespace u2r_gen9 {

struct Mesh {
    uint32_t indices{}, stride{}, bytes{}, vertexCount{};
    std::vector<int32_t> vertexIds;
    std::vector<uint8_t> original;
};
struct Sidecar {
    std::vector<Mesh> meshes;
    const Mesh* Find(uint32_t indices, uint32_t stride, uint32_t bytes) const {
        for (const Mesh& mesh : meshes)
            if (mesh.indices == indices && mesh.stride == stride && mesh.bytes == bytes) return &mesh;
        return nullptr;
    }
};

constexpr uint32_t kVersion = 1, kMaxMeshes = 4096, kMaxVertices = 1u << 22;

inline uint32_t Crc32(const uint8_t* data, size_t size) {
    static uint32_t table[256];
    static bool ready = false;
    if (!ready) {
        for (uint32_t index = 0; index < 256; ++index) {
            uint32_t value = index;
            for (int bit = 0; bit < 8; ++bit) value = (value & 1u) ? (value >> 1) ^ 0xEDB88320u : value >> 1;
            table[index] = value;
        }
        ready = true;
    }
    uint32_t crc = 0xFFFFFFFFu;
    for (size_t at = 0; at < size; ++at) crc = table[(crc ^ data[at]) & 0xFFu] ^ (crc >> 8);
    return crc ^ 0xFFFFFFFFu;
}

namespace detail {
inline void Put(std::vector<uint8_t>& out, uint32_t value) {
    for (int shift = 0; shift < 32; shift += 8) out.push_back(static_cast<uint8_t>(value >> shift));
}
inline bool Get(const uint8_t* data, size_t size, size_t& at, uint32_t& value) {
    if (size < at || size - at < 4) return false;
    value = uint32_t(data[at]) | uint32_t(data[at + 1]) << 8 | uint32_t(data[at + 2]) << 16 | uint32_t(data[at + 3]) << 24;
    at += 4;
    return true;
}
}  // namespace detail

// What the converter writes (the tests use it; the Python writer must produce the same bytes).
inline std::vector<uint8_t> Write(const Sidecar& sidecar) {
    std::vector<uint8_t> out = {'U', '2', 'G', 'V'};
    detail::Put(out, kVersion);
    detail::Put(out, static_cast<uint32_t>(sidecar.meshes.size()));
    detail::Put(out, 0u);
    for (const Mesh& mesh : sidecar.meshes) {
        detail::Put(out, mesh.indices);
        detail::Put(out, mesh.stride);
        detail::Put(out, mesh.bytes);
        detail::Put(out, mesh.vertexCount);
        for (int32_t id : mesh.vertexIds) detail::Put(out, static_cast<uint32_t>(id));
        out.insert(out.end(), mesh.original.begin(), mesh.original.end());
    }
    detail::Put(out, Crc32(out.data(), out.size()));
    return out;
}

// Parses and validates; on any inconsistency returns false with a reason and leaves `out` empty. Never reads outside the buffer, never allocates from an
// unchecked count. `idLimit` (the vertex count of the avatar's morph set) is optional: when given, an id at or above it is refused. A limit of ZERO is a limit
// too (a morph set without vertices: only -1 is allowed); the default kNoIdLimit applies none.
inline constexpr uint32_t kNoIdLimit = 0xFFFFFFFFu;
inline bool Parse(const uint8_t* data, size_t size, Sidecar& out, std::string& error, uint32_t idLimit = kNoIdLimit) {
    out.meshes.clear();
    auto fail = [&](const char* reason) {
        out.meshes.clear();
        error = reason;
        return false;
    };
    if (!data || size < 20) return fail("file too short");
    if (std::memcmp(data, "U2GV", 4) != 0) return fail("bad magic");
    size_t at = size - 4;
    uint32_t stored = 0;
    detail::Get(data, size, at, stored);
    if (stored != Crc32(data, size - 4)) return fail("crc mismatch");
    at = 4;
    uint32_t version = 0, meshCount = 0, reserved = 0;
    detail::Get(data, size - 4, at, version);
    detail::Get(data, size - 4, at, meshCount);
    detail::Get(data, size - 4, at, reserved);
    if (version != kVersion) return fail("unsupported version");
    if (meshCount > kMaxMeshes) return fail("too many meshes");
    const size_t end = size - 4;
    for (uint32_t index = 0; index < meshCount; ++index) {
        Mesh mesh;
        if (!detail::Get(data, end, at, mesh.indices) || !detail::Get(data, end, at, mesh.stride) || !detail::Get(data, end, at, mesh.bytes) ||
            !detail::Get(data, end, at, mesh.vertexCount))
            return fail("truncated mesh header");
        if (mesh.stride != 64 && mesh.stride != 72) return fail("unknown vertex stride");
        if (mesh.vertexCount == 0 || mesh.vertexCount > kMaxVertices) return fail("vertex count out of range");
        if (uint64_t(mesh.vertexCount) * mesh.stride != mesh.bytes) return fail("bytes do not match vertex count and stride");
        const uint64_t need = uint64_t(mesh.vertexCount) * 4u + mesh.bytes;
        if (end - at < need) return fail("truncated mesh data");
        mesh.vertexIds.resize(mesh.vertexCount);
        for (uint32_t vertex = 0; vertex < mesh.vertexCount; ++vertex) {
            uint32_t raw = 0;
            detail::Get(data, end, at, raw);
            const int32_t id = static_cast<int32_t>(raw);
            if (id < -1 || (idLimit != kNoIdLimit && id >= 0 && uint32_t(id) >= idLimit)) return fail("vertex id out of range");
            mesh.vertexIds[vertex] = id;
        }
        mesh.original.assign(data + at, data + at + mesh.bytes);
        at += mesh.bytes;
        if (out.Find(mesh.indices, mesh.stride, mesh.bytes)) return fail("mesh key repeated");
        out.meshes.push_back(std::move(mesh));
    }
    if (at != end) return fail("bytes left after the last mesh");
    error.clear();
    return true;
}
}  // namespace u2r_gen9
