#!/usr/bin/env python3
"""
test_suite_rpf7_share_layer.py
==============================
Identical files are stored once in the streaming RPF7 writer (a protagonist carries the same mesh and atlas on every
outfit slot), and the size budget and the pre-pack guard both count them that way. The deploy protections (protagonist
guard before the repack, backup of the archives the deploy overwrites, the --no-backup switch) live here too.
Called by the extensions suite.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import struct
import subprocess
from pathlib import Path
from typing import Dict, Tuple

import deploy_safety_helper
import npc_registry_helper
import ped_damage_helper
import repack_and_deploy_everything as repack_helper
import vrc2gtav_i18n as i18n
from test_suite_core_layer import print_status_result


def _quiet_repack(peds):
    """`repack_and_deploy_built_peds` reports its own progress ("[PROGRESS pct=99.5]") on the standard output: inside the suite that line would move the pinned bar of the
    suite to 99.5 for good (29/12/2026, "1/2 99%"), so the output of these calls is kept out of the suite's bar."""
    import restore_vanilla_helper

    with contextlib.redirect_stdout(io.StringIO()):
        return restore_vanilla_helper.repack_and_deploy_built_peds(peds)

PAYLOAD_BYTES = 900_000
DIRECTORY_ENTRY_MARK = 0x7FFFFF00


def _entry_sectors(archive_data: bytes) -> dict:
    """File name -> first 512-byte sector, read from an OPEN RPF7 table of contents."""
    _magic, entry_count, names_length, _encryption = struct.unpack_from("<IIII", archive_data, 0)
    names_blob = archive_data[16 + entry_count * 16 : 16 + entry_count * 16 + names_length]
    sectors = {}
    for entry_index in range(entry_count):
        name_word, offset_word, _size_word, _flag_word = struct.unpack_from("<IIII", archive_data, 16 + entry_index * 16)
        if offset_word == DIRECTORY_ENTRY_MARK:
            continue
        entry_name = names_blob[name_word & 0xFFFF :].split(b"\x00", 1)[0].decode("ascii")
        sectors[entry_name] = (offset_word >> 8) & 0x7FFFFF
    return sectors


def check_identical_files_stored_once(tmp_root: Path) -> bool:
    """Shared data in the archive, and shared files counted once by the budget and by the 4 GiB guard."""
    share_root = tmp_root / "share_src" / "player_one"
    share_root.mkdir(parents=True, exist_ok=True)
    atlas_bytes, other_bytes = b"T" * PAYLOAD_BYTES, b"U" * PAYLOAD_BYTES  # same size, different content
    for slot_name, payload in (
        ("uppr_diff_000_a_uni.bin", atlas_bytes),
        ("uppr_diff_001_a_uni.bin", atlas_bytes),
        ("uppr_diff_002_a_uni.bin", other_bytes),
    ):
        (share_root / slot_name).write_bytes(payload)
    source_dir = tmp_root / "share_src"

    archive_path = npc_registry_helper.build_rpf7_open_streaming(tmp_root / "share.rpf", source_dir)
    archive_data = archive_path.read_bytes()
    sectors = _entry_sectors(archive_data)
    read_back = {name: archive_data[sector * 512 : sector * 512 + PAYLOAD_BYTES] for name, sector in sectors.items()}
    archive_ok = (
        sectors["uppr_diff_000_a_uni.bin"] == sectors["uppr_diff_001_a_uni.bin"] != sectors["uppr_diff_002_a_uni.bin"]
        and read_back["uppr_diff_001_a_uni.bin"] == atlas_bytes
        and read_back["uppr_diff_002_a_uni.bin"] == other_bytes
        and len(archive_data) < PAYLOAD_BYTES * 3  # two stored copies, not three
    )

    kept_threshold = repack_helper.RPF7_STREAMING_THRESHOLD_BYTES
    try:
        repack_helper.RPF7_STREAMING_THRESHOLD_BYTES = 1
        packed_large = repack_helper._packed_content_bytes(source_dir)
    finally:
        repack_helper.RPF7_STREAMING_THRESHOLD_BYTES = kept_threshold
    budget_ok = (
        packed_large == PAYLOAD_BYTES * 2 and repack_helper._packed_content_bytes(source_dir) == PAYLOAD_BYTES * 3
    )

    # Bigger atlases on hundreds of outfit slots pass 4 GiB raw but not packed: the guard must not refuse them
    allowed = ped_damage_helper.assert_directory_rpf7_resources_valid(
        source_dir, warn_archive_bytes=1_000_000, max_archive_bytes=2_000_000
    )
    try:
        ped_damage_helper.assert_directory_rpf7_resources_valid(
            source_dir, warn_archive_bytes=1_000_000, max_archive_bytes=1_500_000
        )
        distinct_refused = False
    except ValueError:
        distinct_refused = True
    return archive_ok and budget_ok and allowed["total_bytes"] == PAYLOAD_BYTES * 2 and distinct_refused


def _guard_raises(game_file: Path, players_dir: Path, extracted_dir: Path) -> str:
    """The guard's message when it stops the deploy, empty when it lets it through."""
    try:
        deploy_safety_helper.assert_protagonists_safe(game_file, players_dir, extracted_dir)
    except deploy_safety_helper.ProtagonistRevertError as guard_error:
        return str(guard_error)
    return ""


def _make_player(players_dir: Path, slot_name: str) -> None:
    """A complete protagonist extraction: the skeleton and a folder with files in it."""
    (players_dir / slot_name).mkdir(parents=True, exist_ok=True)
    (players_dir / slot_name / "uppr_000_u.ydd").write_bytes(b"MODEL")
    (players_dir / f"{slot_name}.yft").write_bytes(b"SKELETON")


def _appears_before(source_file: Path, first_text: str, second_text: str) -> bool:
    """Both texts are in the file and the first comes first (used to prove the guard runs before anything is written)."""
    source = source_file.read_text(encoding="utf-8")
    return 0 <= source.find(first_text) < source.find(second_text)


def _patched_paths(guard_root: Path) -> Dict[str, object]:
    """Point the deploy's path lookups at a throwaway game folder; returns what to put back."""
    paths_module = repack_helper.project_paths
    saved = {
        name: getattr(paths_module, name)
        for name in ("get_rpf_paths", "get_project_root", "get_backups_dir", "get_gtav_root_dir", "get_rage_cli", "has_project_config_file")
    }
    staging_dir = guard_root / "staging"
    rpf_map = {
        "x64v_game_rpf": guard_root / "mods" / "x64v.rpf",
        "streamedpeds_extracted": staging_dir / "streamedpeds_players_extracted",
        "x64v_extracted": staging_dir / "x64v_extracted",
    }
    paths_module.get_rpf_paths = lambda: rpf_map
    paths_module.get_project_root = lambda: guard_root
    paths_module.get_backups_dir = lambda: guard_root / "backups"
    paths_module.get_gtav_root_dir = lambda: guard_root
    paths_module.get_rage_cli = lambda: "rage"
    paths_module.has_project_config_file = lambda *_args, **_kwargs: True  # the guard is a no-op without a vrc2gtav.cfg
    return saved


def _restore_paths(saved: Dict[str, object]) -> None:
    for name, original in saved.items():
        setattr(repack_helper.project_paths, name, original)


def check_deploy_protagonist_guard(tmp_root: Path) -> bool:
    """A clean game is never blocked; a mod-installed one with wiped player folders is, and nothing is touched."""
    guard_root = tmp_root / "guard"
    game_file = guard_root / "mods" / "x64v.rpf"
    players_dir = guard_root / "staging" / "streamedpeds_players_extracted"
    extracted_dir = guard_root / "staging" / "x64v_extracted"
    new_archive = guard_root / "x64v_modded.rpf"
    guard_root.mkdir(parents=True, exist_ok=True)
    new_archive.write_bytes(b"NEWARCHIVE")

    clean_game_passes = _guard_raises(game_file, players_dir, extracted_dir) == ""  # no mods/x64v.rpf yet, nothing extracted
    (players_dir / "player_one").mkdir(parents=True, exist_ok=True)  # clean game, but an extraction that died halfway
    clean_half_extraction_stops = "player_zero" in _guard_raises(game_file, players_dir, extracted_dir)
    first_run_may_repair = deploy_safety_helper.assert_protagonists_safe(game_file, players_dir, extracted_dir, repairing=True) is None
    shutil.rmtree(players_dir)
    game_file.parent.mkdir(parents=True, exist_ok=True)
    game_file.write_bytes(b"INSTALLED")
    wiped_message = _guard_raises(game_file, players_dir, extracted_dir)
    message_is_useful = (
        "player_zero" in wiped_message and str(game_file) in wiped_message and "extract" in wiped_message
    )
    for slot_name in deploy_safety_helper.PROTAGONIST_SLOTS:
        _make_player(players_dir, slot_name)
    complete_passes = _guard_raises(game_file, players_dir, extracted_dir) == ""
    shutil.rmtree(players_dir / "player_two")
    (players_dir / "player_two.yft").unlink()
    one_missing_stops = "player_two" in _guard_raises(game_file, players_dir, extracted_dir)
    (players_dir / "player_two").mkdir()  # an extraction that died halfway: folder without files and skeleton is not complete
    half_extracted_stops = "player_two" in _guard_raises(game_file, players_dir, extracted_dir)
    (players_dir / "player_two" / "uppr_000_u.ydd").write_bytes(b"MODEL")
    no_skeleton_stops = "player_two" in _guard_raises(game_file, players_dir, extracted_dir)

    # the installer itself: stopped before the copy, and the installed archive is left alone
    saved_paths = _patched_paths(guard_root)
    deploy_safety_helper.reset_session_for_tests()
    os.environ[deploy_safety_helper.NO_BACKUP_ENV] = "1"
    try:
        install_stopped = False
        try:
            repack_helper.install_archive_to_game(new_archive, game_file, "x64v.rpf")
        except deploy_safety_helper.ProtagonistRevertError:
            install_stopped = True
        untouched = game_file.read_bytes() == b"INSTALLED"
        _make_player(players_dir, "player_two")
        repack_helper.install_archive_to_game(new_archive, game_file, "x64v.rpf")
        installed_when_safe = game_file.read_bytes() == b"NEWARCHIVE"
        os.environ.pop(deploy_safety_helper.NO_BACKUP_ENV, None)  # backups on again for the clean-game case
        clean_batch_root = guard_root / "clean_batch"
        clean_x64v = clean_batch_root / "mods" / "x64v.rpf"
        clean_staging = clean_batch_root / "staging" / "streamedpeds_players_extracted"
        deploy_safety_helper.reset_session_for_tests()
        repack_helper.project_paths.get_rpf_paths = lambda: {
            "x64v_game_rpf": clean_x64v, "streamedpeds_extracted": clean_staging, "x64v_extracted": clean_batch_root / "staging" / "x64v_extracted",
        }
        repack_helper.install_archive_to_game(new_archive, clean_x64v, "x64v.rpf")  # first install of a clean game creates x64v
        batch_continues = True
        try:
            repack_helper.preflight_protagonist_guard()  # the next ped of the same batch
            repack_helper.install_archive_to_game(new_archive, clean_x64v, "x64v.rpf")
        except deploy_safety_helper.ProtagonistRevertError:
            batch_continues = False
        deploy_safety_helper.reset_session_for_tests()
        guard_stops_next_run = _guard_raises(clean_x64v, clean_staging, clean_batch_root / "staging" / "x64v_extracted") != ""
        fresh_file = guard_root / "mods" / "x64e.rpf"  # clean game: first install creates it, the second must not copy it
        repack_helper.install_archive_to_game(new_archive, fresh_file, "x64e.rpf")
        repack_helper.install_archive_to_game(new_archive, fresh_file, "x64e.rpf")
        deploy_safety_helper.reset_session_for_tests()
    finally:
        os.environ.pop(deploy_safety_helper.NO_BACKUP_ENV, None)
        _restore_paths(saved_paths)
        deploy_safety_helper.reset_session_for_tests()

    saved_has_config = repack_helper.project_paths.has_project_config_file  # a fresh clone / CI has no vrc2gtav.cfg: nothing to guard
    repack_helper.project_paths.has_project_config_file = lambda *_args, **_kwargs: False
    try:
        repack_helper.preflight_deploy()
        no_config_is_silent = True
    except Exception:
        no_config_is_silent = False
    finally:
        repack_helper.project_paths.has_project_config_file = saved_has_config

    deploy_safety_helper.reset_session_for_tests()
    deploy_safety_helper._session_installed.add("kept-by-one-operation")
    deploy_safety_helper.start_independent_operation()  # the interactive menu: the next operation forgets the earlier one
    independent_operation_is_clean = "kept-by-one-operation" not in deploy_safety_helper._session_installed
    deploy_safety_helper.begin_operation()  # a command-line run keeps one memory until it ends
    deploy_safety_helper._session_installed.add("kept-by-one-operation")
    deploy_safety_helper.start_independent_operation()
    pinned_operation_keeps_memory = "kept-by-one-operation" in deploy_safety_helper._session_installed
    deploy_safety_helper._operation_pinned = False
    deploy_safety_helper.reset_session_for_tests()

    deploy_sources = [
        (Path(repack_helper.__file__).read_text(encoding="utf-8"), 2),  # the definition and the one call inside the installer
        (Path(npc_registry_helper.__file__).read_text(encoding="utf-8"), 0),
        (Path(deploy_safety_helper.__file__).parent.joinpath("restore_vanilla_helper.py").read_text(encoding="utf-8"), 0),
    ]
    every_install_is_guarded = all(source.count("copy_file_with_progress(") == allowed for source, allowed in deploy_sources)
    tools_dir = Path(deploy_safety_helper.__file__).parent
    entry_points_guarded = (
        "assert_protagonists_safe" in (tools_dir / "setup_first_run.py").read_text(encoding="utf-8")  # First-Run never rebuilds from vanilla
        and "preflight_protagonist_guard()" in (tools_dir / "restore_vanilla_helper.py").read_text(encoding="utf-8")
        and Path(npc_registry_helper.__file__).read_text(encoding="utf-8").count("sync_nested_players_archive(") >= 3  # def + props + no-props
        and "sync_nested_players_archive(" in (tools_dir / "restore_vanilla_helper.py").read_text(encoding="utf-8")
        and _appears_before(tools_dir / "universal_gtav_cli.py", "preflight_deploy(defer_space_without_backup=True)", "if parsed.restore_all")  # once, up front
        and _appears_before(tools_dir / "restore_vanilla_helper.py", "repack_guard.preflight_deploy(requested)", "restored_plan: List[tuple] = []")
        and _appears_before(tools_dir / "setup_first_run.py", "start_independent_operation()", "assert_protagonists_safe(")  # the menu's option 6
        and _appears_before(tools_dir / "run_mod_manager.py", "deploy_safety_helper.end_operation(keep_no_backup=", "        run_interactive_menu()")
        and _appears_before(tools_dir / "universal_gtav_builder.py", "preflight_deploy([target_ped],", "manifest = prepare_universal_npc_build(")
        and _appears_before(tools_dir / "restore_vanilla_helper.py", "repack_late_guard.preflight_protagonist_guard()", "remove_ped_from_physbone_ini(")
    )

    passed = (
        clean_game_passes and clean_half_extraction_stops and first_run_may_repair and message_is_useful and complete_passes and one_missing_stops
        and half_extracted_stops and no_skeleton_stops and no_config_is_silent
        and independent_operation_is_clean and pinned_operation_keeps_memory
        and install_stopped and untouched and installed_when_safe and every_install_is_guarded
        and entry_points_guarded and batch_continues and guard_stops_next_run
    )
    return print_status_result(i18n.translate("tests.deploy_protagonist_guard"), passed)


def check_restore_undo(tmp_root: Path) -> bool:
    """A restore that fails halfway puts the staging of the peds it already restored back as it was."""
    import restore_vanilla_helper

    inner_dir = tmp_root / "undo_inner"
    (inner_dir / "player_one").mkdir(parents=True, exist_ok=True)
    (inner_dir / "player_one" / "uppr_000_u.ydd").write_bytes(b"MODDED MODEL")
    (inner_dir / "player_one.yft").write_bytes(b"MODDED SKELETON")
    (inner_dir / "player_two.yft").write_bytes(b"OTHER PED")  # another ped's file must not be touched
    snapshot = restore_vanilla_helper._snapshot_ped_inner(inner_dir, "player_one", tmp_root / "undo_root")
    shutil.rmtree(inner_dir / "player_one")  # the restore replaced the ped with its vanilla files
    (inner_dir / "player_one").mkdir()
    (inner_dir / "player_one" / "uppr_000_u.ydd").write_bytes(b"VANILLA MODEL")
    (inner_dir / "player_one.yft").write_bytes(b"VANILLA SKELETON")
    (inner_dir / "player_one.ymt").write_bytes(b"VANILLA EXTRA")
    restore_vanilla_helper._restore_ped_snapshot(snapshot, inner_dir, "player_one")
    undone = (
        (inner_dir / "player_one" / "uppr_000_u.ydd").read_bytes() == b"MODDED MODEL"
        and (inner_dir / "player_one.yft").read_bytes() == b"MODDED SKELETON"
        and not (inner_dir / "player_one.ymt").exists()
        and (inner_dir / "player_two.yft").read_bytes() == b"OTHER PED"
    )
    source = Path(restore_vanilla_helper.__file__).read_text(encoding="utf-8")
    wired = (
        "_restore_ped_snapshot(undo_snapshot" in source
        and source.find("repack_and_deploy_built_peds(requested, registry_entries=temp_deploy_entries)")
        < source.find("except BaseException")
        < source.find("remove_ped_from_physbone_ini(")  # the deploy comes first, the configuration is removed only after it worked
    )
    return print_status_result(i18n.translate("tests.deploy_restore_undo"), undone and wired)


def _patch_attributes(patches: list) -> list:
    """Replace attributes and return what is needed to put them back: [(object, name, original), ...]."""
    saved = []
    for target, name, value in patches:
        saved.append((target, name, getattr(target, name)))
        setattr(target, name, value)
    return saved


def check_restore_flow_and_candidates(tmp_root: Path) -> bool:
    """The real restore flow: a failing deploy leaves the staging of a clean (just extracted) ped as it was extracted,
    and the space check only counts archives this tool can write, never other authors' add-ons in mods/."""
    import restore_vanilla_helper

    flow_root = tmp_root / "flow"
    inner_dir = flow_root / "staging" / "npcs_rpf" / "componentpeds_ig_extracted"
    location = {"ped_format": "componentpeds"}
    expected_files = sorted(f"{ped}{ext}" for ped in ("ig_x", "ig_y") for ext in (".yft", ".ydd", ".ytd", ".ymt"))

    def _extract_both(_ped, _location, **_kwargs) -> None:  # a clean staging: this call is what creates the files
        inner_dir.mkdir(parents=True, exist_ok=True)
        for ped_name in ("ig_x", "ig_y"):
            for extension in (".yft", ".ydd", ".ytd", ".ymt"):
                (inner_dir / f"{ped_name}{extension}").write_bytes(b"installed")

    def _deploy_fails(*_args, **_kwargs) -> None:
        raise RuntimeError("no room for the backup")

    saved = _patch_attributes([
        (repack_helper, "preflight_deploy", lambda *_args, **_kwargs: None),
        (repack_helper, "preflight_protagonist_guard", lambda: None),
        (npc_registry_helper, "load_npc_registry", lambda *_args, **_kwargs: {"npcs": {"ig_x": {"location": location}, "ig_y": {"location": location}}}),
        (npc_registry_helper, "get_npc_staging_paths", lambda *_args, **_kwargs: {"inner_extracted_dir": inner_dir, "package_dir": flow_root}),
        (npc_registry_helper, "ensure_npc_staging_extracted", _extract_both),
        (restore_vanilla_helper, "restore_single_ped_in_staging", lambda *_args, **_kwargs: {}),
        (restore_vanilla_helper, "repack_and_deploy_built_peds", _deploy_fails),
    ])
    try:
        deploy_refused = False
        try:
            restore_vanilla_helper.restore_peds_to_vanilla(["ig_x"], gtav_root=flow_root, staging_dir=flow_root / "staging", project_root=flow_root)
        except RuntimeError:
            deploy_refused = True
        staging_kept = sorted(item.name for item in inner_dir.iterdir()) == expected_files and not list((flow_root / "staging").glob("_undo_restore*"))
    finally:
        for target, name, original in reversed(saved):
            setattr(target, name, original)

    mods_dir = flow_root / "mods"
    saved = _patch_attributes([
        (repack_helper.project_paths, "get_rpf_paths", lambda: {"x64v_game_rpf": mods_dir / "x64v.rpf", "streamedpeds_extracted": flow_root / "players"}),
        (repack_helper.project_paths, "get_project_root", lambda: flow_root),
        (npc_registry_helper, "load_npc_registry", lambda *_args, **_kwargs: {"npcs": {"ig_x": {"location": location}}}),
        (npc_registry_helper, "get_npc_staging_paths", lambda *_args, **_kwargs: {
            "outer_game_rpf": mods_dir / "x64e.rpf", "dlc_override_specs": [{"game_dlc_rpf": mods_dir / "dlc" / "dlc.rpf"}],
        }),
    ])
    try:
        candidates = {str(item) for item in repack_helper.deploy_candidate_archives()}
    finally:
        for target, name, original in reversed(saved):
            setattr(target, name, original)
    saved = _patch_attributes([  # a ped this run is about to build, not registered yet: its destination counts before anything is written
        (repack_helper.project_paths, "get_rpf_paths", lambda: {"x64v_game_rpf": mods_dir / "x64v.rpf"}),
        (repack_helper.project_paths, "get_project_root", lambda: flow_root),
        (npc_registry_helper, "load_npc_registry", lambda *_args, **_kwargs: {"npcs": {}}),
        (npc_registry_helper, "discover_npc_location", lambda *_args, **_kwargs: location),
        (npc_registry_helper, "get_npc_staging_paths", lambda *_args, **_kwargs: {"outer_game_rpf": mods_dir / "x64e.rpf"}),
    ])
    try:
        new_ped_counted = str(mods_dir / "x64e.rpf") in {str(item) for item in repack_helper.deploy_candidate_archives(["ig_brand_new"])}
        new_ped_ignored_without_request = str(mods_dir / "x64e.rpf") not in {str(item) for item in repack_helper.deploy_candidate_archives()}
    finally:
        for target, name, original in reversed(saved):
            setattr(target, name, original)
    counts_only_ours = new_ped_counted and new_ped_ignored_without_request and (
        {str(mods_dir / "x64v.rpf"), str(mods_dir / "x64e.rpf"), str(mods_dir / "dlc" / "dlc.rpf")} <= candidates
        and str(mods_dir / "another_author_addon.rpf") not in candidates
    )
    return print_status_result(i18n.translate("tests.deploy_restore_flow_candidates"), deploy_refused and staging_kept and counts_only_ours)


def check_early_backup_and_refusals(tmp_root: Path) -> bool:
    """The build backs up the destinations it really resolved before any registry or ini write, and a refusal of the
    protection reaches the command line as a message with exit code 1, not as a traceback."""
    import io
    import contextlib
    import universal_gtav_cli

    early_root = tmp_root / "early"
    mods_dir = early_root / "mods"
    mods_dir.mkdir(parents=True, exist_ok=True)
    (mods_dir / "x64e.rpf").write_bytes(b"INSTALLED X64E")
    dlc_file = mods_dir / "update" / "dlc.rpf"
    dlc_file.parent.mkdir(parents=True, exist_ok=True)
    dlc_file.write_bytes(b"INSTALLED DLC")
    location = {"ped_format": "componentpeds"}
    info = {"outer_game_rpf": mods_dir / "x64e.rpf", "dlc_override_specs": [{"game_dlc_rpf": dlc_file}], "outer_rpf_name": "x64e.rpf"}
    saved = _patch_attributes([
        (repack_helper.project_paths, "has_project_config_file", lambda *_args, **_kwargs: True),
        (repack_helper.project_paths, "get_backups_dir", lambda: early_root / "backups"),
        (repack_helper.project_paths, "get_gtav_root_dir", lambda: early_root),
        (repack_helper.project_paths, "get_staging_dir", lambda: early_root / "staging"),
        (npc_registry_helper, "get_npc_staging_paths", lambda *_args, **_kwargs: info),
    ])
    deploy_safety_helper.reset_session_for_tests()
    try:
        repack_helper.backup_destinations_before_build("ig_new", location)
        backed_up = sorted(item.name for item in (early_root / "backups").rglob("*.rpf"))
    finally:
        for target, name, original in reversed(saved):
            setattr(target, name, original)
        deploy_safety_helper.reset_session_for_tests()
    backup_made_before_writes = backed_up == ["dlc.rpf", "x64e.rpf"]

    rigging_source = Path(npc_registry_helper.__file__).parent.joinpath("universal_gtav_rigging_layer.py").read_text(encoding="utf-8")
    ordered_before_registry = 0 <= rigging_source.find("backup_destinations_before_build(") < rigging_source.find('reg_data["npcs"][norm_ped] = {')

    refusals_are_messages = True
    for refusal in (deploy_safety_helper.BackupSpaceError("no room"), deploy_safety_helper.ProtagonistRevertError("would revert")):
        saved = _patch_attributes([(universal_gtav_cli, "_run", lambda *_args, **_kwargs: (_ for _ in ()).throw(refusal))])
        printed = io.StringIO()
        try:
            with contextlib.redirect_stdout(printed):
                exit_code = universal_gtav_cli.main(object())
        finally:
            for target, name, original in reversed(saved):
                setattr(target, name, original)
        refusals_are_messages = refusals_are_messages and exit_code == 1 and str(refusal) in printed.getvalue()
    return print_status_result(
        i18n.translate("tests.deploy_early_backup_and_messages"),
        backup_made_before_writes and ordered_before_registry and refusals_are_messages,
    )


def check_location_and_extraction_estimate(tmp_root: Path) -> bool:
    """The deploy preflight picks a ped's location exactly as the build does, and counts the extractions still to be made."""
    scope_root = tmp_root / "locate"
    scope_root.mkdir(parents=True, exist_ok=True)
    valid_outer = scope_root / "outer.rpf"
    valid_outer.write_bytes(b"O" * 1000)
    found_now = {"outer_rpf": str(scope_root / "found_now.rpf")}
    registered_valid = {"location": {"outer_rpf": str(valid_outer)}}
    registered_gone = {"location": {"outer_rpf": str(scope_root / "gone.rpf")}}
    extracted_dir = scope_root / "x64e_extracted"
    inner_dir = scope_root / "x64e_inner"
    dlc_dir, models_dir = scope_root / "dlc_extracted", scope_root / "dlc_models"
    inner_rpf, dlc_inner = extracted_dir / "inner.rpf", dlc_dir / "models.rpf"
    dlc_game = scope_root / "dlc_game.rpf"
    dlc_game.write_bytes(b"D" * 600)
    info = {
        "outer_extracted_dir": extracted_dir, "inner_extracted_dir": inner_dir, "inner_rpf_file": inner_rpf,
        "outer_game_rpf": valid_outer, "vanilla_outer_rpf": valid_outer,
        "dlc_override_specs": [{
            "dlc_extracted_dir": dlc_dir, "models_extracted_dir": models_dir, "inner_rpf_file": dlc_inner,
            "game_dlc_rpf": dlc_game, "vanilla_dlc_rpf": dlc_game,
        }],
    }
    saved = _patch_attributes([
        (npc_registry_helper, "discover_npc_location", lambda *_args, **_kwargs: found_now),
        (npc_registry_helper, "load_npc_registry", lambda *_args, **_kwargs: {"npcs": {}}),
        (npc_registry_helper, "get_npc_staging_paths", lambda *_args, **_kwargs: info),
        (repack_helper.project_paths, "get_project_root", lambda: scope_root),
    ])
    try:
        resolve = npc_registry_helper.resolve_ped_location
        resolution_matches_build = (
            resolve("ig_a", registered_valid) is registered_valid["location"]
            and resolve("ig_a", registered_gone) == found_now  # registered archive no longer there: found again, as the build does
            and resolve("ig_a", registered_valid, force_reextract=True) == found_now
            and resolve("ig_a", None) == found_now
        )
        estimate = repack_helper.estimate_extraction_bytes
        nothing_extracted = estimate(["ig_a", "IG_A"])  # outer 1000 + inner 1000 (at most the outer) + DLC 600 + its models 600; one ped
        extracted_dir.mkdir()  # an empty folder is what an interrupted extraction leaves: the extractor looks at the inner archive
        empty_outer_folder = estimate(["ig_a"])
        inner_rpf.write_bytes(b"I" * 400)  # the outer is done; the ped's files and the DLC still are not
        outer_done = estimate(["ig_a"])
        inner_dir.mkdir()
        (inner_dir / "ig_a.yft").write_bytes(b"y")
        (inner_dir / "ig_a.ydd").write_bytes(b"d")
        dlc_dir.mkdir()
        dlc_inner.write_bytes(b"M" * 300)
        models_dir.mkdir()
        (models_dir / "model.bin").write_bytes(b"m")
        everything_extracted = estimate(["ig_a"])
        forced_again = estimate(["ig_a"], ["ig_a"])  # outer 1000 + inner 400 + DLC 600 + models 300
    finally:
        for target, name, original in reversed(saved):
            setattr(target, name, original)
    estimate_ok = (
        nothing_extracted == 3200 and empty_outer_folder == 3200 and outer_done == 400 + 600 + 600
        and everything_extracted == 0 and forced_again == 1000 + 400 + 600 + 300
    )
    source = Path(repack_helper.__file__).read_text(encoding="utf-8")
    rigging_source = Path(npc_registry_helper.__file__).parent.joinpath("universal_gtav_rigging_layer.py").read_text(encoding="utf-8")
    both_use_the_resolver = "resolve_ped_location(" in source and "resolve_ped_location(norm_ped, reg_existing, force_reextract)" in rigging_source
    return print_status_result(i18n.translate("tests.deploy_location_and_extraction"), resolution_matches_build and estimate_ok and both_use_the_resolver)


def check_batch_backup_and_space_scope(tmp_root: Path) -> bool:
    """A batch backs up every destination once, in the parent, and checks the room once for all of it; its slots (other
    processes) find the copies made and do not check or copy again. A single ped still re-checks after its extractions."""
    batch_root = tmp_root / "batch"
    mods_dir = batch_root / "mods"
    mods_dir.mkdir(parents=True, exist_ok=True)
    for archive_name in ("x64e.rpf", "x64g.rpf"):
        (mods_dir / archive_name).write_bytes(archive_name.encode() * 50)
    location = {"ped_format": "componentpeds"}
    destination_of = {"ig_a": mods_dir / "x64e.rpf", "ig_b": mods_dir / "x64g.rpf"}
    space_checks: list = []
    saved = _patch_attributes([
        (repack_helper.project_paths, "has_project_config_file", lambda *_args, **_kwargs: True),
        (repack_helper.project_paths, "get_backups_dir", lambda: batch_root / "backups"),
        (repack_helper.project_paths, "get_gtav_root_dir", lambda: batch_root),
        (repack_helper.project_paths, "get_staging_dir", lambda: batch_root / "staging"),
        (repack_helper.project_paths, "get_project_root", lambda: batch_root),
        (repack_helper.project_paths, "get_rpf_paths", lambda: {"x64v_game_rpf": mods_dir / "x64v.rpf"}),
        (repack_helper, "preflight_protagonist_guard", lambda: None),
        (npc_registry_helper, "load_npc_registry", lambda *_args, **_kwargs: {"npcs": {}}),
        (npc_registry_helper, "discover_npc_location", lambda *_args, **_kwargs: location),
        (npc_registry_helper, "get_npc_staging_paths", lambda ped_name, *_args, **_kwargs: {"outer_game_rpf": destination_of[ped_name], "outer_rpf_name": destination_of[ped_name].name}),
        (deploy_safety_helper, "assert_backup_space", lambda *args, **_kwargs: space_checks.append(sorted(Path(item).name for item in args[0]))),
    ])
    os.environ.pop(deploy_safety_helper.SPACE_CHECKED_ENV, None)
    try:
        deploy_safety_helper.begin_operation()  # a command-line run
        repack_helper.preflight_deploy(["ig_a", "ig_b"])  # the batch: space once, both destinations backed up here
        sets_after_parent = sorted(item.name for item in (batch_root / "backups").glob("deploy_*"))
        copies_after_parent = sorted(item.name for item in (batch_root / "backups").rglob("*.rpf"))
        slot_env_inherited = deploy_safety_helper.space_already_checked()

        deploy_safety_helper.reset_session_for_tests()  # a slot is another process: no memory, but the env var is inherited
        checks_before_slot = len(space_checks)
        repack_helper.backup_destinations_before_build("ig_a", location)
        repack_helper.backup_destinations_before_build("ig_b", location)
        slot_adds_nothing = (
            len(space_checks) == checks_before_slot
            and sorted(item.name for item in (batch_root / "backups").glob("deploy_*")) == sets_after_parent
        )

        deploy_safety_helper.end_operation()  # next operation: one ped, nobody checked for it, so it re-checks after its extractions
        checks_before_single = len(space_checks)
        repack_helper.backup_destinations_before_build("ig_a", location)
        single_rechecks_after_extraction = len(space_checks) == checks_before_single + 1

        deploy_safety_helper.begin_operation()
        repack_helper.preflight_deploy(["ig_a"])  # one ped: no batch, its own build re-checks later, so nothing is marked
        single_marks_nothing = not deploy_safety_helper.space_already_checked()

        # --no-backup: a full deploy (no ped named: deploy only, the menu, all NPCs) repacks every archive, so the room for all of them is still
        # checked; only the command line, which names its peds to the very next check, defers; a run that names its peds checks just those
        deploy_safety_helper.end_operation()
        deploy_safety_helper.begin_operation()
        deploy_safety_helper.disable_backup()
        space_checks.clear()
        repack_helper.preflight_deploy()
        full_deploy_checked = space_checks == [["x64v.rpf"]]
        space_checks.clear()
        repack_helper.preflight_deploy(defer_space_without_backup=True)
        deferred_without_peds = not space_checks
        repack_helper.preflight_deploy(["ig_a"])
        named_peds_only = space_checks == [["x64e.rpf"]]
        deploy_safety_helper.end_operation()
        deploy_safety_helper.begin_operation()  # with a backup the room is always checked, deferred or not
        space_checks.clear()
        repack_helper.preflight_deploy(defer_space_without_backup=True)
        backup_run_checked = space_checks == [["x64v.rpf"]]
        scope_without_backup_holds = full_deploy_checked and deferred_without_peds and named_peds_only and backup_run_checked
    finally:
        deploy_safety_helper.end_operation()
        os.environ.pop(deploy_safety_helper.SPACE_CHECKED_ENV, None)
        for target, name, original in reversed(saved):
            setattr(target, name, original)
        deploy_safety_helper.reset_session_for_tests()

    parent_backed_up_both = copies_after_parent == ["x64e.rpf", "x64g.rpf"] and len(sets_after_parent) == 1
    rigging_source = Path(npc_registry_helper.__file__).parent.joinpath("universal_gtav_rigging_layer.py").read_text(encoding="utf-8")
    under_shared_lock = (
        "with u2r_parallel_build.shared_files_lock():\n            repack_backup_helper.backup_destinations_before_build(" in rigging_source
    )
    return print_status_result(
        i18n.translate("tests.deploy_batch_backup_scope"),
        parent_backed_up_both and slot_env_inherited and slot_adds_nothing and single_rechecks_after_extraction
        and single_marks_nothing and under_shared_lock and scope_without_backup_holds,
    )


def check_deploy_backup(tmp_root: Path) -> bool:
    """The overwritten archive is copied first (with its SHA-256), unchanged files are not copied twice, --no-backup works."""
    backup_root = tmp_root / "backup_game"
    game_file = backup_root / "mods" / "x64v.rpf"
    game_file.parent.mkdir(parents=True, exist_ok=True)
    game_file.write_bytes(b"ORIGINAL" * 1000)

    def _plain_copy(source: Path, target: Path, _label: str) -> None:
        shutil.copy2(source, target)

    backups_dir = backup_root / "backups"

    def _backup_sets() -> list:
        return sorted(path for path in backups_dir.glob("deploy_*") if path.is_dir()) if backups_dir.is_dir() else []

    deploy_safety_helper.reset_session_for_tests()
    os.environ.pop(deploy_safety_helper.NO_BACKUP_ENV, None)
    first_copy = deploy_safety_helper.backup_before_install(game_file, backups_dir, backup_root, _plain_copy)
    manifest = json.loads((first_copy.parent.parent / "manifest.json").read_text(encoding="utf-8")) if first_copy else {}
    entry = manifest.get("files", {}).get("mods/x64v.rpf", {})
    copied_with_hash = (
        first_copy is not None
        and first_copy.read_bytes() == game_file.read_bytes()
        and entry.get("sha256") == deploy_safety_helper._file_sha256(first_copy)
    )

    game_file.write_bytes(b"CHANGED")  # same run: the first copy already holds the original
    same_run_keeps_original = (
        deploy_safety_helper.backup_before_install(game_file, backups_dir, backup_root, _plain_copy) is None
        and first_copy.read_bytes() == b"ORIGINAL" * 1000
    )

    deploy_safety_helper.reset_session_for_tests()  # next run, the file is the same as the newest backup? no: it changed
    second_copy = deploy_safety_helper.backup_before_install(game_file, backups_dir, backup_root, _plain_copy)
    changed_gets_new_set = second_copy is not None and second_copy.read_bytes() == b"CHANGED" and len(_backup_sets()) == 2

    deploy_safety_helper.reset_session_for_tests()  # next run again, nothing changed since the last backup
    set_count_before = len(_backup_sets())
    unchanged_skipped = (
        deploy_safety_helper.backup_before_install(game_file, backups_dir, backup_root, _plain_copy) is None
        and len(_backup_sets()) == set_count_before
    )

    second_copy.unlink()  # the backup copy is gone: the file is not "already saved" any more
    deploy_safety_helper.reset_session_for_tests()
    redone_copy = deploy_safety_helper.backup_before_install(game_file, backups_dir, backup_root, _plain_copy)
    lost_copy_is_redone = (
        redone_copy is not None
        and not second_copy.parent.parent.exists()  # the set that only had the lost copy goes (its entry was dead)
        and len(_backup_sets()) == set_count_before  # one set out, one in
    )
    set_count_before = len(_backup_sets())

    outside_file = tmp_root / "other_drive_mods" / "x64v.rpf"  # an archive outside the game folder stays inside its set
    outside_file.parent.mkdir(parents=True, exist_ok=True)
    outside_file.write_bytes(b"OUTSIDE")
    deploy_safety_helper.reset_session_for_tests()
    outside_copy = deploy_safety_helper.backup_before_install(outside_file, backups_dir, backup_root, _plain_copy)
    outside_stays_in_set = (
        outside_copy is not None and backups_dir.resolve() in outside_copy.resolve().parents
        and "external" in outside_copy.relative_to(backups_dir).parts and outside_copy.read_bytes() == b"OUTSIDE"
    )
    set_count_before = len(_backup_sets())

    deploy_safety_helper.reset_session_for_tests()
    game_file.write_bytes(b"ONE MORE")
    os.environ[deploy_safety_helper.NO_BACKUP_ENV] = "1"
    try:
        disabled_copies_nothing = (
            not deploy_safety_helper.backup_enabled()
            and deploy_safety_helper.backup_before_install(game_file, backups_dir, backup_root, _plain_copy) is None
            and len(_backup_sets()) == set_count_before
        )
    finally:
        os.environ.pop(deploy_safety_helper.NO_BACKUP_ENV, None)

    deploy_safety_helper.reset_session_for_tests()
    real_disk_usage = deploy_safety_helper.shutil.disk_usage
    deploy_safety_helper.shutil.disk_usage = lambda _path: type("NoSpace", (), {"free": 0})()
    try:
        refused_without_space = False
        try:
            deploy_safety_helper.backup_before_install(game_file, backups_dir, backup_root, _plain_copy)
        except RuntimeError:
            refused_without_space = True
    finally:
        deploy_safety_helper.shutil.disk_usage = real_disk_usage
    deploy_safety_helper.reset_session_for_tests()

    # pruning keeps the newest sets and every set that is the newest holder of some file
    prune_root = tmp_root / "prune_game"
    set_files: Dict[str, Tuple[str, ...]] = {
        "deploy_20251231_000000": ("mods/x64v.rpf",),
        "deploy_20260101_000000": ("mods/x64v.rpf",),
        "deploy_20260102_000000": ("mods/dlc.rpf",),
        "deploy_20260103_000000": ("mods/x64e.rpf",),
    }
    for set_name, file_keys in set_files.items():
        set_dir = prune_root / "backups" / set_name
        set_dir.mkdir(parents=True)
        (set_dir / deploy_safety_helper.SET_MARKER_NAME).write_text(deploy_safety_helper.SET_MARKER_TEXT, encoding="utf-8")
        for file_key in file_keys:
            (set_dir / file_key).parent.mkdir(parents=True, exist_ok=True)
            (set_dir / file_key).write_bytes(b"1")
        (set_dir / "manifest.json").write_text(
            json.dumps({"created": "2026-01-01 00:00:00", "files": {key: {"size": 1, "sha256": "00"} for key in file_keys}}), encoding="utf-8"
        )
    (prune_root / "backups" / "deploy_20240101_original").mkdir()  # the user's own folder: never ours to delete
    (prune_root / "backups" / "deploy_20240101_original" / "x64v.rpf").write_bytes(b"MINE")
    for foreign_name, foreign_manifest in (("deploy_20250101_120000", "{}"), ("deploy_20250102_120000", '{"files": {"a.txt": {}}}')):
        (prune_root / "backups" / foreign_name).mkdir()  # exact name, valid JSON, not the manifest this tool writes: left alone
        (prune_root / "backups" / foreign_name / "manifest.json").write_text(foreign_manifest, encoding="utf-8")
    lookalike = prune_root / "backups" / "deploy_20250103_120000"  # a manifest that copies our format exactly, but no marker: not ours
    lookalike.mkdir()
    (lookalike / "manifest.json").write_text(
        json.dumps({"created": "manual", "files": {"old.txt": {"sha256": "x", "size": 123}}}), encoding="utf-8"
    )
    (lookalike / "manifest_root_is_a_list.json").write_text("[]", encoding="utf-8")
    (prune_root / "backups" / "deploy_20250104_120000").mkdir()  # manifest whose root is not an object: ignored, no crash
    (prune_root / "backups" / "deploy_20250104_120000" / "manifest.json").write_text("[]", encoding="utf-8")
    (prune_root / "backups" / "deploy_20240101_120000").mkdir()  # exact name but no manifest: still the user's, left alone
    (prune_root / "backups" / "deploy_20240101_120000" / "x64v.rpf").write_bytes(b"MINE TOO")
    broken_set = prune_root / "backups" / "deploy_20251230_000000"  # unreadable manifest: left alone
    broken_set.mkdir()
    (broken_set / deploy_safety_helper.SET_MARKER_NAME).write_text(deploy_safety_helper.SET_MARKER_TEXT, encoding="utf-8")
    (broken_set / "manifest.json").write_text("{not json", encoding="utf-8")
    os.environ[deploy_safety_helper.BACKUP_KEEP_ENV] = "2"
    try:
        deploy_safety_helper._prune_old_sets(prune_root / "backups", prune_root / "backups" / "deploy_20260103_000000")
    finally:
        os.environ.pop(deploy_safety_helper.BACKUP_KEEP_ENV, None)
    remaining = sorted(path.name for path in (prune_root / "backups").iterdir())
    prune_keeps_sole_copies = remaining == [
        "deploy_20240101_120000", "deploy_20240101_original", "deploy_20250101_120000", "deploy_20250102_120000", "deploy_20250103_120000", "deploy_20250104_120000", "deploy_20251230_000000", "deploy_20251231_000000",
        "deploy_20260101_000000", "deploy_20260102_000000", "deploy_20260103_000000",
    ]

    deploy_safety_helper.reset_session_for_tests()
    real_usage = deploy_safety_helper.shutil.disk_usage
    deploy_safety_helper.shutil.disk_usage = lambda _path: type("NoSpace", (), {"free": 0})()
    try:
        space_refused_up_front = False
        try:
            deploy_safety_helper.assert_backup_space([game_file], backups_dir)
        except RuntimeError:
            space_refused_up_front = True
        os.environ[deploy_safety_helper.NO_BACKUP_ENV] = "1"
        space_check_stays_without_backup = False  # --no-backup takes the backup copies out of the sum, never the room for the repacks
        try:
            deploy_safety_helper.assert_backup_space([game_file], backups_dir)
        except RuntimeError:
            space_check_stays_without_backup = True
    finally:
        os.environ.pop(deploy_safety_helper.NO_BACKUP_ENV, None)
        deploy_safety_helper.shutil.disk_usage = real_usage
    real_margin = deploy_safety_helper.FREE_SPACE_MARGIN_BYTES  # on one volume the backup, the new archive and its temp copy all fit
    deploy_safety_helper.FREE_SPACE_MARGIN_BYTES = 0
    file_size = game_file.stat().st_size
    try:
        space_results = []
        for free_bytes in (file_size * 3 - 1, file_size * 4):
            deploy_safety_helper.shutil.disk_usage = lambda _path, free_value=free_bytes: type("Space", (), {"free": free_value})()
            try:
                deploy_safety_helper.assert_backup_space([game_file], backups_dir)
                space_results.append(True)
            except RuntimeError:
                space_results.append(False)
    finally:
        deploy_safety_helper.FREE_SPACE_MARGIN_BYTES = real_margin
        deploy_safety_helper.shutil.disk_usage = real_usage
    second_file = game_file.parent / "x64e.rpf"  # two archives on one volume: backups, both new archives and one temporary copy
    second_file.write_bytes(game_file.read_bytes())
    deploy_safety_helper.FREE_SPACE_MARGIN_BYTES = 0
    try:
        for free_bytes in (file_size * 5 - 1, file_size * 5):
            deploy_safety_helper.shutil.disk_usage = lambda _path, free_value=free_bytes: type("Space", (), {"free": free_value})()
            try:
                deploy_safety_helper.assert_backup_space([game_file, second_file], backups_dir)
                space_results.append(True)
            except RuntimeError:
                space_results.append(False)
    finally:
        deploy_safety_helper.FREE_SPACE_MARGIN_BYTES = real_margin
        deploy_safety_helper.shutil.disk_usage = real_usage
        second_file.unlink()
    same_volume_counts_temporaries = space_results == [False, True, False, True]
    saved_copy = deploy_safety_helper.backup_before_install(game_file, backups_dir, backup_root, _plain_copy)
    deploy_safety_helper.reset_session_for_tests()
    deploy_safety_helper.FREE_SPACE_MARGIN_BYTES = 0
    saved_results = []
    try:  # a file with a current backup needs no backup space, but its new archive and the temporary copy still need room
        for free_bytes in (file_size * 2 - 1, file_size * 2):
            deploy_safety_helper.shutil.disk_usage = lambda _path, free_value=free_bytes: type("Space", (), {"free": free_value})()
            try:
                deploy_safety_helper.assert_backup_space([game_file], backups_dir, backup_root, backup_root / "staging")
                saved_results.append(True)
            except RuntimeError:
                saved_results.append(False)
    finally:
        deploy_safety_helper.FREE_SPACE_MARGIN_BYTES = real_margin
        deploy_safety_helper.shutil.disk_usage = real_usage
    saved_needs_only_repack_space = saved_copy is not None and saved_results == [False, True]

    previous_output = backup_root / "staging_previous_output.rpf"  # the repack deletes it before building the new one: no extra room
    previous_output.write_bytes(game_file.read_bytes())
    deploy_safety_helper.FREE_SPACE_MARGIN_BYTES = 0
    output_results = []
    try:
        for free_bytes in (file_size * 2 - 1, file_size * 2):
            deploy_safety_helper.shutil.disk_usage = lambda _path, free_value=free_bytes: type("Space", (), {"free": free_value})()
            try:  # a file with a backup (needs none) whose staging output already exists needs only the temporary copy
                deploy_safety_helper.assert_backup_space(
                    [game_file], backups_dir, backup_root, backup_root / "staging", staging_outputs={game_file: previous_output}
                )
                output_results.append(True)
            except RuntimeError:
                output_results.append(False)
    finally:
        deploy_safety_helper.FREE_SPACE_MARGIN_BYTES = real_margin
        deploy_safety_helper.shutil.disk_usage = real_usage
    existing_output_is_not_counted_twice = output_results == [False, True] or output_results == [True, True]

    other_disk_staging = tmp_root / "vrc_staging_elsewhere"  # staging on another disk: its own space is what counts there
    other_disk_staging.mkdir(exist_ok=True)
    real_disk_key = deploy_safety_helper._disk_key  # the same on every system: a fake second disk, no drive letters involved
    deploy_safety_helper._disk_key = lambda probe: "other" if "vrc_staging_elsewhere" in str(probe) else "main"
    deploy_safety_helper.shutil.disk_usage = lambda probe: type("Space", (), {"free": 0 if "vrc_staging_elsewhere" in str(probe) else 1 << 50})()
    try:
        staging_disk_counted = False
        try:
            deploy_safety_helper.assert_backup_space([game_file], backups_dir, backup_root, other_disk_staging)
        except RuntimeError:
            staging_disk_counted = True
    finally:
        deploy_safety_helper._disk_key = real_disk_key
        deploy_safety_helper.shutil.disk_usage = real_usage
    props_location = {"prop_targets": [{"inner_rpf_rel": "models/cdimages/streamedpedprops.rpf"}]}
    touches_table = (
        npc_registry_helper.npc_touches_x64v({"outer_rpf_name": "x64v.rpf"}, {})
        and npc_registry_helper.npc_touches_x64v({"outer_rpf_name": "x64e.rpf"}, props_location)
        and not npc_registry_helper.npc_touches_x64v({"outer_rpf_name": "x64e.rpf"}, props_location, skip_shared_archives=True)
        and not npc_registry_helper.npc_touches_x64v({"outer_rpf_name": "x64e.rpf"}, {})
    )

    passed = (
        space_refused_up_front and space_check_stays_without_backup and touches_table and same_volume_counts_temporaries
        and saved_needs_only_repack_space and staging_disk_counted and existing_output_is_not_counted_twice
        and copied_with_hash and same_run_keeps_original and changed_gets_new_set and unchanged_skipped
        and lost_copy_is_redone and outside_stays_in_set
        and disabled_copies_nothing and refused_without_space and prune_keeps_sole_copies
    )
    return print_status_result(i18n.translate("tests.deploy_backup_copies_first"), passed)


def check_props_first_slot(tmp_root: Path) -> bool:
    """A ped with props that is the first one on a new staging extracts the whole x64v it needs, into a folder that only appears
    once the extraction finished (the deploy repacks that folder into the game's x64v), and the space estimate counts the same."""
    props_root = tmp_root / "props_first"
    mods_dir = props_root / "mods"
    mods_dir.mkdir(parents=True, exist_ok=True)
    installed_x64v, vanilla_x64v = mods_dir / "x64v.rpf", props_root / "x64v_vanilla.rpf"
    vanilla_x64v.write_bytes(b"V" * 800)
    staging_dir = props_root / "staging"
    x64v_dir, props_dir = staging_dir / "x64v_extracted", staging_dir / "streamedpedprops_extracted"
    props_rel, players_rel = "models/cdimages/streamedpedprops.rpf", "models/cdimages/streamedpeds_players.rpf"
    rpf_paths = {
        "streamedpedprops_extracted": props_dir, "x64v_extracted": x64v_dir, "streamedpedprops_rpf_relative": Path(props_rel),
        "streamedpeds_rpf_relative": Path(players_rel), "x64v_game_rpf": installed_x64v, "x64v_vanilla_rpf": vanilla_x64v,
    }
    calls: list = []
    interrupt = {"now": False}

    def _fake_extract(archive, target, *, gtav_root=None, staging_dir=None, patterns=()) -> None:
        calls.append((Path(archive), list(patterns)))
        (Path(target) / props_rel).parent.mkdir(parents=True, exist_ok=True)
        (Path(target) / props_rel).write_bytes(b"extracted")  # the props archive is written first, as in a real extraction
        if interrupt["now"]:
            raise RuntimeError("the extraction died here")
        (Path(target) / players_rel).write_bytes(b"extracted")

    def _fake_props_extract() -> Path:  # extracting the props archive itself needs it in the x64v folder
        if props_dir.is_dir() and any(props_dir.iterdir()):
            return props_dir  # like the real one, it does nothing when the staging is there
        calls.append(("props", (x64v_dir / props_rel).is_file()))
        props_dir.mkdir(parents=True, exist_ok=True)
        (props_dir / "p_example.bin").write_bytes(b"p")
        return props_dir

    def _run_once() -> list:
        calls.clear()
        npc_registry_helper.ensure_props_staging_extracted()
        return list(calls)

    def _leftovers() -> list:
        return sorted(item.name for item in staging_dir.glob("x64v_extracted.*"))

    def _fresh_staging() -> None:
        shutil.rmtree(staging_dir, ignore_errors=True)

    saved = _patch_attributes([
        (npc_registry_helper.project_paths, "get_rpf_paths", lambda: rpf_paths),
        (npc_registry_helper.project_paths, "ensure_streamedpedprops_extracted", _fake_props_extract),
        (npc_registry_helper, "_extract_archive", _fake_extract),
    ])
    try:
        installed_x64v.write_bytes(b"I" * 1000)
        whole_from_installed = (  # nothing extracted: the installed x64v, whole, and no work folder left behind
            _run_once() == [(installed_x64v, []), ("props", True)]
            and (x64v_dir / players_rel).is_file() and (x64v_dir / props_rel).is_file() and not _leftovers()
        )
        _fresh_staging()
        installed_x64v.unlink()
        whole_from_vanilla = _run_once() == [(vanilla_x64v, []), ("props", True)]  # a clean game: the vanilla one
        shutil.rmtree(props_dir)
        (x64v_dir / props_rel).unlink()
        (x64v_dir / "stale.bin").write_bytes(b"s")
        only_players_left = _run_once() == [(vanilla_x64v, []), ("props", True)] and not (x64v_dir / "stale.bin").exists() and not _leftovers()
        shutil.rmtree(props_dir)
        (x64v_dir / players_rel).unlink()  # the other half of an interrupted extraction: only the props archive there
        only_props_left = _run_once() == [(vanilla_x64v, []), ("props", True)] and (x64v_dir / players_rel).is_file() and not _leftovers()
        nothing_to_do = _run_once() == []  # props staging in place and the folder whole: no extraction at all
        shutil.rmtree(x64v_dir)  # the staging of the props is there, the x64v folder is gone (a deleted folder, as the message says)
        folder_back_with_props_kept = (
            _run_once() == [(vanilla_x64v, [])] and (x64v_dir / players_rel).is_file() and (props_dir / "p_example.bin").is_file()
        )
        _fresh_staging()
        interrupt["now"] = True
        try:
            _run_once()
            interrupted_run_failed = False
        except RuntimeError:
            interrupted_run_failed = True
        folder_absent_after_dead_run = not x64v_dir.exists() and _leftovers() == ["x64v_extracted.extracting"]
        interrupt["now"] = False
        resumed = _run_once() == [(vanilla_x64v, []), ("props", True)] and (x64v_dir / players_rel).is_file() and not _leftovers()
        _fresh_staging()
        vanilla_x64v.unlink()
        no_archive_left_to_the_props_error = _run_once() == [("props", False)]  # the props helper raises the message
        vanilla_x64v.write_bytes(b"V" * 800)
        reason_dir = props_root / "reason_outer"
        reason_info = {"inner_rpf_file": reason_dir / "inner.rpf", "outer_rpf_name": "x64v.rpf", "outer_extracted_dir": reason_dir}
        reason = npc_registry_helper._outer_extraction_reason
        reasons = [reason(reason_info, False)]  # nothing extracted: the inner archive is missing
        reason_dir.mkdir()
        (reason_dir / "inner.rpf").write_bytes(b"i")
        reasons.append(reason(reason_info, False))  # the inner archive is there but the folder lacks nested archives
        for relative_path in (props_rel, players_rel):
            (reason_dir / relative_path).parent.mkdir(parents=True, exist_ok=True)
            (reason_dir / relative_path).write_bytes(b"n")
        reasons.append(reason(reason_info, False))  # whole
        reasons.append(reason(reason_info, True))  # forced
        reasons.append(reason(dict(reason_info, outer_rpf_name="x64e.rpf", outer_extracted_dir=props_root / "no_such"), False))  # not the x64v
        every_x64v_ped_heals_folder = reasons == ["inner", "incomplete", "", "inner", ""]
    finally:
        for target, name, original in reversed(saved):
            setattr(target, name, original)

    ped_outer = props_root / "ped_outer.rpf"
    ped_outer.write_bytes(b"O" * 100)
    ped_inner = props_root / "ped_inner"
    ped_inner.mkdir(exist_ok=True)
    for ped_name in ("ig_a", "ig_b"):
        for extension in (".yft", ".ydd"):
            (ped_inner / f"{ped_name}{extension}").write_bytes(b"x")
    ped_inner_rpf = props_root / "inner.rpf"
    ped_inner_rpf.write_bytes(b"N" * 100)
    ped_info = {
        "outer_extracted_dir": props_root / "ped_extracted", "inner_extracted_dir": ped_inner, "inner_rpf_file": ped_inner_rpf,
        "outer_game_rpf": ped_outer, "vanilla_outer_rpf": ped_outer, "dlc_override_specs": [],
    }
    props_location = {"ped_format": "componentpeds", "prop_targets": [{"inner_rpf_rel": props_rel}]}
    _fresh_staging()
    installed_x64v.write_bytes(b"I" * 1000)
    saved = _patch_attributes([
        (npc_registry_helper.project_paths, "get_rpf_paths", lambda: rpf_paths),
        (npc_registry_helper.project_paths, "get_project_root", lambda: props_root),
        (npc_registry_helper, "load_npc_registry", lambda *_args, **_kwargs: {"npcs": {}}),
        (npc_registry_helper, "discover_npc_location", lambda *_args, **_kwargs: props_location),
        (npc_registry_helper, "get_npc_staging_paths", lambda *_args, **_kwargs: ped_info),
    ])
    try:
        estimate = repack_helper.estimate_extraction_bytes
        nothing_there = estimate(["ig_a", "ig_b"])  # the x64v (1000) and the props archive, at most as big (1000): counted once for both
        (x64v_dir / props_rel).parent.mkdir(parents=True, exist_ok=True)
        (x64v_dir / props_rel).write_bytes(b"P" * 300)
        only_props_there = estimate(["ig_a"])  # without the players archive the folder is redone: x64v 1000 + props 300
        (x64v_dir / players_rel).write_bytes(b"L")
        x64v_there = estimate(["ig_a"])  # the folder is whole: only the content of the props archive is still to come
        props_dir.mkdir(parents=True, exist_ok=True)
        (props_dir / "p_example.bin").write_bytes(b"p")
        all_there = estimate(["ig_a", "ig_b"])
        shutil.rmtree(x64v_dir)
        folder_gone_props_kept = estimate(["ig_a"])  # the props staging is there, the x64v folder is not: only the x64v
        props_location.pop("prop_targets")  # now a ped inside the x64v that has no props at all
        ped_info.update(outer_rpf_name="x64v.rpf", outer_extracted_dir=x64v_dir, outer_game_rpf=installed_x64v)
        x64v_ped_incomplete = estimate(["ig_a"])  # its folder lacks the nested archives: the extractor takes the x64v again
        for relative_path in (props_rel, players_rel):
            (x64v_dir / relative_path).parent.mkdir(parents=True, exist_ok=True)
            (x64v_dir / relative_path).write_bytes(b"n")
        x64v_ped_whole = estimate(["ig_a"])
    finally:
        for target, name, original in reversed(saved):
            setattr(target, name, original)
    estimate_matches = (
        nothing_there == 2000 and only_props_there == 1300 and x64v_there == 300 and all_there == 0 and folder_gone_props_kept == 1000
        and x64v_ped_incomplete == 1000 and x64v_ped_whole == 0
    )
    builder_source = Path(npc_registry_helper.__file__).read_text(encoding="utf-8")
    build_calls_helper = (
        "ensure_props_staging_extracted(gtav_root=resolved_gtav, staging_dir=resolved_staging)" in builder_source
        and "_extract_archive_whole(outer_seed, outer_dir," in builder_source  # the protagonist's x64v extraction is whole-or-nothing too
        and "publish_extracted_dir(x64v_work_dir, x64v_extracted_dir)" in Path(npc_registry_helper.__file__).parent.joinpath("setup_first_run.py").read_text(encoding="utf-8")
    )
    passed = (
        whole_from_installed and whole_from_vanilla and only_players_left and only_props_left and nothing_to_do and folder_back_with_props_kept
        and interrupted_run_failed and folder_absent_after_dead_run and resumed and no_archive_left_to_the_props_error
        and every_x64v_ped_heals_folder and estimate_matches and build_calls_helper
    )
    return print_status_result(i18n.translate("tests.deploy_props_first_slot"), passed)


def check_props_extraction_is_published_whole(tmp_root: Path) -> bool:
    """The props staging only appears once its extraction finished: a dead one leaves no staging that looks done."""
    import vrc2gtav_paths as paths_module

    atomic_root = tmp_root / "props_atomic"
    props_rel = Path("models/cdimages/streamedpedprops.rpf")
    x64v_dir, props_dir = atomic_root / "x64v_extracted", atomic_root / "props_extracted"
    (x64v_dir / props_rel).parent.mkdir(parents=True, exist_ok=True)
    (x64v_dir / props_rel).write_bytes(b"A")
    rpf_paths = {"streamedpedprops_extracted": props_dir, "x64v_extracted": x64v_dir, "streamedpedprops_rpf_relative": props_rel}
    state = {"die": True}
    real_rmtree = shutil.rmtree

    def _fake_rage(command, check=False, **_kwargs) -> None:
        output_dir = Path(command[command.index("-o") + 1])
        (output_dir / "p_first.bin").write_bytes(b"1")
        if state["die"]:
            raise subprocess.CalledProcessError(1, command)
        (output_dir / "p_second.bin").write_bytes(b"2")

    saved = _patch_attributes([
        (paths_module, "get_rpf_paths", lambda: rpf_paths),
        (paths_module, "get_gtav_root_dir", lambda: atomic_root),
        (paths_module, "build_rage_command", lambda *rage_args: ["rage", *rage_args]),
        (subprocess, "run", _fake_rage),
    ])
    try:
        try:
            paths_module.ensure_streamedpedprops_extracted()
            first_run_died = False
        except subprocess.CalledProcessError:
            first_run_died = True
        nothing_looks_done = not props_dir.exists() and (atomic_root / "props_extracted.extracting" / "p_first.bin").is_file()
        state["die"] = False
        paths_module.ensure_streamedpedprops_extracted()
        published = sorted(item.name for item in props_dir.iterdir()) == ["p_first.bin", "p_second.bin"]
        no_leftovers = sorted(item.name for item in atomic_root.glob("props_extracted.*")) == []
        (props_dir / "old.bin").write_bytes(b"o")
        paths_module.ensure_streamedpedprops_extracted()  # not forced: the staging is there, nothing changes
        left_alone = (props_dir / "old.bin").is_file()
        state["die"] = True
        try:
            paths_module.ensure_streamedpedprops_extracted(force=True)
            forced_run_died = False
        except subprocess.CalledProcessError:
            forced_run_died = True
        old_kept_until_done = forced_run_died and (props_dir / "old.bin").is_file() and (props_dir / "p_second.bin").is_file()
        state["die"] = False
        paths_module.ensure_streamedpedprops_extracted(force=True)
        replaced_when_done = sorted(item.name for item in props_dir.iterdir()) == ["p_first.bin", "p_second.bin"]
        forced_no_leftovers = sorted(item.name for item in atomic_root.glob("props_extracted.*")) == []
        stuck_dir = atomic_root / "stuck.extracting"
        stuck_dir.mkdir()

        def _cannot_remove(*_args, **_kwargs) -> None:
            raise PermissionError("in use")

        paths_module.shutil.rmtree = _cannot_remove
        try:
            paths_module.fresh_work_dir(stuck_dir)
            dirty_dir_refused = False
        except PermissionError:
            dirty_dir_refused = True
    finally:
        paths_module.shutil.rmtree = real_rmtree
        for target, name, original in reversed(saved):
            setattr(target, name, original)
    forced_ok = left_alone and old_kept_until_done and replaced_when_done and forced_no_leftovers and dirty_dir_refused
    return print_status_result(
        i18n.translate("tests.deploy_props_published_whole"),
        first_run_died and nothing_looks_done and published and no_leftovers and forced_ok,
    )


def check_props_batch_and_whole_folder(tmp_root: Path) -> bool:
    """The shared props archive is repacked and installed whichever ped of a batch is last, and the x64v is never rebuilt
    from a folder an interrupted extraction left incomplete."""
    import restore_vanilla_helper

    batch_root = tmp_root / "props_batch"
    x64v_dir, props_dir = batch_root / "x64v_extracted", batch_root / "props_extracted"
    props_rel, players_rel = "models/cdimages/streamedpedprops.rpf", "models/cdimages/streamedpeds_players.rpf"
    for relative_path in (props_rel, players_rel):
        (x64v_dir / relative_path).parent.mkdir(parents=True, exist_ok=True)
        (x64v_dir / relative_path).write_bytes(b"A")
    props_dir.mkdir(parents=True, exist_ok=True)
    (props_dir / "p_example.bin").write_bytes(b"p")
    game_x64v, game_x64e = batch_root / "mods" / "x64v.rpf", batch_root / "mods" / "x64e.rpf"
    rpf_paths = {
        "streamedpedprops_rpf_relative": Path(props_rel), "streamedpeds_rpf_relative": Path(players_rel),
        "streamedpedprops_extracted": props_dir, "x64v_extracted": x64v_dir,
    }
    props_location = {"ped_format": "componentpeds", "prop_targets": [{"inner_rpf_rel": props_rel}]}
    plain_location = {"ped_format": "componentpeds"}
    entries = {
        name: {"location": props_location if name == "ig_props" else plain_location}
        for name in ("ig_props", "ig_plain", "ig_other", "ig_inside")
    }
    ped_info = {
        "outer_rpf_name": "x64e.rpf", "outer_game_rpf": game_x64e, "inner_rpf_file": batch_root / "inner.rpf",
        "inner_extracted_dir": batch_root / "inner", "outer_modded_rpf": batch_root / "x64e_modded.rpf",
        "outer_extracted_dir": batch_root / "x64e_extracted", "dlc_override_specs": [],
    }
    inside_info = dict(ped_info, outer_rpf_name="x64v.rpf", outer_extracted_dir=x64v_dir, outer_game_rpf=game_x64v)  # a ped inside the x64v
    infos = {"ig_inside": inside_info}
    repack_paths = {
        "streamedpedprops_rpf_file": x64v_dir / props_rel, "streamedpedprops_extracted_dir": props_dir,
        "x64v_modded_rpf_file": batch_root / "x64v_modded.rpf", "x64v_extracted_dir": x64v_dir, "target_x64v_rpf_path": game_x64v,
    }
    flags: list = []
    stages: list = []
    installs: list = []
    guard_calls: list = []

    class _StopAfterInstall(Exception):
        """Raised by the archive check that follows the installs: the rest of the deploy needs the game folder."""

    def _record_entry(_ped, _entry, **kwargs) -> list:
        flags.append(kwargs.get("force_props_repack"))
        return [game_x64e]

    def _stop_after_install(_archive) -> dict:
        raise _StopAfterInstall()

    def _deploy(ped_name: str, **kwargs) -> None:
        try:
            npc_registry_helper.repack_and_deploy_npc_entry(ped_name, plain_entry, **kwargs)
        except _StopAfterInstall:
            pass

    saved = _patch_attributes([
        (npc_registry_helper.project_paths, "get_project_root", lambda: batch_root),
        (npc_registry_helper.project_paths, "get_rage_cli", lambda: "rage"),
        (npc_registry_helper.project_paths, "get_rpf_paths", lambda: rpf_paths),
        (npc_registry_helper, "load_npc_registry", lambda *_args, **_kwargs: {"npcs": entries}),
        (npc_registry_helper, "get_npc_staging_paths", lambda ped_name, *_args, **_kwargs: infos.get(ped_name, ped_info)),
        (npc_registry_helper, "repack_and_deploy_npc_entry", _record_entry),
        (repack_helper, "preflight_protagonist_guard", lambda: guard_calls.append(1)),
    ])
    try:
        for batch in (["ig_props", "ig_plain"], ["ig_plain", "ig_props"], ["ig_plain", "ig_other"]):
            _quiet_repack(batch)
        props_flag_follows_the_batch = flags == [True, True, False]
        (x64v_dir / players_rel).unlink()  # an interrupted extraction: nothing of a batch with a ped inside the x64v is installed
        batch_refused = False
        try:
            _quiet_repack(["ig_inside", "ig_plain"])
        except deploy_safety_helper.IncompleteStagingError:
            batch_refused = True
        batch_refused = batch_refused and flags == [True, True, False]  # the deploy of the last ped never started
        (x64v_dir / players_rel).write_bytes(b"A")
        other_dir = batch_root / "other_x64v"  # a ped inside another x64v folder, after a props ped whose own checks pass
        (other_dir / props_rel).parent.mkdir(parents=True, exist_ok=True)
        (other_dir / props_rel).write_bytes(b"A")
        infos["ig_inside"] = dict(inside_info, outer_extracted_dir=other_dir)
        later_ped_refused = False
        try:
            _quiet_repack(["ig_props", "ig_inside", "ig_plain"])
        except deploy_safety_helper.IncompleteStagingError:
            later_ped_refused = True
        later_ped_refused = later_ped_refused and flags == [True, True, False]
        infos["ig_inside"] = inside_info
        shutil.rmtree(props_dir)  # the batch needs props that are not there
        props_gone_refused = False
        try:
            _quiet_repack(["ig_props", "ig_plain"])
        except deploy_safety_helper.IncompleteStagingError:
            props_gone_refused = True
        props_gone_refused = props_gone_refused and flags == [True, True, False]
        props_dir.mkdir(parents=True, exist_ok=True)
        (props_dir / "p_example.bin").write_bytes(b"p")
    finally:
        for target, name, original in reversed(saved):
            setattr(target, name, original)

    plain_entry = {"location": plain_location}
    saved = _patch_attributes([
        (ped_damage_helper, "inspect_rpf7_archive_limits", _stop_after_install),
        (npc_registry_helper.project_paths, "get_rage_cli", lambda: "rage"),
        (npc_registry_helper.project_paths, "get_rpf_paths", lambda: rpf_paths),
        (npc_registry_helper, "get_npc_staging_paths", lambda ped_name, *_args, **_kwargs: infos.get(ped_name, ped_info)),
        (npc_registry_helper, "sync_nested_players_archive", lambda *_args, **_kwargs: False),
        (repack_helper, "_load_repack_paths", lambda: repack_paths),
        (repack_helper, "preflight_protagonist_guard", lambda: guard_calls.append(1)),
        (repack_helper, "repack_single_rpf_stage", lambda _dest, _source, label, _cli: stages.append(label)),
        (repack_helper, "install_archive_to_game", lambda _source, dest, _label: installs.append(Path(dest))),
    ])
    try:
        guard_calls.clear()
        _deploy("ig_plain")
        plain_stages, plain_installs = list(stages), list(installs)
        stages.clear()
        installs.clear()
        guard_calls.clear()
        _deploy("ig_plain", force_props_repack=True)
        props_stages, props_installs, props_guarded = list(stages), list(installs), bool(guard_calls)
        stages.clear()
        installs.clear()
        (x64v_dir / players_rel).unlink()  # an interrupted extraction: the props archive there, the players one not
        refused_message = ""
        try:
            _deploy("ig_plain", force_props_repack=True)
        except deploy_safety_helper.IncompleteStagingError as refusal:
            refused_message = str(refusal)
        nothing_was_packed = not stages and not installs
        moved_aside = batch_root / "x64v_moved_aside"
        x64v_dir.rename(moved_aside)  # the folder gone altogether (what the old message told to do): a refusal, never a silent skip
        absent_refused = False
        try:
            _deploy("ig_plain", force_props_repack=True)
        except deploy_safety_helper.IncompleteStagingError:
            absent_refused = True
        absent_refused = absent_refused and not stages and not installs
        moved_aside.rename(x64v_dir)
        (x64v_dir / players_rel).write_bytes(b"A")
        shutil.rmtree(props_dir)  # props needed by the deploy, staging gone: a refusal, not a silent skip
        props_staging_refused = False
        try:
            _deploy("ig_plain", force_props_repack=True)
        except deploy_safety_helper.IncompleteStagingError:
            props_staging_refused = True
        props_staging_refused = props_staging_refused and not stages and not installs
        props_dir.mkdir(parents=True, exist_ok=True)
        (props_dir / "p_example.bin").write_bytes(b"p")
        inside_refused = False
        (x64v_dir / props_rel).unlink()
        infos["ig_plain"] = inside_info  # now the ped itself is inside the x64v: its own outer repack is the one to refuse
        try:
            _deploy("ig_plain")
        except deploy_safety_helper.IncompleteStagingError:
            inside_refused = True
        inside_refused = inside_refused and not stages and not installs
        infos.pop("ig_plain")
    finally:
        for target, name, original in reversed(saved):
            setattr(target, name, original)
    cli_source = Path(npc_registry_helper.__file__).parent.joinpath("universal_gtav_cli.py").read_text(encoding="utf-8")
    deploys_the_batch_props = (
        plain_installs == [game_x64e] and not any("props" in label for label in plain_stages)
        and props_installs == [game_x64v, game_x64e] and props_guarded
        and any("streamedpedprops.rpf" in label for label in props_stages) and any("outer x64v.rpf" in label for label in props_stages)
    )
    refused_the_folder = (
        str(x64v_dir) in refused_message and "streamedpeds_players.rpf" in refused_message and nothing_was_packed
        and absent_refused and inside_refused and batch_refused and later_ped_refused and props_gone_refused and props_staging_refused
        and "IncompleteStagingError" in cli_source
        and "streamedpedprops_extracted_dir.is_dir() and any(streamedpedprops_extracted_dir.iterdir())" in Path(repack_helper.__file__).read_text(encoding="utf-8")
        and "ensure_streamedpedprops_extracted(force=force_reextract)" in Path(npc_registry_helper.__file__).parent.joinpath("setup_first_run.py").read_text(encoding="utf-8")
        and 'x64v_ok = (rpf_paths_cfg["x64v_extracted"] / rpf_paths_cfg["streamedpeds_rpf_relative"]).is_file()' in Path(npc_registry_helper.__file__).parent.joinpath("setup_first_run.py").read_text(encoding="utf-8")  # the diagnosis never starts the vanilla First-Run over an installed x64v
        and "assert_x64v_folder_ready(x64v_extracted_dir)" in Path(repack_helper.__file__).read_text(encoding="utf-8")  # the full deploy
    )
    return print_status_result(
        i18n.translate("tests.deploy_props_batch_and_folder"), props_flag_follows_the_batch and deploys_the_batch_props and refused_the_folder
    )


def check_no_backup_switch_everywhere(repo_root: Path) -> bool:
    """`--no-backup` exists on every deploy entry point, in the Unity command and under the advanced options."""
    tools_dir = Path(deploy_safety_helper.__file__).parent
    cli_files = ("universal_gtav_cli.py", "run_mod_manager.py", "build_universal_avatar.py", "repack_and_deploy_everything.py")
    cli_passed = all('"--no-backup"' in (tools_dir / name).read_text(encoding="utf-8") for name in cli_files)
    messages_passed = all(
        all(i18n.MESSAGES.get(key, {}).get(lang) for lang in ("en", "ja", "pt"))
        for key in (
            "deploy.guard_protagonists", "deploy.backup_start", "deploy.backup_skip_same", "deploy.backup_disabled",
            "deploy.backup_no_space", "deploy.backup_pruned", "deploy.cli_no_backup", "paths.streamedpedprops_not_found", "deploy.x64v_folder_incomplete",
        )
    )
    editor_dir = repo_root / "unity_plugin" / "Assets" / "VRCAvatar2GTAV" / "Editor"
    unity_passed = True
    if editor_dir.is_dir():
        builder_text = (editor_dir / "Vrc2GtavCommandBuilder.cs").read_text(encoding="utf-8")
        runner_text = (editor_dir / "Vrc2GtavProcessRunner.cs").read_text(encoding="utf-8")
        words_text = (editor_dir / "Vrc2GtavLocalization.cs").read_text(encoding="utf-8")
        unity_passed = (
            builder_text.count('"--no-backup"') == 3  # export, slots, restore
            and 'T("opt.no_backup")' in runner_text
            and '["opt.no_backup"]' in words_text
            and '["opt.no_backup.tip"]' in words_text
        )
        advanced_at = runner_text.find("T(\"opt.advanced\")")
        unity_passed = unity_passed and advanced_at != -1 and runner_text.find('T("opt.no_backup")') > advanced_at
    return print_status_result(i18n.translate("tests.deploy_no_backup_switch"), cli_passed and messages_passed and unity_passed)


def check_backup_retention_and_env(tmp_root: Path) -> bool:
    """Backup retention is per file (the newest copies plus the very first one, never a whole set pinned by a small archive), keeps the
    order of the sets, drops dead entries and old orphans; --no-backup keeps the space check and end_operation gives the variable back."""
    import time

    backups_root = tmp_root / "retention_per_file" / "backups"

    def make_set(name: str, files: Dict[str, bytes], hours_old: int) -> Path:
        set_dir = backups_root / name
        set_dir.mkdir(parents=True)
        (set_dir / deploy_safety_helper.SET_MARKER_NAME).write_text(deploy_safety_helper.SET_MARKER_TEXT, encoding="utf-8")
        for file_key, payload in files.items():
            (set_dir / file_key).parent.mkdir(parents=True, exist_ok=True)
            (set_dir / file_key).write_bytes(payload)
        manifest = {"created": "2026-01-01 00:00:00", "files": {key: {"size": len(payload), "sha256": "00"} for key, payload in files.items()}}
        (set_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        stamp = time.time() - hours_old * 3600
        os.utime(set_dir / "manifest.json", (stamp, stamp))
        return set_dir

    def make_set_in(root: Path, name: str, files: Dict[str, bytes], hours_old: int) -> Path:
        set_dir = root / name
        set_dir.mkdir(parents=True)
        (set_dir / deploy_safety_helper.SET_MARKER_NAME).write_text(deploy_safety_helper.SET_MARKER_TEXT, encoding="utf-8")
        for file_key, payload in files.items():
            (set_dir / file_key).parent.mkdir(parents=True, exist_ok=True)
            (set_dir / file_key).write_bytes(payload)
        manifest = {"created": "2026-01-01 00:00:00", "files": {key: {"size": len(payload), "sha256": "00"} for key, payload in files.items()}}
        (set_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        stamp = time.time() - hours_old * 3600
        os.utime(set_dir / "manifest.json", (stamp, stamp))
        return set_dir

    first_set = make_set("deploy_20260101_000000", {"mods/x64v.rpf": b"ORIGINAL"}, 50)
    second_set = make_set("deploy_20260102_000000", {"mods/x64v.rpf": b"B", "mods/small.rpf": b"s"}, 40)
    third_set = make_set("deploy_20260103_000000", {"mods/x64v.rpf": b"C"}, 30)
    fourth_set = make_set("deploy_20260104_000000", {"mods/x64v.rpf": b"D"}, 20)
    current_set = make_set("deploy_20260105_000000", {"mods/x64v.rpf": b"E"}, 10)
    manifest_path = second_set / "manifest.json"
    document = json.loads(manifest_path.read_text(encoding="utf-8"))
    document["files"]["mods/ghost.rpf"] = {"size": 5, "sha256": "00"}  # listed, but the copy is gone
    manifest_path.write_text(json.dumps(document), encoding="utf-8")
    old_stamp = time.time() - 40 * 3600
    os.utime(manifest_path, (old_stamp, old_stamp))
    half_copy = second_set / "mods" / ".half.rpf.tmp.99"  # the temporary name of our copier, never listed: from a run that died
    user_note = second_set / "LEIA-ME.txt"  # a file of the user and a whole copy nobody listed: neither is ours to delete
    user_note.write_text("mine", encoding="utf-8")
    whole_copy = second_set / "mods" / "whole.rpf"
    whole_copy.write_bytes(b"whole")
    os.utime(user_note, (1, 1))
    os.utime(whole_copy, (1, 1))
    half_copy.write_bytes(b"half")
    os.utime(half_copy, (1, 1))  # a copy carries the old time of its original
    fresh_copy = fourth_set / "mods" / "copying.rpf"  # unlisted and newer than an hour: a run may still be copying it
    fresh_copy.write_bytes(b"busy")
    wrong_size_set = make_set("deploy_20251231_000000", {"mods/odd.rpf": b"1"}, 60)  # a listed copy with another size: it may be the only one
    wrong_manifest = json.loads((wrong_size_set / "manifest.json").read_text(encoding="utf-8"))
    wrong_manifest["files"]["mods/odd.rpf"]["size"] = 5
    (wrong_size_set / "manifest.json").write_text(json.dumps(wrong_manifest), encoding="utf-8")
    os.utime(wrong_size_set / "manifest.json", (time.time() - 60 * 3600, time.time() - 60 * 3600))
    dead_first = backups_root / "deploy_20251230_000000"  # a run that died during its FIRST copy: marker and a temporary name, no manifest
    dead_first.mkdir()
    (dead_first / deploy_safety_helper.SET_MARKER_NAME).write_text(deploy_safety_helper.SET_MARKER_TEXT, encoding="utf-8")
    (dead_first / "mods").mkdir()
    (dead_first / "mods" / ".x64v.rpf.tmp.99").write_bytes(b"partial")
    young_first = backups_root / "deploy_20251229_000000"  # the same, but it has just begun
    young_first.mkdir()
    (young_first / deploy_safety_helper.SET_MARKER_NAME).write_text(deploy_safety_helper.SET_MARKER_TEXT, encoding="utf-8")
    real_clock = deploy_safety_helper.time.time
    old_marker = time.time() - 86400
    for old_item in (dead_first / deploy_safety_helper.SET_MARKER_NAME, dead_first / "mods" / ".x64v.rpf.tmp.99"):
        os.utime(old_item, (old_marker, old_marker))
    os.environ[deploy_safety_helper.BACKUP_KEEP_ENV] = "2"
    deploy_safety_helper.time.time = lambda: real_clock() + 7200  # two hours later: the copies and sets above are past the hour, `copying.rpf` is not
    for recent_item in (fresh_copy, young_first / deploy_safety_helper.SET_MARKER_NAME):
        os.utime(recent_item, (real_clock() + 5400, real_clock() + 5400))  # written "half an hour ago" by that clock
    try:
        deploy_safety_helper._prune_old_sets(backups_root, current_set)
    finally:
        deploy_safety_helper.time.time = real_clock
        os.environ.pop(deploy_safety_helper.BACKUP_KEEP_ENV, None)
    second_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    ordered = [item.name for item in deploy_safety_helper._list_backup_sets(backups_root)]
    per_file = (
        [name for name in ordered if name != young_first.name] == ["deploy_20260105_000000", "deploy_20260104_000000", "deploy_20260102_000000", "deploy_20260101_000000", "deploy_20251231_000000"]
        and not third_set.exists() and not dead_first.exists() and young_first.exists()  # a first copy that died is cleaned, one just begun is not
        and (wrong_size_set / "mods" / "odd.rpf").is_file() and "mods/odd.rpf" in json.loads((wrong_size_set / "manifest.json").read_text(encoding="utf-8"))["files"]
        and (first_set / "mods" / "x64v.rpf").read_bytes() == b"ORIGINAL"  # the user's first copy of the x64v stays
        and not (second_set / "mods" / "x64v.rpf").exists() and (second_set / "mods" / "small.rpf").read_bytes() == b"s"  # the 2 GB copy goes, the small file stays
        and sorted(second_manifest["files"]) == ["mods/small.rpf"] and second_manifest["created"] == "2026-01-01 00:00:00"
        and not half_copy.exists() and fresh_copy.exists() and user_note.exists() and whole_copy.exists()
        and (fourth_set / "mods" / "x64v.rpf").exists() and (current_set / "mods" / "x64v.rpf").exists()
    )
    # --no-backup: the room for the repacks and the temporary copy is still checked; end_operation hands the variable back
    game_dir = tmp_root / "retention_per_file" / "game"
    game_dir.mkdir()
    game_file = game_dir / "x64v.rpf"
    game_file.write_bytes(b"G" * 1000)
    real_usage, real_margin = deploy_safety_helper.shutil.disk_usage, deploy_safety_helper.FREE_SPACE_MARGIN_BYTES
    deploy_safety_helper.FREE_SPACE_MARGIN_BYTES = 0
    os.environ.pop(deploy_safety_helper.NO_BACKUP_ENV, None)
    deploy_safety_helper.reset_session_for_tests()
    space_results = []
    try:
        deploy_safety_helper.disable_backup()
        for free_bytes in (1999, 2000):  # new archive + temporary copy; no backup copy in the sum
            deploy_safety_helper.shutil.disk_usage = lambda _path, free_value=free_bytes: type("Space", (), {"free": free_value})()
            try:
                deploy_safety_helper.assert_backup_space([game_file], backups_root)
                space_results.append(True)
            except RuntimeError:
                space_results.append(False)
    finally:
        deploy_safety_helper.shutil.disk_usage, deploy_safety_helper.FREE_SPACE_MARGIN_BYTES = real_usage, real_margin
    held_while_running = os.environ.get(deploy_safety_helper.NO_BACKUP_ENV) == "1"
    deploy_safety_helper.begin_operation()
    deploy_safety_helper.end_operation()  # a command-line run that falls into the menu
    given_back = deploy_safety_helper.NO_BACKUP_ENV not in os.environ and deploy_safety_helper.backup_enabled()
    os.environ[deploy_safety_helper.NO_BACKUP_ENV] = "1"  # the user had it set already: it stays set
    deploy_safety_helper.disable_backup()
    deploy_safety_helper.end_operation()
    kept_when_user_set = os.environ.get(deploy_safety_helper.NO_BACKUP_ENV) == "1"
    os.environ.pop(deploy_safety_helper.NO_BACKUP_ENV, None)
    deploy_safety_helper.reset_session_for_tests()
    manager_text = (Path(__file__).resolve().parent / "run_mod_manager.py").read_text(encoding="utf-8")
    passed = per_file and space_results == [False, True] and held_while_running and given_back and kept_when_user_set
    passed &= "deploy_safety_helper.disable_backup()" in manager_text and 'os.environ["VRC2GTAV_NO_BACKUP"]' not in manager_text
    passed &= "deploy_safety_helper.end_operation(keep_no_backup=True)" in manager_text
    # `--no-backup` given for the menu itself (no run before it) stays; the flag taken twice still gives back the ORIGINAL value
    os.environ.pop(deploy_safety_helper.NO_BACKUP_ENV, None)
    deploy_safety_helper.disable_backup()
    deploy_safety_helper.end_operation(keep_no_backup=True)
    stays_for_menu = os.environ.get(deploy_safety_helper.NO_BACKUP_ENV) == "1"
    deploy_safety_helper.end_operation()
    stays_for_menu &= deploy_safety_helper.NO_BACKUP_ENV not in os.environ
    os.environ[deploy_safety_helper.NO_BACKUP_ENV] = "0"
    deploy_safety_helper.disable_backup()
    deploy_safety_helper.disable_backup()
    deploy_safety_helper.end_operation()
    twice_gives_original = os.environ.get(deploy_safety_helper.NO_BACKUP_ENV) == "0"
    os.environ.pop(deploy_safety_helper.NO_BACKUP_ENV, None)
    os.environ.pop(deploy_safety_helper.BACKUP_KEEP_ENV, None)
    keep_default = deploy_safety_helper._backup_keep_count() == 3
    os.environ[deploy_safety_helper.BACKUP_KEEP_ENV] = "2"
    keep_from_variable = deploy_safety_helper._backup_keep_count() == 2
    os.environ.pop(deploy_safety_helper.BACKUP_KEEP_ENV, None)
    passed &= stays_for_menu and twice_gives_original and keep_default and keep_from_variable
    # a failing clean-up never takes down a deploy whose backup is made; the order of the sets survives a failing `os.utime`
    def plain_copier(source: Path, target: Path, label: str) -> None:
        shutil.copyfile(source, target)

    real_prune, real_utime = deploy_safety_helper._prune_old_sets, deploy_safety_helper.os.utime
    deploy_safety_helper.reset_session_for_tests()

    def failing_prune(root: Path, current: Path) -> None:
        raise PermissionError("the antivirus holds a manifest")

    deploy_safety_helper._prune_old_sets = failing_prune
    try:
        made_copy = deploy_safety_helper.backup_before_install(game_file, tmp_root / "retention_per_file" / "backups_two", game_dir, plain_copier)
    finally:
        deploy_safety_helper._prune_old_sets = real_prune
    deploy_safety_helper.reset_session_for_tests()
    passed &= made_copy is not None and made_copy.read_bytes() == game_file.read_bytes()
    old_manifest_text = (first_set / "manifest.json").read_text(encoding="utf-8")
    old_manifest_time = (first_set / "manifest.json").stat().st_mtime_ns

    def failing_utime(*args, **kwargs):
        raise OSError("cannot touch the time")

    deploy_safety_helper.os.utime = failing_utime
    try:
        try:
            deploy_safety_helper._write_manifest(first_set, {"mods/x64v.rpf": {"size": 1, "sha256": "00"}}, keep_age=True)
        except OSError:
            pass
    finally:
        deploy_safety_helper.os.utime = real_utime
    passed &= (first_set / "manifest.json").read_text(encoding="utf-8") == old_manifest_text and (first_set / "manifest.json").stat().st_mtime_ns == old_manifest_time
    passed &= not any(first_set.glob("*manifest.json.tmp*"))  # the failed write left no temporary behind
    # the build's own space check stays on with --no-backup, and the refusal then does not tell the user to use --no-backup
    repack_text = (Path(__file__).resolve().parent / "repack_and_deploy_everything.py").read_text(encoding="utf-8")
    build_check = repack_text[repack_text.index("def backup_destinations_before_build"):repack_text.index("def install_archive_to_game")]
    passed &= "not deploy_safety_helper.backup_enabled()" not in build_check  # the room for the repack is checked whether or not a backup is made
    passed &= "if deploy_safety_helper.backup_enabled():\n        _backup_archives(list(destinations))" in build_check
    os.environ[deploy_safety_helper.NO_BACKUP_ENV] = "1"
    deploy_safety_helper.shutil.disk_usage = lambda _path: type("Space", (), {"free": 0})()
    try:
        deploy_safety_helper.assert_backup_space([game_file], backups_root)
        refusal_text = ""
    except deploy_safety_helper.BackupSpaceError as refusal:
        refusal_text = str(refusal)
    finally:
        deploy_safety_helper.shutil.disk_usage = real_usage
        os.environ.pop(deploy_safety_helper.NO_BACKUP_ENV, None)
    passed &= "vrc2gtav.cfg" in refusal_text and "rode com --no-backup" not in refusal_text and "run with --no-backup" not in refusal_text
    # a manifest that cannot be read for a moment never drops what this run listed, and the original survives a later clean-up
    race_root = tmp_root / "retention_per_file" / "race"
    first_file, second_file = game_dir / "x64e.rpf", game_dir / "x64v.rpf"
    first_file.write_bytes(b"ORIG_E")
    second_file.write_bytes(b"ORIG_V")
    deploy_safety_helper.reset_session_for_tests()
    deploy_safety_helper.backup_before_install(first_file, race_root, game_dir, plain_copier)
    real_read, reads = deploy_safety_helper._read_manifest, [0]

    def read_once_unreadable(set_dir: Path):
        reads[0] += 1
        return None if reads[0] == 1 else real_read(set_dir)

    deploy_safety_helper._read_manifest = read_once_unreadable
    try:
        deploy_safety_helper.backup_before_install(second_file, race_root, game_dir, plain_copier)
    finally:
        deploy_safety_helper._read_manifest = real_read
    only_set = deploy_safety_helper._list_backup_sets(race_root)[0]
    passed &= sorted(real_read(only_set) or {}) == ["x64e.rpf", "x64v.rpf"]
    # the set another run removed is claimed again (with its marker), the clean-up never takes the set of this run
    shutil.rmtree(only_set)
    third_file = game_dir / "x64g.rpf"
    third_file.write_bytes(b"ORIG_G")
    real_claim = deploy_safety_helper._claim_new_set

    def claim_same_name(_root: Path) -> Path:  # the removed set comes back within the same second, under the same name
        only_set.mkdir()
        (only_set / deploy_safety_helper.SET_MARKER_NAME).write_text(deploy_safety_helper.SET_MARKER_TEXT, encoding="utf-8")
        return only_set

    deploy_safety_helper._claim_new_set = claim_same_name
    try:
        deploy_safety_helper.backup_before_install(third_file, race_root, game_dir, plain_copier)
    finally:
        deploy_safety_helper._claim_new_set = real_claim
    passed &= len(deploy_safety_helper._list_backup_sets(race_root)) == 1
    passed &= sorted(real_read(only_set) or {}) == ["x64g.rpf"]  # it lists what it holds, not what the removed set held
    deploy_safety_helper.reset_session_for_tests()
    # the first copy is also the set CREATED first (by name), even when another set's manifest is older than the first one's
    order_root = tmp_root / "retention_per_file" / "order"
    original_set = make_set_in(order_root, "deploy_20260101_000000", {"mods/x64v.rpf": b"ORIGINAL", "mods/x64e.rpf": b"E"}, 5)  # last written most recently
    make_set_in(order_root, "deploy_20260102_000000", {"mods/x64v.rpf": b"MOD1"}, 50)
    for later_number, later_age in ((3, 40), (4, 30), (5, 20)):
        make_set_in(order_root, f"deploy_2026010{later_number}_000000", {"mods/x64v.rpf": b"MOD%d" % later_number}, later_age)
    newest_set = make_set_in(order_root, "deploy_20260106_000000", {"mods/x64v.rpf": b"MOD6"}, 10)
    os.environ[deploy_safety_helper.BACKUP_KEEP_ENV] = "3"
    try:
        deploy_safety_helper._prune_old_sets(order_root, newest_set)
    finally:
        os.environ.pop(deploy_safety_helper.BACKUP_KEEP_ENV, None)
    passed &= (original_set / "mods" / "x64v.rpf").read_bytes() == b"ORIGINAL"
    # sets made in the same second: the first copy is the set with no number, then 2, then 3 (not whichever the list shows first)
    tie_root = tmp_root / "retention_per_file" / "tie"
    first_made = make_set_in(tie_root, "deploy_20260101_000000", {"mods/x64v.rpf": b"FIRST"}, 50)
    make_set_in(tie_root, "deploy_20260101_000000_2", {"mods/x64v.rpf": b"SECOND"}, 40)
    make_set_in(tie_root, "deploy_20260101_000000_3", {"mods/x64v.rpf": b"THIRD"}, 60)
    make_set_in(tie_root, "deploy_20260105_000000", {"mods/x64v.rpf": b"MOD5"}, 20)
    tie_newest = make_set_in(tie_root, "deploy_20260106_000000", {"mods/x64v.rpf": b"MOD6"}, 10)
    os.environ[deploy_safety_helper.BACKUP_KEEP_ENV] = "2"
    try:
        deploy_safety_helper._prune_old_sets(tie_root, tie_newest)
    finally:
        os.environ.pop(deploy_safety_helper.BACKUP_KEEP_ENV, None)
    passed &= (first_made / "mods" / "x64v.rpf").is_file() and (first_made / "mods" / "x64v.rpf").read_bytes() == b"FIRST"
    # edge values of the number of copies kept
    os.environ[deploy_safety_helper.BACKUP_KEEP_ENV] = "0"
    keep_zero_is_one = deploy_safety_helper._backup_keep_count() == 1
    os.environ[deploy_safety_helper.BACKUP_KEEP_ENV] = "abc"
    keep_bad_is_default = deploy_safety_helper._backup_keep_count() == 3
    os.environ.pop(deploy_safety_helper.BACKUP_KEEP_ENV, None)
    passed &= keep_zero_is_one and keep_bad_is_default
    return print_status_result(i18n.translate("tests.deploy_backup_per_file_and_env"), passed)


def check_deploy_safety(tmp_root: Path, repo_root: Path) -> bool:
    """The three deploy protections: guard, backup, and the `--no-backup` switch on every entry point."""
    guard_passed = check_deploy_protagonist_guard(tmp_root)
    backup_passed = all([
        check_deploy_backup(tmp_root), check_restore_undo(tmp_root), check_restore_flow_and_candidates(tmp_root),
        check_early_backup_and_refusals(tmp_root), check_batch_backup_and_space_scope(tmp_root),
        check_location_and_extraction_estimate(tmp_root), check_props_first_slot(tmp_root),
        check_props_batch_and_whole_folder(tmp_root), check_props_extraction_is_published_whole(tmp_root), check_backup_retention_and_env(tmp_root),
    ])
    switch_passed = check_no_backup_switch_everywhere(repo_root)
    return guard_passed and backup_passed and switch_passed
