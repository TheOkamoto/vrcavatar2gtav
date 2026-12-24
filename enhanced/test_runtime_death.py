"""Real death (audit 61, Opus): a restore is run in a child process that dies, with `os._exit`, at the Nth swap of a file, before it and after it, with
no `finally` and no `except` running. A second process takes the folder the first one left (the same files: same inode, same time) and repeats the
operation: it must end well, the registry and the data files must agree and nothing may be left beside them. The in-process tests raise an error
instead, which lets the code clean up after itself: death does not."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1]
IDS = {"player_zero": 10, "player_two": 11, "ig_denise": 12}
PEDS = ["ig_denise", "player_two"]  # player_two has a DLC pack of its own; ig_denise stays in its archive
WANTED = {"restore": (["ig_denise"], [], [12], []),  # (registry, unfinished, banks, leftovers) after the operation has been repeated
          "all": ([], [], [], [])}
WORKERS = 6


def make_world():
    """The same fixture as the restore tests, with the real run-time sync (the generator stands in for the profile generator)."""
    from enhanced import test_runtime_audit61 as audit

    class DeathWorld(audit.RestoreWorld):
        fake_sync = False

    world = DeathWorld("setUp")
    world.setUp()
    world.char_ids.update(IDS)
    return world


def fill_the_world(world):
    from enhanced import runtime_sync as sync
    from enhanced import test_runtime_sync as sync_test
    world.install(*PEDS)
    for ped in PEDS:
        world.make_package(ped)
    blobs = sync_test.make_blobs(len(PEDS))
    for source, target in sync.DATA_FILES.items():
        if source in blobs:
            (world.game / target).write_bytes(blobs[source])
    sync_test.write_profiles(world.game / "VToonTrace_profiles.bin", [IDS[ped] for ped in PEDS], blobs=blobs)
    (world.game / "VToonTrace.txt").write_text("1\nvtoon-forward\n1 72 72\n")


def operate(world, scenario):
    from enhanced import replace_avatar as replacement
    with world.in_the_pack("player_two"), patch.object(replacement, "runtime_generator", world.generator), \
            patch.object(replacement, "check_room_before_writing", lambda *args, **keywords: None):
        return replacement.restore(scenario == "all", "" if scenario == "all" else "player_two", False)


def run_and_die(dest, kill_at, scenario):
    world = make_world()
    fill_the_world(world)
    steps, real = [0], os.replace

    def step(label):
        steps[0] += 1
        if steps[0] == kill_at:
            Path(dest, "where.txt").write_text(label, "utf-8")
            Path(dest, "root.txt").write_text(str(world.root), "utf-8")
            os._exit(3)

    def replace(source, target, *args, **keywords):
        step("before " + Path(target).name)
        real(source, target, *args, **keywords)
        step("after " + Path(target).name)

    from enhanced import runtime_sync as sync
    real_unlink = Path.unlink

    def unlink(path, missing_ok=False):
        if path.name.endswith(".old") or path.name == sync.JOURNAL_NAME:  # the cleaning at the end of an update: death between two of them is the interesting one
            step("before unlink " + path.name)
        return real_unlink(path, missing_ok=missing_ok)

    os.replace = replace
    Path.unlink = unlink
    operate(world, scenario)
    Path(dest, "count.txt").write_text(str(steps[0]), "utf-8")
    os._exit(0)


def repeat(dest, scenario):
    from enhanced import replace_avatar as replacement
    old = Path(Path(dest, "root.txt").read_text("utf-8"))
    world = make_world()
    shutil.rmtree(world.game)
    os.rename(old / "game", world.game)  # the very files the dead process left, with their own inodes and times
    for ped in PEDS:
        world.make_package(ped)
    results = []
    for _round in range(2):
        world.output.truncate(0)
        world.output.seek(0)
        try:
            code = operate(world, scenario)
        except SystemExit as stop:
            code = f"exit {stop.code}"
        except BaseException as problem:  # whatever it is, the test says it
            code = f"{type(problem).__name__}: {problem}"
        leftovers = sorted(path.name for path in world.game.iterdir() if path.name.endswith((".old", ".new")) or "publication" in path.name)
        results.append({"code": code, "registry": sorted(replacement.registry_entries()), "unfinished": sorted(replacement.unfinished_peds()),
                        "banks": sorted(world.bank_ids()), "leftovers": leftovers, "said": world.output.getvalue()[-300:].replace("\n", " / ")})
    sys.__stdout__.write(json.dumps(results) + "\n")
    sys.__stdout__.flush()
    shutil.rmtree(old, ignore_errors=True)
    os._exit(0)


def child(*arguments, temporary=None, timeout=240):
    """A process of the test. Its temporary folders (the world it builds, the world it leaves when it dies) are made inside `temporary`: the test removes them all."""
    environment = dict(os.environ, PYTHONUTF8="1", VRC2GTAV_MUTATIONS="off")
    if temporary is not None:
        environment.update(TEMP=str(temporary), TMP=str(temporary), TMPDIR=str(temporary))
    return subprocess.run([sys.executable, "-X", "utf8", "-m", "enhanced.test_runtime_death", *map(str, arguments)], cwd=PROJECT, capture_output=True,
                          text=True, errors="replace", timeout=timeout, env=environment)


class RealDeathTest(unittest.TestCase):
    def every_point(self, scenario):
        with tempfile.TemporaryDirectory() as folder:
            counted, scratch = Path(folder, "count"), Path(folder, "tmp")
            counted.mkdir()
            scratch.mkdir()
            ended = child("die", counted, 10 ** 9, scenario, temporary=scratch)
            self.assertEqual(ended.returncode, 0, ended.stderr[-1500:])
            points = int(Path(counted, "count.txt").read_text("utf-8"))
            self.assertGreaterEqual(points, 8)  # a restore with a pack, an archive, the data and the registry swaps more than that

            def one(point):
                dest = Path(folder, f"point_{point}")
                dest.mkdir()
                died = child("die", dest, point, scenario, temporary=scratch)
                if died.returncode != 3:
                    return point, "?", f"the child did not die where it was told to ({died.returncode}): {died.stderr[-600:]}"
                where = Path(dest, "where.txt").read_text("utf-8")
                again = child("again", dest, scenario, temporary=scratch)
                if again.returncode != 0 or not again.stdout.strip():
                    return point, where, f"the second process failed ({again.returncode}): {again.stderr[-800:]}"
                return point, where, json.loads(again.stdout.strip().splitlines()[-1])

            with ThreadPoolExecutor(WORKERS) as pool:
                outcomes = list(pool.map(one, range(1, points + 1)))
        wanted_registry, wanted_unfinished, wanted_banks, wanted_leftovers = WANTED[scenario]
        for point, where, results in outcomes:
            with self.subTest(point=point, died=where):
                self.assertIsInstance(results, list, results)
                first = results[0]
                self.assertEqual(first["code"], 0, first)
                self.assertEqual((first["registry"], first["unfinished"], first["banks"], first["leftovers"]),
                                 (wanted_registry, wanted_unfinished, wanted_banks, wanted_leftovers), first)
                self.assertEqual(results[1]["code"], 0, results[1])  # and doing it once more changes nothing

    def test_restore_of_one_avatar_with_dlc_pack_killed_at_every_swap(self):
        self.every_point("restore")

    def test_restore_of_all_the_avatars_killed_at_every_swap(self):
        self.every_point("all")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "die":
        run_and_die(sys.argv[2], int(sys.argv[3]), sys.argv[4])
    elif len(sys.argv) > 1 and sys.argv[1] == "again":
        repeat(sys.argv[2], sys.argv[3])
    else:
        unittest.main()
