// Draw filter tables (index counts and per-mesh geometries) with O(1) open-addressed lookup.
// Included inside namespace vtoon_live after Stats.
inline constexpr UINT kMaxCounts = 256u;
inline constexpr UINT kCountTableMask = 511u;
inline constexpr UINT kMaxGeometries = 1024u;
inline constexpr UINT kGeometryTableMask = 2047u;
static_assert(kMaxCounts * 2u <= kCountTableMask + 1u && ((kCountTableMask + 1u) & kCountTableMask) == 0u);
static_assert(kMaxGeometries * 2u <= kGeometryTableMask + 1u && ((kGeometryTableMask + 1u) & kGeometryTableMask) == 0u);

// Strict per-package geometry match, in addition to shader, MRT and atlas checks.
struct Geometry {
    UINT indices{}, stride{}, bytes{};
};

inline UINT counts[kMaxCounts]{};
inline UINT countSize{};
inline UINT countTable[kCountTableMask + 1u]{};
inline UINT countTableBuilt{};
inline Geometry geometry[kMaxGeometries]{};
inline UINT geometryCount{};
inline Geometry geometryTable[kGeometryTableMask + 1u]{};
inline UINT geometryTableBuilt{};

inline UINT HashCount(UINT value) {
    return ((value * 2654435761u) >> 23) & kCountTableMask;
}

inline UINT HashGeometry(UINT indices, UINT stride, UINT bytes) {
    UINT mixed = (indices * 2654435761u) ^ (bytes * 2246822519u) ^ (stride * 3266489917u);
    mixed ^= mixed >> 16;
    return mixed & kGeometryTableMask;
}

inline void ResetFilterTables() {
    countSize = 0u;
    countTableBuilt = 0u;
    geometryCount = 0u;
    geometryTableBuilt = 0u;
    std::memset(counts, 0, sizeof(counts));
    std::memset(countTable, 0, sizeof(countTable));
    std::memset(geometry, 0, sizeof(geometry));
    std::memset(geometryTable, 0, sizeof(geometryTable));
}

// Build read-only hash tables once after reading VToonTrace.txt, before any D3D12 hooks are attached.
inline void BuildFilterTables() {
    std::memset(countTable, 0, sizeof(countTable));
    const UINT cappedCounts = (std::min)(countSize, kMaxCounts);
    for (UINT idx = 0u; idx < cappedCounts; ++idx) {
        const UINT value = counts[idx];
        if (!value) continue;
        UINT slot = HashCount(value);
        while (countTable[slot] && countTable[slot] != value) slot = (slot + 1u) & kCountTableMask;
        countTable[slot] = value;
    }
    countTableBuilt = cappedCounts;
    std::memset(geometryTable, 0, sizeof(geometryTable));
    const UINT cappedGeometries = (std::min)(geometryCount, kMaxGeometries);
    for (UINT idx = 0u; idx < cappedGeometries; ++idx) {
        const auto& mesh = geometry[idx];
        if (!mesh.indices) continue;
        UINT slot = HashGeometry(mesh.indices, mesh.stride, mesh.bytes);
        while (geometryTable[slot].indices &&
               (geometryTable[slot].indices != mesh.indices ||
                geometryTable[slot].stride != mesh.stride ||
                geometryTable[slot].bytes != mesh.bytes)) {
            slot = (slot + 1u) & kGeometryTableMask;
        }
        geometryTable[slot] = mesh;
    }
    geometryTableBuilt = cappedGeometries;
}

inline bool HasCount(UINT indices) {
    if (!indices) return false;
    if (countTableBuilt == countSize && countTableBuilt > 0u) {
        for (UINT slot = HashCount(indices);; slot = (slot + 1u) & kCountTableMask) {
            const UINT entry = countTable[slot];
            if (!entry) return false;
            if (entry == indices) return true;
        }
    }
    for (UINT idx = 0u; idx < countSize; ++idx) {
        if (counts[idx] == indices) return true;
    }
    return false;
}

inline bool MatchesMesh(const Stats& draw, UINT indices) {
    if (!indices) return false;
    if (geometryTableBuilt == geometryCount && geometryTableBuilt > 0u) {
        for (UINT slot = HashGeometry(indices, draw.stride, draw.bytes);; slot = (slot + 1u) & kGeometryTableMask) {
            const auto& entry = geometryTable[slot];
            if (!entry.indices) return false;
            if (entry.indices == indices && entry.stride == draw.stride && entry.bytes == draw.bytes) return true;
        }
    }
    for (UINT idx = 0u; idx < geometryCount; ++idx) {
        const auto& mesh = geometry[idx];
        if (indices == mesh.indices && draw.stride == mesh.stride && draw.bytes == mesh.bytes) return true;
    }
    return false;
}
