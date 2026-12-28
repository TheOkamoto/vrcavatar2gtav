"""
blender_alpha_seam_layer.py
===========================
Blender-side helper (runs inside Blender's Python) that keeps the seam between
opaque ped_default polygons and translucent ped_alpha polygons watertight.

GTA V draws ped_default (deferred) and ped_alpha (forward) with different
vertex shaders, so an edge shared by the two draws is not rasterized
watertight and leaves dotted pixel gaps. Giving ped_alpha its own copy of the
bordering opaque ring puts that edge inside a single draw; the copy sits
exactly on top of its deferred original, so only the former gap pixels change.

ped_alpha is also drawn in index order with depth writes, so the order of the
triangles decides what shows through where two translucent layers overlap.
Blender's triangulation appends the second half of every quad after all the
first halves, so two overlapping strands draw interleaved and show a row of
triangular teeth. `tag_draw_order` remembers the model's polygon order and
`restore_draw_order` puts it back, as Unity draws it.
"""

from typing import Any, Dict, List, Sequence, Tuple


_DRAW_ORDER_ATTR = "vrc2gtav_draw_order"
_OLD_FACE_ATTR = "vrc2gtav_face_before_sort"


# A "fake shadow" shader only tints the face behind a stencil in Unity (lilToon, Poiyomi): drawn as a surface it is a
# pale solid shell around the hair, so its faces are not exported
FAKE_SHADOW_SHADER_GUIDS = frozenset({"00795bf598b44dc4e9bd363348e77085", "5ab467a3a3d657b40836c4493ff3e51d"})


FAKE_SHADOW_QUIET_DARKENING = 0.08  # a fake shadow that darkens the face by less than this (8 percent) is not worth an effect of its own


def fake_shadow_darkening(material_text: str) -> float:
    """How much a lilToon fake shadow darkens the skin it covers (0 to 1), from the text of its `.mat`: the shader multiplies the face by
    `_Color` (`Blend DstColor Zero`) and the alpha of `_Color` is its share, so the darkest channel of `1 - _Color` times the alpha is the most the
    face loses. The shadow of a white `_Color` costs nothing."""
    import re
    found = re.search(r"-\s*_Color:\s*\{r:\s*([-0-9.eE]+),\s*g:\s*([-0-9.eE]+),\s*b:\s*([-0-9.eE]+),\s*a:\s*([-0-9.eE]+)\}", material_text)
    if found is None:
        return 0.0
    red, green, blue, alpha = (min(1.0, max(0.0, float(group))) for group in found.groups())
    return max(1.0 - red, 1.0 - green, 1.0 - blue) * alpha


def fake_shadow_report(material_name: str, material_path: str) -> str:
    """The line the builder prints for a fake shadow it leaves out, with what the shadow would have done to the face."""
    import os
    try:
        with open(material_path, "r", encoding="utf-8", errors="replace") as handle:
            darkening = fake_shadow_darkening(handle.read())
    except OSError:
        return f"[FakeShadow] '{material_name}' is left out (its material file could not be read)."
    if darkening < FAKE_SHADOW_QUIET_DARKENING:
        return f"[FakeShadow] '{material_name}' is left out: it darkens the face by {darkening:.0%} at most, not noticeable."
    return (f"[FakeShadow] '{material_name}' is left out but it darkens the face by up to {darkening:.0%} in Unity: the shadow under the bangs "
            "is not reproduced in GTA V.")


def is_overlay_only_material(info: Dict[str, Any]) -> bool:
    """True for materials whose faces must not be drawn in GTA: body alpha overlays and fake shadows."""
    return bool(info.get("is_body_alpha_overlay")) or str(info.get("shader_guid", "")).lower() in FAKE_SHADOW_SHADER_GUIDS


def tag_draw_order(bmesh_mod: Any) -> None:
    """Remember each polygon's place in the model, before triangulation splits it."""
    order_layer = bmesh_mod.faces.layers.int.new(_DRAW_ORDER_ATTR)
    for position, face_item in enumerate(bmesh_mod.faces):
        face_item[order_layer] = position


def sort_faces_by_draw_order(bmesh_mod: Any) -> None:
    """Put the triangles of every tagged polygon back together, in the model's order, and drop the tag."""
    order_layer = bmesh_mod.faces.layers.int.get(_DRAW_ORDER_ATTR)
    if order_layer is None:
        return
    bmesh_mod.faces.sort(key=lambda face_item: face_item[order_layer])
    bmesh_mod.faces.layers.int.remove(order_layer)
    bmesh_mod.faces.index_update()


def restore_draw_order(mesh_objs: Sequence[Any]) -> None:
    """
    Apply `sort_faces_by_draw_order` to the tagged meshes, keeping their custom normals.

    Call it after the polygon budget: decimation breaks its ties by face order, so reordering earlier
    would change which triangles survive. Blender stores custom normals relative to the order of the
    faces around a vertex, so they are read before the sort and written back after it.
    """
    import bmesh

    for mesh_obj in mesh_objs:
        mesh_data = getattr(mesh_obj, "data", None)
        attributes = getattr(mesh_data, "attributes", None)
        if attributes is None or attributes.get(_DRAW_ORDER_ATTR) is None:
            continue
        old_normals: List[Tuple[float, ...]] = []
        old_loops: List[List[int]] = []
        if mesh_data.has_custom_normals:
            mesh_data.calc_normals_split()
            old_normals = [tuple(loop_item.normal) for loop_item in mesh_data.loops]
            old_loops = [list(poly_item.loop_indices) for poly_item in mesh_data.polygons]
            old_face = attributes.new(_OLD_FACE_ATTR, "INT", "FACE")
            for position, item in enumerate(old_face.data):
                item.value = position
        bmesh_mod = bmesh.new()
        bmesh_mod.from_mesh(mesh_data)
        sort_faces_by_draw_order(bmesh_mod)
        bmesh_mod.to_mesh(mesh_data)
        bmesh_mod.free()
        if old_loops:
            old_face = mesh_data.attributes[_OLD_FACE_ATTR]
            new_normals = [(0.0, 0.0, 0.0)] * len(mesh_data.loops)
            for poly_item in mesh_data.polygons:
                for loop_idx, old_loop in zip(poly_item.loop_indices, old_loops[old_face.data[poly_item.index].value]):
                    new_normals[loop_idx] = old_normals[old_loop]
            mesh_data.attributes.remove(old_face)
            mesh_data.normals_split_custom_set(new_normals)
        mesh_data.update()


def duplicate_alpha_seam_ring(
    mesh_obj: Any,
    translucent_polys: set[int],
    candidate_slots: Sequence[int],
) -> List[int]:
    """Copy the opaque polygons touching the translucent region; return the new polygon indices."""
    import bmesh

    mesh_data = getattr(mesh_obj, "data", None)
    slot_set = {int(slot_idx) for slot_idx in candidate_slots}
    if mesh_data is None or not translucent_polys or not slot_set:
        return []

    def _pos_key(coord_vec: Any) -> Tuple[float, float, float]:
        return (round(float(coord_vec.x), 6), round(float(coord_vec.y), 6), round(float(coord_vec.z), 6))

    bmesh_mod = bmesh.new()
    bmesh_mod.from_mesh(mesh_data)
    bmesh_mod.faces.ensure_lookup_table()
    seam_keys = {
        _pos_key(vert_item.co)
        for poly_idx in translucent_polys
        if 0 <= poly_idx < len(bmesh_mod.faces)
        for vert_item in bmesh_mod.faces[poly_idx].verts
    }
    ring_faces = [
        face_item
        for face_item in bmesh_mod.faces
        if face_item.index not in translucent_polys
        and int(face_item.material_index) in slot_set
        and any(_pos_key(vert_item.co) in seam_keys for vert_item in face_item.verts)
    ]
    if not ring_faces:
        bmesh_mod.free()
        return []
    base_count = len(bmesh_mod.faces)
    bmesh.ops.duplicate(bmesh_mod, geom=ring_faces)
    bmesh_mod.to_mesh(mesh_data)
    bmesh_mod.free()
    mesh_data.update()
    return list(range(base_count, len(mesh_data.polygons)))

def grow_translucent_fringe(
    mesh_obj: Any,
    poly_min_alpha: Dict[int, float],
    seed_polys: set[int],
    fringe_polys: set[int],
    min_rise: float = 0.004,
) -> set[int]:
    """Fringe polygons reached from a see-through seed while the alpha keeps rising toward opaque.

    A sheer window fades from see-through to opaque; walking outward from the window, each ring is a little more
    opaque until the fade ends, so the whole fade is drawn translucent and the window edge stays soft instead of
    following the triangle edges. A uniform, slightly see-through fabric (e.g. alpha 0.9 everywhere) stops the walk
    after its first ring: the alpha no longer rises.
    """
    mesh_data = getattr(mesh_obj, "data", None)
    if mesh_data is None or not seed_polys or not fringe_polys:
        return set()
    vert_keys = [
        (round(float(vert_item.co.x), 6), round(float(vert_item.co.y), 6), round(float(vert_item.co.z), 6))
        for vert_item in mesh_data.vertices
    ]
    poly_keys = {
        poly_idx: {vert_keys[vert_idx] for vert_idx in mesh_data.polygons[poly_idx].vertices}
        for poly_idx in (set(fringe_polys) | set(seed_polys))
        if 0 <= poly_idx < len(mesh_data.polygons)
    }
    polys_by_key: Dict[Tuple[float, float, float], List[int]] = {}
    for poly_idx in fringe_polys:
        for pos_key in poly_keys.get(poly_idx, ()):
            polys_by_key.setdefault(pos_key, []).append(poly_idx)
    grown: set[int] = set()
    front = [poly_idx for poly_idx in seed_polys if poly_idx in poly_keys]
    while front:
        next_front: List[int] = []
        for poly_idx in front:
            rise_floor = float(poly_min_alpha.get(poly_idx, 0.0)) + float(min_rise)
            for pos_key in poly_keys[poly_idx]:
                for near_idx in polys_by_key.get(pos_key, ()):
                    if near_idx in grown or near_idx in seed_polys:
                        continue
                    if float(poly_min_alpha.get(near_idx, 1.0)) > rise_floor:
                        grown.add(near_idx)
                        next_front.append(near_idx)
        front = next_front
    return grown
