"""The conversion writes the sidecar of original vertices when the plugin poses the avatar (the default: the M2 is on) and keeps the old baked behaviour with U2R_RUNTIME_POSE=0."""

import copy
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

import numpy

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import animator_gen9  # noqa: E402
import u2r_gen9_sidecar as sidecar  # noqa: E402


def vertex_buffer(count, seed):
    layout = numpy.dtype([("POSITION0", "<f4", (4,)), ("rest", "u1", (72 - 16,))])
    buffer = numpy.zeros(count, dtype=layout)
    for vertex in range(count):
        buffer["POSITION0"][vertex] = (vertex * 0.01 + seed, vertex * 0.02, vertex * 0.03, 1.0)
        buffer["rest"][vertex] = (vertex + seed) % 251
    return buffer


def geometry(count, index_count, seed):
    return types.SimpleNamespace(vb=types.SimpleNamespace(buffer=vertex_buffer(count, seed)), ib=types.SimpleNamespace(indices=numpy.arange(index_count, dtype=numpy.uint32)))


def fake_gen9(dictionary):
    exported = []

    class Dictionary:
        @staticmethod
        def import_rsc(path):
            return types.SimpleNamespace(result=dictionary)

        @staticmethod
        def export_rsc(target, path):
            exported.append(path)

    return types.SimpleNamespace(DrawableDictionary=Dictionary), exported


class Lod:
    def __init__(self, name):
        self.name = name


def fake_dictionary(*groups):
    lods = {}
    for name, geometries in groups:
        lods[Lod(name)] = types.SimpleNamespace(models=[types.SimpleNamespace(geometries=geometries)])
    return types.SimpleNamespace(drawables={"body": types.SimpleNamespace(lods=lods)})


def fake_exe(calls):
    """Stands for vtoon_animator.exe: every point with an even index gets id index // 2, the others are not in any shape."""
    def run(command, check=True):
        calls.append(list(command))
        points = numpy.fromfile(command[3], dtype="<f4").reshape(-1, 3)
        pose = numpy.zeros((len(points), 4), dtype="<f4")
        pose.tofile(command[4])
        if "--ids" in command:
            ids = numpy.array([index // 2 if index % 2 == 0 else -1 for index in range(len(points))], dtype="<i4")
            ids.tofile(command[command.index("--ids") + 1])
        return subprocess.CompletedProcess(command, 0)
    return run


class RuntimeSidecarTest(unittest.TestCase):
    def prepare(self, folder):
        source = Path(folder) / "package" / "uppr_000_u.ydd"
        runtime = source.parent / "animator_runtime"
        runtime.mkdir(parents=True)
        (runtime / "u2r_morph.bin").write_bytes(b"morph")
        (runtime / "animator_manifest.json").write_text("{}", encoding="utf-8")
        exe = Path(folder) / "vtoon_animator.exe"
        exe.write_bytes(b"")
        return source, runtime, exe

    def run_pose(self, folder, dictionary):
        source, runtime, exe = self.prepare(folder)
        calls = []
        with mock.patch.object(animator_gen9.subprocess, "run", fake_exe(calls)):
            animator_gen9.write_runtime_sidecar(dictionary, runtime, exe, "player_one", folder)
        return runtime, calls

    def test_sidecar_holds_every_lod_with_original_bytes_and_ids(self):
        dictionary = fake_dictionary(("HIGH", [geometry(40, 90, 1), geometry(30, 60, 2)]), ("MEDIUM", [geometry(20, 30, 3)]))
        with tempfile.TemporaryDirectory() as folder:
            runtime, calls = self.run_pose(folder, dictionary)
            meshes = sidecar.unpack((runtime / "u2r_gen9_vertices.bin").read_bytes())
        self.assertEqual(sorted(mesh.key for mesh in meshes), sorted([(90, 72, 40 * 72), (60, 72, 30 * 72), (30, 72, 20 * 72)]))
        first = next(mesh for mesh in meshes if mesh.indices == 90)
        self.assertEqual(first.original, vertex_buffer(40, 1).tobytes())  # the bytes as converted
        self.assertEqual(list(first.vertex_ids[:4]), [0, -1, 1, -1])  # what the tool answered for the first points
        self.assertIn("--ids", calls[0])

    def test_second_drawable_adds_its_meshes_to_the_same_file(self):
        with tempfile.TemporaryDirectory() as folder:
            source, runtime, exe = self.prepare(folder)
            calls = []
            with mock.patch.object(animator_gen9.subprocess, "run", fake_exe(calls)):
                animator_gen9.write_runtime_sidecar(fake_dictionary(("HIGH", [geometry(40, 90, 1)])), runtime, exe, "player_one", folder)
                animator_gen9.write_runtime_sidecar(fake_dictionary(("HIGH", [geometry(25, 33, 2)])), runtime, exe, "player_one", folder)
            keys = sorted(mesh.key for mesh in sidecar.unpack((runtime / "u2r_gen9_vertices.bin").read_bytes()))
        self.assertEqual(keys, sorted([(90, 72, 40 * 72), (33, 72, 25 * 72)]))

    def test_meshes_sharing_key_are_left_out_not_guessed(self):
        dictionary = fake_dictionary(("HIGH", [geometry(40, 90, 1), geometry(40, 90, 2), geometry(10, 12, 3)]))
        with tempfile.TemporaryDirectory() as folder:
            source, runtime, exe = self.prepare(folder)
            with mock.patch.object(animator_gen9.subprocess, "run", fake_exe([])):
                animator_gen9.write_runtime_sidecar(dictionary, runtime, exe, "player_one", folder)
            keys = [mesh.key for mesh in sidecar.unpack((runtime / "u2r_gen9_vertices.bin").read_bytes())]
        self.assertEqual(keys, [(12, 72, 10 * 72)])

    def test_sidecar_is_refreshed_with_the_bytes_the_worker_leaves_after_rebinding_the_bones(self):
        # the worker rewrites the bone indices of every drawable after the body was converted: the sidecar must carry the final bytes, never the first ones
        dictionary = fake_dictionary(("HIGH", [geometry(40, 90, 1), geometry(30, 60, 2)]), ("MEDIUM", [geometry(20, 30, 3)]))
        with tempfile.TemporaryDirectory() as folder:
            runtime, calls = self.run_pose(folder, dictionary)
            written = sidecar.unpack((runtime / "u2r_gen9_vertices.bin").read_bytes())
            high = dictionary.drawables["body"]
            for lod, group in high.lods.items():
                if lod.name == "HIGH":
                    group.models[0].geometries[0].vb.buffer["rest"][:, 8] = 200  # what rebind does to BLEND_INDICES0
            final_dictionary = types.SimpleNamespace(drawables={"body": types.SimpleNamespace(lods={lod: types.SimpleNamespace(models=[types.SimpleNamespace(
                geometries=[geometry_ for geometry_ in group.models[0].geometries if geometry_.ib.indices.size != 30])]) for lod, group in high.lods.items()})})
            gen9, exported = fake_gen9(final_dictionary)
            with mock.patch.object(sidecar, "unpack", wraps=sidecar.unpack):
                refreshed, dropped = animator_gen9.refresh_runtime_sidecar(gen9, [Path(folder) / "uppr_000_u.ydd"], runtime, "player_one")
            after = sidecar.unpack((runtime / "u2r_gen9_vertices.bin").read_bytes())
        self.assertEqual((refreshed, dropped), (1, 1))  # the one mesh whose bytes changed; the one no final mesh has
        self.assertEqual(sorted(mesh.key for mesh in after), sorted([(90, 72, 40 * 72), (60, 72, 30 * 72)]))
        moved = next(mesh for mesh in after if mesh.indices == 90)
        self.assertEqual(moved.original, final_dictionary.drawables["body"].lods[next(lod for lod in final_dictionary.drawables["body"].lods if lod.name == "HIGH")].models[0].geometries[0].vb.buffer.tobytes())
        self.assertNotEqual(moved.original, next(mesh for mesh in written if mesh.indices == 90).original)
        self.assertEqual(list(moved.vertex_ids), list(next(mesh for mesh in written if mesh.indices == 90).vertex_ids))  # the ids belong to the vertex order, which never changes
        self.assertEqual(exported, [])  # nothing is exported: only the sidecar is rewritten

    def test_refresh_without_sidecar_does_nothing(self):
        gen9, exported = fake_gen9(fake_dictionary(("HIGH", [geometry(10, 12, 1)])))
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(animator_gen9.refresh_runtime_sidecar(gen9, [Path(folder) / "a.ydd"], Path(folder), "player_one"), (0, 0))
            self.assertFalse((Path(folder) / animator_gen9.SIDECAR_NAME).exists())

    def test_worker_refreshes_the_sidecar_after_the_bones_are_rebound_and_not_before(self):
        text = (HERE / "gen9_worker.py").read_text(encoding="utf-8")
        rebind_loop = text.index("moved = rebind(path, position, total, old_names)")
        refresh = text.index("refresh_runtime_sidecar(gen9, sorted(out.rglob(\"*.ydd\")), runtime_folder, ped)")
        self.assertLess(rebind_loop, refresh)
        self.assertLess(text.index("apply_startup_pose(gen9, out / rel, sources[rel], ped)"), rebind_loop)

    def test_switch_is_on_unless_the_variable_says_zero(self):
        for value, expected in (("", True), (" ", True), ("0", False), (" 0 ", False), ("1", True), ("yes", True)):
            with mock.patch.dict(os.environ, {animator_gen9.RUNTIME_POSE_ENV: value}):
                self.assertEqual(animator_gen9.runtime_pose_enabled(), expected, value)

    def test_runtime_pose_returns_before_the_baking_and_never_exports_the_drawable(self):
        dictionary = fake_dictionary(("HIGH", [geometry(40, 90, 1)]))
        gen9, exported = fake_gen9(dictionary)
        with tempfile.TemporaryDirectory() as folder:
            source, runtime, exe = self.prepare(folder)
            fake_root = Path(folder) / "repo" / "enhanced"
            exe_target = Path(folder) / "staging" / "enhanced_vtoon"
            exe_target.mkdir(parents=True)
            (exe_target / "vtoon_animator.exe").write_bytes(b"")
            calls = []
            with mock.patch.dict(os.environ, {animator_gen9.RUNTIME_POSE_ENV: "1"}), mock.patch.object(animator_gen9.subprocess, "run", fake_exe(calls)), \
                    mock.patch.object(animator_gen9, "__file__", str(fake_root / "animator_gen9.py")):
                animator_gen9.apply_startup_pose(gen9, source, source, "player_one")
            self.assertEqual(exported, [])  # no bake: the drawable is not written back
            self.assertTrue((runtime / "u2r_gen9_vertices.bin").is_file())


    def test_twin_meshes_get_degenerate_triangles_until_every_key_is_unique(self):
        twins = [geometry(40, 90, 1), geometry(40, 90, 2), geometry(40, 90, 3), geometry(10, 12, 4), geometry(40, 93, 5)]
        before = [geometry_.vb.buffer.tobytes() for geometry_ in twins]
        changed = animator_gen9.separate_twin_meshes(twins)
        keys = [animator_gen9.geometry_key(geometry_) for geometry_ in twins]
        self.assertEqual(len(set(keys)), len(keys))  # the new count of one mesh never lands on another's
        self.assertEqual(len(twins[0].ib.indices), 90)  # the first of a group is left alone
        self.assertEqual(len(twins[3].ib.indices), 12)  # a mesh with a key of its own too
        self.assertGreaterEqual(changed, 2)
        for geometry_, old_bytes in zip(twins, before):
            self.assertEqual(geometry_.vb.buffer.tobytes(), old_bytes)  # only the index buffer changes
        self.assertTrue(all(int(value) == 0 for value in twins[1].ib.indices[90:]))  # the appended triangles repeat vertex 0: no area

    def neighbour_sidecar(self, base, name, meshes, folder="5_rpf_package"):
        runtime = Path(base) / name / folder / "animator_runtime"
        runtime.mkdir(parents=True)
        (runtime / animator_gen9.SIDECAR_NAME).write_bytes(sidecar.pack([sidecar.SidecarMesh(indices, 72, [0] * count, bytes(count * 72)) for indices, count in meshes]))
        return runtime

    def test_mesh_with_the_key_another_avatar_holds_is_told_apart(self):
        # audit 66 final (Opus 1): the plugin finds a mesh by its key in the whole game, so a key two avatars share would leave both unposed
        first, second, free = geometry(40, 90, 1), geometry(40, 90, 2), geometry(10, 12, 3)
        taken = {animator_gen9.geometry_key(first)}
        changed = animator_gen9.separate_twin_meshes([first, second, free], taken)
        keys = [animator_gen9.geometry_key(item) for item in (first, second, free)]
        self.assertEqual(len(set(keys)), 3)
        self.assertFalse(taken.intersection(keys))  # none of the meshes of this avatar keeps a key another avatar has
        self.assertEqual(len(free.ib.indices), 12)  # a mesh with a free key is left alone
        self.assertGreaterEqual(changed, 2)

    def test_only_the_keys_another_avatar_holds_move_when_the_twins_are_left_alone(self):
        twin_one, twin_two, taken_mesh = geometry(40, 90, 1), geometry(40, 90, 2), geometry(10, 12, 3)
        animator_gen9.separate_twin_meshes([twin_one, twin_two, taken_mesh], {animator_gen9.geometry_key(taken_mesh)}, twins=False)
        self.assertEqual(len(twin_one.ib.indices), 90)
        self.assertEqual(len(twin_two.ib.indices), 90)  # the twins of this avatar stay as they are (the baked pose does not need them apart)
        self.assertEqual(len(taken_mesh.ib.indices), 15)

    def test_neighbour_without_any_sidecar_gives_its_keys_from_the_list_or_from_the_draw_filter(self):
        with tempfile.TemporaryDirectory() as base:
            own = Path(base) / "ig_own" / "5_rpf_package" / "animator_runtime"
            own.mkdir(parents=True)
            listed = Path(base) / "ig_listed" / "5_rpf_package"
            listed.mkdir(parents=True)
            (listed / "mesh_keys.txt").write_text("57999 72 7200\n3 72 216\nnot a row\n")
            filtered = Path(base) / "ig_filtered" / "5_rpf_package"
            filtered.mkdir(parents=True)
            (filtered / "VToonTrace.txt").write_text("7116\n24\nvtoon-forward\n24 64 1280\n7116 72 7200\n")
            taken = animator_gen9.other_avatar_keys(own, "ig_own")
            self.assertEqual(taken, {(57999, 72, 7200), (3, 72, 216), (24, 64, 1280), (7116, 72, 7200)})

    def test_avatar_with_nothing_to_pose_is_still_told_apart_from_the_other_avatars(self):
        # audit 66 final (Opus 1, third round): without a sidecar the plugin cannot see the avatar, and writes the vertices of another one over its mesh
        with tempfile.TemporaryDirectory() as base:
            package = Path(base) / "ig_own" / "5_rpf_package"
            (package / "animator_runtime").mkdir(parents=True)  # no u2r_morph.bin, no manifest: nothing to pose
            other = Path(base) / "ig_other" / "5_rpf_package"
            other.mkdir(parents=True)
            (other / "mesh_keys.txt").write_text("90 72 2880\n")
            ydd = package / "uppr_000_u.ydd"
            ydd.write_bytes(b"first")
            snapshot = [fake_dictionary(("HIGH", [geometry(40, 90, 1), geometry(10, 12, 2)]))]

            class Dictionary:
                @staticmethod
                def import_rsc(path):
                    return types.SimpleNamespace(result=copy.deepcopy(snapshot[0]))

                @staticmethod
                def export_rsc(target, path):
                    snapshot[0] = copy.deepcopy(target)
                    Path(path).write_bytes(b"second")

            gen9 = types.SimpleNamespace(DrawableDictionary=Dictionary)
            self.assertFalse(animator_gen9.apply_startup_pose(gen9, ydd, ydd, "ig_own"))
            self.assertEqual(ydd.read_bytes(), b"second")  # the drawable was written again with the mesh moved
            keys = [animator_gen9.geometry_key(item) for item in animator_gen9.all_geometries(snapshot[0])]
            self.assertNotIn((90, 72, 2880), keys)
            self.assertIn((12, 72, 720), keys)  # the mesh with a free key is untouched

    def test_conversion_writes_the_keys_of_every_mesh_of_the_package(self):
        with tempfile.TemporaryDirectory() as base:
            package = Path(base) / "ig_own" / "5_rpf_package"
            package.mkdir(parents=True)
            first, second = package / "uppr_000_u.ydd", package / "hair_000_u.ydd"
            first.write_bytes(b"1")
            second.write_bytes(b"2")
            by_file = {str(first): fake_dictionary(("HIGH", [geometry(40, 90, 1)])), str(second): fake_dictionary(("HIGH", [geometry(10, 12, 2)]))}

            class Dictionary:
                @staticmethod
                def import_rsc(path):
                    return types.SimpleNamespace(result=by_file[path])

            written = animator_gen9.write_mesh_keys(types.SimpleNamespace(DrawableDictionary=Dictionary), [first, second, package / "missing.ydd"], package)
            self.assertEqual(written, 2)
            self.assertEqual(sidecar.parse_key_rows((package / "mesh_keys.txt").read_text()), {(90, 72, 2880), (12, 72, 720)})
        text = (HERE / "gen9_worker.py").read_text(encoding="utf-8")
        self.assertIn("write_mesh_keys(gen9, sorted(out.rglob(\"*.ydd\")), sources[yft_rel].parent)", text)

    def test_keys_are_read_from_the_headers_of_the_sidecar(self):
        data = sidecar.pack([sidecar.SidecarMesh(90, 72, [0] * 40, bytes(40 * 72)), sidecar.SidecarMesh(12, 64, [1] * 10, bytes(10 * 64))])
        self.assertEqual(sidecar.read_keys(data), {(90, 72, 2880), (12, 64, 640)})
        for broken in (b"", b"U2GV" + bytes(30), data[:30]):
            with self.assertRaises(ValueError):
                sidecar.read_keys(broken)

    def test_key_taken_again_after_the_move_is_moved_again(self):
        mesh = geometry(40, 90, 1)
        taken = {(90, 72, 40 * 72), (93, 72, 40 * 72), (96, 72, 40 * 72)}
        animator_gen9.separate_twin_meshes([mesh], taken)
        self.assertEqual(len(mesh.ib.indices), 99)

    def test_neighbour_packages_give_the_keys_other_avatars_hold(self):
        with tempfile.TemporaryDirectory() as base:
            own = Path(base) / "ig_own" / "5_rpf_package" / "animator_runtime"
            own.mkdir(parents=True)
            (own / animator_gen9.SIDECAR_NAME).write_bytes(sidecar.pack([sidecar.SidecarMesh(5, 72, [0] * 4, bytes(4 * 72))]))
            self.neighbour_sidecar(base, "ig_other", [(90, 40)])
            self.neighbour_sidecar(base, "ig_flat", [(12, 10)], folder="")  # the bundle right under the avatar folder is read too
            (Path(base) / "ig_broken" / "5_rpf_package" / "animator_runtime").mkdir(parents=True)
            (Path(base) / "ig_broken" / "5_rpf_package" / "animator_runtime" / animator_gen9.SIDECAR_NAME).write_bytes(b"not a sidecar")
            taken = animator_gen9.other_avatar_keys(own, "ig_own")
            self.assertEqual(taken, {(90, 72, 40 * 72), (12, 72, 10 * 72)})  # not its own meshes, not the broken file

    def test_runtime_pose_asks_the_neighbours_for_their_keys_before_writing_the_sidecar(self):
        text = (HERE / "animator_gen9.py").read_text(encoding="utf-8")
        body = text[text.index("def apply_startup_pose"):]
        self.assertLess(body.index("other_avatar_keys(runtime, ped)"), body.index("separate_and_reload(gen9, dictionary, path, ped, taken, work)"))
        self.assertLess(body.index("separate_and_reload(gen9, dictionary, path, ped, taken, work)"), body.index("write_runtime_sidecar(dictionary, runtime, exe, ped, work)"))
        self.assertEqual(body.count("separate_and_reload("), 3)  # the run-time pose, the baked pose and the avatar with nothing to pose: every conversion tells its meshes apart from the other avatars'
        self.assertIn("twins=False", body)

    def test_twin_meshes_with_more_indices_than_sixteen_bit_index_can_name_are_still_told_apart(self):
        # a 16-bit index limits the vertex NUMBERS to 65535, not how many indices a mesh has: 70000 indices of uint16 are a valid mesh
        first = geometry(40, 90, 1)
        first.ib.indices = numpy.zeros(70000, dtype=numpy.uint16)
        second = geometry(40, 90, 2)
        second.ib.indices = numpy.zeros(70000, dtype=numpy.uint16)
        self.assertEqual(animator_gen9.separate_twin_meshes([first, second]), 1)
        self.assertEqual(len(second.ib.indices), 70003)
        self.assertNotEqual(animator_gen9.geometry_key(first), animator_gen9.geometry_key(second))

    def test_runtime_pose_writes_the_drawable_again_only_to_tell_twin_meshes_apart(self):
        dictionary = fake_dictionary(("HIGH", [geometry(40, 90, 1), geometry(40, 90, 2), geometry(10, 12, 3)]))
        exported = []

        class Dictionary:
            @staticmethod
            def import_rsc(path):  # what the file holds: a fresh dictionary (the real library gives new buffers, the old ones are stale after the export)
                return types.SimpleNamespace(result=copy.deepcopy(snapshot[0]))

            @staticmethod
            def export_rsc(target, path):
                exported.append(path)
                snapshot[0] = copy.deepcopy(target)
                for drawable in target.drawables.values():
                    for group in drawable.lods.values():
                        for geometry_ in group.models[0].geometries:
                            geometry_.vb.buffer = None  # stale from now on
                Path(path).write_bytes(b"drawable")

        snapshot = [dictionary]

        gen9 = types.SimpleNamespace(DrawableDictionary=Dictionary)
        with tempfile.TemporaryDirectory() as folder:
            source, runtime, exe = self.prepare(folder)
            source.write_bytes(b"old")
            fake_root = Path(folder) / "repo" / "enhanced"
            exe_target = Path(folder) / "staging" / "enhanced_vtoon"
            exe_target.mkdir(parents=True)
            (exe_target / "vtoon_animator.exe").write_bytes(b"")
            with mock.patch.dict(os.environ, {animator_gen9.RUNTIME_POSE_ENV: "1"}), mock.patch.object(animator_gen9.subprocess, "run", fake_exe([])), \
                    mock.patch.object(animator_gen9, "__file__", str(fake_root / "animator_gen9.py")):
                animator_gen9.apply_startup_pose(gen9, source, source, "player_one")
            self.assertEqual(len(exported), 1)
            self.assertEqual(source.read_bytes(), b"drawable")  # the file the game gets is the one with the distinct index counts
            keys = [mesh.key for mesh in sidecar.unpack((runtime / "u2r_gen9_vertices.bin").read_bytes())]
        self.assertEqual(len(keys), 3)  # every mesh is in the sidecar, none left out as a twin
        self.assertEqual(len(set(keys)), 3)


    def test_baked_conversion_deletes_the_sidecar_earlier_run_time_conversion_left(self):
        # with the sidecar kept, refresh_runtime_sidecar would turn the "originals" into bytes that are already posed and the plugin would pose them twice
        dictionary = fake_dictionary(("HIGH", [geometry(40, 90, 1)]))
        gen9, _exported = fake_gen9(dictionary)
        with tempfile.TemporaryDirectory() as folder:
            source, runtime, exe = self.prepare(folder)
            (runtime / "u2r_gen9_vertices.bin").write_bytes(b"left by an earlier conversion")
            fake_root = Path(folder) / "repo" / "enhanced"  # a tree without staging/enhanced_vtoon/vtoon_animator.exe: the conversion stops after the clean-up
            with mock.patch.dict(os.environ, {animator_gen9.RUNTIME_POSE_ENV: "0"}), mock.patch.object(animator_gen9, "__file__", str(fake_root / "animator_gen9.py")):
                self.assertFalse(animator_gen9.apply_startup_pose(gen9, source, source, "player_one"))
            self.assertFalse((runtime / "u2r_gen9_vertices.bin").exists())

    def test_worker_only_refreshes_sidecar_written_by_this_conversion(self):
        text = (HERE / "gen9_worker.py").read_text(encoding="utf-8")
        self.assertIn("if apply_startup_pose(gen9, out / rel, sources[rel], ped):", text)
        self.assertIn("runtime_folders.add(", text[text.index("if apply_startup_pose("):text.index("if job.get(\"shrink\")")])

    def test_refresh_drops_key_that_two_final_meshes_share_with_different_bytes(self):
        dictionary = fake_dictionary(("HIGH", [geometry(40, 90, 1)]))
        with tempfile.TemporaryDirectory() as folder:
            runtime, _calls = self.run_pose(folder, dictionary)
            twin = geometry(40, 90, 9)  # the same three numbers as the sidecar mesh, other bytes, in another drawable file
            final = fake_dictionary(("HIGH", [geometry(40, 90, 1), twin]))
            gen9, _exported = fake_gen9(final)
            refreshed, dropped = animator_gen9.refresh_runtime_sidecar(gen9, [Path(folder) / "a.ydd"], runtime, "player_one")
            kept = sidecar.unpack((runtime / "u2r_gen9_vertices.bin").read_bytes())
        self.assertEqual((refreshed, dropped, len(kept)), (0, 1, 0))  # neither candidate can be the one the sidecar describes


if __name__ == "__main__":
    unittest.main()
