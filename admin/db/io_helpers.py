#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
PMHub Shared Database & JSON I/O Helpers (admin/db/io_helpers.py)
=================================================================
Centralizes common SQLite connection setup, Windows-safe atomic JSON writes,
and sharded archive JSON resolution/loading across exporter, seeder, syncer,
reporting tools, utils, and test suites.
"""

from contextlib import contextmanager
import json
import os
import re
import sqlite3
import time
from pathlib import Path
from typing import Any, Callable, Dict, Generator, List, Optional

BASE_DIR = Path(__file__).resolve().parent.parent.parent
DEFAULT_DB_PATH = BASE_DIR / "admin" / "pmhub.db"

_ARCHIVE_SHARD_RE = re.compile(r"data_archive_(\d+)\.json$")


def open_db_connection(
    db_path: Path = DEFAULT_DB_PATH,
    timeout: float = 30.0,
    row_factory: Any = None,
    foreign_keys: bool = True,
) -> sqlite3.Connection:
    """Create and configure a raw SQLite connection (caller must close)."""
    conn = sqlite3.connect(str(db_path), timeout=timeout)
    if foreign_keys:
        conn.execute("PRAGMA foreign_keys = ON;")
    if row_factory is not None:
        conn.row_factory = row_factory
    return conn


@contextmanager
def open_db(
    db_path: Path = DEFAULT_DB_PATH,
    timeout: float = 30.0,
    row_factory: Any = None,
    foreign_keys: bool = True,
) -> Generator[sqlite3.Connection, None, None]:
    """Open a SQLite connection with consistent timeout, PRAGMA, and cleanup."""
    conn = open_db_connection(db_path, timeout=timeout, row_factory=row_factory, foreign_keys=foreign_keys)
    try:
        yield conn
    finally:
        conn.close()


def safe_write_json(
    file_path: Path,
    data_obj: Any,
    minify: bool = False,
    retries: int = 5,
    retry_delay: float = 0.35,
) -> bool:
    """Atomically write JSON via a temp file with retry for Windows handle locks."""
    file_path = Path(file_path)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = file_path.with_suffix(".tmp")
    for attempt in range(retries):
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                if minify:
                    json.dump(data_obj, f, ensure_ascii=False, separators=(",", ":"))
                else:
                    json.dump(data_obj, f, ensure_ascii=False, indent=2)
            if file_path.exists():
                try:
                    file_path.unlink()
                except OSError:
                    pass
            os.replace(tmp_path, file_path)
            return True
        except (PermissionError, OSError):
            if attempt == retries - 1:
                raise
            time.sleep(retry_delay)
    return False


def _archive_shard_sort_key(path: Path):
    m = _ARCHIVE_SHARD_RE.search(path.name)
    return (0, int(m.group(1))) if m else (1, path.name)


def resolve_archive_paths(
    public_data: Optional[Dict[str, Any]],
    public_json_path: Path,
    archive_json_path: Optional[Path] = None,
) -> List[Path]:
    """
    Resolve archive JSON file paths in priority order:
    1. Explicit ``public_data['archiveFiles']`` shard list
    2. Explicit ``archive_json_path`` if provided and existing (legacy single-file compatibility)
    3. Globbed ``data_archive_*.json`` shards sorted numerically
    4. Legacy ``data_archive.json`` next to ``public_json_path`` if present
    """
    public_json_path = Path(public_json_path)
    base_dir = public_json_path.parent

    if isinstance(public_data, dict):
        archive_files = public_data.get("archiveFiles")
        if isinstance(archive_files, list) and archive_files:
            return [base_dir / fname for fname in archive_files]

    if archive_json_path is not None:
        arc_path = Path(archive_json_path)
        if arc_path.exists():
            return [arc_path]

    shard_paths = sorted(base_dir.glob("data_archive_*.json"), key=_archive_shard_sort_key)
    if shard_paths:
        return shard_paths

    legacy_path = base_dir / "data_archive.json"
    if legacy_path.exists():
        return [legacy_path]

    return []


def load_archive_meetings(
    public_data: Optional[Dict[str, Any]],
    public_json_path: Path,
    archive_json_path: Optional[Path] = None,
    on_error: Optional[Callable[[Path, Exception], None]] = None,
) -> List[Dict[str, Any]]:
    """Load and concatenate ``meetings`` lists across all resolved archive JSON files."""
    meetings: List[Dict[str, Any]] = []
    for arc_path in resolve_archive_paths(public_data, public_json_path, archive_json_path):
        if not arc_path.exists():
            continue
        try:
            with open(arc_path, "r", encoding="utf-8") as f:
                arc_data = json.load(f)
            if isinstance(arc_data, dict) and isinstance(arc_data.get("meetings"), list):
                meetings.extend(arc_data["meetings"])
        except Exception as exc:
            if on_error is not None:
                on_error(arc_path, exc)
    return meetings
