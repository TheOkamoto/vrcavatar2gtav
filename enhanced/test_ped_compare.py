"""ped_compare.py on synthetic images: identical targets report no difference, a changed component is found where it changed."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

import numpy

spec = importlib.util.spec_from_file_location("ped_compare", Path(__file__).resolve().parent / "ped_compare.py")
ped_compare = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ped_compare)

WIDTH, HEIGHT = 8, 4


def write_set(folder, change=None):
    rng = numpy.random.default_rng(7)
    (Path(folder) / "ped_cmp_0_info.txt").write_text(f"{WIDTH} {HEIGHT} 87 87 87 87 34\n")
    for number in range(5):
        if number < 4:
            data = rng.integers(0, 256, (HEIGHT, WIDTH, 4), dtype=numpy.uint8)
            if number == 2:
                data[..., 3] = 255  # replica coverage: target 2 alpha is 1
                data[:, :2, 3] = 0  # two columns the replica did not write
            real, repl = data.copy(), data.copy()
            if change == number:
                repl[:, 4:, 0] = numpy.clip(repl[:, 4:, 0].astype(int) + 9, 0, 255).astype(numpy.uint8)  # memory byte 0 is blue
        else:
            data = rng.standard_normal((HEIGHT, WIDTH, 2)).astype(numpy.float16)
            real, repl = data.copy(), data.copy()
        (Path(folder) / f"ped_cmp_0_real_{number}.bin").write_bytes(real.tobytes())
        (Path(folder) / f"ped_cmp_0_repl_{number}.bin").write_bytes(repl.tobytes())


class PedCompareTest(unittest.TestCase):
    def test_nan_in_covered_pixel_is_difference_and_empty_coverage_is_not_pass(self):
        with tempfile.TemporaryDirectory() as folder:
            write_set(folder)
            path = Path(folder) / "ped_cmp_0_repl_4.bin"
            motion = numpy.frombuffer(path.read_bytes(), dtype=numpy.float16).reshape(HEIGHT, WIDTH, 2).copy()
            motion[1, 5, 0] = numpy.nan  # a pixel of the covered columns
            path.write_bytes(motion.tobytes())
            report = ped_compare.compare(folder)
            peak = max(row["max"] for row in report["targets"][4]["components"])
            self.assertTrue(numpy.isinf(peak))
        with tempfile.TemporaryDirectory() as folder:
            write_set(folder)
            alpha = Path(folder) / "ped_cmp_0_repl_2.bin"
            data = numpy.frombuffer(alpha.read_bytes(), dtype=numpy.uint8).reshape(HEIGHT, WIDTH, 4).copy()
            data[..., 3] = 0
            alpha.write_bytes(data.tobytes())
            self.assertEqual(ped_compare.compare(folder)["covered"], 0)

    def test_identical_targets_have_no_difference(self):
        with tempfile.TemporaryDirectory() as folder:
            write_set(folder)
            report = ped_compare.compare(folder)
            self.assertEqual(report["covered"], (WIDTH - 2) * HEIGHT)
            for target in report["targets"]:
                for row in target["components"]:
                    self.assertEqual(row["max"], 0.0, (target["index"], row["component"]))

    def test_changed_component_is_reported_where_changed(self):
        with tempfile.TemporaryDirectory() as folder:
            write_set(folder, change=1)
            report = ped_compare.compare(folder)
            blue = [row for row in report["targets"][1]["components"] if row["component"] == "B"][0]  # memory byte 0 is blue
            self.assertGreaterEqual(blue["max"], 8.5)
            self.assertGreater(blue["over4"], 0.0)
            for index in (0, 2, 3, 4):
                self.assertTrue(all(row["max"] == 0.0 for row in report["targets"][index]["components"]), index)


if __name__ == "__main__":
    unittest.main()
