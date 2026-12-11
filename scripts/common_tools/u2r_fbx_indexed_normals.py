"""Blender 4.0's FBX importer drops normals stored per vertex with an index (`ByVertice` + `IndexToDirect`).

It only warns, and the mesh then gets normals computed from its faces: the artist's smooth shading (anime faces above
all) is lost and no longer matches Unity.  `install()` teaches the importer that one case.
"""

from __future__ import annotations

from typing import Any, Callable

import numpy


def _reading_indexed(importer: Any, original: Callable[..., Any]) -> Callable[..., Any]:
    def read(mesh, blen_data, blen_attr, blen_dtype, layer_data, layer_index, mapping, ref, stride, item_size, descr,
             xform=None, quiet=False):
        if (blen_attr == "normal" and mapping == b"ByVertice" and ref == b"IndexToDirect" and layer_index is not None
                and len(layer_index) == len(mesh.vertices)):
            loop_vertices = numpy.empty(len(mesh.loops), dtype=numpy.int64)
            for position, loop in enumerate(mesh.loops):
                loop_vertices[position] = loop.vertex_index
            importer.blen_read_geom_array_foreach_set_indexed(
                blen_data, blen_attr, blen_dtype, layer_data, numpy.asarray(layer_index)[loop_vertices], stride, item_size,
                descr, xform)
            return True
        return original(mesh, blen_data, blen_attr, blen_dtype, layer_data, layer_index, mapping, ref, stride, item_size,
                        descr, xform, quiet)

    read.vrc2gtav_indexed = True
    return read


def install(importer: Any = None) -> bool:
    """Patch the running importer once; False when it is not there (outside Blender, or a changed add-on)."""
    if importer is None:
        try:
            from io_scene_fbx import import_fbx as importer
        except ImportError:
            return False
    original = getattr(importer, "blen_read_geom_array_mapped_polyloop", None)
    if original is None or not hasattr(importer, "blen_read_geom_array_foreach_set_indexed"):
        return False
    if not getattr(original, "vrc2gtav_indexed", False):
        importer.blen_read_geom_array_mapped_polyloop = _reading_indexed(importer, original)
    return True
