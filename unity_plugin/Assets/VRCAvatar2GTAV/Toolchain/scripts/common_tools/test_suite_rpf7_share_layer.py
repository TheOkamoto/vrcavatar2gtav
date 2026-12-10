#!/usr/bin/env python3
"""
test_suite_rpf7_share_layer.py
==============================
Identical files are stored once in the streaming RPF7 writer (a protagonist carries the same mesh and atlas on every
outfit slot), and the size budget and the pre-pack guard both count them that way. Called by the extensions suite.
"""

from __future__ import annotations

import struct
from pathlib import Path

import npc_registry_helper
import ped_damage_helper
import repack_and_deploy_everything as repack_helper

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
