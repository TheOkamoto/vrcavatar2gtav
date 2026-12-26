"""u2r_gen9_vertices.bin: what the M2 needs from the converted avatar and cannot read from the game (its vertex pool is video memory without CPU access).

The format is the one enhanced/vtoon/u2r_gen9_sidecar.hpp reads (see its head); this module writes it for the conversion and reads it back for the tests.
  header   b"U2GV", uint32 version = 1, uint32 mesh count, uint32 reserved = 0
  per mesh uint32 indices, stride, bytes, vertex count, int32 vertex ids (-1: the vertex belongs to no shape), then the ORIGINAL vertex bytes (before any pose
           was baked into them)
  trailer  uint32 crc32 (zlib) of everything before it
All little endian. The key (indices, stride, bytes) names a mesh of the game's geometry table and is unique in a file.
"""

from __future__ import annotations

from dataclasses import dataclass
import struct
from typing import Iterable, List, Optional, Sequence
import zlib

MAGIC = b"U2GV"
VERSION = 1
MAX_MESHES = 4096
MAX_VERTICES = 1 << 22
STRIDES = (64, 72)


@dataclass
class SidecarMesh:
    indices: int
    stride: int
    vertex_ids: Sequence[int]
    original: bytes

    @property
    def vertex_count(self) -> int:
        return len(self.vertex_ids)

    @property
    def key(self):
        return (self.indices, self.stride, len(self.original))


def _check(mesh: SidecarMesh) -> None:
    if mesh.stride not in STRIDES:
        raise ValueError(f"vertex stride {mesh.stride} is neither 64 nor 72")
    if not 0 < mesh.vertex_count <= MAX_VERTICES:
        raise ValueError(f"vertex count {mesh.vertex_count} out of range")
    if len(mesh.original) != mesh.vertex_count * mesh.stride:
        raise ValueError("the original bytes are not vertex count * stride")
    if min(mesh.vertex_ids) < -1:
        raise ValueError("a vertex id below -1")


def pack(meshes: Iterable[SidecarMesh]) -> bytes:
    meshes = list(meshes)
    if len(meshes) > MAX_MESHES:
        raise ValueError("too many meshes")
    keys = [mesh.key for mesh in meshes]
    if len(set(keys)) != len(keys):
        raise ValueError("two meshes share the key (indices, stride, bytes): the game could not tell them apart")
    out = bytearray(MAGIC + struct.pack("<III", VERSION, len(meshes), 0))
    for mesh in meshes:
        _check(mesh)
        out += struct.pack("<IIII", mesh.indices, mesh.stride, len(mesh.original), mesh.vertex_count)
        out += struct.pack(f"<{mesh.vertex_count}i", *mesh.vertex_ids)
        out += mesh.original
    out += struct.pack("<I", zlib.crc32(bytes(out)) & 0xFFFFFFFF)
    return bytes(out)


def unpack(data: bytes, id_limit: Optional[int] = None) -> List[SidecarMesh]:
    """The reader of the tests: refuses what the C++ reader refuses. `id_limit` None: no limit; 0 (a morph set without vertices): no id but -1 is allowed."""
    if len(data) < 20 or data[:4] != MAGIC:
        raise ValueError("bad magic or too short")
    if struct.unpack_from("<I", data, len(data) - 4)[0] != zlib.crc32(data[:-4]) & 0xFFFFFFFF:
        raise ValueError("crc mismatch")
    version, count, _reserved = struct.unpack_from("<III", data, 4)
    if version != VERSION or count > MAX_MESHES:
        raise ValueError("unsupported version or too many meshes")
    cursor, end, meshes = 16, len(data) - 4, []
    for _ in range(count):
        if end - cursor < 16:
            raise ValueError("truncated mesh header")
        indices, stride, size, vertices = struct.unpack_from("<IIII", data, cursor)
        cursor += 16
        if stride not in STRIDES or not 0 < vertices <= MAX_VERTICES or vertices * stride != size:
            raise ValueError("inconsistent mesh header")
        if end - cursor < vertices * 4 + size:
            raise ValueError("truncated mesh data")
        ids = struct.unpack_from(f"<{vertices}i", data, cursor)
        cursor += vertices * 4
        if min(ids) < -1 or (id_limit is not None and max(ids) >= id_limit):
            raise ValueError("vertex id out of range")
        meshes.append(SidecarMesh(indices, stride, ids, data[cursor:cursor + size]))
        cursor += size
    if cursor != end:
        raise ValueError("bytes left after the last mesh")
    if len({mesh.key for mesh in meshes}) != len(meshes):
        raise ValueError("mesh key repeated")
    return meshes
