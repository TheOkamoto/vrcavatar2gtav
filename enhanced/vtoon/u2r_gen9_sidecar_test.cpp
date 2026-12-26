// Offline test of u2r_gen9_sidecar.hpp: the format round-trips, every truncation and a flipped byte are refused, inconsistent counts, repeated keys and
// out-of-range ids are refused, and a huge mesh count in a tiny file does not allocate. (Standalone: tools/handoff/enhanced/sidecar_test.bat.)
#include <cstdio>
#include <string>
#include <vector>

#include "u2r_gen9_sidecar.hpp"

namespace {
using namespace u2r_gen9;
int failures = 0;
void Expect(bool condition, const char* what) {
    if (!condition) {
        std::printf("FAIL %s\n", what);
        ++failures;
    }
}
Mesh MakeMesh(uint32_t indices, uint32_t stride, uint32_t vertices, uint32_t seed) {
    Mesh mesh;
    mesh.indices = indices;
    mesh.stride = stride;
    mesh.vertexCount = vertices;
    mesh.bytes = vertices * stride;
    for (uint32_t vertex = 0; vertex < vertices; ++vertex) mesh.vertexIds.push_back(vertex % 7 == 0 ? -1 : int32_t(vertex * 3 + seed));
    for (uint32_t at = 0; at < mesh.bytes; ++at) mesh.original.push_back(uint8_t(at * 31u + seed));
    return mesh;
}
void Patch32(std::vector<uint8_t>& file, size_t at, uint32_t value) {  // change a field and fix the CRC, to reach the checks behind it
    for (int shift = 0; shift < 32; shift += 8) file[at + shift / 8] = uint8_t(value >> shift);
    const uint32_t crc = Crc32(file.data(), file.size() - 4);
    for (int shift = 0; shift < 32; shift += 8) file[file.size() - 4 + shift / 8] = uint8_t(crc >> shift);
}
}  // namespace

int main(int argc, char** argv) {
    if (argc > 2 && std::string(argv[1]) == "--inspect") {  // the cross-language check: print what the C++ reader sees in a file the Python writer made
        FILE* input = nullptr;
        if (fopen_s(&input, argv[2], "rb") != 0 || !input) return 3;
        std::vector<uint8_t> data;
        for (int byte; (byte = std::fgetc(input)) != EOF;) data.push_back(static_cast<uint8_t>(byte));
        std::fclose(input);
        Sidecar parsed;
        std::string why;
        if (!Parse(data.data(), data.size(), parsed, why)) {
            std::printf("refused: %s\n", why.c_str());
            return 4;
        }
        std::printf("meshes=%zu\n", parsed.meshes.size());
        for (const Mesh& mesh : parsed.meshes) {
            long long idsum = 0;
            for (int32_t id : mesh.vertexIds) idsum += id;
            std::printf("mesh %u %u %u %u idsum=%lld crc=%08X\n", mesh.indices, mesh.stride, mesh.bytes, mesh.vertexCount, idsum, Crc32(mesh.original.data(), mesh.original.size()));
        }
        return 0;
    }
    Sidecar sidecar;
    sidecar.meshes = {MakeMesh(57999, 72, 40, 1), MakeMesh(6870, 72, 11, 2), MakeMesh(12000, 64, 25, 3)};
    const std::vector<uint8_t> file = Write(sidecar);

    Sidecar back;
    std::string error;
    Expect(Parse(file.data(), file.size(), back, error) && error.empty(), "a good file parses");
    Expect(back.meshes.size() == 3, "three meshes");
    bool same = back.meshes.size() == 3;
    for (size_t index = 0; same && index < 3; ++index)
        same = back.meshes[index].indices == sidecar.meshes[index].indices && back.meshes[index].vertexIds == sidecar.meshes[index].vertexIds &&
               back.meshes[index].original == sidecar.meshes[index].original;
    Expect(same, "the round trip keeps every field");
    Expect(back.Find(6870, 72, 11 * 72) && !back.Find(6870, 64, 11 * 72) && !back.Find(1, 72, 72), "lookup by (indices, stride, bytes)");

    for (size_t cut = 0; cut < file.size(); ++cut) {
        Sidecar partial;
        if (Parse(file.data(), cut, partial, error)) {
            Expect(false, "a truncated file must be refused");
            break;
        }
        Expect(partial.meshes.empty(), "a refused file leaves nothing behind");
    }
    for (size_t at : {size_t(5), file.size() / 2, file.size() - 9}) {
        auto damaged = file;
        damaged[at] ^= 0x01u;
        Sidecar broken;
        Expect(!Parse(damaged.data(), damaged.size(), broken, error) && error == "crc mismatch", "a flipped byte is caught by the crc");
    }
    {
        Sidecar again;
        Expect(!Parse(file.data(), file.size(), again, error, 30) && error == "vertex id out of range", "an id at or above the morph vertex count is refused");
        Expect(Parse(file.data(), file.size(), again, error, 1000), "the same file against a large enough morph set is accepted");
        Expect(!Parse(file.data(), file.size(), again, error, 0) && error == "vertex id out of range", "a morph set without vertices (limit 0) allows no id but -1");
    }
    {
        auto lying = file;  // first mesh: bytes field (header 16 + indices 4 + stride 4 = offset 24)
        Patch32(lying, 24, 72 * 40 + 1);
        Sidecar broken;
        Expect(!Parse(lying.data(), lying.size(), broken, error) && error == "bytes do not match vertex count and stride", "bytes must equal vertices * stride");
        auto stride = file;
        Patch32(stride, 20, 68);
        Expect(!Parse(stride.data(), stride.size(), broken, error) && error == "unknown vertex stride", "only 64 and 72 byte vertices");
        auto many = file;
        Patch32(many, 8, 0x7FFFFFFFu);
        Expect(!Parse(many.data(), many.size(), broken, error) && error == "too many meshes", "a huge mesh count in a tiny file");
        auto version = file;
        Patch32(version, 4, 2);
        Expect(!Parse(version.data(), version.size(), broken, error) && error == "unsupported version", "an unknown version");
        auto trailing = file;
        trailing.insert(trailing.end() - 4, {0, 0, 0, 0});
        Patch32(trailing, 8, 3);  // rewrite the crc over the longer body
        Expect(!Parse(trailing.data(), trailing.size(), broken, error) && error == "bytes left after the last mesh", "extra bytes after the last mesh");
    }
    {
        Sidecar twin;
        twin.meshes = {MakeMesh(100, 72, 5, 1), MakeMesh(100, 72, 5, 2)};
        const auto repeated = Write(twin);
        Sidecar broken;
        Expect(!Parse(repeated.data(), repeated.size(), broken, error) && error == "mesh key repeated", "the key of a mesh is unique");
    }
    {
        // the crc is the one of Python's zlib.crc32: "123456789" -> 0xCBF43926
        const uint8_t sample[] = {'1', '2', '3', '4', '5', '6', '7', '8', '9'};
        Expect(Crc32(sample, sizeof(sample)) == 0xCBF43926u, "crc32 matches the zlib value");
    }
    std::printf("%s (%d failures)\n", failures ? "FAILED" : "OK: sidecar format", failures);
    return failures ? 2 : 0;
}
