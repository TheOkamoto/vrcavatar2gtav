#!/usr/bin/env python3
"""
u2r_unity_cache.py
==================
Disk cache for the two slow reads of the Animator build step: the project-wide `.meta` GUID scan (tens of thousands
of small files) and the parsed Unity YAML of the animation clips.

An entry cannot go stale: `.meta` files are re-read when their modification time or size changes, and parsed clips
are keyed by the bytes of the asset and of the parser itself (so re-baked but identical clips still hit).
`U2R_CACHE_DIR` moves the cache; `U2R_CACHE_DIR=0` turns it off.
"""

from __future__ import annotations

import atexit
import concurrent.futures
import functools
import hashlib
import json
import os
import re
import sqlite3
import time
import zlib
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Sequence, Tuple

CACHE_ENV = "U2R_CACHE_DIR"
UNUSED_SECONDS = 30 * 24 * 3600
_SKIPPED_DIRS = (".git", "__pycache__")
_GUID_LINE = re.compile(r"^guid:\s*([0-9a-f]{32})", re.M)


def cache_root() -> Optional[Path]:
    """Folder of the cache, or None when it is turned off."""
    chosen = os.environ.get(CACHE_ENV)
    if chosen is not None:
        return None if chosen.strip() in ("", "0") else Path(chosen)
    base_dir = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".cache")
    return Path(base_dir) / "VRCAvatar2GTAV" / "u2r_cache"


def _write_atomic(target: Path, payload: bytes) -> None:
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        temp_file = target.with_name(f"{target.name}.{os.getpid()}.tmp")
        temp_file.write_bytes(payload)
        os.replace(temp_file, target)
    except OSError:
        pass


def _load_packed(source: Path) -> Any:
    try:
        return json.loads(zlib.decompress(source.read_bytes()))
    except (OSError, ValueError, zlib.error):
        return None


# ------------------------------------------------------------------------------------------------- GUID index

def _walk_metas(scan_root: str, lower_suffixes: Tuple[str, ...]) -> Iterator[Tuple[str, int, int]]:
    """`(path, mtime_ns, size)` of the matching files, files of a folder before its subfolders (as `os.walk` does).
    The listing already carries time and size on Windows, so no file is opened here."""
    pending: List[Tuple[str, int]] = [(scan_root, 0)]
    while pending:
        folder, depth = pending.pop()
        subfolders: List[Tuple[str, int]] = []
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    if entry.is_dir():
                        # linked folders are only followed directly under the scan root
                        if entry.name not in _SKIPPED_DIRS and (depth == 0 or not entry.is_symlink()):
                            subfolders.append((entry.path, depth + 1))
                    elif entry.name.lower().endswith(lower_suffixes):
                        info = entry.stat()
                        yield entry.path, info.st_mtime_ns, info.st_size
        except OSError:
            continue
        pending.extend(reversed(subfolders))


def _read_meta_guid(meta_path: str) -> str:
    try:
        with open(meta_path, "r", encoding="utf-8", errors="ignore") as meta_handle:
            found = _GUID_LINE.search(meta_handle.read(400))
    except OSError:
        return ""
    return found.group(1) if found else ""


def _drop_unused_indexes(current: Path) -> None:
    """Mark this project's index as used and delete the indexes of projects not built for a month."""
    try:
        if current.is_file():
            os.utime(current)
        limit = time.time() - UNUSED_SECONDS
        with os.scandir(current.parent) as entries:
            for entry in entries:
                if entry.is_file() and entry.stat().st_mtime < limit:
                    os.remove(entry.path)
    except OSError:
        pass


def index_meta_guids(scan_roots: Sequence[Path], lower_suffixes: Tuple[str, ...]) -> Dict[str, str]:
    """`{guid: asset path}` of every `<asset>.meta` with one of `lower_suffixes` under `scan_roots`."""
    root_dir = cache_root()
    store: Optional[Path] = None
    known: Dict[str, List[Any]] = {}
    if root_dir is not None:
        roots_key = "|".join(str(folder).lower() for folder in scan_roots)
        store = root_dir / "guid" / hashlib.blake2b(roots_key.encode("utf-8"), digest_size=12).hexdigest()
        loaded = _load_packed(store)
        known = loaded if isinstance(loaded, dict) else {}
        _drop_unused_indexes(store)

    listed = [item for folder in scan_roots for item in _walk_metas(str(folder), lower_suffixes)]
    stale = [path for path, mtime_ns, size in listed if known.get(path, (None, None))[:2] != [mtime_ns, size]]
    if len(stale) >= 64:
        with concurrent.futures.ThreadPoolExecutor(max_workers=16) as read_pool:
            fresh = dict(zip(stale, read_pool.map(_read_meta_guid, stale)))
    else:
        fresh = {path: _read_meta_guid(path) for path in stale}

    guid_map: Dict[str, str] = {}
    # entries of suffixes this caller did not ask for stay in the cache for the callers that do
    kept = {path: entry for path, entry in known.items() if not path.lower().endswith(lower_suffixes)}
    for path, mtime_ns, size in listed:
        guid = fresh[path] if path in fresh else known[path][2]
        kept[path] = [mtime_ns, size, guid]
        if guid:
            guid_map[guid] = path[: path.rfind(".")]
    if store is not None and (stale or len(kept) != len(known)):
        _write_atomic(store, zlib.compress(json.dumps(kept).encode("utf-8"), 1))
    return guid_map


# ---------------------------------------------------------------------------------------------- parsed assets

@functools.lru_cache(maxsize=None)
def _file_stamp(source_file: str) -> bytes:
    return hashlib.blake2b(Path(source_file).read_bytes(), digest_size=16).digest()


@functools.lru_cache(maxsize=None)
def _docs_database(store_file: str) -> Optional[sqlite3.Connection]:
    """One database instead of one file per asset: every file opened costs a virus scan on Windows.
    Opening it also drops what no build asked for in a month, so the cache cannot grow forever."""
    try:
        Path(store_file).parent.mkdir(parents=True, exist_ok=True)
        database = sqlite3.connect(store_file, timeout=5.0, isolation_level=None)
        database.execute("PRAGMA journal_mode=WAL")
        database.execute("PRAGMA synchronous=OFF")
        database.execute("CREATE TABLE IF NOT EXISTS docs (digest BLOB PRIMARY KEY, used REAL, body BLOB)")
        database.execute("DELETE FROM docs WHERE used < ?", (time.time() - UNUSED_SECONDS,))
    except (OSError, sqlite3.Error):
        return None
    atexit.register(database.close)
    return database


def cached_docs(
    asset_path: Path,
    variant: str,
    parser_file: str,
    parse: Callable[[], Dict[str, Tuple[str, Dict[str, Any]]]],
) -> Dict[str, Tuple[str, Dict[str, Any]]]:
    """Result of `parse()` (a `{fileID: (classID, fields)}` map of `asset_path`), remembered by content.
    `variant` names the document filter the caller applies; `parser_file` is the source of the parser."""
    root_dir = cache_root()
    database = _docs_database(str(root_dir / "docs.sqlite")) if root_dir is not None else None
    if database is None:
        return parse()
    try:
        content = Path(asset_path).read_bytes()
        stamp = _file_stamp(parser_file)
    except OSError:
        return parse()
    digest = hashlib.blake2b(stamp + variant.encode("utf-8") + b"\0" + content, digest_size=20).digest()
    now = time.time()
    try:
        found = database.execute("SELECT used, body FROM docs WHERE digest = ?", (digest,)).fetchone()
        if found is not None:
            if now - found[0] > 86400:
                database.execute("UPDATE docs SET used = ? WHERE digest = ?", (now, digest))
            loaded = json.loads(zlib.decompress(found[1]))
            return {file_id: (doc[0], doc[1]) for file_id, doc in loaded.items()}
    except (sqlite3.Error, ValueError, zlib.error):
        pass
    docs = parse()
    if docs:
        try:
            packed = zlib.compress(json.dumps(docs).encode("utf-8"), 1)
            database.execute("INSERT OR REPLACE INTO docs VALUES (?, ?, ?)", (digest, now, packed))
        except (sqlite3.Error, TypeError, ValueError):  # the cache is an optimisation: a doc it cannot serialise is simply not cached
            pass
    return docs
