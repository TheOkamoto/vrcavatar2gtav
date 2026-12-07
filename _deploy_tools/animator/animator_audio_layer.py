#!/usr/bin/env python3
"""
animator_audio_layer.py
=======================
Audio of the ported avatar: every AudioSource that exists on the avatar once NDMF ran (any plugin, any prefab) and every
AudioClip played by VRCAnimatorPlayAudio behaviours. The Unity exporter already decoded the clips to PCM16 WAV, so the
runtime bundle only has to carry the WAV files (`audio/<name>.wav`) plus a small table the GTA V ASI mixes from:

  manifest["audio"] = {
      "sources": [{"path", "file", "volume", "loop", "play_on_awake", "enabled", "mute",
                   "chain_paths": [...], "chain_active": [...]}],
      "files":   {"<Unity asset path of an AudioClip>": "audio/<name>.wav"}
  }

Audio is optional: when the bake carries none, no `audio` key is written and the bundle is unchanged.
"""

from __future__ import annotations

from pathlib import Path
import shutil
import struct
from typing import Any, Dict, List, Optional

AUDIO_DIR_NAME = "audio"
MAX_WAV_BYTES = 96 * 1024 * 1024  # a longer clip would bloat the bundle and the game's memory; it is skipped with a warning


def is_pcm16_wav(wav_path: Path) -> bool:
    """True when the file is a RIFF/WAVE container holding 16-bit integer PCM (what the runtime mixer reads)."""
    try:
        with open(wav_path, "rb") as handle:
            head = handle.read(64)
    except OSError:
        return False
    if len(head) < 36 or head[0:4] != b"RIFF" or head[8:12] != b"WAVE":
        return False
    cursor = 12
    while cursor + 8 <= len(head):
        chunk_id = head[cursor : cursor + 4]
        chunk_size = struct.unpack_from("<I", head, cursor + 4)[0]
        if chunk_id == b"fmt " and cursor + 24 <= len(head):
            audio_format, _channels, _rate, _bytes_sec, _align, bits = struct.unpack_from("<HHIIHH", head, cursor + 8)
            return audio_format == 1 and bits == 16
        cursor += 8 + chunk_size + (chunk_size & 1)
    return False


def resolve_bake_audio(bake_data: Dict[str, Any], project_root: Path, warnings: List[str]) -> Dict[str, Any]:
    """Turn the audio section of the NDMF bake JSON into `{"sources": [...], "files": {...}}` with absolute WAV paths."""

    def resolve(raw_path: Any) -> Optional[Path]:
        text = str(raw_path or "").strip()
        if not text:
            return None
        candidate = Path(text)
        if not candidate.is_absolute():
            candidate = Path(project_root) / candidate
        if not candidate.is_file():
            return None
        if candidate.stat().st_size > MAX_WAV_BYTES:
            warnings.append(f"Audio clip skipped (larger than {MAX_WAV_BYTES // (1024 * 1024)} MiB): {candidate.name}")
            return None
        if not is_pcm16_wav(candidate):
            warnings.append(f"Audio clip skipped (not 16-bit PCM WAV): {candidate.name}")
            return None
        return candidate

    sources: List[Dict[str, Any]] = []
    for row in bake_data.get("audio_sources") or []:
        wav_path = resolve(row.get("wav"))
        if wav_path is None:
            continue
        entry = dict(row)
        entry["wav"] = str(wav_path)
        sources.append(entry)
    files: Dict[str, str] = {}
    for row in bake_data.get("audio_files") or []:
        wav_path = resolve(row.get("wav"))
        if wav_path is not None and str(row.get("asset_path", "")).strip():
            files[str(row["asset_path"]).strip()] = str(wav_path)
    return {"sources": sources, "files": files}


def package_audio(audio_info: Dict[str, Any], bundle_dir: Path) -> Dict[str, Any]:
    """Copy the WAV files into `bundle_dir/audio/` and return the runtime `audio` manifest section (bundle-relative paths)."""
    audio_dir = Path(bundle_dir) / AUDIO_DIR_NAME
    shutil.rmtree(audio_dir, ignore_errors=True)  # stale clips of an older build must not linger in the bundle
    copied: Dict[str, str] = {}

    def place(wav_abs: str) -> str:
        known = copied.get(wav_abs)
        if known is not None:
            return known
        audio_dir.mkdir(parents=True, exist_ok=True)
        rel_name = f"{AUDIO_DIR_NAME}/{Path(wav_abs).name}"
        shutil.copyfile(wav_abs, Path(bundle_dir) / rel_name)
        copied[wav_abs] = rel_name
        return rel_name

    sources_out: List[Dict[str, Any]] = []
    for row in audio_info.get("sources", ()):
        sources_out.append(
            {
                "path": str(row.get("path", "")),
                "file": place(str(row["wav"])),
                "volume": float(row.get("volume", 1.0)),
                "pitch": float(row.get("pitch", 1.0)),
                "loop": bool(row.get("loop", False)),
                "play_on_awake": bool(row.get("play_on_awake", True)),
                "enabled": bool(row.get("component_enabled", True)),
                "mute": bool(row.get("mute", False)),
                "chain_paths": [str(item) for item in row.get("chain_paths", ())],
                "chain_active": [bool(item) for item in row.get("chain_active", ())],
            }
        )
    files_out = {asset: place(wav_abs) for asset, wav_abs in audio_info.get("files", {}).items()}
    return {"sources": sources_out, "files": files_out}
