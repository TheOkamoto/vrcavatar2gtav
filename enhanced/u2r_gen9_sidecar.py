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


KEYS_NAME = "mesh_keys.txt"  # <package>/5_rpf_package/mesh_keys.txt: `indices stride bytes` of every mesh of every drawable the conversion made (any avatar, with or without Animator)


def parse_key_rows(text: str) -> set:
    """{(indices, stride, bytes)} from rows of three whole numbers; anything else is ignored (a note, a blank line)."""
    keys = set()
    for line in text.splitlines():
        tokens = line.split()
        if len(tokens) == 3 and all(token.isdigit() for token in tokens):
            keys.add(tuple(int(token) for token in tokens))
    return keys


def filter_keys(text: str) -> set:
    """The geometry rows of a VToonTrace.txt (index counts, the trace mode, then `indices stride bytes` rows): what an avatar converted before mesh_keys.txt existed still tells."""
    tokens = text.split()
    position = 0
    while position < len(tokens) and tokens[position].isdigit():
        position += 1
    rest = tokens[position + 1:]
    if len(rest) % 3 or not all(token.isdigit() for token in rest):
        return set()
    return {tuple(int(token) for token in rest[start:start + 3]) for start in range(0, len(rest), 3)}


def package_keys(folder) -> set:
    """The mesh keys a package folder (`<avatar>/5_rpf_package/...`) tells, with or without a sidecar: its mesh_keys.txt and the rows of its draw filter."""
    from pathlib import Path
    keys = set()
    for name, read in ((KEYS_NAME, parse_key_rows), ("VToonTrace.txt", filter_keys)):
        try:
            keys.update(read((Path(folder) / "5_rpf_package" / name).read_text(encoding="utf-8-sig")))
        except (OSError, ValueError):
            pass
    return keys


def read_keys(data: bytes) -> set:
    """{(indices, stride, bytes)} of the meshes of a sidecar, from the headers only (the vertex ids and the original bytes are skipped, not materialised): what another avatar
    needs to know. The checksum is not computed here; a file that is cut short or inconsistent raises ValueError, as `unpack` does."""
    if len(data) < 20 or data[:4] != MAGIC:
        raise ValueError("bad magic or too short")
    version, count, _reserved = struct.unpack_from("<III", data, 4)
    if version != VERSION or count > MAX_MESHES:
        raise ValueError("unsupported version or too many meshes")
    cursor, end, keys = 16, len(data) - 4, set()
    for _ in range(count):
        if end - cursor < 16:
            raise ValueError("truncated mesh header")
        indices, stride, size, vertices = struct.unpack_from("<IIII", data, cursor)
        cursor += 16
        if stride not in STRIDES or not 0 < vertices <= MAX_VERTICES or vertices * stride != size:
            raise ValueError("inconsistent mesh header")
        if end - cursor < vertices * 4 + size:
            raise ValueError("truncated mesh data")
        cursor += vertices * 4 + size
        keys.add((indices, stride, size))
    return keys
