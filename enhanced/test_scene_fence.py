"""The scene walk of an FBX armature must not be cut by the host of an accessory that hangs from one of its own bones."""

from pathlib import Path
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import patch


COMMON = Path(__file__).resolve().parents[1] / "scripts" / "common_tools"
with patch.object(sys, "path", [str(COMMON), *sys.path]):
    import modular_avatar_helper as assistant
    import u2r_morph_export as exporter


def transform(father):
    return {"father_tr": father}


class SceneFenceTest(unittest.TestCase):
    def setUp(self):
        # "root" is the armature of the hair, "head" one of its bones; the butterfly's armature hangs directly from that bone;
        # the outfit has its own root outside the hair armature
        self.tree = {
            "avatar": transform("0"), "root": transform("avatar"), "hips": transform("root"), "head": transform("hips"),
            "butterfly_armature": transform("head"), "outfit_root": transform("avatar"), "outfit_armature": transform("outfit_root"),
        }
        self.stops = {("butterfly_armature", "head"), ("outfit_armature", "outfit_root")}

    def test_bone_hosting_the_butterfly_stays_open_but_the_butterfly_is_fenced(self):
        fence = assistant.fence_other_sub_armatures(self.stops, self.tree, "root", "avatar")
        self.assertNotIn("head", fence)  # the head and the hair under it stay in the scene poses of the hair
        self.assertIn("butterfly_armature", fence)

    def test_outfit_outside_the_armature_stays_fenced_with_its_host(self):
        fence = assistant.fence_other_sub_armatures(self.stops, self.tree, "root", "avatar")
        self.assertEqual(fence, {"butterfly_armature", "outfit_armature", "outfit_root"})

    def test_armature_itself_and_its_own_host_are_never_fenced(self):
        stops = {("root", "avatar"), ("butterfly_armature", "head")}
        fence = assistant.fence_other_sub_armatures(stops, self.tree, "root", "avatar")
        self.assertNotIn("root", fence)
        self.assertNotIn("avatar", fence)

    def test_instance_without_armature_root_keeps_every_host_fenced(self):
        fence = assistant.fence_other_sub_armatures(self.stops, self.tree, "", "avatar")
        self.assertEqual(fence, {"butterfly_armature", "head", "outfit_armature", "outfit_root"})


class LiftedCopyTest(unittest.TestCase):
    @staticmethod
    def copy_object(scale, normals):
        vertices = [SimpleNamespace(co=SimpleNamespace(x=float(index), y=2.0, z=3.0)) for index in range(len(normals))]
        mesh = SimpleNamespace(vertices=vertices, vertex_normals=[SimpleNamespace(vector=SimpleNamespace(x=compx, y=compy, z=compz)) for compx, compy, compz in normals],
                               updates=[], update=lambda: mesh.updates.append(1))
        return SimpleNamespace(data=mesh, matrix_world=SimpleNamespace(to_scale=lambda: scale))

    def test_copy_moves_half_millimetre_out_along_its_normals(self):
        copy = self.copy_object((1.0, 1.0, 1.0), [(0.0, 0.0, 1.0), (1.0, 0.0, 0.0)])
        assistant.lift_mesh_copy(copy)
        first, second = copy.data.vertices
        self.assertAlmostEqual(first.co.z, 3.0005, places=7)
        self.assertAlmostEqual(first.co.x, 0.0, places=7)
        self.assertAlmostEqual(second.co.x, 1.0005, places=7)
        self.assertEqual(len(copy.data.updates), 1)

    def test_lift_follows_object_scale_meters(self):
        copy = self.copy_object((0.01, 0.01, 0.01), [(0.0, 0.0, 1.0)])
        assistant.lift_mesh_copy(copy)
        self.assertAlmostEqual(copy.data.vertices[0].co.z, 3.0 + 0.0005 / 0.01, places=6)  # 0.05 units of the object are half a millimetre in the world

    def test_lift_exceeds_two_cells_of_the_grid(self):
        self.assertGreaterEqual(assistant.COPY_LIFT_METERS, 0.00002)  # the animator rounds positions to 0.01 mm

    def test_object_without_scale_stays_untouched(self):
        copy = self.copy_object((0.0, 0.0, 0.0), [(0.0, 0.0, 1.0)])
        assistant.lift_mesh_copy(copy)
        self.assertEqual(copy.data.vertices[0].co.z, 3.0)


class CopyFlagTest(unittest.TestCase):
    def test_copy_flag_reaches_object_replacing_copy(self):
        source = {exporter.COPY_PROP: 1}
        target = {}
        exporter.carry_tag(SimpleNamespace(get=source.get), _Props(target))
        self.assertEqual(target.get(exporter.COPY_PROP), 1)

    def test_object_without_copy_flag_gets_none(self):
        target = {}
        exporter.carry_tag(SimpleNamespace(get=lambda key: None), _Props(target))
        self.assertNotIn(exporter.COPY_PROP, target)


class _Props:
    """What carry_tag needs of a Blender object: `new_obj[key] = value`."""

    def __init__(self, store):
        self.store = store

    def __setitem__(self, key, value):
        self.store[key] = value


if __name__ == "__main__":
    unittest.main()
