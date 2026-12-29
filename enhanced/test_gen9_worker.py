"""Source and unit tests for the Gen9 conversion worker (direct vs embedded skeleton and m_SharedMatrixSet)."""
from pathlib import Path
import collections
import contextlib
import importlib
import json
import os
import re
import struct
import sys
import tempfile
import types
import unittest
from unittest.mock import patch
import zlib

try:
    import numpy
except ImportError:
    numpy = None

from enhanced.vtoon import vtoon_geometry

WORKER = Path(__file__).resolve().parent / "gen9_worker.py"


class OutputFolderTest(unittest.TestCase):
    def test_conversion_folder_is_recreated_and_locked_files_are_not_hidden(self):
        # A rebuild into the same work folder crashed with FileExistsError at out.mkdir(parents=True); hiding the delete
        # errors would bring the same crash back for a file locked by an antivirus, with the real cause lost.
        text = WORKER.read_text(encoding="utf-8")
        body = re.sub(r"#[^\n]*", "", text[text.index("def main(job_path"):])
        self.assertIn("if out.exists():\n        shutil.rmtree(out)", body)
        self.assertNotIn("ignore_errors", body)
        self.assertLess(body.index("shutil.rmtree(out)"), body.index("out.mkdir(parents=True)"))


class ComponentPedGeometryFilterTest(unittest.TestCase):
    """Garante que malhas dummy de 3 vértices dos componentpeds não poluam o filtro VToonTrace.txt."""

    def make_drawable(self, vertex_counts, stride=72):
        geometries = []
        for count in vertex_counts:
            buffer = types.SimpleNamespace(dtype=types.SimpleNamespace(itemsize=stride))

            class FakeBuffer(list):
                pass

            vert_list = FakeBuffer(range(count))
            vert_list.dtype = buffer.dtype
            geometries.append(types.SimpleNamespace(
                vb=types.SimpleNamespace(buffer=vert_list),
                ib=types.SimpleNamespace(indices=[0] * (count * 3)),
            ))
        high_lod = collections.namedtuple("Lod", "name")("HIGH")  # hashable, with the .name the production code reads
        return types.SimpleNamespace(lods={high_lod: types.SimpleNamespace(models=[types.SimpleNamespace(geometries=geometries)])})

    def test_three_vertex_dummies_are_filtered_out_when_real_meshes_exist(self):
        # Em componentpeds, slots vazios têm 3 vértices; só as malhas reais do avatar entram no filtro.
        data = types.SimpleNamespace(drawables={
            "uppr_000_u": self.make_drawable([1200, 800]),
            "head_000_r": self.make_drawable([3]),
            "lowr_000_u": self.make_drawable([3]),
        })
        self.assertEqual(vtoon_geometry.geometry(data), [(2400, 72, 57600), (3600, 72, 86400)])

    def test_tiny_synthetic_mesh_still_works_when_no_larger_mesh_exists(self):
        # Sem malhas maiores (teste sintético), o fallback mantém a linha de 3 vértices.
        data = types.SimpleNamespace(drawables={"uppr_000_u": self.make_drawable([3])})
        self.assertEqual(vtoon_geometry.geometry(data), [(9, 72, 216)])

    def test_geometry_filter_limits_allow_more_than_256_and_refuse_above_cap(self):
        # The plugin has independent limits for geometry rows and distinct index counts.
        data = types.SimpleNamespace(drawables={"uppr_000_u": self.make_drawable(range(10, 312))})
        self.assertEqual(len(vtoon_geometry.geometry(data)), 302)
        overflow_data = types.SimpleNamespace(
            drawables={"uppr_000_u": self.make_drawable(range(10, 10 + vtoon_geometry.MAX_GEOMETRIES + 1))}
        )
        with self.assertRaises(ValueError):
            vtoon_geometry.geometry(overflow_data)
        with tempfile.TemporaryDirectory() as tmp_dir:
            output_path = Path(tmp_dir) / "VToonTrace.txt"
            limit_rows = [(3 * (index + 1), 72, 72 * (index + 1)) for index in range(256)]
            vtoon_geometry.write_filter(limit_rows, output_path, "vtoon-forward")
            self.assertIn("vtoon-forward", output_path.read_text(encoding="ascii"))
            with self.assertRaises(ValueError):
                vtoon_geometry.write_filter([*limit_rows, (999999, 72, 72)], output_path, "vtoon-forward")


class Gen9SkeletonAndMatrixSetTest(unittest.TestCase):
    """Testa o teto de 255 matrizes (gBoneMtx[255]), fronteiras 255/256/340 ossos e m_SharedMatrixSet em Gen9."""

    def setUp(self):
        if numpy is None:
            self.skipTest("numpy is not installed")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.patches = contextlib.ExitStack()
        self.addCleanup(self.patches.close)
        self.fake_gen8 = types.ModuleType("pymateria.gta5.gen8")
        self.fake_gen9 = types.ModuleType("pymateria.gta5.gen9")
        fake_gta5 = types.ModuleType("pymateria.gta5")
        fake_gta5.gen8 = self.fake_gen8
        fake_gta5.gen9 = self.fake_gen9
        fake_pymateria = types.ModuleType("pymateria")
        fake_pymateria.__path__ = []
        fake_pymateria.gta5 = fake_gta5
        fake_szio_gta5 = types.ModuleType("szio.gta5")
        fake_szio_gta5.AssetFormat = fake_szio_gta5.AssetTarget = fake_szio_gta5.AssetVersion = None
        fake_szio_gta5.save_asset = fake_szio_gta5.try_load_asset = None
        fake_szio_shader = types.ModuleType("szio.gta5.shader")
        fake_szio_shader.ShaderManager = type("ShaderManager", (), {})
        fake_szio = types.ModuleType("szio")
        fake_szio.__path__ = []
        fake_szio.gta5 = fake_szio_gta5
        stub_modules = {
            "pymateria": fake_pymateria,
            "pymateria.gta5": fake_gta5,
            "pymateria.gta5.gen8": self.fake_gen8,
            "pymateria.gta5.gen9": self.fake_gen9,
            "szio": fake_szio,
            "szio.gta5": fake_szio_gta5,
            "szio.gta5.shader": fake_szio_shader,
        }
        self.patches.enter_context(patch.object(sys, "path", list(sys.path)))
        self.patches.enter_context(patch.dict(os.environ, {"VRC2GTAV_GEN9_SITE": str(self.root)}))
        os.environ.pop("VRC2GTAV_GEN9_ALLOW_PAGE_GROWTH", None)
        self.patches.enter_context(patch.dict(sys.modules, stub_modules))
        sys.modules.pop("enhanced.gen9_worker", None)
        self.worker = importlib.import_module("enhanced.gen9_worker")

    def make_skeleton(self, bone_names):
        bones = [types.SimpleNamespace(name=bone_name, id=index, default_scale=(1.0, 1.0, 1.0, 1.0))
                 for index, bone_name in enumerate(bone_names)]
        return types.SimpleNamespace(get_bones=lambda: list(bones))

    def make_drawable(self, bone_names, vertex_indices, vertex_weights=None, matrix_count=None, matrix_palette=None):
        vertex_dtype = numpy.dtype([("BLEND_INDICES0", numpy.uint8, (4,)), ("BLEND_WEIGHT0", numpy.uint8, (4,))])
        vertex_buffer = numpy.zeros(len(vertex_indices), dtype=vertex_dtype)
        for row_index, idx_row in enumerate(vertex_indices):
            vertex_buffer["BLEND_INDICES0"][row_index] = idx_row
            if vertex_weights is not None:
                vertex_buffer["BLEND_WEIGHT0"][row_index] = vertex_weights[row_index]
            else:
                vertex_buffer["BLEND_WEIGHT0"][row_index] = (255, 0, 0, 0)
        resolved_count = len(bone_names) if (matrix_count is None and bone_names is not None) else (matrix_count or 0)
        resolved_palette = list(range(resolved_count)) if matrix_palette is None else list(matrix_palette)
        geometry_item = types.SimpleNamespace(
            vb=types.SimpleNamespace(buffer=vertex_buffer),
            matrix_palette=resolved_palette,
        )
        model_item = types.SimpleNamespace(matrix_count=resolved_count, geometries=[geometry_item])
        lod_item = types.SimpleNamespace(models=[model_item])
        skeleton = self.make_skeleton(bone_names) if bone_names is not None else None
        return types.SimpleNamespace(skeleton=skeleton, lods={"HIGH": lod_item})

    def write_synthetic_yft(
        self,
        path: Path,
        bone_count: int,
        *,
        matrix_offset: int = 0x4000,
        matrix_count: int = 0,
        matrix_capacity: int = 0,
        bucket_counts=None,
        base_shift: int = 0,
        rsc_version: int = 171,
        gfx_flags: int = 0,
    ) -> Path:
        # Layout RSC7 sintetico com base_unit = 0x200 << base_shift (com base_shift=1: s0=16 KiB, s1=8 KiB).
        if bucket_counts is None:
            bucket_counts = [0, 0, 0, 0, 2, 0, 0, 0, 0]  # duas paginas de 16 KiB com base_shift=1
            base_shift = 1
        sys_flags = self.worker.encode_rsc7_pages(0, base_shift, bucket_counts)
        sys_layout = self.worker.decode_rsc7_pages(sys_flags)
        gfx_layout = self.worker.decode_rsc7_pages(gfx_flags)
        payload = bytearray(sys_layout["total_bytes"] + gfx_layout["total_bytes"])
        struct.pack_into("<Q", payload, self.worker.FRAG_BONE_COUNT_OFFSET, bone_count)
        if matrix_offset is not None:
            struct.pack_into("<Q", payload, self.worker.FRAG_SHARED_MATRIX_PTR_OFFSET, 0x50000000 | matrix_offset)
            payload[matrix_offset + self.worker.MATRIX_SET_COUNT_OFFSET] = matrix_count
            payload[matrix_offset + self.worker.MATRIX_SET_CAPACITY_OFFSET] = matrix_capacity
        packer = zlib.compressobj(6, zlib.DEFLATED, -15)
        compressed = packer.compress(bytes(payload)) + packer.flush()
        header = struct.pack("<4sIII", b"RSC7", rsc_version, sys_flags, gfx_flags)
        path.write_bytes(header + compressed)
        return path

    def install_fake_drawable_io(self, dictionary):
        exported = []
        self.fake_gen9.DrawableDictionary = types.SimpleNamespace(
            import_rsc=lambda _path: types.SimpleNamespace(result=dictionary),
            export_rsc=lambda asset, target: exported.append((asset, Path(target))),
        )
        return exported

    def install_fake_fragment_io(self, bone_names, shared_matrix_count=None):
        exported = []
        matrix_set = (
            types.SimpleNamespace(matrices=[object()] * shared_matrix_count)
            if shared_matrix_count is not None
            else None
        )
        fragment = types.SimpleNamespace(
            client_class_id=7,
            shared_matrix_set=matrix_set,
            drawable=types.SimpleNamespace(
                skeleton_type=types.SimpleNamespace(value=1),
                skeleton=self.make_skeleton(bone_names),
            ),
        )
        self.fake_gen9.Fragment = types.SimpleNamespace(
            import_rsc=lambda _path: types.SimpleNamespace(result=fragment),
            export_rsc=lambda asset, target: exported.append((asset, Path(target))),
        )
        return fragment, exported

    def test_flat_multi_drawable_rebind_uses_each_source_palette_and_rejects_256(self):
        path = self.root / "ig_chef.ydd"
        for total in (255, 256):
            names = [f"bone_{index}" for index in range(total)]
            position = {name: index for index, name in enumerate(names)}
            body = self.make_drawable(names, [(0, 1, 255, 0)] * 10, [(128, 127, 0, 0)] * 10,
                                      matrix_count=2, matrix_palette=[254, 17])
            dummy = self.make_drawable([names[13]], [(0, 0, 0, 0)] * 3)
            dictionary = types.SimpleNamespace(drawables={100: body, 200: dummy})
            exports = self.install_fake_drawable_io(dictionary)
            if total == 256:
                with self.assertRaisesRegex(SystemExit, "componentped.*255.*256"):
                    self.worker.rebind(path, position, total, names, component=True)
                self.assertFalse(exports)
                self.assertIsNotNone(body.skeleton)
                continue
            self.worker.rebind(path, position, total, names, component=True)
            self.assertEqual(len(exports), 1)
            self.assertEqual(set(exports[0][0].drawables), {100, 200})
            for drawable, expected in ((body, (254, 17, 0, 0)), (dummy, (13, 0, 0, 0))):
                self.assertIsNone(drawable.skeleton)
                model = drawable.lods["HIGH"].models[0]
                self.assertEqual(model.matrix_count, 255)
                self.assertEqual(model.geometries[0].matrix_palette, list(range(255)))
                for row in model.geometries[0].vb.buffer["BLEND_INDICES0"]:
                    self.assertEqual(tuple(row), expected)

    def test_flat_componentped_keeps_the_fragment_skeleton_only_in_the_head_drawable(self):
        # ig_maude, ig_tanisha and ig_chef: the game ships the skeleton of the fragment in head_000_r alone, the other drawables without one
        # (the export of the avatar gives every drawable a copy: they are dropped).
        path = self.root / "ig_maude.ydd"
        names = [f"bone_{index}" for index in range(198)]
        position = {name: index for index, name in enumerate(names)}
        head_key = self.worker.joaat("head_000_r")

        def skeleton_of(count):
            return types.SimpleNamespace(get_bones=lambda: [types.SimpleNamespace(name=name) for name in names[:count]])

        def drawables():
            head = self.make_drawable(names, [(0, 1, 255, 0)] * 10, [(128, 127, 0, 0)] * 10, matrix_count=2, matrix_palette=[197, 17])
            other = self.make_drawable(names, [(0, 1, 255, 0)] * 10, [(128, 127, 0, 0)] * 10, matrix_count=2, matrix_palette=[197, 17])
            return head, other  # both come out of the export with a skeleton of their own

        head, other = drawables()
        fragment_skeleton = skeleton_of(198)
        self.install_fake_drawable_io(types.SimpleNamespace(drawables={head_key: head, 200: other}))
        self.worker.rebind(path, position, 198, names, component=True, fragment_skeleton=fragment_skeleton)
        self.assertIs(head.skeleton, fragment_skeleton)  # the kept skeleton is the fragment's, in the order the rewritten indices use
        self.assertIsNone(other.skeleton)
        for drawable in (head, other):
            model = drawable.lods["HIGH"].models[0]
            self.assertEqual(model.matrix_count, 198)
            for row in model.geometries[0].vb.buffer["BLEND_INDICES0"]:
                self.assertEqual(tuple(row), (197, 17, 0, 0))
        head, other = drawables()  # a streamed ped does not get one, whatever the call passes
        self.install_fake_drawable_io(types.SimpleNamespace(drawables={head_key: head, 200: other}))
        self.worker.rebind(path, position, 198, names, component=False, fragment_skeleton=fragment_skeleton)
        self.assertIsNone(head.skeleton)
        head, other = drawables()  # and a skeleton that does not hold the bones of the fragment is refused
        self.install_fake_drawable_io(types.SimpleNamespace(drawables={head_key: head, 200: other}))
        with self.assertRaisesRegex(SystemExit, "kept embedded skeleton must hold the 198 bones"):
            self.worker.rebind(path, position, 198, names, component=True, fragment_skeleton=skeleton_of(100))

    def test_the_head_drawable_is_found_by_hash_text_or_by_name_and_missing_head_is_refused(self):
        # audits of 29/12/2026 (Codex, agy): a key that did not read as 0x... was taken for "not the head" and EVERY drawable lost the skeleton, and the checks accepted it
        path = self.root / "ig_chef.ydd"
        names = [f"bone_{index}" for index in range(198)]
        position = {name: index for index, name in enumerate(names)}
        head_hash = self.worker.joaat("head_000_r")
        fragment_skeleton = types.SimpleNamespace(get_bones=lambda: [types.SimpleNamespace(name=name) for name in names])
        self.assertEqual(self.worker.drawable_key_value(head_hash), head_hash)
        self.assertEqual(self.worker.drawable_key_value(f"HashString(0x{head_hash:X})"), head_hash)
        self.assertEqual(self.worker.drawable_key_value("head_000_r"), head_hash)  # the name, as some builds of the library print the key
        self.assertEqual(self.worker.drawable_key_value("HashString(head_000_r)"), head_hash)
        self.assertEqual(self.worker.drawable_key_value("HashString(???)"), -1)  # unreadable: -1, and the build stops further on
        # the whole text, not any piece of it (audit round 3): a quoted name, the number of the API, and text that only CONTAINS a hash is not a key
        self.assertEqual(self.worker.drawable_key_value("HashString('head_000_r')"), head_hash)
        self.assertEqual(self.worker.drawable_key_value('HashString("head_000_r")'), head_hash)
        self.assertEqual(self.worker.drawable_key_value(types.SimpleNamespace(hash=head_hash)), head_hash)
        self.assertEqual(self.worker.drawable_key_value("junk 0x1234 junk"), -1)
        self.assertEqual(self.worker.drawable_key_value("Other(0x1234)"), -1)  # only the wrapper the library prints
        self.assertEqual(self.worker.drawable_key_value("HashString('head_000_r)"), -1)  # a quote without its pair
        self.assertEqual(self.worker.drawable_key_value("HashString(''head_000_r'')"), -1)
        self.assertEqual(self.worker.drawable_key_value("HashString(0x12G4)"), -1)
        self.assertEqual(self.worker.drawable_key_value(True), -1)
        for spelling in ("head_000_r", f"HashString(0x{head_hash:x})"):
            head = self.make_drawable(names, [(0, 1, 255, 0)] * 10, [(128, 127, 0, 0)] * 10, matrix_count=2, matrix_palette=[197, 17])
            other = self.make_drawable(names, [(0, 1, 255, 0)] * 10, [(128, 127, 0, 0)] * 10, matrix_count=2, matrix_palette=[197, 17])
            self.install_fake_drawable_io(types.SimpleNamespace(drawables={spelling: head, "uppr_000_r": other}))
            self.worker.KEPT_SKELETONS.clear()
            self.worker.rebind(path, position, 198, names, component=True, fragment_skeleton=fragment_skeleton)
            self.assertIs(head.skeleton, fragment_skeleton, spelling)
            self.assertIsNone(other.skeleton, spelling)
            self.assertEqual(self.worker.KEPT_SKELETONS, ["ig_chef.ydd"], spelling)
        # a dictionary where no key says head_000_r keeps nothing: the count is 0 and the guard of the build refuses it
        only = self.make_drawable(names, [(0, 1, 255, 0)] * 10, [(128, 127, 0, 0)] * 10, matrix_count=2, matrix_palette=[197, 17])
        self.install_fake_drawable_io(types.SimpleNamespace(drawables={"HashString(???)": only}))
        self.worker.KEPT_SKELETONS.clear()
        self.worker.rebind(path, position, 198, names, component=True, fragment_skeleton=fragment_skeleton)
        self.assertEqual(self.worker.KEPT_SKELETONS, [])
        with self.assertRaisesRegex(SystemExit, "exactly one drawable \\(head_000_r\\), this build kept it in 0"):
            self.worker.require_one_flat_skeleton("ig_chef", True, 198, len(self.worker.KEPT_SKELETONS), "this build kept it in")
        with self.assertRaisesRegex(SystemExit, "the files written, read back, hold it in 2"):
            self.worker.require_one_flat_skeleton("ig_chef", True, 198, 2, "the files written, read back, hold it in")
        self.worker.require_one_flat_skeleton("ig_chef", True, 198, 1, "x")  # exactly one: fine
        self.worker.require_one_flat_skeleton("ig_wade", False, 198, 0, "x")  # a streamed ped has none and needs none
        self.worker.require_one_flat_skeleton("ig_big", True, 300, 0, "x")  # above the direct limit the embedded skeletons are the ones of the component, another path

    def run_flat_job(self, make_dictionary, after_export=None):
        """The whole job of a flat ped over fakes: `make_dictionary(head_key)` is what the body .ydd holds; `after_export(dictionary)` changes what the next read of the written file gives."""
        names = ["root", "head"]
        self.install_fake_fragment_io(names)
        fragment = self.write_synthetic_yft(self.root / "ig_chef.yft", 2, matrix_offset=None)
        body = self.root / "ig_chef.ydd"
        body.write_bytes(b"dictionary")
        head_key = self.worker.joaat("head_000_r")  # a flat ped has its head drawable (it keeps the skeleton of the fragment: the build refuses one without)
        dictionary = make_dictionary(names, head_key)
        exported = self.install_fake_drawable_io(dictionary)
        if after_export is not None:
            original = self.fake_gen9.DrawableDictionary.export_rsc
            self.fake_gen9.DrawableDictionary.export_rsc = lambda asset, target: (original(asset, target), after_export(asset))
        job = self.root / "job.json"
        job.write_text(json.dumps({
            "ped": "ig_chef", "flat": True, "body_name": body.name, "enhanced_dir": str(self.root),
            "sources": {body.name: str(body), fragment.name: str(fragment)}, "out": str(self.root / "result"),
        }), encoding="utf-8")
        animator = types.SimpleNamespace(apply_startup_pose=lambda *args: False, write_mesh_keys=lambda *args: None)
        with patch.dict(sys.modules, animator_gen9=animator), patch.object(self.worker, "convert", self.worker.shutil.copyfile), \
                patch.object(self.worker, "drawable_key", side_effect=AssertionError("single drawable lookup")), patch("builtins.print"):
            self.worker.main(str(job))
        return exported, head_key

    def test_flat_job_keeps_all_drawable_keys(self):
        exported, head_key = self.run_flat_job(lambda names, head_key: types.SimpleNamespace(drawables={
            head_key: self.make_drawable(names, [(0, 0, 0, 0)] * 10),
            102: self.make_drawable(names, [(1, 0, 0, 0)] * 3),
        }))
        self.assertEqual(set(exported[0][0].drawables), {head_key, 102})

    def test_flat_job_without_head_drawable_is_refused_by_the_guard_of_the_build(self):
        # audits of 29/12/2026: no drawable carried the key of head_000_r, so every one lost the skeleton and the build went on; the first guard (right after the rebind) says it
        with self.assertRaisesRegex(SystemExit, "exactly one drawable \\(head_000_r\\), this build kept it in 0"):
            self.run_flat_job(lambda names, head_key: types.SimpleNamespace(drawables={
                101: self.make_drawable(names, [(0, 0, 0, 0)] * 10),
                102: self.make_drawable(names, [(1, 0, 0, 0)] * 3),
            }))

    def test_flat_job_whose_written_files_lost_the_skeleton_is_refused_by_the_read_back_guard(self):
        # the build kept it (first guard passes) but the file that was written does not hold it when it is read again: the second guard says it
        def lose_skeleton(asset):
            for drawable in asset.drawables.values():
                drawable.skeleton = None
        with self.assertRaisesRegex(SystemExit, "the files written, read back, hold it in 0"):
            self.run_flat_job(lambda names, head_key: types.SimpleNamespace(drawables={
                head_key: self.make_drawable(names, [(0, 0, 0, 0)] * 10),
                102: self.make_drawable(names, [(1, 0, 0, 0)] * 3),
            }), after_export=lose_skeleton)

    def test_flat_job_whose_written_skeleton_has_other_bones_or_sits_in_another_drawable_is_refused(self):
        # audit round 3 (Codex #7): the count of skeletons passed a file whose head carried the bones of something else, or a skeleton that moved to another drawable
        def dictionary(names, head_key):
            return types.SimpleNamespace(drawables={head_key: self.make_drawable(names, [(0, 0, 0, 0)] * 10), 102: self.make_drawable(names, [(1, 0, 0, 0)] * 3)})

        head_hash = self.worker.joaat("head_000_r")

        def other_bones(asset):
            asset.drawables[head_hash].skeleton = self.make_skeleton(["head", "root"])

        with self.assertRaisesRegex(SystemExit, "does not hold the bones of the fragment, with their ids, in its order"):
            self.run_flat_job(dictionary, after_export=other_bones)

        def other_ids(asset):
            skeleton = self.make_skeleton(["root", "head"])
            for bone in skeleton.get_bones():
                bone.id = 77  # same names in the same order, other ids
            asset.drawables[head_hash].skeleton = skeleton

        with self.assertRaisesRegex(SystemExit, "does not hold the bones of the fragment, with their ids, in its order"):
            self.run_flat_job(dictionary, after_export=other_ids)

        def moved(asset):
            asset.drawables[102].skeleton = asset.drawables[head_hash].skeleton
            asset.drawables[head_hash].skeleton = None

        with self.assertRaisesRegex(SystemExit, "is not in the head_000_r drawable"):
            self.run_flat_job(dictionary, after_export=moved)

    def test_direct_rebind_refuses_active_slot_outside_compact_palette(self):
        names = ["head", "jaw", "root"]
        drawable = self.make_drawable(names, [(2, 0, 0, 0)], matrix_palette=[2, 1])
        exports = self.install_fake_drawable_io(types.SimpleNamespace(drawables={123: drawable}))
        with self.assertRaisesRegex(SystemExit, "outside.*source palette"):
            self.worker.rebind(self.root / "test.ydd", dict(zip(names, range(3))), 3, names)
        self.assertFalse(exports)

    def test_embedded_ignores_only_slots_with_explicit_zero_weight(self):
        drawable = self.make_drawable(["root", "head"], [(1, 255, 0, 0)])
        model = drawable.lods["HIGH"].models[0]
        geometry = model.geometries[0]
        validate = self.worker.validate_drawable_skinning
        validate("test", drawable, False, 340)
        geometry.vb.buffer["BLEND_WEIGHT0"][:] = 0
        validate("test", drawable, False, 340)
        geometry.vb.buffer = geometry.vb.buffer[["BLEND_INDICES0"]]
        with self.assertRaisesRegex(SystemExit, "bone index 255"):
            validate("test", drawable, False, 340)
        geometry.vb.buffer["BLEND_INDICES0"][:] = 0
        model.matrix_count = 1
        with self.assertRaisesRegex(SystemExit, "palette length"):
            validate("test", drawable, False, 340)

    def test_animator_bounds_and_reexport_signature(self):
        path = self.root / "test.yft"
        for count in (0, 1, 512, 513):
            names = [f"bone_{index}" for index in range(count)]
            self.install_fake_fragment_io(names)
            self.write_synthetic_yft(path, count, matrix_offset=None)
            if count in (1, 512):
                self.assertEqual(self.worker.prepare_fragment_skeleton(path)[0], names)
            else:
                with self.assertRaisesRegex(SystemExit, "1..512"):
                    self.worker.prepare_fragment_skeleton(path)
        for change in ("name", "tag", "count", "matrices"):
            fragment, _exports = self.install_fake_fragment_io(["head", "jaw"], 1)
            self.write_synthetic_yft(path, 2, matrix_count=2, matrix_capacity=2)

            def altered(asset, _target):
                bones = asset.drawable.skeleton.get_bones()
                if change == "name":
                    bones[0].name = "other"
                elif change == "tag":
                    bones[0].id = 500
                elif change == "count":
                    asset.drawable.skeleton = self.make_skeleton(["head"])
                else:
                    asset.shared_matrix_set.matrices.pop()

            self.fake_gen9.Fragment.export_rsc = altered
            with self.subTest(change=change), self.assertRaisesRegex(SystemExit, "round-trip"):
                self.worker.prepare_fragment_skeleton(path)

    def test_direct_limit_matches_rage_255_matrix_cap(self):
        self.assertEqual(self.worker.DIRECT_LIMIT, 255)

    def test_exact_255_bones_with_255_matrices_uses_direct_rebind(self):
        # Esqueleto no teto exato de 255 ossos: entra no modo direto (indices 0..254) e descarta o esqueleto embutido.
        fragment_bones = [f"bone_{index:03d}" for index in range(255)]
        embedded_bones = [fragment_bones[254], fragment_bones[0], fragment_bones[100]]
        drawable = self.make_drawable(
            embedded_bones,
            vertex_indices=[(0, 1, 2, 0), (2, 0, 0, 0)],
            vertex_weights=[(200, 55, 0, 0), (255, 0, 0, 0)],
        )
        dictionary = types.SimpleNamespace(drawables={"uppr_000_u": drawable})
        exported_drawables = self.install_fake_drawable_io(dictionary)
        self.install_fake_fragment_io(fragment_bones, shared_matrix_count=255)
        yft_path = self.write_synthetic_yft(self.root / "story_255.yft", 255, matrix_offset=0x4000, matrix_count=255, matrix_capacity=255)

        loaded_bones, matrix_info = self.worker.prepare_fragment_skeleton(yft_path)
        self.assertEqual(len(loaded_bones), 255)
        self.assertEqual(matrix_info["matrix_count"], 255)
        self.assertFalse(matrix_info["rewritten"])

        position = {name: index for index, name in enumerate(loaded_bones)}
        moved = self.worker.rebind(self.root / "uppr_000_u.ydd", position, 255, fragment_bones)
        self.assertGreater(moved, 0)
        self.assertEqual(len(exported_drawables), 1)
        self.assertIsNone(drawable.skeleton)
        model = drawable.lods["HIGH"].models[0]
        self.assertEqual(model.matrix_count, 255)
        self.assertEqual(model.geometries[0].matrix_palette, list(range(255)))
        rebound_rows = model.geometries[0].vb.buffer["BLEND_INDICES0"]
        self.assertEqual(tuple(rebound_rows[0]), (254, 0, 0, 0))
        self.assertEqual(tuple(rebound_rows[1]), (100, 0, 0, 0))

    def test_exact_256_bones_with_255_matrices_switches_to_embedded_skeleton(self):
        # Com 256 ossos (1 acima do teto), o modo direto estouraria gBoneMtx[255]: mantem o esqueleto embutido.
        fragment_bones = [f"bone_{index:03d}" for index in range(256)]
        embedded_bones = [fragment_bones[0], fragment_bones[120], fragment_bones[255]]
        drawable = self.make_drawable(
            embedded_bones,
            vertex_indices=[(0, 2, 0, 0)],
            vertex_weights=[(128, 127, 0, 0)],
        )
        dictionary = types.SimpleNamespace(drawables={"uppr_000_u": drawable})
        exported_drawables = self.install_fake_drawable_io(dictionary)
        self.install_fake_fragment_io(fragment_bones, shared_matrix_count=255)
        yft_path = self.write_synthetic_yft(self.root / "story_256.yft", 256, matrix_offset=0x4000, matrix_count=255, matrix_capacity=255)

        loaded_bones, matrix_info = self.worker.prepare_fragment_skeleton(yft_path)
        self.assertEqual(len(loaded_bones), 256)
        self.assertEqual(matrix_info["matrix_count"], 255)
        self.assertFalse(matrix_info["rewritten"])

        position = {name: index for index, name in enumerate(loaded_bones)}
        moved = self.worker.rebind(self.root / "uppr_000_u.ydd", position, 256, fragment_bones)
        self.assertEqual(moved, 0)
        self.assertEqual(exported_drawables, [])
        self.assertIsNotNone(drawable.skeleton)
        self.assertEqual(drawable.lods["HIGH"].models[0].matrix_count, 3)

    def test_cutscene_340_bones_with_255_matrices_passes_embedded_validation(self):
        # Caso real dos peds de cutscene (340 ossos no .yft, 255 matrizes na pagina de 16 KiB, .ydd com ~160 ossos embutidos).
        fragment_bones = [f"bone_{index:03d}" for index in range(340)]
        embedded_bones = [fragment_bones[index] for index in range(60)] + [fragment_bones[index] for index in range(240, 340)]
        drawable = self.make_drawable(
            embedded_bones,
            vertex_indices=[(0, 159, 0, 0), (59, 100, 0, 0)],
            vertex_weights=[(128, 127, 0, 0), (200, 55, 0, 0)],
        )
        dictionary = types.SimpleNamespace(drawables={"uppr_000_u": drawable})
        exported_drawables = self.install_fake_drawable_io(dictionary)
        self.install_fake_fragment_io(fragment_bones, shared_matrix_count=255)
        yft_path = self.write_synthetic_yft(self.root / "cutscene_340.yft", 340, matrix_offset=0x4000, matrix_count=255, matrix_capacity=255)

        loaded_bones, matrix_info = self.worker.prepare_fragment_skeleton(yft_path)
        self.assertEqual(len(loaded_bones), 340)
        self.assertEqual(matrix_info["matrix_count"], 255)
        self.assertEqual(matrix_info["required_end"], 0x4000 + 0x20 + 340 * 0x30)
        self.assertLessEqual(matrix_info["required_end"], matrix_info["page_end"])
        self.assertFalse(matrix_info["expanded"])
        self.assertFalse(matrix_info["rewritten"])

        position = {name: index for index, name in enumerate(loaded_bones)}
        moved = self.worker.rebind(self.root / "uppr_000_u.ydd", position, 340, fragment_bones)
        self.assertEqual(moved, 0)
        self.assertEqual(exported_drawables, [])
        self.worker.validate_drawable_skinning("uppr_000_u.ydd", drawable, direct=False, total=340)

    def test_validation_refuses_embedded_drawable_needing_more_than_255_matrices(self):
        # Qualquer .ydd que tente usar >255 ossos, matrix_count>255, matrix_palette>255 ou indice 255 precisa falhar com SystemExit.
        fragment_bones = [f"bone_{index:03d}" for index in range(340)]
        position = {name: index for index, name in enumerate(fragment_bones)}

        oversized_bones = [f"bone_{index:03d}" for index in range(256)]
        oversized_drawable = self.make_drawable(oversized_bones, vertex_indices=[(0, 254, 0, 0)])
        self.install_fake_drawable_io(types.SimpleNamespace(drawables={"uppr_000_u": oversized_drawable}))
        with self.assertRaisesRegex(SystemExit, "exceeding the 255-matrix skinning limit"):
            self.worker.rebind(self.root / "uppr_000_u.ydd", position, 340, fragment_bones)

        bad_count_drawable = self.make_drawable(fragment_bones[:160], vertex_indices=[(0, 1, 0, 0)], matrix_count=256, matrix_palette=list(range(160)))
        with self.assertRaisesRegex(SystemExit, "model matrix_count 256 exceeds the 255-matrix"):
            self.worker.validate_drawable_skinning("uppr_000_u.ydd", bad_count_drawable, direct=False, total=340)

        bad_palette_drawable = self.make_drawable(fragment_bones[:160], vertex_indices=[(0, 1, 0, 0)], matrix_count=160, matrix_palette=list(range(256)))
        with self.assertRaisesRegex(SystemExit, "geometry matrix_palette has 256 entries"):
            self.worker.validate_drawable_skinning("uppr_000_u.ydd", bad_palette_drawable, direct=False, total=340)

        bad_index_drawable = self.make_drawable(fragment_bones[:255], vertex_indices=[(255, 0, 0, 0)])
        with self.assertRaisesRegex(SystemExit, "bone index 255 outside"):
            self.worker.validate_drawable_skinning("uppr_000_u.ydd", bad_index_drawable, direct=False, total=340)

        missing_skeleton_drawable = self.make_drawable(None, vertex_indices=[(0, 0, 0, 0)], matrix_count=1, matrix_palette=[0])
        self.install_fake_drawable_io(types.SimpleNamespace(drawables={"uppr_000_u": missing_skeleton_drawable}))
        with self.assertRaisesRegex(SystemExit, "needs the component's embedded skeleton"):
            self.worker.rebind(self.root / "uppr_000_u.ydd", position, 256, fragment_bones[:100])

    def test_native_gen9_shared_matrix_set_null_expand_and_overflow_refusal(self):
        # 1) m_SharedMatrixSet nulo (protagonistas, ig_wade, ig_tracydisanto): aceito sem alteracao.
        null_yft = self.write_synthetic_yft(self.root / "player_zero.yft", 485, matrix_offset=None)
        null_info = self.worker.ensure_yft_shared_matrix_set(null_yft, expected_bones=485)
        self.assertEqual(null_info["matrix_count"], 0)
        self.assertFalse(null_info["rewritten"])

        # A short allocation must be re-exported by PyMateria, never fixed by increasing raw counts.
        for count, capacity in ((100, 100), (220, 100), (100, 220)):
            short = self.write_synthetic_yft(self.root / "short.yft", 220, matrix_count=count, matrix_capacity=capacity)
            before = short.read_bytes()
            with self.assertRaisesRegex(SystemExit, "count, capacity"):
                self.worker.ensure_yft_shared_matrix_set(short, expected_bones=220)
            self.assertEqual(short.read_bytes(), before)

        # 3) Overflow sem expansao segura (341 ossos na primeira pagina de 16 KiB de duas paginas s0): recusa com SystemExit.
        overflow_yft = self.write_synthetic_yft(
            self.root / "cutscene_341_overflow.yft",
            341,
            matrix_offset=0x4000,
            matrix_count=255,
            matrix_capacity=255,
            bucket_counts=[0, 0, 0, 0, 2, 0, 0, 0, 0],  # duas paginas irmas no mesmo bucket s0 nao podem ser redimensionadas
            base_shift=1,
        )
        with self.assertRaisesRegex(SystemExit, "m_SharedMatrixSet does not fit"):
            self.worker.ensure_yft_shared_matrix_set(overflow_yft, expected_bones=341)

        # 4) Divergencia entre cabecalho bruto (+0x130) e contagem do PyMateria: recusa com SystemExit.
        with self.assertRaisesRegex(SystemExit, "does not match skeleton bone count"):
            self.worker.ensure_yft_shared_matrix_set(null_yft, expected_bones=480)

    def test_bad_reexport_leaves_original_fragment_intact(self):
        path = self.write_synthetic_yft(self.root / "short.yft", 340, matrix_count=200, matrix_capacity=200)
        before = path.read_bytes()
        self.install_fake_fragment_io([f"bone_{index}" for index in range(340)], 200)

        def occupied_export(_asset, target):
            candidate = self.write_synthetic_yft(Path(target), 340, matrix_count=255, matrix_capacity=255)
            data = candidate.read_bytes()
            payload = bytearray(zlib.decompress(data[16:], -15))
            payload[0x7100] = 1
            candidate.write_bytes(data[:16] + zlib.compress(payload)[2:-4])

        self.fake_gen9.Fragment.export_rsc = occupied_export
        with self.assertRaisesRegex(SystemExit, "other data"):
            self.worker.prepare_fragment_skeleton(path)
        self.assertEqual(path.read_bytes(), before)

    def test_real_cutscene_layout_checks_references_even_when_no_resize_is_needed(self):
        path = self.root / "cutscene.yft"
        for total, offset, occupied, expected in (
            (358, 0x18000, "name", "other data"), (358, 0x18000, "pointer", "pointer target"),
            (340, 0x18000, "name", "other data"), (340, 0x18000, "pointer", "pointer target"),
            (330, 0x18010, "none", "page start"), (358, 0x18000, "none", None),
        ):
            payload = bytearray(0x1C000)
            struct.pack_into("<Q", payload, 0x130, total)
            struct.pack_into("<Q", payload, 0xA8, 0x50000000 + offset)
            payload[offset + 16:offset + 18] = bytes((255, 255))
            target = 0x1BFE0 if total == 358 else 0x1B040
            if occupied != "none":
                struct.pack_into("<Q", payload, 0x6D48, 0x50000000 + target)
            if occupied == "name":
                payload[target:target + 9] = b"RB_Neck_1"
            original = struct.pack("<4sIII", b"RSC7", 171, 0xA0000980, 0xB0000000) + zlib.compress(payload)[2:-4]
            path.write_bytes(original)
            if not expected:
                with self.assertRaisesRegex(SystemExit, "340"):
                    self.worker.ensure_yft_shared_matrix_set(path, total)
                self.assertEqual(path.read_bytes(), original)
            with patch.dict(os.environ, VRC2GTAV_GEN9_ALLOW_PAGE_GROWTH="1"):
                if expected:
                    with self.assertRaisesRegex(SystemExit, expected):
                        self.worker.ensure_yft_shared_matrix_set(path, total)
                    self.assertEqual(path.read_bytes(), original)
                else:
                    self.assertTrue(self.worker.ensure_yft_shared_matrix_set(path, total)["expanded"])
                    self.assertFalse(self.worker.ensure_yft_shared_matrix_set(path, total)["rewritten"])

    def test_intermediate_page_cannot_grow(self):
        path = self.write_synthetic_yft(self.root / "middle.yft", 358, matrix_count=255, matrix_capacity=255,
                                        bucket_counts=[0, 0, 0, 0, 2, 1, 0, 0, 0], base_shift=1)
        before = path.read_bytes()
        with patch.dict(os.environ, VRC2GTAV_GEN9_ALLOW_PAGE_GROWTH="1"), self.assertRaisesRegex(SystemExit, "non-trailing"):
            self.worker.ensure_yft_shared_matrix_set(path, 358)
        self.assertEqual(path.read_bytes(), before)

    def test_grow_shared_matrix_set_and_restore_fragment_respect_255_cap(self):
        short_set = types.SimpleNamespace(matrices=[1, 2])
        self.assertTrue(self.worker.grow_shared_matrix_set(short_set, 340))
        self.assertEqual(len(short_set.matrices), 255)
        self.assertFalse(self.worker.grow_shared_matrix_set(short_set, 340))

        too_large = types.SimpleNamespace(matrices=[1] * 256)
        with self.assertRaisesRegex(SystemExit, "exceeding the 255-matrix uint8 limit"):
            self.worker.grow_shared_matrix_set(too_large, 340)

        bones = [f"bone_{index:03d}" for index in range(300)]
        source_fragment = types.SimpleNamespace(
            client_class_id=9,
            shared_matrix_set=types.SimpleNamespace(matrices=[1] * 100),
            drawable=types.SimpleNamespace(
                skeleton_type=types.SimpleNamespace(value=2),
                skeleton=self.make_skeleton(bones),
            ),
        )
        converted_fragment, exported_fragments = self.install_fake_fragment_io(bones, shared_matrix_count=None)
        converted_fragment.drawable.skeleton_type = 0
        self.fake_gen8.Fragment = types.SimpleNamespace(
            import_rsc=lambda _path: types.SimpleNamespace(result=source_fragment),
        )
        self.worker.restore_fragment(self.root / "gen8.yft", self.root / "gen9.yft")
        self.assertEqual(len(exported_fragments), 1)
        self.assertEqual(len(converted_fragment.shared_matrix_set.matrices), 255)


@unittest.skipUnless(os.environ.get("VRC2GTAV_TEST_CUTSCENE_YFT"), "requires a native cutscene fixture and PyMateria")
class NativeMatrixLayoutTest(unittest.TestCase):
    def test_pymateria_repacked_cutscene_refuses_occupied_space(self):
        import pymateria.gta5 as assets
        import pymateria.gta5.gen9 as native
        worker = importlib.import_module("enhanced.gen9_worker")

        source = Path(os.environ["VRC2GTAV_TEST_CUTSCENE_YFT"])
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, VRC2GTAV_GEN9_ALLOW_PAGE_GROWTH="1"):
            path = Path(folder) / "repacked.yft"
            path.write_bytes(source.read_bytes())
            before = path.read_bytes()
            names, info = worker.prepare_fragment_skeleton(path)
            self.assertEqual(info["matrix_count"], 255)
            self.assertLessEqual(len(names), 340)
            self.assertEqual(path.read_bytes(), before)
            fragment = native.Fragment.import_rsc(str(source)).result
            skeleton = fragment.drawable.skeleton
            count = len(skeleton.get_bones())
            self.assertLessEqual(count, 340)
            self.assertEqual(len(fragment.shared_matrix_set.matrices), 255)
            for total in (358, 370, 400, 446):
                for index in range(count, total):
                    bone = assets.Bone()
                    bone.name = f"PB_Audit_{index:03d}"
                    bone.id = 50000 + index
                    bone.degrees_of_freedom = 0x77
                    bone.default_scale = skeleton.root_bone.default_scale
                    bone.default_rotation = skeleton.root_bone.default_rotation
                    skeleton.root_bone.children.append(bone)
                count = total
                native.Fragment.export_rsc(fragment, str(path))
                before = path.read_bytes()
                payload = zlib.decompress(before[16:], -15)
                self.assertEqual(struct.unpack_from("<Q", payload, 0x130)[0], total)
                offset = struct.unpack_from("<Q", payload, 0xA8)[0] & 0x0FFFFFFF
                flags = struct.unpack_from("<I", before, 8)[0]
                pages = worker.decode_rsc7_pages(flags)["pages"]
                end = next(page["end"] for page in pages if page["start"] <= offset < page["end"])
                if not any(payload[offset + 0x20 + 255 * 48:min(end, offset + 0x20 + total * 48)]):
                    continue
                with self.assertRaisesRegex(SystemExit, "other data|page start"):
                    worker.prepare_fragment_skeleton(path)
                self.assertEqual(path.read_bytes(), before)
                return
            self.fail("PyMateria did not produce an occupied matrix page in the tested layouts")


if __name__ == "__main__":
    unittest.main()
