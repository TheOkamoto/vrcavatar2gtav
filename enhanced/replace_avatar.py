"""Replace peds of GTA V Enhanced with the avatars already built for Legacy.

    python replace_avatar.py ig_davenorton player_zero player_one player_two [--dry-run]

What the Legacy mod changed (its archive against the vanilla one) is converted to Enhanced, fixed (see gen9_worker.py) and
written to <Enhanced>/mods/<archive>.rpf. The Enhanced install is only read. Needs the OpenRPF ASI to load the mods folder.

Environment overrides: VRC2GTAV_LEGACY_DIR, VRC2GTAV_ENHANCED_DIR, VRC2GTAV_BLENDER_DIR, VRC2GTAV_RAGE, VRC2GTAV_WORK_DIR.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ROOT = REPO.parent  # the work folder: tools/, staging/ and BlenderTools/ live next to the repo
sys.path.insert(0, str(REPO / "scripts" / "common_tools"))

import terminal_progress  # noqa: E402  (the Legacy CLI's apt-style bar)
from npc_registry_helper import build_rpf7_open_streaming  # noqa: E402

LEGACY = Path(os.environ.get("VRC2GTAV_LEGACY_DIR", r"D:\GTAV"))
ENHANCED = Path(os.environ.get("VRC2GTAV_ENHANCED_DIR", r"E:\GTAVEnhanced"))
BLENDER = Path(os.environ.get("VRC2GTAV_BLENDER_DIR") or next(
    (candidate for candidate in (ROOT / "BlenderTools" / "blender-4.0.2-windows-x64", ROOT.parent / "BlenderTools" / "blender-4.0.2-windows-x64")
     if (candidate / "4.0" / "python" / "bin" / "python.exe").is_file()),
    ROOT / "BlenderTools" / "blender-4.0.2-windows-x64"))
RAGE = Path(os.environ.get("VRC2GTAV_RAGE", ROOT / "tools" / "rage.exe"))
WORK = Path(os.environ.get("VRC2GTAV_WORK_DIR", ROOT / "staging" / "enhanced_work"))

# ped prefix -> (outer archive, nested archive holding the ped folders)
KINDS = {
    "ig_": ("x64e.rpf", "models/cdimages/streamedpeds_ig.rpf"),
    "player_": ("x64v.rpf", "models/cdimages/streamedpeds_players.rpf"),
}


def say(percent: float, text: str) -> None:
    print(f"[PROGRESS pct={percent:.1f}] {text}", flush=True)


def rage(exe: Path, *args) -> None:
    env = dict(os.environ, RAGE_NO_UPDATE_CHECK="1")
    subprocess.run([str(RAGE), "--exe", str(exe), *map(str, args)], env=env, check=True, stdout=subprocess.DEVNULL)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def extract_ped_files(exe: Path, archive: Path, nested: str, peds: list, out: Path) -> Path:
    """Extract just the files of `peds` from a nested archive; returns the folder holding <ped>.* and <ped>/."""
    holder = out / "archive"
    rage(exe, "extract", "-o", holder, archive, nested)
    nested_file = holder / nested
    files = out / "files"
    for ped in peds:
        rage(exe, "extract", "-o", files, nested_file, f"{ped}.*")
        rage(exe, "extract", "-o", files, nested_file, f"{ped}/*")
    return files


def changed_files(ped: str, mod: Path, vanilla: Path) -> list:
    names = [f"{ped}.{ext}" for ext in ("yft", "ymt")] + sorted(f"{ped}/{path_item.name}" for path_item in (mod / ped).glob("*") if path_item.is_file())
    changed = []
    for rel in names:
        source = mod / rel
        if source.is_file() and (not (vanilla / rel).is_file() or sha(source) != sha(vanilla / rel)):
            changed.append(rel)
    return changed


def run_worker(job: dict) -> None:
    job_file = WORK / f"job_{job['ped']}.json"
    job_file.write_text(json.dumps(job), encoding="utf-8")
    env = dict(os.environ, VRC2GTAV_GEN9_SITE=str(BLENDER / "4.0" / "config" / "sollumz" / "data" / "lib" / "python3.10" / "site-packages"))
    command = [str(BLENDER / "4.0" / "python" / "bin" / "python.exe"), "-I", str(Path(__file__).with_name("gen9_worker.py")), str(job_file)]
    terminal_progress.run_child(command, env=env, check=True)


def find_dlc_overrides(peds: list) -> dict:
    """Online DLC packs hold their own copies of some ped files (Trevor's head is in mpPatchesNG) and win over the base archive.
    Returns {dlc.rpf path: {nested archive: [ped file path inside it]}}."""
    found: dict = {}
    env = dict(os.environ, RAGE_NO_UPDATE_CHECK="1")
    for dlc in sorted((ENHANCED / "update" / "x64" / "dlcpacks").glob("*/dlc.rpf")):
        for ped in peds:
            result = subprocess.run([str(RAGE), "--exe", str(ENHANCED / "GTA5_Enhanced.exe"), "search", str(dlc), f"{ped}/"],
                                    env=env, capture_output=True, text=True, errors="replace")
            for line in result.stdout.splitlines():
                inside = line.split("dlc.rpf:dlc.rpf/", 1)
                if len(inside) != 2 or f"/{ped}/" not in inside[1] or not inside[1].lower().endswith((".ydd", ".ytd")):
                    continue
                nested, _, rel = inside[1].partition(f".rpf/{ped}/")
                found.setdefault(dlc, {}).setdefault(nested + ".rpf", []).append(f"{ped}/{rel}")
    return found


def override_dlc_packs(peds: list) -> None:
    """Write mods/update/x64/dlcpacks/<pack>/dlc.rpf for every pack that overrides one of the peds, with those files emptied."""
    overrides = find_dlc_overrides(peds)
    if not overrides:
        return
    sample = {ext: min((path_item for path_item in WORK.rglob(f"*.{ext}") if "out" in path_item.parts), key=lambda path_item: path_item.stat().st_size, default=None) for ext in ("ydd", "ytd")}
    for dlc, nested_map in overrides.items():
        pack = dlc.parent.name
        say(95.0, f"DLC pack {pack}: emptying {sum(map(len, nested_map.values()))} files")
        work = WORK / f"dlc_{pack}"
        outer_dir = work / "outer"
        rage(ENHANCED / "GTA5_Enhanced.exe", "extract", "-o", outer_dir, dlc)
        for nested, files in nested_map.items():
            nested_file = outer_dir / nested
            nested_dir = work / "nested"
            rage(ENHANCED / "GTA5_Enhanced.exe", "extract", "-o", nested_dir, nested_file)
            blank = work / "blank"
            job = {"ped": f"dlc_{pack}", "blank": True, "out": str(blank), "files": files,
                   "ydd_dummy": str(sample["ydd"]), "ytd_dummy": str(sample["ytd"])}
            run_worker(job)
            for rel in files:
                shutil.copyfile(blank / rel, nested_dir / rel)
            build_rpf7_open_streaming(nested_file, nested_dir)
            shutil.rmtree(nested_dir, ignore_errors=True)
        target = ENHANCED / "mods" / "update" / "x64" / "dlcpacks" / pack / "dlc.rpf"
        target.parent.mkdir(parents=True, exist_ok=True)
        build_rpf7_open_streaming(target, outer_dir)
        say(98.0, f"DLC pack {pack}: {target.stat().st_size / 1e6:.0f} MB written to {target}")
        shutil.rmtree(work, ignore_errors=True)


def main(argv: list) -> int:
    dry = "--dry-run" in argv
    peds = [argument for argument in argv if not argument.startswith("--")]
    if not peds:
        print(__doc__)
        return 2
    groups: dict = {}
    for ped in peds:
        kind = next((kind_prefix for kind_prefix in KINDS if ped.startswith(kind_prefix)), None)
        if kind is None:
            raise SystemExit(f"unsupported ped '{ped}' (supported prefixes: {', '.join(KINDS)})")
        groups.setdefault(KINDS[kind], []).append(ped)

    with terminal_progress.progress_bar(lambda: "Enhanced avatar replacement"):
        shutil.rmtree(WORK, ignore_errors=True)
        WORK.mkdir(parents=True)
        total_steps = len(groups) * 6
        step = 0
        for (outer, nested), group in groups.items():
            def tick(text):
                nonlocal step
                say(100.0 * step / total_steps, f"{outer}: {text}")
                step += 1

            base = WORK / outer.replace(".", "_")
            tick("reading the vanilla Legacy archive")
            vanilla = extract_ped_files(LEGACY / "GTA5.exe", LEGACY / outer, nested, group, base / "vanilla")
            tick("reading the Legacy mod")
            mod = extract_ped_files(LEGACY / "GTA5.exe", LEGACY / "mods" / outer, nested, group, base / "mod")
            tick("reading Enhanced")
            enhanced_outer = base / "enhanced_outer"
            rage(ENHANCED / "GTA5_Enhanced.exe", "extract", "-o", enhanced_outer, ENHANCED / outer)
            nested_path = enhanced_outer / nested
            enhanced_files = base / "enhanced_files"
            for ped in group:
                rage(ENHANCED / "GTA5_Enhanced.exe", "extract", "-o", enhanced_files, nested_path, f"{ped}.*")
                rage(ENHANCED / "GTA5_Enhanced.exe", "extract", "-o", enhanced_files, nested_path, f"{ped}/*")

            tick("converting")
            outputs = []
            for ped in group:
                changed = changed_files(ped, mod, vanilla)
                print(f"{ped}: {len(changed)} files changed by the Legacy mod", flush=True)
                if not changed or dry:
                    continue
                out = base / "out" / ped
                run_worker({"ped": ped, "out": str(out), "legacy_dir": str(mod), "enhanced_dir": str(enhanced_files),
                            "changed": changed})
                outputs.append(out)
            if dry:
                continue

            tick("replacing the files")
            nested_dir = base / "enhanced_nested"
            rage(ENHANCED / "GTA5_Enhanced.exe", "extract", "-o", nested_dir, nested_path)
            added = replaced = 0
            for out in outputs:
                for source in out.rglob("*"):
                    if source.is_file():
                        target = nested_dir / source.relative_to(out)
                        added += not target.is_file()
                        replaced += target.is_file()
                        target.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(source, target)
            print(f"{replaced} files replaced, {added} added", flush=True)

            tick("building the archives")
            build_rpf7_open_streaming(nested_path, nested_dir)
            mods = ENHANCED / "mods"
            mods.mkdir(exist_ok=True)
            build_rpf7_open_streaming(mods / outer, enhanced_outer)
            say(100.0 * step / total_steps, f"{outer}: {(mods / outer).stat().st_size / 1e6:.0f} MB written to {mods / outer}")

        if not dry:
            override_dlc_packs(peds)
        shutil.rmtree(WORK, ignore_errors=True)
        say(100.0, "done")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
