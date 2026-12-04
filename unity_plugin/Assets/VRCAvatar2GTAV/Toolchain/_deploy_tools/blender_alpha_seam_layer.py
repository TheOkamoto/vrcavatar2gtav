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
"""

from typing import Any, Dict, List, Sequence, Tuple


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
