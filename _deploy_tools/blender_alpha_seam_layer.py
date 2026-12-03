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

from typing import Any, List, Sequence, Tuple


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
