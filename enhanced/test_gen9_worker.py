"""Source checks for the Gen9 conversion worker, which only runs under Blender's Python."""
from pathlib import Path
import collections
import re
import tempfile
import types
import unittest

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

    def test_flat_componentped_skips_single_drawable_key_rewrite(self):
        # Peds de peça única (componentpeds) têm vários drawables internos e não podem passar por drawable_key() de 1 item.
        text = WORKER.read_text(encoding="utf-8")
        self.assertIn("def body_relative_path(job: dict) -> str:", text)
        self.assertIn("if flat_ped:", text)
        self.assertIn("assert check.drawables", text)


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
        # O filtro aceita >256 geometrias (ex.: 302) e recusa acima do limite do plugin (1024 geometrias / 255 contagens).
        data = types.SimpleNamespace(drawables={"uppr_000_u": self.make_drawable(range(10, 312))})
        self.assertEqual(len(vtoon_geometry.geometry(data)), 302)
        overflow_data = types.SimpleNamespace(
            drawables={"uppr_000_u": self.make_drawable(range(10, 10 + vtoon_geometry.MAX_GEOMETRIES + 1))}
        )
        with self.assertRaises(ValueError):
            vtoon_geometry.geometry(overflow_data)
        with tempfile.TemporaryDirectory() as tmp_dir:
            output_path = Path(tmp_dir) / "VToonTrace.txt"
            limit_rows = [(3 * (index + 1), 72, 72 * (index + 1)) for index in range(vtoon_geometry.MAX_COUNTS)]
            vtoon_geometry.write_filter(limit_rows, output_path, "vtoon-forward")
            self.assertIn("vtoon-forward", output_path.read_text(encoding="ascii"))
            with self.assertRaises(ValueError):
                vtoon_geometry.write_filter([*limit_rows, (999999, 72, 72)], output_path, "vtoon-forward")


if __name__ == "__main__":
    unittest.main()
