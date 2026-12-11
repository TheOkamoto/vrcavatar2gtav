"""Two hairstyles on one set of physics bones: the build's variants and the plugin's swap, run on its own."""

from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

import u2r_chain_variants as variants
import u2r_cloth_motion as cloth_motion
import vrc2gtav_i18n as i18n

SCRIPTS = Path(__file__).resolve().parents[1]
HARNESS = SCRIPTS / "physbones_asi" / "u2r_variants_harness.cpp"


def _strand(name: str, bones: int, hidden_object: str = "") -> dict:
    spokes = [f"{name}_{step}" for step in range(bones)]
    return {"root_bone": spokes[0], "spoke_bones": spokes, "all_descendants": [], "parent_bone": "SKEL_Head",
            "ancestor_bones": ["Hair A"], "menu_hidden": bool(hidden_object), "hidden_object": hidden_object, "pull": 0.6}


def _build_checks(print_status_result, folder: Path) -> bool:
    import physbone_cfg_ini_layer as cfg_ini
    import physbone_helper

    shown = [_strand(f"hair{index}.back", 3) for index in range(2)]
    packed = physbone_helper.pack_physbone_chains_to_gtav_budget(
        shown + [_strand("braid.back", 5, "hair b"), _strand("tuft.back", 3, "hair b")], max_custom_bones=6)
    swapped = [chain for chain in packed["chains"].values() if chain.get("variants")]
    chain = swapped[0] if swapped else {"chain_bones": []}
    # no extra bone, one variant per hidden object (its longest strand), sampled onto the shared bones
    pack_ok = (len(packed["custom_bones"]) == 6 and len(swapped) == 1 and len(chain["variants"]) == 1
               and chain["variants"][0]["source_bones"] == ["braid.back_0", "braid.back_2", "braid.back_4"]
               and chain["variants"][0]["object"] == "hair b" and "hair a" in chain["toggle_objects"])

    cfg_path = folder / "pb.cfg"
    chain = dict(chain, variants=[dict(item, object="hair b 100%") for item in chain.get("variants", ())])
    cfg_ini.save_physbone_config(cfg_path, {"hair": chain})
    loaded = cfg_ini.load_physbone_config(cfg_path)["chains"]["hair"]
    cfg_ok = loaded.get("variants") == chain["variants"] and loaded.get("toggle_objects") == chain["toggle_objects"]

    rest = {"local_pos": (0.0, 0.0, 0.1), "local_rot": (0.0, 0.0, 0.0, 1.0)}
    lines = variants.ini_lines(loaded, {"config": {"pull": 0.2, "spring": 0.5}}, lambda _item: [dict(rest)] * 3)
    ini_path = folder / "pb.ini"
    ini_path.write_text("\n".join(["[Chain_0]", "name = PB_hair", "bone_count = 0", *lines]) + "\n", encoding="utf-8")
    kept = cfg_ini._load_ini_chain_records(ini_path)[0]["variant_lines"]
    ini_ok = ("variant_0_pull = 0.6" in lines and "variant_0_spring = 0.5" in lines and "variant_0_bone_count = 3" in lines
              and sorted(kept) == sorted(lines))

    plan = {"fbx_instances": [{"mesh_toggles": {"Ears": {"hidden": True, "toggles": [{"path": "Menu/Ears$1f", "hidden": True}]},
                                                "Hair": {"hidden": False, "toggles": []}}}]}
    hidden = variants.hidden_mesh_objects(plan)
    weights = {"a.fbx": {"ears": {"ear"}, "hair": {"back"}, "off": {"ear"}}}
    # bones outside the switched object count as hidden when every exported mesh they move is hidden
    mesh_ok = (hidden == {"ears": "ears"} and variants.hidden_by_meshes(["Ear"], weights, {"off"}, hidden) == "ears"
               and variants.hidden_by_meshes(["Ear", "Back"], weights, {"off"}, hidden) == ""
               and variants.shared_words("back", "first layer_back alt") == 1)
    return print_status_result(i18n.translate("tests.u2r_hotswap_build"), pack_ok and cfg_ok and ini_ok and mesh_ok,
                               f"pack={pack_ok} cfg={cfg_ok} ini={ini_ok} mesh={mesh_ok}")


def _plugin_checks(print_status_result, folder: Path) -> bool:
    label = i18n.translate("tests.u2r_hotswap_plugin")
    wired = all(text in (SCRIPTS / path).read_text(encoding="utf-8") for path, text in (
        ("physbones_asi/gtav_physbones_solver.hpp", "RebindToSharedBones("),
        ("physbones_asi/gtav_physbones_solver.hpp", "SelectChainVariant(chain_ref, PickChainVariant("),
        ("vtoon_asi/u2r/u2r_morph_runtime.hpp", "U2RPublishHidden("),
        ("vtoon_asi/u2r/u2r_hidden_objects.hpp", "VRC2GTAV_HiddenObjects_"),
        ("physbones_asi/gtav_physbones_variants.hpp", "VRC2GTAV_HiddenObjects_")))
    # the plugin's math needs windows.h
    binary = cloth_motion.build_harness(folder / "build", HARNESS, "u2r_variants_harness") if os.name == "nt" else None
    if binary is None:
        return print_status_result(label, wired, "wiring only: no Windows C++ compiler")
    output = subprocess.run([str(binary)], check=True, capture_output=True, text=True).stdout.split()
    passed = wired and output == ["parsed=1", "pick=1", "swap=1", "rest=1", "rigid=1"]
    return print_status_result(label, passed, f"wired={wired} " + " ".join(output))


def run_hotswap_checks(print_status_result) -> bool:
    with tempfile.TemporaryDirectory(prefix="u2r_hotswap_") as tmp:
        folder = Path(tmp)
        return _build_checks(print_status_result, folder) & _plugin_checks(print_status_result, folder)
