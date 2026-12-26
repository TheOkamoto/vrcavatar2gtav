"""The Python writer of the Gen9 sidecar and the C++ reader of the plugin agree on the format."""

from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

from enhanced import u2r_gen9_sidecar as sidecar

REPO = Path(__file__).resolve().parent.parent
READER = REPO.parent / "staging" / "enhanced_vtoon" / "m2_deform_test" / "u2r_gen9_sidecar_test.exe"


def make_mesh(indices, stride, vertices, seed):
    ids = [-1 if vertex % 7 == 0 else vertex * 3 + seed for vertex in range(vertices)]
    original = bytes((position * 31 + seed) & 0xFF for position in range(vertices * stride))
    return sidecar.SidecarMesh(indices, stride, ids, original)


class FormatTest(unittest.TestCase):
    def test_round_trip_keeps_every_field(self):
        meshes = [make_mesh(57999, 72, 40, 1), make_mesh(12000, 64, 25, 3)]
        back = sidecar.unpack(sidecar.pack(meshes))
        self.assertEqual([(mesh.indices, mesh.stride, list(mesh.vertex_ids), mesh.original) for mesh in back],
                         [(mesh.indices, mesh.stride, list(mesh.vertex_ids), mesh.original) for mesh in meshes])

    def test_header_and_trailer_follow_the_documented_layout(self):
        data = sidecar.pack([make_mesh(100, 72, 5, 2)])
        self.assertEqual(data[:4], b"U2GV")
        self.assertEqual(struct.unpack_from("<III", data, 4), (1, 1, 0))
        self.assertEqual(struct.unpack_from("<I", data, len(data) - 4)[0], zlib.crc32(data[:-4]) & 0xFFFFFFFF)

    def test_writer_refuses_what_the_reader_would_refuse(self):
        with self.assertRaises(ValueError):
            sidecar.pack([make_mesh(100, 72, 5, 1), make_mesh(100, 72, 5, 2)])  # the same key twice
        with self.assertRaises(ValueError):
            sidecar.pack([sidecar.SidecarMesh(1, 68, [0, 1], bytes(136))])  # a stride the game does not have
        with self.assertRaises(ValueError):
            sidecar.pack([sidecar.SidecarMesh(1, 72, [0, 1], bytes(100))])  # bytes that do not match the vertices
        with self.assertRaises(ValueError):
            sidecar.pack([sidecar.SidecarMesh(1, 72, [0, -2], bytes(144))])  # an id below minus one

    def test_every_truncation_and_flipped_byte_are_refused(self):
        data = sidecar.pack([make_mesh(57999, 72, 40, 1), make_mesh(6870, 64, 11, 2)])
        for cut in range(len(data)):
            with self.assertRaises(ValueError):
                sidecar.unpack(data[:cut])
        damaged = bytearray(data)
        damaged[len(data) // 2] ^= 1
        with self.assertRaises(ValueError):
            sidecar.unpack(bytes(damaged))

    def test_ids_must_stay_under_the_morph_vertex_count(self):
        data = sidecar.pack([make_mesh(57999, 72, 40, 1)])
        with self.assertRaises(ValueError):
            sidecar.unpack(data, id_limit=30)
        self.assertEqual(len(sidecar.unpack(data, id_limit=1000)), 1)

    def test_morph_set_without_vertices_allows_no_id_but_minus_one(self):
        # a limit of 0 once meant "no limit" and switched the check off for a morph file with no vertices (audit 66: Codex 9, agy 16)
        data = sidecar.pack([make_mesh(57999, 72, 40, 1)])
        with self.assertRaises(ValueError):
            sidecar.unpack(data, id_limit=0)
        mesh = make_mesh(57999, 72, 40, 1)
        free = sidecar.SidecarMesh(mesh.indices, mesh.stride, [-1] * len(mesh.vertex_ids), mesh.original)
        self.assertEqual(len(sidecar.unpack(sidecar.pack([free]), id_limit=0)), 1)
        self.assertEqual(len(sidecar.unpack(data)), 1)  # no limit given: none applied


@unittest.skipUnless(READER.is_file() and sys.platform.startswith("win"), "the C++ reader test is a Windows program built by tools/handoff/enhanced/sidecar_test.bat")
class CrossLanguageTest(unittest.TestCase):
    def test_cpp_reader_sees_what_the_python_writer_wrote(self):
        meshes = [make_mesh(57999, 72, 40, 1), make_mesh(6870, 64, 11, 2), make_mesh(12000, 72, 300, 5)]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "u2r_gen9_vertices.bin"
            path.write_bytes(sidecar.pack(meshes))
            result = subprocess.run([str(READER), "--inspect", str(path)], capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        lines = result.stdout.strip().splitlines()
        self.assertEqual(lines[0], f"meshes={len(meshes)}")
        for line, mesh in zip(lines[1:], meshes):
            expected = (f"mesh {mesh.indices} {mesh.stride} {len(mesh.original)} {mesh.vertex_count} idsum={sum(mesh.vertex_ids)} "
                        f"crc={zlib.crc32(mesh.original) & 0xFFFFFFFF:08X}")
            self.assertEqual(line, expected)

    def test_cpp_reader_refuses_damaged_python_file(self):
        data = bytearray(sidecar.pack([make_mesh(57999, 72, 40, 1)]))
        data[30] ^= 0x10
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "damaged.bin"
            path.write_bytes(bytes(data))
            result = subprocess.run([str(READER), "--inspect", str(path)], capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 4)
        self.assertIn("crc mismatch", result.stdout)


if __name__ == "__main__":
    unittest.main()
