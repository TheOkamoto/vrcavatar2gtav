"""Replace GTA V Enhanced peds using builder outputs and the game's own component names.

    python replace_avatar.py ig_davenorton player_zero player_one player_two [--dry-run]

Read gen8 assets from <npcs>/<ped> and write OpenRPF archives under <Enhanced>/mods.
Override paths with VRC2GTAV_NPCS_DIR, VRC2GTAV_ENHANCED_DIR, VRC2GTAV_ENHANCED_MODS_DIR,
VRC2GTAV_BLENDER_DIR, VRC2GTAV_RAGE and VRC2GTAV_WORK_DIR.
"""
from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ROOT = REPO.parent  # the work folder: tools/, staging/ and BlenderTools/ live next to the repo
sys.path.insert(0, str(REPO / "scripts" / "common_tools"))

import terminal_progress  # noqa: E402
from npc_registry_helper import build_rpf7_open_streaming  # noqa: E402
from vrc2gtav_paths import get_dummy_ydd_path, has_project_config_file  # noqa: E402

NPCS = Path(os.environ.get("VRC2GTAV_NPCS_DIR", ROOT / "npcs"))
ENHANCED = Path(os.environ.get("VRC2GTAV_ENHANCED_DIR", r"E:\GTAVEnhanced"))
MODS = Path(os.environ.get("VRC2GTAV_ENHANCED_MODS_DIR", ENHANCED / "mods"))
ENHANCED_EXE = ENHANCED / "GTA5_Enhanced.exe"
BODY = "uppr_000_u.ydd"
ATLAS = "uppr_diff_000_a_uni.ytd"
UPPER_BODY = re.compile(r"^uppr_\d+_[a-z]+(_\d+)?\.ydd$", re.IGNORECASE)
UPPER_ATLAS = re.compile(r"^uppr_diff_\d+_[a-z]_[a-z]+\.ytd$", re.IGNORECASE)
BLENDER = Path(os.environ.get("VRC2GTAV_BLENDER_DIR") or next(
    (candidate for candidate in (ROOT / "BlenderTools" / "blender-4.0.2-windows-x64", ROOT.parent / "BlenderTools" / "blender-4.0.2-windows-x64")
     if (candidate / "4.0" / "python" / "bin" / "python.exe").is_file()),
    ROOT / "BlenderTools" / "blender-4.0.2-windows-x64"))
RAGE = Path(os.environ.get("VRC2GTAV_RAGE", ROOT / "tools" / "rage.exe"))
WORK = Path(os.environ.get("VRC2GTAV_WORK_DIR", ROOT / "staging" / "enhanced_work"))
# Largest atlas side written (0 keeps the original size). Michael's 8192 atlas is suspected to be refused by Enhanced.
MAX_ATLAS_SIDE = int(os.environ.get("VRC2GTAV_MAX_ATLAS", "4096"))

# ped prefix -> (outer archive, nested archive holding the ped folders)
KINDS = {
    "ig_": ("x64e.rpf", "models/cdimages/streamedpeds_ig.rpf"),
    "player_": ("x64v.rpf", "models/cdimages/streamedpeds_players.rpf"),
}


def say(percent: float, text: str) -> None:
    print(f"[PROGRESS pct={percent:.1f}] {text}", flush=True)


def rage(*args) -> None:
    env = dict(os.environ, RAGE_NO_UPDATE_CHECK="1")
    subprocess.run([str(RAGE), "--exe", str(ENHANCED_EXE), *map(str, args)], env=env, check=True, stdout=subprocess.DEVNULL)


def build_dummy_texture(target: Path) -> None:
    """Use the builder's black 16x16 RGB PNG without requiring Pillow in the CLI."""
    image = target.with_name("vrc2gtav_dummy_blank.png")
    image.write_bytes(base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAIAAACQkWg2AAAAEElEQVR4nGNgGAWjYBTAAAADEAABPywr7AAAAABJRU5ErkJggg=="
    ))
    rage("textures", "build", "--mips", "1", "-o", target, image)


def avatar_inputs(ped: str) -> dict:
    package = NPCS / ped / "5_rpf_package"
    return {
        f"{ped}.yft": package / f"{ped}.yft",
        f"{ped}/{BODY}": package / BODY,
        f"{ped}/{ATLAS}": NPCS / ped / "3_textures_gtav" / f"{ped}_atlas.ytd",
    }


def replacement_sources(ped: str, enhanced_files: Path, dummies: dict) -> dict:
    """Only replace slots present in the Enhanced archive. Preserve metadata and cloth."""
    sources = avatar_inputs(ped)
    for rel in sources:
        if not (enhanced_files / rel).is_file():
            raise SystemExit(f"missing Enhanced slot: {rel}")
    for component in sorted((enhanced_files / ped).iterdir()):
        suffix = component.suffix.lower()
        if not (suffix in dummies and component.is_file()):
            continue
        # Every torso slot (alternate outfits too) shows the avatar, as the Legacy mod does; everything else is emptied.
        if UPPER_BODY.match(component.name):
            sources[f"{ped}/{component.name}"] = sources[f"{ped}/{BODY}"]
        elif UPPER_ATLAS.match(component.name):
            sources[f"{ped}/{component.name}"] = sources[f"{ped}/{ATLAS}"]
        else:
            sources.setdefault(f"{ped}/{component.name}", dummies[suffix])
    return sources


def run_worker(job: dict) -> None:
    job_file = WORK / f"job_{job['ped']}.json"
    job_file.write_text(json.dumps(job), encoding="utf-8")
    env = dict(os.environ, VRC2GTAV_GEN9_SITE=str(BLENDER / "4.0" / "config" / "sollumz" / "data" / "lib" / "python3.10" / "site-packages"))
    command = [str(BLENDER / "4.0" / "python" / "bin" / "python.exe"), "-I", "-B", str(Path(__file__).with_name("gen9_worker.py")), str(job_file)]
    terminal_progress.run_child(command, env=env, check=True)


def find_dlc_overrides(peds: list) -> dict:
    """Online DLC packs hold their own copies of some ped files (Trevor's head is in mpPatchesNG) and win over the base archive.
    Returns {dlc.rpf path: {nested archive: [ped file path inside it]}}."""
    found: dict = {}
    env = dict(os.environ, RAGE_NO_UPDATE_CHECK="1")
    for dlc in sorted((ENHANCED / "update" / "x64" / "dlcpacks").glob("*/dlc.rpf")):
        for ped in peds:
            result = subprocess.run([str(RAGE), "--exe", str(ENHANCED_EXE), "search", str(dlc), f"{ped}/"],
                                    env=env, capture_output=True, text=True, errors="replace")
            for line in result.stdout.splitlines():
                inside = line.split("dlc.rpf:dlc.rpf/", 1)
                if len(inside) != 2 or f"/{ped}/" not in inside[1] or not inside[1].lower().endswith((".ydd", ".ytd")):
                    continue
                nested, _, rel = inside[1].partition(f".rpf/{ped}/")
                found.setdefault(dlc, {}).setdefault(nested + ".rpf", []).append(f"{ped}/{rel}")
    return found


def override_dlc_packs(peds: list, samples: dict) -> None:
    """Write mods/update/x64/dlcpacks/<pack>/dlc.rpf for every pack that overrides one of the peds, with those files emptied."""
    overrides = find_dlc_overrides(peds)
    if not overrides:
        return
    for index, (dlc, nested_map) in enumerate(overrides.items()):
        pack = dlc.parent.name
        say(95.0 + 4 * index / len(overrides), f"DLC pack {pack}: emptying {sum(map(len, nested_map.values()))} files")
        work = WORK / f"dlc_{pack}"
        outer_dir = work / "outer"
        rage("extract", "-o", outer_dir, dlc)
        for nested, files in nested_map.items():
            nested_file = outer_dir / nested
            nested_dir = work / "nested"
            rage("extract", "-o", nested_dir, nested_file)
            blank = work / "blank"
            job = {"ped": f"dlc_{pack}", "blank": True, "out": str(blank), "files": files,
                   "dummies": samples}
            run_worker(job)
            for rel in files:
                shutil.copyfile(blank / rel, nested_dir / rel)
            build_rpf7_open_streaming(nested_file, nested_dir)
            shutil.rmtree(nested_dir, ignore_errors=True)
        target = MODS / "update" / "x64" / "dlcpacks" / pack / "dlc.rpf"
        target.parent.mkdir(parents=True, exist_ok=True)
        build_rpf7_open_streaming(target, outer_dir)
        say(95.0 + 4 * (index + 1) / len(overrides), f"DLC pack {pack}: {target.stat().st_size / 1e6:.0f} MB written to {target}")
        shutil.rmtree(work, ignore_errors=True)


def main(argv: list) -> int:
    dry = "--dry-run" in argv
    peds = list(dict.fromkeys(argument for argument in argv if not argument.startswith("--")))
    if not peds:
        print(__doc__)
        return 2
    groups: dict = {}
    for ped in peds:
        kind = next((kind_prefix for kind_prefix in KINDS if ped.startswith(kind_prefix)), None)
        if kind is None or not ped.replace("_", "").isalnum():
            raise SystemExit(f"unsupported ped '{ped}' (supported prefixes: {', '.join(KINDS)})")
        groups.setdefault(KINDS[kind], []).append(ped)

    dummy_drawable = get_dummy_ydd_path() if has_project_config_file() else REPO / "_deploy_tools" / "head_000_r.ydd"
    dummies = {".ydd": dummy_drawable, ".ytd": WORK / "dummy.ytd"}
    required = [dummy_drawable, *(source for ped in peds for source in avatar_inputs(ped).values())]
    for source in required:
        if not source.is_file():
            raise SystemExit(f"missing build input: {source}")

    with terminal_progress.progress_bar(lambda: "Enhanced avatar replacement"):
        # A leftover of a failed run in our own default folder is cleared; a folder the caller supplied is never touched.
        if WORK.exists() and "VRC2GTAV_WORK_DIR" not in os.environ:
            shutil.rmtree(WORK)
        WORK.mkdir(parents=True)
        if not dry:
            build_dummy_texture(dummies[".ytd"])
        samples = {}
        total_steps = len(groups) * (2 if dry else 4)
        step = 0
        for (outer, nested), group in groups.items():
            def tick(text):
                nonlocal step
                say(95.0 * step / total_steps, f"{outer}: {text}")
                step += 1

            base = WORK / outer.replace(".", "_")
            tick("reading Enhanced")
            enhanced_outer = base / "enhanced_outer"
            if dry:
                rage("extract", "-o", enhanced_outer, ENHANCED / outer, nested)
            else:
                rage("extract", "-o", enhanced_outer, ENHANCED / outer)
            nested_path = enhanced_outer / nested
            enhanced_files = base / "enhanced_files"
            for ped in group:
                rage("extract", "-o", enhanced_files, nested_path, f"{ped}.*")
                rage("extract", "-o", enhanced_files, nested_path, f"{ped}/*")

            tick("listing slots" if dry else "converting")
            outputs = []
            for ped in group:
                sources = replacement_sources(ped, enhanced_files, dummies)
                print(f"{ped}: {len(sources)} files to replace", flush=True)
                if dry:
                    for rel, source in sources.items():
                        print(f"  {rel} <- {source.name}")
                    continue
                out = base / "out" / ped
                run_worker({"ped": ped, "out": str(out), "enhanced_dir": str(enhanced_files),
                            "sources": {rel: str(source) for rel, source in sources.items()},
                            "shrink": {"max_side": MAX_ATLAS_SIDE, "python": sys.executable, "rage": str(RAGE), "exe": str(ENHANCED_EXE),
                                       "helper": str(Path(__file__).with_name("shrink_image.py"))} if MAX_ATLAS_SIDE else None})
                # A DLC must reuse a blank rebound to this ped's own skeleton.
                samples[ped] = {}
                for rel, source in sources.items():
                    if source in dummies.values():
                        samples[ped].setdefault(source.suffix, str(out / rel))
                outputs.append(out)
            if dry:
                continue

            tick("replacing the files")
            nested_dir = base / "enhanced_nested"
            rage("extract", "-o", nested_dir, nested_path)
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
            MODS.mkdir(parents=True, exist_ok=True)
            build_rpf7_open_streaming(MODS / outer, enhanced_outer)
            say(95.0 * step / total_steps, f"{outer}: {(MODS / outer).stat().st_size / 1e6:.0f} MB written to {MODS / outer}")

        if not dry:
            override_dlc_packs(peds, samples)
        shutil.rmtree(WORK)
        say(100.0, "done")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
